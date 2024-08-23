pyinstaller --onedir --strip --windowed --icon=assets/icons/sol-mark-bordered.png --add-data "assets/images:assets/images" --name="Sol Reader EPUB Uploader" --paths=. src/ui/app_window.py
