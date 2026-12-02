# -*- coding: utf-8 -*-
"""Run next to job_index.csv to summarize available direct-learning results."""
from pathlib import Path
from tempfile import NamedTemporaryFile
import numpy as np
import pandas as pd


# Locate jobs and enforce one observation per seed and target task.
Root = Path(__file__).resolve().parent
Jobs = pd.read_csv(Root / 'job_index.csv')
Task = ['target', 'target_size']
Keys = Task + ['run', 'seed', 'job_dir']
Metrics = ['R2', 'RMSE', 'MAE', 'Loss']
Datasets = ['Test', 'Validation', 'Training']

if Jobs[Keys].isna().any().any() or Jobs.duplicated(Task + ['seed']).any():
    raise ValueError('Missing job identifiers or duplicate seeds in job_index.csv.')

# Extract direct-learning results from each available job.
records = []
statuses = []
for job in Jobs[Keys].to_dict('records'):
    status = job.copy()
    path = Root / job['job_dir'] / 'Direct_results.csv'
    try:
        data = pd.read_csv(path, usecols=['Dataset', 'N'] + Metrics)
        if len(data) != len(Datasets) or set(data['Dataset']) != set(Datasets):
            raise ValueError('Expected one row each for Training, Validation and Test.')
        data[['N'] + Metrics] = data[['N'] + Metrics].apply(pd.to_numeric)
        if not np.isfinite(data[['N'] + Metrics].to_numpy(dtype=float)).all():
            raise ValueError('Incomplete or nonfinite metric values.')
    except FileNotFoundError:
        status['Direct'] = 'Awaiting file'
    except (ValueError, OSError) as error:
        status['Direct'] = f'Check file: {error}'
    else:
        status['Direct'] = 'Extracted'
        for row in data.to_dict('records'):
            records.append({**job, **row})
    statuses.append(status)

Runs = pd.DataFrame(records, columns=Keys + ['Dataset', 'N'] + Metrics)
Status = pd.DataFrame(statuses, columns=Keys + ['Direct'])

# Summarize seeds for each task and split, retaining tasks with no results yet.
expected = Jobs.groupby(Task, sort=False).size().rename('Expected_seeds').reset_index()
grid = pd.DataFrame({'Dataset': Datasets})
Summary = expected.merge(grid, how='cross')
groups = Task + ['Dataset']
Runs[['N'] + Metrics] = Runs[['N'] + Metrics].astype(float)
by_seed = Runs.groupby(groups, sort=False)
stats = by_seed[Metrics].agg(['mean', 'sem'])
stats.columns = [f'{metric}_{stat}' for metric, stat in stats.columns]
stats['N_mean'] = by_seed['N'].mean()
stats['N_min'] = by_seed['N'].min()
stats['N_max'] = by_seed['N'].max()
stats['Available_seeds'] = by_seed.size()
Summary = Summary.merge(stats.reset_index(), on=groups, how='left')
Summary['Available_seeds'] = Summary['Available_seeds'].fillna(0).astype(int)
Summary['All_seeds_ready'] = Summary['Available_seeds'] == Summary['Expected_seeds']
Target_test = Summary.loc[Summary['Dataset'] == 'Test']

# Publish a complete workbook after writing all sheets.
with NamedTemporaryFile(dir=Root, suffix='.xlsx', delete=False) as temporary:
    temporary_path = Path(temporary.name)
try:
    with pd.ExcelWriter(temporary_path, engine='openpyxl') as writer:
        for sheet, table in [('Target_test', Target_test), ('Summary', Summary),
                             ('Individual_runs', Runs), ('Job_status', Status)]:
            table.to_excel(writer, sheet_name=sheet, index=False, freeze_panes=(1, 2))
    temporary_path.replace(Root / 'Direct_results.xlsx')
finally:
    temporary_path.unlink(missing_ok=True)
