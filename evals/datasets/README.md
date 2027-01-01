# Real Evaluation Datasets

Synthetic placeholder datasets were moved to `tests/fixtures/` (unit tests only).
Populate real human-labeled data using:

```bash
uv run newsletter eval export-for-labeling --last 50 --out out/labeling.csv
# Fill in human_faithfulness, human_signal_honesty, human_newsworthiness (1-5)
uv run newsletter eval import-labels out/labeling.csv
uv run newsletter eval calibrate --live
```

Judge calibration is marked **TRUSTED** only with:
- `>= 40` real human-labeled items
- `within-1 agreement >= 80%`
- `Cohen's kappa >= 0.40`
