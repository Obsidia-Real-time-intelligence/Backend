web: uvicorn src.dashboard.app:app --host 0.0.0.0 --port $PORT --workers 2
worker: python -m src.workers.alerts_worker --interval 60
