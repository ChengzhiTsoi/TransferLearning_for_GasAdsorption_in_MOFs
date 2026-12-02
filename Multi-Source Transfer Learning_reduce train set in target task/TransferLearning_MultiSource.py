# -*- coding: utf-8 -*-
from pathlib import Path
import re
import numpy as np
import pandas as pd
import torch
import torch.nn as nn
import torch.optim as optim
from torch.utils.data import TensorDataset, DataLoader
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import r2_score, mean_squared_error, mean_absolute_error


# Settings
EXCEL_PATH = Path(__file__).resolve().parent / 'AllData.xlsx'
OUTPUT_DIR = Path(__file__).resolve().parent

# Each source is one gas / temperature / pressure condition.
# generate.sh replaces this tuple with two or more source tasks.
Source = (('N2', 298, 100000), ('O2', 298, 100000))
Target = ('CH4', 298, 100000)
Target_size = 10 # 0: full target training pool

Source_epochs = 1000
Target_epochs = 1000
Batch_size = 32
Source_lr = 0.0001
Target_lr = 0.0001
Seed = 42
Split_seed = 42

features = ['VSA/(m^2/cm^3)', 'PLD/Å', 'LCD/Å', 'VF', 'ρ/(kg/m^3)']
device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')

torch.manual_seed(Seed)
np.random.seed(Seed)
if torch.cuda.is_available():
    torch.cuda.manual_seed_all(Seed)
    

if len(Source) < 2 or len(set(Source)) != len(Source) or Target in Source:
    raise ValueError('Require at least two distinct source tasks, excluding the target task.')

source_data = {}
for gas, temperature, pressure in Source:
    df = pd.read_excel(EXCEL_PATH, sheet_name = gas, engine = 'openpyxl')
    headers = {re.sub(r'\s+', '', str(col)).lower(): col for col in df.columns}
    key = f'{pressure}Pa,{temperature}K,mol/kg'.lower()

    if key not in headers:
        raise ValueError(f'Missing uptake column: {gas}, {temperature} K, {pressure} Pa')
    if not set(['CSD'] + features).issubset(df.columns):
        raise ValueError(f'Missing descriptors in sheet {gas}')

    data = df[['CSD'] + features].copy()
    data['uptake'] = pd.to_numeric(df[headers[key]], errors = 'coerce')

    # Converted N2/CH4 mol/kg columns may contain zero where raw uptake was missing.
    prefix = f'{pressure}Pa,{temperature}K,'.lower()
    raw_cols = [col for normalized, col in headers.items()
                if normalized.startswith(prefix) and 'cm3' in normalized]
    if raw_cols:
        raw = pd.to_numeric(df[raw_cols[0]], errors = 'coerce')
        data.loc[raw.isna(), 'uptake'] = np.nan

    data['CSD'] = data['CSD'].astype('string').str.strip()
    data['CSD'] = data['CSD'].replace({'': pd.NA, 'nan': pd.NA, 'None': pd.NA})
    data[features] = data[features].apply(pd.to_numeric, errors = 'coerce')
    data = data.replace([np.inf, -np.inf], np.nan)
    data = data.dropna(subset = ['CSD'] + features + ['uptake'])
    data = data[data['uptake'] >= 0].reset_index(drop = True)

    if data['CSD'].duplicated().any():
        raise ValueError(f'Duplicate CSD identifiers in source {gas}, {temperature} K, {pressure} Pa')
    if len(data) < 20:
        raise ValueError(f'Too few source samples: {gas}, {temperature} K, {pressure} Pa')

    task_name = f'{gas}_{temperature}K_{pressure}Pa'
    source_data[task_name] = data

# Target data
gas, temperature, pressure = Target
df = pd.read_excel(EXCEL_PATH, sheet_name = gas, engine = 'openpyxl')
headers = {re.sub(r'\s+', '', str(col)).lower(): col for col in df.columns}
key = f'{pressure}Pa,{temperature}K,mol/kg'.lower()
if key not in headers:
    raise ValueError(f'Missing target uptake column: {gas}, {temperature} K, {pressure} Pa')
