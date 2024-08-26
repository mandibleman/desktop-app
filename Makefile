PHONY: run

# On windows use venv\Scripts instead of venv/bin
ifeq ($(OS),Windows_NT)
	VENV_BIN_DIR = venv/Scripts/
else
	VENV_BIN_DIR = venv/bin/
endif

# Check if VENV_BIN_DIR exists, if not, just clear it
ifeq ("$(wildcard $(VENV_BIN_DIR))","")
	VENV_BIN_DIR =
endif

run:
	python -m src.main

bundle:
	$(VENV_BIN_DIR)pyinstaller desktop-app.spec

lint:
	$(VENV_BIN_DIR)isort --profile black --skip venv --skip build --skip dist --skip lib .
	$(VENV_BIN_DIR)black --line-length 110 --exclude '(\.git|venv|build|buck-out|build|dist|__pypackages__|lib)' .
	$(VENV_BIN_DIR)flake8 . --count --select=E9,F63,F7,F82 --show-source --statistics --exclude=venv,build,dist,lib
	$(VENV_BIN_DIR)isort --profile black --skip venv --skip build --skip dist --skip lib --check --diff .
