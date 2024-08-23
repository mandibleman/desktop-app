PHONY: run

run:
	python -m src.ui.app_window

install:
	./make-app.sh

console:
	./make-app.sh --console
	./dist/Sol\ Reader\ EPUB\ Uploader/Sol\ Reader\ EPUB\ Uploader

clean:
	rm -rf dist
	rm -rf build
