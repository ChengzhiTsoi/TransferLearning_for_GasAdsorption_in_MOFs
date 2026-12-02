# -*- coding: utf-8 -*-
"""Summarize Multi-source TL results next to job_index.csv."""
from pathlib import Path
from tempfile import NamedTemporaryFile
import numpy as np
import pandas as pd


# Locate jobs. A multi-source job is identified by all source conditions + target.
Root = Path(__file__).resolve().parent
Jobs = pd.read_csv(Root / 'job_index.csv')
Pair = ['job_name', 'source', 'source_conditions', 'target', 'target_size']
Keys = ['run', 'seed'] + Pair + ['job_dir']
Metrics = ['R2', 'RMSE', 'MAE', 'Loss']
Datasets = ['Test', 'Validation', 'Training']
Stages = ['Target', 'Source']

if (Jobs[Keys].isna().any().any() or
        Jobs.duplicated(Pair + ['seed']).any() or
        Jobs.duplicated(['job_dir']).any()):
    raise ValueError('Missing job identifiers or duplicate source/target/size + seed / job_dir in job_index.csv.')

# Read Target and combined Source metrics from each completed job.
records = []
statuses = []
source_task_records = []
for job in Jobs[Keys].to_dict('records'):
    status = job.copy()
    for stage in Stages:
        path = Root / job['job_dir'] / f'{stage}_results.csv'
        try:
            data = pd.read_csv(path, usecols=['Dataset', 'N'] + Metrics)
            if len(data) != len(Datasets) or set(data['Dataset']) != set(Datasets):
                raise ValueError('Expected one row each for Training, Validation and Test.')
            data[['N'] + Metrics] = data[['N'] + Metrics].apply(pd.to_numeric)
            if stage == 'Target' and job['target_size'] != 0 and data.loc[data['Dataset'] == 'Training', 'N'].iloc[0] != job['target_size']:
                raise ValueError('Target training count does not match target_size.')
            if not np.isfinite(data[['N'] + Metrics].to_numpy(dtype=float)).all():
                raise ValueError('Incomplete or nonfinite metric values.')
        except FileNotFoundError:
            status[stage] = 'Awaiting file'
            continue
        except (ValueError, OSError, KeyError) as error:
            status[stage] = f'Check file: {error}'
            continue

        status[stage] = 'Extracted'
        for row in data.to_dict('records'):
            records.append({**job, 'Stage': stage, **row})

    # The multi-source DNN also writes one metric table per individual source head.
    path = Root / job['job_dir'] / 'Source_task_results.csv'
    try:
        data = pd.read_csv(path, usecols=['Source_task', 'Dataset', 'N'] + Metrics)
        if (data.duplicated(['Source_task', 'Dataset']).any() or
                len(data) != 3 * data['Source_task'].nunique() or
                set(data['Dataset']) != set(Datasets) or
                set(data['Source_task']) != set(job['source_conditions'].split('+'))):
            raise ValueError('Expected Training, Validation and Test for each source task.')
        data[['N'] + Metrics] = data[['N'] + Metrics].apply(pd.to_numeric)
        if not np.isfinite(data[['N'] + Metrics].to_numpy(dtype=float)).all():
            raise ValueError('Incomplete or nonfinite metric values.')
    except FileNotFoundError:
        status['Source_details'] = 'Awaiting file'
    except (ValueError, OSError, KeyError) as error:
        status['Source_details'] = f'Check file: {error}'
    else:
        status['Source_details'] = 'Extracted'
        for row in data.to_dict('records'):
            source_task_records.append({**job, **row})
    statuses.append(status)

Runs = pd.DataFrame(records, columns=Keys + ['Stage', 'Dataset', 'N'] + Metrics)
Status = pd.DataFrame(statuses, columns=Keys + Stages + ['Source_details'])
Source_tasks = pd.DataFrame(source_task_records, columns=Keys + ['Source_task', 'Dataset', 'N'] + Metrics)

# Average each complete Source-conditions -> Target combination over available seeds.
expected = Jobs.groupby(Pair, sort=False).size().rename('Expected_seeds').reset_index()
grid = pd.MultiIndex.from_product([Stages, Datasets], names=['Stage', 'Dataset']).to_frame(index=False)
expected['_join'] = 1
grid['_join'] = 1
Summary = expected.merge(grid, on='_join').drop(columns='_join')
groups = Pair + ['Stage', 'Dataset']
Runs[['N'] + Metrics] = Runs[['N'] + Metrics].astype(float)
by_seed = Runs.groupby(groups, sort=False)
stats = by_seed[Metrics].agg(['mean', 'sem'])
stats.columns = [f'{metric}_{stat}' for metric, stat in stats.columns]
stats['Available_seeds'] = by_seed.size()
for stat in ['mean', 'min', 'max']:
    stats[f'N_{stat}'] = by_seed['N'].agg(stat)
Summary = Summary.merge(stats.reset_index(), on=groups, how='left')
Summary['Available_seeds'] = Summary['Available_seeds'].fillna(0).astype(int)
Summary['All_seeds_ready'] = Summary['Available_seeds'] == Summary['Expected_seeds']
Target_test = Summary.loc[(Summary['Stage'] == 'Target') & (Summary['Dataset'] == 'Test')]

# Summarize individual source heads separately for each target size.
source_keys = Pair + ['Source_task', 'Dataset']
Source_tasks[['N'] + Metrics] = Source_tasks[['N'] + Metrics].astype(float)
source_by_seed = Source_tasks.groupby(source_keys, sort=False)
Source_summary = source_by_seed[Metrics].agg(['mean', 'sem'])
Source_summary.columns = [f'{metric}_{stat}' for metric, stat in Source_summary.columns]
Source_summary['Available_seeds'] = source_by_seed.size()
for stat in ['mean', 'min', 'max']:
    Source_summary[f'N_{stat}'] = source_by_seed['N'].agg(stat)
Source_summary = Source_summary.reset_index()

# Save in the same workbook format, with source-specific summaries.
with NamedTemporaryFile(dir=Root, suffix='.xlsx', delete=False) as temporary:
    temporary_path = Path(temporary.name)
try:
    with pd.ExcelWriter(temporary_path, engine='openpyxl') as writer:
        for sheet, table in [('Target_test', Target_test), ('Summary', Summary),
                             ('Individual_runs', Runs), ('Job_status', Status),
                             ('Source_task_runs', Source_tasks), ('Source_task_summary', Source_summary)]:
            table.to_excel(writer, sheet_name=sheet, index=False, freeze_panes=(1, 2))
    temporary_path.replace(Root / 'MSTL_results.xlsx')
finally:
    if temporary_path.exists():
        temporary_path.unlink()