if not set(['CSD'] + features).issubset(df.columns):
    raise ValueError(f'Missing target descriptors in sheet {gas}')

Target_data = df[['CSD'] + features].copy()
Target_data['uptake'] = pd.to_numeric(df[headers[key]], errors = 'coerce')
prefix = f'{pressure}Pa,{temperature}K,'.lower()
raw_cols = [col for normalized, col in headers.items()
            if normalized.startswith(prefix) and 'cm3' in normalized]
if raw_cols:
    raw = pd.to_numeric(df[raw_cols[0]], errors = 'coerce')
    Target_data.loc[raw.isna(), 'uptake'] = np.nan
Target_data['CSD'] = Target_data['CSD'].astype('string').str.strip()
Target_data['CSD'] = Target_data['CSD'].replace({'': pd.NA, 'nan': pd.NA, 'None': pd.NA})
Target_data[features] = Target_data[features].apply(pd.to_numeric, errors = 'coerce')
Target_data = Target_data.replace([np.inf, -np.inf], np.nan)
Target_data = Target_data.dropna(subset = ['CSD'] + features + ['uptake'])
Target_data = Target_data[Target_data['uptake'] >= 0].reset_index(drop = True)
if Target_data['CSD'].duplicated().any():
    raise ValueError('Duplicate CSD identifiers in target data.')
if len(Target_data) < 20:
    raise ValueError('Too few target samples.')


# Split each source task independently: 81% training / 9% validation / 10% test.
source_groups = {}
for task_name, data in source_data.items():
    Source_train_1, Source_test = train_test_split(
                                                 data,
                                                 test_size = 0.1,
                                                 random_state = Split_seed,
                                                )
    Source_train, Source_val = train_test_split(
                                               Source_train_1,
                                               test_size = 0.1,
                                               random_state = Split_seed,
                                              )
    source_groups[task_name] = {'Training': Source_train,
                                'Validation': Source_val,
                                'Test': Source_test}

# Target split is identical to the single-source TL and Direct Learning scripts.
Target_train_1, Target_test = train_test_split(
                                               Target_data,
                                               test_size = 0.1,
                                               random_state = Split_seed,
                                              )
Target_train, Target_val = train_test_split(
                                           Target_train_1,
                                           test_size = 0.1,
                                           random_state = Split_seed,
                                          )
Target_pool = Target_train.copy()
if Target_size != 0:
    if not 2 <= Target_size <= len(Target_pool):
        raise ValueError(f'Target_size={Target_size}; available training MOFs: {len(Target_pool)}')
    Target_train = Target_pool.sample(frac = 1, replace = False,
                                      random_state = Seed).iloc[:Target_size].reset_index(drop = True)

# Save MOF identities so matched DL/TL subsets can be verified later.
Target_train.to_csv(OUTPUT_DIR / 'Target_sampled_MOFs.csv', index = False)
pd.concat([data[['CSD']].assign(Dataset = name)
           for name, data in [('Training', Target_train), ('Validation', Target_val),
                              ('Test', Target_test)]], ignore_index = True).to_csv(
                                  OUTPUT_DIR / 'Target_split_MOFs.csv', index = False)

# Exclude target holdout MOFs from each source training partition.
Excluded_MOFs = pd.concat([Target_val['CSD'], Target_test['CSD']]).unique()
for task_name, group in source_groups.items():
    group['Training'] = group['Training'][~group['Training']['CSD'].isin(Excluded_MOFs)].reset_index(drop = True)
    if len(group['Training']) < 2:
        raise ValueError(f'Too few source training MOFs after exclusion: {task_name}')

pd.concat([group['Training'][['CSD']].assign(Source_task = task_name)
           for task_name, group in source_groups.items()], ignore_index = True).to_csv(
               OUTPUT_DIR / 'Source_training_MOFs.csv', index = False)

target_groups = {'Training': Target_train, 'Validation': Target_val, 'Test': Target_test}

