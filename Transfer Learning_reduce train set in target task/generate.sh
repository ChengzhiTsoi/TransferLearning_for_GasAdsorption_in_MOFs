#!/usr/bin/env bash
# Generate training jobs for submit_jobs.sh.
# Put generate.sh, TransferLearning.py, submit_jobs.sh, and AllData.xlsx together.

set -euo pipefail

base_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
template="$base_dir/TransferLearning.py"
excel="$base_dir/AllData.xlsx"
outdir="${OUTDIR:-$base_dir/TL_Condor_Recommended_TargetSizes_50Runs}"

# Settings
seeds=($(seq 42 91))
read -r -a target_sizes <<< "${TARGET_SIZES:-10 25 50 100 200 500 1000 0}"
target_gas_filter="${TARGET_GAS:-}"
max_pairs="${MAX_PAIRS:-0}"          # 0: all pairs; 2: two pairs for testing
include_same_gas="${INCLUDE_SAME_GAS:-0}"                  # 1: include transfers within the same gas
include_n2_77k=1                   # 1: include N2 at 77 K
# Recommended source tasks by target gas (from Source_Dataset_Recommendations.xlsx).
# Each listed source is transferred separately to every condition of its target gas.
# Set RECOMMENDED_ONLY=0 to disable the recommendation filter.
recommended_only="${RECOMMENDED_ONLY:-1}"
declare -A recommended_sources=(
    [CH4]="N2_77K_18Pa N2_77K_20000Pa N2_77K_5623Pa O2_298K_100000Pa"
    [N2]="CH4_280K_100000Pa CH4_280K_580000Pa CH4_280K_6500000Pa CH4_298K_100000Pa CH4_298K_580000Pa CH4_298K_6500000Pa CO2_298K_1600000Pa O2_298K_100000Pa"
    [O2]="CH4_298K_100000Pa N2_77K_4Pa"
    [CO2]="N2_77K_316Pa O2_298K_100000Pa"
)

# Available gas, temperature (K), pressure (Pa) combinations in AllData.xlsx
# Update this list if the pressure columns in AllData.xlsx change.
groups=(
    'CH4,280,100000'
    'CH4,280,580000'
    'CH4,280,6500000'
    'CH4,298,100000'
    'CH4,298,580000'
    'CH4,298,6500000'
    'CO2,298,15000'
    'CO2,298,1600000'
    'N2,77,1'
    'N2,77,4'
    'N2,77,10'
    'N2,77,18'
    'N2,77,75'
    'N2,77,80'
    'N2,77,200'
    'N2,77,316'
    'N2,77,500'
    'N2,77,1000'
    'N2,77,1334'
    'N2,77,1500'
    'N2,77,2000'
    'N2,77,5000'
    'N2,77,5623'
    'N2,77,20000'
    'N2,77,23714'
    'N2,77,40000'
    'N2,77,60000'
    'N2,77,80000'
    'N2,77,99900'
    'N2,77,100000'
    'N2,298,100000'
    'O2,298,100000'
)

# Check input files and variable names in the current Python training script.
for filename in "$template" "$excel" "$base_dir/submit_jobs.sh"; do
    if [[ ! -f "$filename" ]]; then
        echo "Missing required file: $filename" >&2
        exit 1
    fi
done
if [[ "$base_dir" == *","* || "$base_dir" == *" "* || "$outdir" == *","* || "$outdir" == *" "* ]]; then
    echo 'Please use file paths without spaces or commas for this submit script.' >&2
    exit 1
fi
if [[ ! "$max_pairs" =~ ^[0-9]+$ ]]; then
    echo 'MAX_PAIRS must be a nonnegative integer.' >&2
    exit 1
fi
for name in Source Target Target_size Seed Split_seed; do
    if [[ $(grep -Ec "^${name}[[:space:]]*=" "$template") -ne 1 ]]; then
        echo "Expected exactly one setting named $name in $template" >&2
        exit 1
    fi
done
declare -A seen_sizes=()
for size in "${target_sizes[@]}"; do
    if [[ ! "$size" =~ ^(0|[2-9]|[1-9][0-9]+)$ ]] || [[ -n "${seen_sizes[$size]:-}" ]]; then
        echo "Invalid or duplicate target size: $size" >&2
        exit 1
    fi
    seen_sizes[$size]=1
