#!/bin/bash
set -euo pipefail

# Run this script inside MultiSource_Condor_5Runs.
cd "$(dirname "$0")"

Excel="$(pwd -P)/AllData.xlsx"
Max_materialize=1000
Max_jobs=${MAX_JOBS:-0}   # 0 = all jobs; 2 = two-job test
Auto_submit=${AUTO_SUBMIT:-1}

[[ -f job_paths.txt ]] || { echo 'Missing job_paths.txt' >&2; exit 1; }
[[ -f "$Excel" ]] || { echo "Missing Excel file: $Excel" >&2; exit 1; }

: > scripts.txt
job_count=0
while IFS= read -r jobdir || [[ -n "$jobdir" ]]; do
    [[ -z "$jobdir" ]] && continue
    [[ -f "$jobdir/train.py" ]] || { echo "Missing: $jobdir/train.py" >&2; exit 1; }

    # train.py expects AllData.xlsx in the same folder.
    if [[ ! -e "$jobdir/AllData.xlsx" ]]; then
        [[ ! -L "$jobdir/AllData.xlsx" ]] || { echo "Broken Excel link: $jobdir/AllData.xlsx" >&2; exit 1; }
        ln -s "$Excel" "$jobdir/AllData.xlsx"
    fi

    printf '%s/train.py\n' "$(cd "$jobdir" && pwd -P)" >> scripts.txt
    job_count=$((job_count + 1))
    if [[ "$Max_jobs" -gt 0 && "$job_count" -ge "$Max_jobs" ]]; then
        break
    fi
done < job_paths.txt

[[ "$job_count" -gt 0 ]] || { echo 'No jobs in job_paths.txt' >&2; exit 1; }

cat > run_py.sh <<'EOF'
#!/bin/bash
set -e
source /users/ccai/miniconda3/bin/activate dl-env
export OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
exec python "$1"
EOF
chmod +x run_py.sh

Runner="$(pwd -P)/run_py.sh"
cat > condor.sh <<EOF
#!/bin/bash
Universe = vanilla
Executable = $Runner
Arguments = \$(script)

should_transfer_files = NO

output = \$(script).out
error = \$(script).err
log = \$(script).log

request_cpus = 1
request_memory = 1GB
max_materialize = $Max_materialize

queue script from scripts.txt
EOF

if [[ "$Auto_submit" == 1 ]]; then
    condor_submit condor.sh
fi