# One shared scaler fitted only on all SOURCE training records.
Source_train_all = pd.concat([data['Training'] for data in source_groups.values()],
                             ignore_index = True)
scaler = StandardScaler()
scaler.fit(Source_train_all[features].to_numpy(dtype = float))

source_loaders = {}
for task_name, group in source_groups.items():
    data = group['Training']
    X = torch.tensor(scaler.transform(data[features].to_numpy(dtype = float)),
                     dtype = torch.float32)
    y = torch.tensor(data['uptake'].to_numpy(dtype = float),
                     dtype = torch.float32).reshape(-1, 1)
    source_loaders[task_name] = DataLoader(TensorDataset(X, y),
                                           batch_size = Batch_size, shuffle = True)

target_loaders = {}
for name, data in target_groups.items():
    X = torch.tensor(scaler.transform(data[features].to_numpy(dtype = float)),
                     dtype = torch.float32)
    y = torch.tensor(data['uptake'].to_numpy(dtype = float),
                     dtype = torch.float32).reshape(-1, 1)
    target_loaders[name] = DataLoader(TensorDataset(X, y),
                                      batch_size = Batch_size,
                                      shuffle = (name == 'Training'))


# DNN: shared 5 -> 128 -> 32 -> 16 structure layers, separate source output heads.
# Different gas/pressure labels must not be assigned to an identical 5-feature input.
class NeuralNet(nn.Module):
    def __init__(self, input_size, hidden_size1, hidden_size2, hidden_size3, output_size, tasks):
        super(NeuralNet, self).__init__()
        self.input_layer = nn.Linear(input_size, hidden_size1)
        self.hidden_layer1 = nn.Linear(hidden_size1, hidden_size2)
        self.hidden_layer2 = nn.Linear(hidden_size2, hidden_size3)
        self.output_layer = nn.Linear(hidden_size3, output_size)
        self.source_heads = nn.ModuleDict({task: nn.Linear(hidden_size3, output_size)
                                           for task in tasks})
        self.relu = nn.ReLU()

    def forward(self, x, task = 'Target'):
        x = self.relu(self.input_layer(x))
        x = self.relu(self.hidden_layer1(x))
        x = self.relu(self.hidden_layer2(x))
        if task == 'Target':
            return self.output_layer(x)
        return self.source_heads[task](x)

model = NeuralNet(5, 128, 32, 16, 1, list(source_data)).to(device)
criterion = nn.MSELoss()


# Multi-source pretraining
# Train on two or more source conditions, each with its own output head.
# Shared layers learn from all source tasks. Each condition retains a distinct label.
optimizer_st = optim.Adam(model.parameters(), lr = Source_lr)
source_history = []

for epoch in range(1, Source_epochs + 1):
    model.train()
    for task_name in np.random.permutation(list(source_loaders)):
        for x, y in source_loaders[task_name]:
            x, y = x.to(device), y.to(device)
            optimizer_st.zero_grad()
            loss = criterion(model(x, task_name), y)
            loss.backward()
            optimizer_st.step()

    if epoch % 10 == 0 or epoch == Source_epochs:
        model.eval()
        source_scores = {}
        source_task_scores = []
        with torch.no_grad():
            for name in ('Training', 'Validation', 'Test'):
                true_all = []
                pred_all = []
                for task_name, group in source_groups.items():
                    data = group[name]
                    X = torch.tensor(scaler.transform(data[features].to_numpy(dtype = float)),
                                     dtype = torch.float32, device = device)
                    y_pred = model(X, task_name).cpu().numpy().ravel()
                    y_true = data['uptake'].to_numpy(dtype = float)
                    true_all.append(y_true)
                    pred_all.append(y_pred)
                    source_task_scores.append({
                        'Source_task': task_name,
                        'Dataset': name,
                        'N': len(data),
                        'R2': float(r2_score(y_true, y_pred)),
                        'RMSE': float(np.sqrt(mean_squared_error(y_true, y_pred))),
                        'MAE': float(mean_absolute_error(y_true, y_pred)),
                        'Loss': float(mean_squared_error(y_true, y_pred)),
                    })

                y_true = np.concatenate(true_all)
                y_pred = np.concatenate(pred_all)
                source_scores[name] = {
                    'Dataset': name,
                    'N': len(y_true),
                    'R2': float(r2_score(y_true, y_pred)),
                    'RMSE': float(np.sqrt(mean_squared_error(y_true, y_pred))),
                    'MAE': float(mean_absolute_error(y_true, y_pred)),
                    'Loss': float(mean_squared_error(y_true, y_pred)),
                }

        source_history.append({
                               'Epoch': epoch,
                               'Train_R2': source_scores['Training']['R2'],
                               'Val_R2': source_scores['Validation']['R2'],
                               'Test_R2': source_scores['Test']['R2'],
                               'Train_Loss': source_scores['Training']['Loss'],
                               'Val_Loss': source_scores['Validation']['Loss'],
                               'Test_Loss': source_scores['Test']['Loss'],
                              })

