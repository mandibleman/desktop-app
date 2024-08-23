# Check if the virtual environment exists and activate it if it does
if [ -f ~/.virtualenvs/sol-desktop/bin/activate ]; then
    source ~/.virtualenvs/sol-desktop/bin/activate
    echo "Virtual environment activated."
else
    echo "Virtual environment not found. Proceeding without activation."
fi

if [[ "$1" == "--console" ]]; then
    ~/.virtualenvs/sol-desktop/bin/pyinstaller --clean --onedir --strip --console --noconfirm --icon=images/sol-mark-bordered.png --add-data "images:images" --name="Sol Reader EPUB Uploader" --paths=. src/ui/app_window.py
else
    ~/.virtualenvs/sol-desktop/bin/pyinstaller --clean --onedir --strip --windowed --icon=images/sol-mark-bordered.png --add-data "images:images" --name="Sol Reader EPUB Uploader" --paths=. src/ui/app_window.py
fi
