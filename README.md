# Transfer Learning for Gas Adsorption in MOFs

This project compares direct learning, single-source transfer learning, and multi-source transfer learning for predicting gas adsorption uptake in metal-organic frameworks (MOFs). The three methods are evaluated with both standard and reduced target training sets to assess whether transfer learning helps when fewer MOFs are available for target training.

## Repository structure

| Method | Standard target training set | Reduced target training set |
| --- | --- | --- |
| Direct learning | `Direct Learning` | `Direct Learning_reduce train set in target task` |
| Single-source transfer learning | `Single-Source Transfer Learning` | `Single-Source Transfer Learning_reduce train set in target task` |
| Multi-source transfer learning | `Multi-Source Transfer Learning` | `Multi-Source Transfer Learning_reduce train set in target task` |

Direct learning trains a neural network from scratch using target data.
Single-source and multi-source transfer learning pretrain the model using one or multiple source adsorption tasks, respectively, before fine-tuning it on the target task.

In this repository also contains code on how source tasks were selected for final analysis of Single-source and multi-source transfer learning.
The Jupyter Notebook containing the code can be found in the  `Source Selection Strategy` folder.

## Data and scripts

1. `AllData.xlsx` contains MOF structural descriptors and gas adsorption uptake data. The repository includes scripts for generating and submitting HTCondor jobs and extracting model performance metrics.
2.  `TL_result.xlsx` contains the results for the full combinatorial list of single-source transfer learning models that were constructed using `AllData.xlsx` file. `TL_result.xlsx` was used for source selection and can be found in the `Source Selection Strategy` folder.