pd.DataFrame([source_scores['Training'], source_scores['Validation'],
              source_scores['Test']]).to_csv(OUTPUT_DIR / 'Source_results.csv', index = False)
pd.DataFrame(source_task_scores).to_csv(OUTPUT_DIR / 'Source_task_results.csv', index = False)
pd.DataFrame(source_history).to_csv(OUTPUT_DIR / 'Source_training_history.csv', index = False)


# Target fine-tuning: freeze input_layer and hidden_layer1, as in the TL template.
# The target output head is newly initialized; source-specific heads are not used.
for param in model.input_layer.parameters():
    param.requires_grad = False
for param in model.hidden_layer1.parameters():
    param.requires_grad = False
for param in model.hidden_layer2.parameters():
    param.requires_grad = True
for param in model.output_layer.parameters():
    param.requires_grad = True
for param in model.source_heads.parameters():
    param.requires_grad = False

optimizer_tt = optim.Adam(filter(lambda p: p.requires_grad, model.parameters()),
                          lr = Target_lr)
history = []

for epoch in range(1, Target_epochs + 1):
    model.train()
    for x, y in target_loaders['Training']:
        x, y = x.to(device), y.to(device)
        optimizer_tt.zero_grad()
        loss = criterion(model(x), y)
        loss.backward()
        optimizer_tt.step()

    if epoch % 10 == 0 or epoch == Target_epochs:
        model.eval()
        scores = {}
        with torch.no_grad():
            for name, data in target_groups.items():
                X = torch.tensor(scaler.transform(data[features].to_numpy(dtype = float)),
                                 dtype = torch.float32, device = device)
                y_pred = model(X).cpu().numpy().ravel()
                y_true = data['uptake'].to_numpy(dtype = float)
                scores[name] = {
                    'Dataset': name,
                    'N': len(data),
                    'R2': float(r2_score(y_true, y_pred)),
                    'RMSE': float(np.sqrt(mean_squared_error(y_true, y_pred))),
                    'MAE': float(mean_absolute_error(y_true, y_pred)),
                    'Loss': float(mean_squared_error(y_true, y_pred)),
                }
                if name == 'Test':
                    test_predictions = y_pred

        history.append({
                        'Epoch': epoch,
                        'Train_R2': scores['Training']['R2'],
                        'Val_R2': scores['Validation']['R2'],
                        'Test_R2': scores['Test']['R2'],
                        'Train_Loss': scores['Training']['Loss'],
                        'Val_Loss': scores['Validation']['Loss'],
                        'Test_Loss': scores['Test']['Loss'],
                       })

pd.DataFrame([scores['Training'], scores['Validation'],
              scores['Test']]).to_csv(OUTPUT_DIR / 'Target_results.csv', index = False)
pd.DataFrame(history).to_csv(OUTPUT_DIR / 'Target_training_history.csv', index = False)
pd.DataFrame({
              'CSD': Target_test['CSD'].to_numpy(),
              'y_simu': Target_test['uptake'].to_numpy(),
              'y_pred': test_predictions,
             }).to_csv(OUTPUT_DIR / 'Target_test_predictions.csv', index = False)
