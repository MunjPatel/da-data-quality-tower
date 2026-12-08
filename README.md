# Data-Quality Control Tower

Fault-injection data-quality tower: null keys, duplicates, stale feeds, precision/recall on break detection, and KPI bias measurement.

## Quick start

```bash
pip install -r requirements.txt
python scripts/run_mvp.py
streamlit run app/dashboard.py
pytest tests -q
```

Committed artifacts under `outputs/` (when present) power the demo dashboard.
