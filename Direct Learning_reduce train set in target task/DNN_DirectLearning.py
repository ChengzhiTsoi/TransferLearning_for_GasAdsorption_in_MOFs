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

Target = ('CO2', 298, 15000)
Target_size = 10 # 0: full training pool; positive integer: number of training MOFs.

Target_epochs = 1000
Batch_size = 32
Target_lr = 0.0001
Seed = 42
Split_seed = 42

features = ['VSA/(m^2/cm^3)', 'PLD/Å', 'LCD/Å', 'VF', 'ρ/(kg/m^3)']
device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')

torch.manual_seed(Seed)
if torch.cuda.is_available():
    torch.cuda.manual_seed_all(Seed)


# Loading target task data
# Use the same data selection and cleaning rules as TransferLearning.py.
gas, temperature, pressure = Target
df = pd.read_excel(EXCEL_PATH, sheet_name = gas, engine = 'openpyxl')
headers = {re.sub(r'\s+', '', str(col)).lower(): col for col in df.columns}
key = f'{pressure}Pa,{temperature}K,mol/kg'.lower()

if key not in headers:
    raise ValueError(f'Missing uptake column: {gas}, {temperature} K, {pressure} Pa')
if not set(['CSD'] + features).issubset(df.columns):
    raise ValueError(f'Missing descriptors in sheet {gas}')

Target_data = df[['CSD'] + features].copy()
Target_data['uptake'] = pd.to_numeric(df[headers[key]], errors = 'coerce')

# For N2/CH4, missing raw uptake may appear as zero in converted mol/kg columns.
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


# Require unique MOF identifiers to keep the original row-based split safe.
if Target_data['CSD'].duplicated().any():
    raise ValueError('Duplicate CSD identifiers in target data; resolve before splitting.')

# Target task: train / validation / test = 81% / 9% / 10%
# Identical split to Target in TransferLearning.py.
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

# Subsample only the fixed target training pool; validation and test stay unchanged.
# Use the same sampling procedure in single-source and multi-source TL.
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

# Standardize descriptors using only target training data; no source data in scratch.
scaler = StandardScaler()
scaler.fit(Target_train[features].to_numpy(dtype = float))

target_groups = {'Training': Target_train, 'Validation': Target_val, 'Test': Target_test}
target_loaders = {}
for name, data in target_groups.items():
    X = torch.tensor(scaler.transform(data[features].to_numpy(dtype = float)),
                     dtype = torch.float32)
    y = torch.tensor(data['uptake'].to_numpy(dtype = float),
                     dtype = torch.float32).reshape(-1, 1)
    target_loaders[name] = DataLoader(TensorDataset(X, y),
                                      batch_size = Batch_size,
                                      shuffle = (name == 'Training'))


# Build the same neural network as TransferLearning.py
class NeuralNet(nn.Module):
    def __init__(self, input_size, hidden_size1, hidden_size2, hidden_size3, output_size):
        super(NeuralNet, self).__init__()
        self.input_layer = nn.Linear(input_size, hidden_size1)
        self.hidden_layer1 = nn.Linear(hidden_size1, hidden_size2)
        self.hidden_layer2 = nn.Linear(hidden_size2, hidden_size3)
        self.output_layer = nn.Linear(hidden_size3, output_size)
        self.relu = nn.ReLU()

    def forward(self, x):
        x = self.relu(self.input_layer(x))
        x = self.relu(self.hidden_layer1(x))
        x = self.relu(self.hidden_layer2(x))
        return self.output_layer(x)

model = NeuralNet(5, 128, 32, 16, 1).to(device)
criterion = nn.MSELoss()


# Direct learning: train a new DNN using only the target task.
optimizer = optim.Adam(model.parameters(), lr = Target_lr)
history = []

for epoch in range(1, Target_epochs + 1):
    model.train()
    for x, y in target_loaders['Training']:
        x, y = x.to(device), y.to(device)
        optimizer.zero_grad()
        loss = criterion(model(x), y)
        loss.backward()
        optimizer.step()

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


# Save results
pd.DataFrame([scores['Training'],
              scores['Validation'],
              scores['Test']]).to_csv(OUTPUT_DIR / 'Direct_results.csv', index = False)
pd.DataFrame(history).to_csv(OUTPUT_DIR / 'Direct_training_history.csv', index = False)
pd.DataFrame({
              'CSD': Target_test['CSD'].to_numpy(),
              'y_simu': Target_test['uptake'].to_numpy(),
              'y_pred': test_predictions,
             }).to_csv(OUTPUT_DIR / 'Direct_test_predictions.csv', index = False)
