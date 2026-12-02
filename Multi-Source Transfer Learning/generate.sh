#!/usr/bin/env bash
# Generate all multi-source TL combinations for the existing submit_jobs.sh.
# Put this script with TransferLearning_MultiSource.py, AllData.xlsx, submit_jobs.sh.

set -euo pipefail

base_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
template="$base_dir/TransferLearning_MultiSource.py"
excel="$base_dir/AllData.xlsx"
outdir="${OUTDIR:-$base_dir/MultiSource_Condor_5Runs}"

# Settings
seeds=(42 43 44 45 46)
max_cases="${MAX_CASES:-0}"   # 0: all 702 combinations; 2: first two for testing

# One condition is selected from each participating gas for each source set.
n2_specs=(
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
)
o2_specs=('O2,298,100000')
co2_specs=('CO2,298,15000' 'CO2,298,1600000')

targets=(
    'CH4,280,100000'
    'CH4,280,580000'
    'CH4,280,6500000'
    'CH4,298,100000'
    'CH4,298,580000'
    'CH4,298,6500000'
)

# 23x1 + 23x2 + 1x2 + 23x1x2 = 117 multi-source sets.
source_sets=()
for n2 in "${n2_specs[@]}"; do
    for o2 in "${o2_specs[@]}"; do
        source_sets+=("N2+O2|${n2};${o2}")
    done
    for co2 in "${co2_specs[@]}"; do
        source_sets+=("N2+CO2|${n2};${co2}")
    done
done
for o2 in "${o2_specs[@]}"; do
    for co2 in "${co2_specs[@]}"; do
        source_sets+=("O2+CO2|${o2};${co2}")
    done
done
for n2 in "${n2_specs[@]}"; do
    for o2 in "${o2_specs[@]}"; do
        for co2 in "${co2_specs[@]}"; do
            source_sets+=("N2+O2+CO2|${n2};${o2};${co2}")
        done
    done
done

# Check files before generating jobs.
for filename in "$template" "$excel" "$base_dir/submit_jobs.sh"; do
    if [[ ! -f "$filename" ]]; then
        echo "Missing required file: $filename" >&2
        exit 1
    fi
done
if [[ "$base_dir" == *","* || "$base_dir" == *" "* || "$outdir" == *","* || "$outdir" == *" "* ]]; then
    echo 'Please use paths without spaces or commas.' >&2
    exit 1
fi
if [[ ! "$max_cases" =~ ^[0-9]+$ ]]; then
    echo 'MAX_CASES must be a nonnegative integer.' >&2
    exit 1
fi
for name in Source Target Seed Split_seed; do
    if [[ $(grep -Ec "^${name}[[:space:]]*=" "$template") -ne 1 ]]; then
        echo "Expected exactly one variable named $name in $template" >&2
        exit 1
    fi
done
if [[ -e "$outdir/job_index.csv" ]]; then
    echo "Output already exists: $outdir (choose a different OUTDIR)." >&2
    exit 1
fi

mkdir -p "$outdir"
ln -s "$excel" "$outdir/AllData.xlsx"
printf 'run,seed,job_name,source,target,job_dir,source_conditions\n' > "$outdir/job_index.csv"
: > "$outdir/job_paths.txt"
printf 'source_set,source_conditions\n' > "$outdir/source_sets.csv"
printf 'gas,temperature_K,pressure_Pa\n' > "$outdir/target_groups.csv"
for target_spec in "${targets[@]}"; do
    IFS=, read -r target_gas target_temp target_pressure <<< "$target_spec"
    printf '%s,%s,%s\n' "$target_gas" "$target_temp" "$target_pressure" >> "$outdir/target_groups.csv"
done

# Each source set is fine-tuned separately on all six CH4 targets.
case_count=0
job_count=0
for source_set in "${source_sets[@]}"; do
    IFS='|' read -r source_label conditions <<< "$source_set"

    source_expression=''
    source_conditions=''
    IFS=';' read -ra condition_list <<< "$conditions"
    for condition in "${condition_list[@]}"; do
        IFS=, read -r gas temperature pressure <<< "$condition"
        if [[ -n "$source_expression" ]]; then
            source_expression+=', '
            source_conditions+='+'
        fi
        source_expression+="('${gas}', ${temperature}, ${pressure})"
        source_conditions+="${gas}_${temperature}K_${pressure}Pa"
    done
    source_expression="(${source_expression})"
    printf '%s,%s\n' "$source_label" "$source_conditions" >> "$outdir/source_sets.csv"

    for target_spec in "${targets[@]}"; do
        if (( max_cases > 0 && case_count >= max_cases )); then
            break 2
        fi
        IFS=, read -r target_gas target_temp target_pressure <<< "$target_spec"
        target_id="${target_gas}_${target_temp}K_${target_pressure}Pa"
        pair_name="${source_conditions}_TO_${target_id}"
        case_count=$((case_count + 1))

        for k in "${!seeds[@]}"; do
            seed="${seeds[k]}"
            run="Run_$((k + 1))"
            jobdir="$run/jobs/$pair_name"
            mkdir -p "$outdir/$jobdir"

            # Only replace Source, Target, and Seed. All other settings unchanged.
            sed -E \
                -e "s|^Source[[:space:]]*=.*|Source = ${source_expression}|" \
                -e "s|^Target[[:space:]]*=.*|Target = ('${target_gas}', ${target_temp}, ${target_pressure})|" \
                -e "s|^Seed[[:space:]]*=.*|Seed = ${seed}|" \
                "$template" > "$outdir/$jobdir/train.py"

            printf '%s\n' "$jobdir" >> "$outdir/job_paths.txt"
            printf '%s,%s,%s,%s,%s,%s,%s\n' \
                "$run" "$seed" "$pair_name" "$source_label" "$target_id" "$jobdir" "$source_conditions" \
                >> "$outdir/job_index.csv"
            job_count=$((job_count + 1))
        done
    done
done

cp "$base_dir/submit_jobs.sh" "$outdir/submit_jobs.sh"

echo "Created $case_count multi-source -> CH4 combinations and $job_count jobs in $outdir"
echo "To submit: cd '$outdir' && bash submit_jobs.sh"
