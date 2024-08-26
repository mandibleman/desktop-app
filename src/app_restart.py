import logging
import os
import shutil
import subprocess
import sys
import time

logger = logging.getLogger(__name__)


def restart_app(args=None, executable=None):
    current_args = args if args else sys.argv[1:]
    if not executable:
        executable = sys.executable

    logger.info(f"Restarting application {executable} with arguments: {current_args}")

    if getattr(sys, "frozen", False):
        # If PyInstaller, we don't need to specify the module
        os.execl(executable, executable, *current_args)
    else:
        os.execl(executable, executable, "-m", "src.ui.app_window", *current_args)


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


def switch_to_new_executable(executable_file_path: str, app_model):
    logger.info(f"Switching to new executable: {executable_file_path}")
    current_executable_path = sys.executable
    current_app_path = os.path.dirname(current_executable_path)
    logger.info(f"Current app path: {current_app_path}")
    if current_app_path.endswith(".app/Contents/MacOS"):
        current_app_path = os.path.dirname(os.path.dirname(current_app_path))
        logger.info(f"Current app path: {current_app_path}")
    archive_directory_path = os.path.join(os.path.dirname(current_app_path), "sol-archive")
    logger.info(f"Archive directory path: {archive_directory_path}")

    # Create a temporary script to handle the file replacement and restart
    temp_script = create_temp_update_script(current_app_path, executable_file_path, archive_directory_path)

    # Execute the temporary script and shutdown the current process
    logger.info(f"Executing temporary update script: {temp_script}")
    log_file = os.path.join(archive_directory_path, "update_log.txt")
    # Make script executable
    os.chmod(temp_script, 0o755)
    logger.info(f"Executing: {temp_script} {log_file} {sys.argv[1:]}")
    subprocess.Popen([temp_script, log_file] + sys.argv[1:])
    logger.info("Shutting down current process")
    app_model.shutdown()
    sys.exit(0)


def create_temp_update_script(current_app_path, new_executable_path, archive_directory_path):
    script_content = f"""#!/usr/bin/env python3

import os
import shutil
import time
import subprocess
import logging
import sys

def setup_logging(log_file):
    os.makedirs(os.path.dirname(log_file), exist_ok=True)
    logging.basicConfig(
        level=logging.DEBUG,
        format='%(asctime)s - %(levelname)s - %(message)s',
        filename=log_file,
        filemode='w'
    )
    return logging.getLogger(__name__)

if len(sys.argv) < 2:
    print("Usage: python temp_update_script.py <log_file> [app arguments...]")
    sys.exit(1)

log_file = sys.argv[1]
logger = setup_logging(log_file)
# Remove the script name and log file from the arguments
app_args = sys.argv[2:]

logger.info("Starting update process")
logger.info(f"Current app path: {current_app_path}")
logger.info(f"New executable: {new_executable_path}")
logger.info(f"Archive directory: {archive_directory_path}")
logger.info(f"App arguments: {{app_args}}")

def archive_app(current_path, archive_dir):
    if not os.path.exists(archive_dir):
        os.makedirs(archive_dir)
    timestamp = time.strftime("%Y%m%d%H%M%S")
    basename = os.path.basename(current_path)
    name, extension = os.path.splitext(basename)
    archive_path = os.path.join(archive_dir, f"{{name}}_{{timestamp}}{{extension}}")
    shutil.move(current_path, archive_path)
    logger.info(f"Archived current app to {{archive_path}}")

# Wait for the original process to exit
logger.info("Waiting for original process to exit")
time.sleep(2)

try:
    # Archive the current app
    logger.info(f"Archiving current app: {current_app_path} to {archive_directory_path}")
    archive_app("{current_app_path}", "{archive_directory_path}")

    # Remove the existing app if it exists
    if os.path.exists("{current_app_path}"):
        logger.info(f"Removing existing app: {current_app_path}")
        shutil.rmtree("{current_app_path}")

    # Copy the new app instead of moving it
    logger.info(f"Copying new app: {new_executable_path} to {current_app_path}")
    shutil.copytree("{new_executable_path}", "{current_app_path}", symlinks=True)

    # Start the new app
    logger.info(f"Starting new app: {current_app_path}")
    if sys.platform == 'darwin':
        subprocess.Popen(["open", "{current_app_path}"])
    else:
        subprocess.Popen(["{current_app_path}"])
    logger.info("Update process completed successfully")
except Exception as e:
    logger.error(f"Error during update process: {{e}}", exc_info=True)

# Delete the temporary script
os.remove(__file__)
"""

    temp_script_path = os.path.join(os.path.dirname(current_app_path), "temp_update_script.py")
    logger.info(f"Creating temporary update script at: {temp_script_path}")
    with open(temp_script_path, "w") as f:
        f.write(script_content)
    logger.info(f"Created temporary update script at: {temp_script_path}, {len(script_content)} bytes")
    return temp_script_path
