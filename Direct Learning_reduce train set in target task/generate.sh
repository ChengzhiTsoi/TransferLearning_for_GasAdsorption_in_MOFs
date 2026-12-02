#!/usr/bin/env bash
# Generate 50 seeded direct-learning jobs per target and training size.
# Put generate.sh, DNN_DirectLearning.py, submit_jobs.sh, and AllData.xlsx together.

set -euo pipefail

base_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
template="$base_dir/DNN_DirectLearning.py"
excel="$base_dir/AllData.xlsx"
outdir="${OUTDIR:-$base_dir/Direct_Condor_TargetSizes_50Runs}"

# Settings
seeds=($(seq 42 91))
read -r -a target_sizes <<< "${TARGET_SIZES:-10 25 50 100 200 500 1000 0}" # 0: full pool
max_targets="${MAX_TARGETS:-0}"        # 0: all targets; 2: two targets for testing
include_n2_77k=1                    # 1: include N2 at 77 K

# Available gas, temperature (K), pressure (Pa) combinations in AllData.xlsx.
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

# Check input files and settings.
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

if [[ ! "$max_targets" =~ ^[0-9]+$ ]]; then
    echo 'MAX_TARGETS must be a nonnegative integer.' >&2
    exit 1
fi

if (( ${#target_sizes[@]} == 0 )); then
    echo 'TARGET_SIZES cannot be empty.' >&2
    exit 1
fi
for size in "${target_sizes[@]}"; do
    if [[ ! "$size" =~ ^(0|[2-9]|[1-9][0-9]+)$ ]]; then
        echo "Invalid target size: $size (use 0 or an integer >= 2)." >&2
        exit 1
    fi
done
if [[ $(printf '%s\n' "${target_sizes[@]}" | sort -u | wc -l) -ne ${#target_sizes[@]} ]]; then
    echo 'Duplicate TARGET_SIZES.' >&2
    exit 1
fi

for name in Target Target_size Seed Split_seed; do
    if [[ $(grep -Ec "^${name}[[:space:]]*=" "$template") -ne 1 ]]; then
        echo "Expected exactly one setting named $name in $template" >&2
        exit 1
    fi
done

if [[ -e "$outdir/job_index.csv" ]]; then
    echo "Output already exists: $outdir (choose a new OUTDIR or move the old folder)." >&2
    exit 1
fi

mkdir -p "$outdir"
ln -s "$excel" "$outdir/AllData.xlsx"
printf 'gas,temperature_K,pressure_Pa\n' > "$outdir/data_groups.csv"
printf 'run,seed,job_name,target,target_size,job_dir\n' > "$outdir/job_index.csv"
: > "$outdir/job_paths.txt"

# Generate each target task once per training size and random seed.
target_count=0
job_count=0
for group in "${groups[@]}"; do
    IFS=, read -r target_gas target_temp target_pressure <<< "$group"

    if [[ "$include_n2_77k" == 0 && "$target_gas" == N2 && "$target_temp" == 77 ]]; then
        continue
    fi

    if (( max_targets > 0 && target_count >= max_targets )); then
        break
    fi

    target_count=$((target_count + 1))
    target_id="${target_gas}_${target_temp}K_${target_pressure}Pa"
    printf '%s,%s,%s\n' "$target_gas" "$target_temp" "$target_pressure" >> "$outdir/data_groups.csv"

    for size in "${target_sizes[@]}"; do
        for k in "${!seeds[@]}"; do
            seed="${seeds[k]}"
            run="Run_$((k + 1))"
            job_name="${target_id}_N${size}"
            jobdir="$run/jobs/$job_name"
            mkdir -p "$outdir/$jobdir"

            # Replace Target, Target_size and Seed; keep Split_seed fixed.
            sed -E \
                -e "s|^Target[[:space:]]*=.*|Target = ('${target_gas}', ${target_temp}, ${target_pressure})|" \
                -e "s|^Target_size[[:space:]]*=.*|Target_size = ${size}|" \
                -e "s|^Seed[[:space:]]*=.*|Seed = ${seed}|" \
                "$template" > "$outdir/$jobdir/train.py"

            printf '%s\n' "$jobdir" >> "$outdir/job_paths.txt"
            printf '%s,%s,%s,%s,%s,%s\n' \
                "$run" "$seed" "$job_name" "$target_id" "$size" "$jobdir" \
                >> "$outdir/job_index.csv"
            job_count=$((job_count + 1))
        done
    done
done

# The existing submit_jobs.sh creates run_py.sh, condor.sh, and scripts.txt.
cp "$base_dir/submit_jobs.sh" "$outdir/submit_jobs.sh"

echo "Generated $job_count jobs for $target_count targets in $outdir"
