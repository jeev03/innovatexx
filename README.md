# FloodWatch – Urban Flood Nowcasting (Bengaluru)

Streamlit dashboard: rainfall nowcast → drain network → street-level flooding (0–3 h) → flood-safe routing.

## Run locally
    pip install -r requirements.txt
    streamlit run app.py

## Deploy
1. Push this folder to GitHub (app.py, backend.py, requirements.txt at repo root).
2. Go to share.streamlit.io → New app → pick the repo, branch, and `app.py`.

## Plug in your real backend
Edit `backend.py` (sections marked `>>> REPLACE`). Keep the function names/returns and `app.py` needs no change.
