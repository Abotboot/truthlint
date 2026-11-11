.PHONY: test serve format

test:
	pytest -q

serve:
	uvicorn app.main:app --reload

format:
	ruff format .
