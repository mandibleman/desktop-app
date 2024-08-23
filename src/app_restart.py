import logging
import os
import shutil
import sys
import time

logger = logging.getLogger(__name__)


def restart_app(args=None, executable=None):
    current_args = args if args else sys.argv[:]
    if not executable:
        executable = sys.executable

    logger.info(f"Restarting application {executable} with arguments: {current_args}")

    if getattr(sys, "frozen", False):
        # If PyInstaller, we don't need to specify the module
        os.execl(executable, executable, *current_args[1:])
    else:
        os.execl(executable, executable, "-m", "src.ui.app_window", *current_args[1:])


def is_python_executable(executable_path=None):
    if not executable_path:
        executable_path = sys.executable

    # Simple check based on the executable name; might need refinement based on your requirements
    executable_name = os.path.basename(executable_path).lower()
    return "python" in executable_name


def archive_executable(current_executable_path, archive_directory_path):
    if not os.path.exists(archive_directory_path):
        os.makedirs(archive_directory_path)
    timestamp = time.strftime("%Y%m%d%H%M%S")
    basename = os.path.basename(current_executable_path)
    # Split the basename into the name and extension
    basename, extension = os.path.splitext(basename)
    archive_path = os.path.join(archive_directory_path, f"{basename}_{timestamp}{extension}")
    shutil.move(current_executable_path, archive_path)
    logger.info(f"Archived current executable to {archive_path}")


def copy_executable_to_directory(executable_path, target_directory_path):
    target_path = os.path.join(target_directory_path, os.path.basename(executable_path))
    shutil.copy(executable_path, target_path)
    logger.info(f"Copied {executable_path} to {target_path}")


def switch_to_new_executable(executable_file_path: str):
    current_executable_path = sys.executable
    archive_directory_path = os.path.join(os.path.dirname(current_executable_path), "archive")

    if not is_python_executable(current_executable_path):
        archive_executable(current_executable_path, archive_directory_path)

    # Restart app with new executable
    restart_app(executable=executable_file_path)
