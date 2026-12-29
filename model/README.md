# model/ - XGBoost demand model

| file | what it does |
|---|---|
| `config.py` | horizons (1 and 8 weeks), feature list, season mapping, XGBoost parameters, back-test settings |
| `features.py` | SKU x week feature table (continuous weekly series, derivatives, influencer rolling totals, season) |
| `train.py` | per-horizon training, early stopping, leak-free back-test |
| `stack.py` | out-of-fold 1-week forecast used as a feature of the 8-week model |
| `predict.py` | live forecast per SKU and per Producto, with the derivative forecast alongside |
| `explain.py` | SHAP values via XGBoost `pred_contribs` |
| `compare.py` | derivative baseline and error metrics (MAE, RMSE, WAPE, bias) |
| `pipeline.py` | runs everything (`run_xgboost_pipeline`), used by the dashboard and the CLI |
| `views.py`, `export.py`, `run_model.py` | tables for the dashboard, Excel export, command line |

Derivative baseline = the app's existing forecast: next week = units + first derivative (never below 0); in 8 weeks =
flat 4-week average velocity (what the dashboard's 8-week stock projection uses).
The model's derivatives are computed on a continuous weekly series (weeks without sales = 0); the app's weekly
derivative tables skip those weeks, so about 40% of their derivatives span more than one week.
