import os
import sys


def resource_path(relative_path: list[str] | str) -> str:
    """Get absolute path to resource, works for dev and for PyInstaller"""
    if isinstance(relative_path, list):
        relative_path = os.path.join(*relative_path)
    if hasattr(sys, "_MEIPASS"):
        base_path = sys._MEIPASS
    else:
        # Calculate the parent directory relative to this file
        base_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    return os.path.join(base_path, relative_path)
