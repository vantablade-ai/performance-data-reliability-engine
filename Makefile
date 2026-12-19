PYTHON ?= python3
VENV ?= .venv
BIN = $(VENV)/bin
.PHONY: install run demo test check
install:
	$(PYTHON) -m venv $(VENV)
	$(BIN)/python -m pip install -r requirements-dev.txt
run:
	$(BIN)/python -m engine.bootstrap
	$(BIN)/python -m uvicorn engine.api:app --host 127.0.0.1 --port 8000
demo:
	$(BIN)/python -m engine.demo
test:
	$(BIN)/python -m pytest
check:
	$(BIN)/python -m ruff check engine tests
	$(BIN)/python -m ruff format --check engine tests
	$(BIN)/python -m compileall -q engine tests
	$(BIN)/python -m pytest
