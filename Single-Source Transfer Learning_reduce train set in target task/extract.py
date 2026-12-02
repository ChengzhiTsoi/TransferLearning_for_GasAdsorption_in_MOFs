# -*- coding: utf-8 -*-
"""Summarize source/target training metrics by full task condition and run."""
from pathlib import Path
from tempfile import NamedTemporaryFile
import numpy as np
import pandas as pd
from openpyxl import Workbook


# Settings
Root = Path(__file__).resolve().parent
Jobs = pd.read_csv(Root / 'job_index.csv')
Metrics = ['R2', 'RMSE', 'MAE', 'Loss']
Datasets = ['Test', 'Validation', 'Training']
Stages = ['Target', 'Source']

# A source/target pair can appear at several training-data sizes.
# Group by the full job folder after removing its Run_1, Run_2, ... prefix.
Required = ['run', 'seed', 'job_dir']
if not set(Required).issubset(Jobs.columns):
    raise ValueError('job_index.csv must contain run, seed, and job_dir.')
if Jobs[Required].isna().any().any():
    raise ValueError('Missing run, seed, or job_dir in job_index.csv.')
if Jobs['job_dir'].duplicated().any():
    raise ValueError('Duplicate job_dir values in job_index.csv.')

Jobs['case_id'] = (Jobs['job_dir'].astype(str)
                   .str.replace('\\', '/', regex=False)
                   .str.replace(r'(^|/)Run_[0-9]+/', r'\1', regex=True))

if Jobs.duplicated(['case_id', 'run']).any():
    raise ValueError('Repeated task condition within the same run; check job_dir.')

# Keep all metadata in the job index, including any Target_size / sample-size columns.
Keys = ['case_id'] + [name for name in Jobs.columns if name != 'case_id']
Metadata = ['case_id'] + [name for name in Jobs.columns
                          if name not in ['case_id', 'run', 'seed', 'job_dir']]

# Read results already available. Missing/incomplete jobs are recorded, not discarded.
records = []
statuses = []
for job in Jobs[Keys].to_dict('records'):
    status = dict(job)
    for stage in Stages:
        path = Root / job['job_dir'] / (stage + '_results.csv')
        if stage == 'Target' and not path.exists():
            alternative = Root / job['job_dir'] / 'TL_results.csv'
            if alternative.exists():
                path = alternative
        try:
            data = pd.read_csv(path, usecols=['Dataset', 'N'] + Metrics)
            if len(data) != len(Datasets) or set(data['Dataset']) != set(Datasets):
                raise ValueError('Expected one row per Training, Validation and Test.')
            data[['N'] + Metrics] = data[['N'] + Metrics].apply(pd.to_numeric)
            if not np.isfinite(data[['N'] + Metrics].to_numpy(dtype=float)).all():
                raise ValueError('Incomplete or nonfinite metrics.')
        except FileNotFoundError:
            status[stage] = 'Awaiting file'
            continue
        except (ValueError, OSError, KeyError) as error:
            status[stage] = 'Check file: ' + str(error)
            continue

        status[stage] = 'Extracted'
        for row in data.to_dict('records'):
            records.append({**job, 'Stage': stage, **row})
    statuses.append(status)

Runs = pd.DataFrame(records, columns=Keys + ['Stage', 'Dataset', 'N'] + Metrics)
Status = pd.DataFrame(statuses, columns=Keys + Stages)

# Each full experimental condition (including data size) is a separate group.
Expected = Jobs.groupby('case_id', sort=False).size().rename('Expected_runs').reset_index()
Grid = pd.DataFrame([(stage, data) for stage in Stages for data in Datasets],
                    columns=['Stage', 'Dataset'])
Summary = (Expected.assign(_join=1)
           .merge(Grid.assign(_join=1), on='_join')
           .drop(columns='_join'))

Groups = ['case_id', 'Stage', 'Dataset']
if len(Runs) > 0:
    Runs[['N'] + Metrics] = Runs[['N'] + Metrics].astype(float)
    by_run = Runs.groupby(Groups, sort=False)
    Stats = by_run[['N'] + Metrics].agg(['mean', 'sem'])
    Stats.columns = [metric + '_' + stat for metric, stat in Stats.columns]
    Stats['Available_runs'] = by_run.size()
    Summary = Summary.merge(Stats.reset_index(), on=Groups, how='left')
else:
    for field in ['N'] + Metrics:
        Summary[field + '_mean'] = np.nan
        Summary[field + '_sem'] = np.nan
    Summary['Available_runs'] = 0

Summary['Available_runs'] = Summary['Available_runs'].fillna(0).astype(int)
Summary['All_runs_ready'] = Summary['Available_runs'] == Summary['Expected_runs']

# Retain original source/target/task-size metadata for filtering and comparisons.
Summary = (Jobs[Metadata].drop_duplicates('case_id')
           .merge(Summary, on='case_id', how='right'))
Target_test = Summary.loc[(Summary['Stage'] == 'Target') &
                          (Summary['Dataset'] == 'Test')].copy()

# Write all four sheets with streaming Excel output to reduce memory use.
with NamedTemporaryFile(dir=Root, suffix='.xlsx', delete=False) as temporary:
    temporary_path = Path(temporary.name)
try:
    book = Workbook(write_only=True)
    for sheet_name, table in [('Target_test', Target_test), ('Summary', Summary),
                              ('Individual_runs', Runs), ('Job_status', Status)]:
        sheet = book.create_sheet(sheet_name)
        sheet.append(list(table.columns))
        for row in table.itertuples(index=False, name=None):
            values = []
            for value in row:
                if pd.isna(value):
                    values.append(None)
                elif isinstance(value, np.generic):
                    values.append(value.item())
                else:
                    values.append(value)
            sheet.append(values)
    book.save(temporary_path)
    temporary_path.replace(Root / 'TL_results.xlsx')
finally:
    if temporary_path.exists():
        temporary_path.unlink()
