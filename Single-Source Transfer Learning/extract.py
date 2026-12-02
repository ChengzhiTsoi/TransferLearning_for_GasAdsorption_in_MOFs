# -*- coding: utf-8 -*-
"""Run next to job_index.csv to summarize available transfer-learning results."""
from pathlib import Path
from tempfile import NamedTemporaryFile
import numpy as np
import pandas as pd


# Locate jobs and enforce one observation per seed and transfer direction.
Root = Path(__file__).resolve().parent
Jobs = pd.read_csv(Root / 'job_index.csv')
Pair = ['source', 'target']
Keys = Pair + ['run', 'seed', 'job_dir']
Metrics = ['R2', 'RMSE', 'MAE', 'Loss']
Datasets = ['Test', 'Validation', 'Training']
Stages = ['Target', 'Source']

if Jobs[Keys].isna().any().any() or Jobs.duplicated(Pair + ['seed']).any():
    raise ValueError('Missing job identifiers or duplicate seeds in job_index.csv.')

# Extract each stage independently, including source results available before fine-tuning ends.
records = []
statuses = []
for job in Jobs[Keys].to_dict('records'):
    status = job.copy()
    for stage in Stages:
        path = Root / job['job_dir'] / f'{stage}_results.csv'
        try:
            data = pd.read_csv(path, usecols=['Dataset', 'N'] + Metrics)
            if len(data) != len(Datasets) or set(data['Dataset']) != set(Datasets):
                raise ValueError('Expected one row each for Training, Validation and Test.')
            data[['N'] + Metrics] = data[['N'] + Metrics].apply(pd.to_numeric)
            if not np.isfinite(data[['N'] + Metrics].to_numpy(dtype=float)).all():
                raise ValueError('Incomplete or nonfinite metric values.')
        except FileNotFoundError:
            status[stage] = 'Awaiting file'
            continue
        except (ValueError, OSError) as error:
            status[stage] = f'Check file: {error}'
            continue

        status[stage] = 'Extracted'
        for row in data.to_dict('records'):
            records.append({**job, 'Stage': stage, **row})
    statuses.append(status)

Runs = pd.DataFrame(records, columns=Keys + ['Stage', 'Dataset', 'N'] + Metrics)
Status = pd.DataFrame(statuses, columns=Keys + Stages)

# Summarize seeds for each direction, stage and split, retaining pairs with no results yet.
expected = Jobs.groupby(Pair, sort=False).size().rename('Expected_seeds').reset_index()
grid = pd.MultiIndex.from_product([Stages, Datasets], names=['Stage', 'Dataset']).to_frame(index=False)
Summary = expected.merge(grid, how='cross')
groups = Pair + ['Stage', 'Dataset']
Runs[Metrics] = Runs[Metrics].astype(float)
by_seed = Runs.groupby(groups, sort=False)
stats = by_seed[Metrics].agg(['mean', 'sem'])
stats.columns = [f'{metric}_{stat}' for metric, stat in stats.columns]
stats['Available_seeds'] = by_seed.size()
Summary = Summary.merge(stats.reset_index(), on=groups, how='left')
Summary['Available_seeds'] = Summary['Available_seeds'].fillna(0).astype(int)
Summary['All_seeds_ready'] = Summary['Available_seeds'] == Summary['Expected_seeds']
Target_test = Summary.loc[(Summary['Stage'] == 'Target') & (Summary['Dataset'] == 'Test')]

# Publish a complete workbook after writing all sheets.
with NamedTemporaryFile(dir=Root, suffix='.xlsx', delete=False) as temporary:
    temporary_path = Path(temporary.name)
try:
    with pd.ExcelWriter(temporary_path, engine='openpyxl') as writer:
        for sheet, table in [('Target_test', Target_test), ('Summary', Summary),
                             ('Individual_runs', Runs), ('Job_status', Status)]:
            table.to_excel(writer, sheet_name=sheet, index=False, freeze_panes=(1, 2))
    temporary_path.replace(Root / 'TL_results.xlsx')
finally:
    temporary_path.unlink(missing_ok=True)