done
if [[ ${#target_sizes[@]} -eq 0 ]]; then exit 1; fi
if [[ -e "$outdir/job_index.csv" ]]; then
    echo "Output already exists: $outdir (choose a new OUTDIR or move the old folder)." >&2
    exit 1
fi

if [[ ! "$recommended_only" =~ ^[01]$ || ! "$include_same_gas" =~ ^[01]$ ]]; then
    echo 'RECOMMENDED_ONLY and INCLUDE_SAME_GAS must be 0 or 1.' >&2
    exit 1
fi
if [[ -n "$target_gas_filter" && ! "$target_gas_filter" =~ ^(CH4|N2|CO2|O2)$ ]]; then
    echo 'Unknown TARGET_GAS.' >&2
    exit 1
fi

mkdir -p "$outdir"
ln -s "$excel" "$outdir/AllData.xlsx"
printf 'gas,temperature_K,pressure_Pa\n' > "$outdir/data_groups.csv"
for group in "${groups[@]}"; do
    IFS=, read -r gas temperature pressure <<< "$group"
    if [[ "$include_n2_77k" == 0 && "$gas" == N2 && "$temperature" == 77 ]]; then
        continue
    fi
    printf '%s,%s,%s\n' "$gas" "$temperature" "$pressure" >> "$outdir/data_groups.csv"
done

printf 'run,seed,job_name,source,target,target_size,job_dir\n' > "$outdir/job_index.csv"
: > "$outdir/job_paths.txt"

# Generate the Source -> Target combinations, then each target size and seed.
pair_count=0
job_count=0
for ((i=0; i<${#groups[@]}; i++)); do
    IFS=, read -r source_gas source_temp source_pressure <<< "${groups[i]}"
    if [[ "$include_n2_77k" == 0 && "$source_gas" == N2 && "$source_temp" == 77 ]]; then
        continue
    fi

    for ((j=0; j<${#groups[@]}; j++)); do
        if (( i == j )); then
            continue
        fi
        IFS=, read -r target_gas target_temp target_pressure <<< "${groups[j]}"
        if [[ "$include_n2_77k" == 0 && "$target_gas" == N2 && "$target_temp" == 77 ]]; then
            continue
        fi
        if [[ -n "$target_gas_filter" && "$target_gas" != "$target_gas_filter" ]]; then
            continue
        fi
        if [[ "$include_same_gas" == 0 && "$source_gas" == "$target_gas" ]]; then
            continue
        fi
        source_id="${source_gas}_${source_temp}K_${source_pressure}Pa"
        if [[ "$recommended_only" == 1 && " ${recommended_sources[$target_gas]:-} " != *" $source_id "* ]]; then
            continue
        fi
        if (( max_pairs > 0 && pair_count >= max_pairs )); then
            break 2
        fi

        pair_count=$((pair_count + 1))
        target_id="${target_gas}_${target_temp}K_${target_pressure}Pa"
        pair_name="${source_id}_TO_${target_id}"

        for size in "${target_sizes[@]}"; do
            for k in "${!seeds[@]}"; do
                seed="${seeds[k]}"
                run="Run_$((k + 1))"
                job_name="${pair_name}_N${size}"
                jobdir="$run/jobs/$job_name"
                mkdir -p "$outdir/$jobdir"

                # Replace Source, Target, Target_size and Seed.
                # Source_epochs, Target_epochs, Batch_size, Source_lr, Target_lr,
                # Split_seed, network structure, and frozen layers are unchanged.
                sed -E \
                    -e "s|^Source[[:space:]]*=.*|Source = ('${source_gas}', ${source_temp}, ${source_pressure})|" \
                    -e "s|^Target[[:space:]]*=.*|Target = ('${target_gas}', ${target_temp}, ${target_pressure})|" \
                    -e "s|^Target_size[[:space:]]*=.*|Target_size = ${size}|" \
                    -e "s|^Seed[[:space:]]*=.*|Seed = ${seed}|" \
                    "$template" > "$outdir/$jobdir/train.py"

                printf '%s\n' "$jobdir" >> "$outdir/job_paths.txt"
                printf '%s,%s,%s,%s,%s,%s,%s\n' \
                    "$run" "$seed" "$job_name" "$source_id" "$target_id" "$size" "$jobdir" \
                    >> "$outdir/job_index.csv"
                job_count=$((job_count + 1))
            done
        done
    done
done

cp "$base_dir/submit_jobs.sh" "$outdir/submit_jobs.sh"

echo "Generated $job_count jobs for $pair_count pairs in $outdir"
