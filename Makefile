PHONY: run

# On windows use venv\Scripts instead of venv/bin
ifeq ($(OS),Windows_NT)
VENV_BIN_DIR := venv/Scripts/
else
VENV_BIN_DIR := $(shell if [ -d venv/bin ]; then echo "venv/bin/"; else echo ""; fi)
endif

console:
	./make-app.sh --console
	./dist/Sol\ Reader\ EPUB\ Uploader/Sol\ Reader\ EPUB\ Uploader

clean:
	rm -rf dist
	rm -rf build
req:
	$(VENV_BIN_DIR)pip install -r requirements.txt
	$(VENV_BIN_DIR)pip install -r requirements_tools.txt

run:
	$(VENV_BIN_DIR)python -m src.main

bundle:
	$(VENV_BIN_DIR)pyinstaller desktop-app.spec --noconfirm

lint:
	$(VENV_BIN_DIR)isort --profile black --skip venv --skip build --skip dist --skip lib .
	$(VENV_BIN_DIR)black --line-length 110 --exclude '(\.git|venv|build|buck-out|build|dist|__pypackages__|lib)' .
	$(VENV_BIN_DIR)flake8 . --count --select=E9,F63,F7,F82 --show-source --statistics --exclude=venv,build,dist,lib
	$(VENV_BIN_DIR)isort --profile black --skip venv --skip build --skip dist --skip lib --check --diff .
