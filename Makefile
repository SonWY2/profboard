.PHONY: demo backend frontend test

demo:
	python scripts/generate_demo_run.py

backend:
	uvicorn backend.app.main:app --reload --port 8010

frontend:
	streamlit run frontend/streamlit_app.py

test:
	pytest -q

browser-test:
	pytest -q tests/test_streamlit_browser_smoke.py
