import logging
import os
import platform
import shutil
import subprocess
import sys
import time

logger = logging.getLogger(__name__)


def is_platform_mac():
    return platform.system() == "Darwin"


def is_platform_windows():
    return platform.system() == "Windows"


def is_platform_linux():
    return platform.system() == "Linux"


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


def switch_to_new_executable(executable_file_path: str, app_model, log_file_path: str):
    logger.info(f"Switching to new executable: {executable_file_path}")
    current_executable_path = sys.executable
    if is_platform_mac():
        current_executable_path = os.path.dirname(current_executable_path)
        logger.info(f"Current executable path: {current_executable_path}")
        if current_executable_path.endswith(".app/Contents/MacOS"):
            current_executable_path = os.path.dirname(os.path.dirname(current_executable_path))
            logger.info(f"Current executable path: {current_executable_path}")
    else:
        logger.info(f"Current executable path: {current_executable_path}")

    archive_directory_path = os.path.dirname(log_file_path)
    logger.info(f"Archive directory path: {archive_directory_path}")

    # Create a temporary script to handle the file replacement and restart
    temp_script = create_temp_update_script(
        current_executable_path, executable_file_path, archive_directory_path
    )

    # Execute the temporary script and shutdown the current process
    logger.info(f"Executing temporary update script: {temp_script}")
    # Make script executable
    os.chmod(temp_script, 0o755)
    logger.info(f"Executing: {temp_script} {sys.argv[1:]}")

    # Shutdown the app model
    logger.info("Shutting down current process")
    app_model.shutdown()

    # Wait for a short time to ensure shutdown is complete
    time.sleep(2)

    # Now run the temp update script
    logger.info(f"Executing temp script: {temp_script}")
    try:
        if platform.system() == "Windows":
            # On Windows, use PowerShell to run the script
            powershell_command = f'powershell.exe -ExecutionPolicy Bypass -File "{temp_script}"'
            for arg in sys.argv[1:]:
                powershell_command += f' "{arg}"'
            subprocess.Popen(powershell_command, shell=True)
        else:
            # On other platforms, execute the script directly
            subprocess.Popen([temp_script] + sys.argv[1:])
    except Exception as e:
        logger.error(f"Failed to execute temp script: {e}")

    sys.exit()


def create_temp_update_script(current_executable_path, new_executable_path, archive_directory_path):
    update_log_path = os.path.join(archive_directory_path, "sol-reader-update.log")
    current_executable_dir = os.path.dirname(current_executable_path)
    new_executable_path_in_current_dir = os.path.join(
        current_executable_dir, os.path.basename(new_executable_path)
    )

    if platform.system() == "Windows":
        script_content = f"""
# PowerShell script for Windows
$ErrorActionPreference = "Stop"
$logFile = "{update_log_path}"

function Write-Log {{
    param([string]$message)
    Add-Content -Path $logFile -Value "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') - $message"
}}

Write-Log "Starting update process"
Write-Log "Current executable path: {current_executable_path}"
Write-Log "New executable: {new_executable_path}"
Write-Log "Archive directory: {archive_directory_path}"

# Wait for the original process to exit
Write-Log "Waiting for original process to exit"
Start-Sleep -Seconds 2

try {{
    # Archive the current app
    $timestamp = Get-Date -Format "yyyyMMddHHmmss"
    $archivePath = Join-Path "{archive_directory_path}" ("{os.path.basename(current_executable_path)}_$timestamp")
    Write-Log "Archiving current app to $archivePath"
    Move-Item -Path "{current_executable_path}" -Destination $archivePath -Force

    # Copy the new app
    Write-Log "Copying new app: {new_executable_path} to {new_executable_path_in_current_dir}"
    Copy-Item -Path "{new_executable_path}" -Destination "{new_executable_path_in_current_dir}" -Force

    # Start the new app and bring it to foreground
    Write-Log "Starting new app and bringing it to foreground: {new_executable_path_in_current_dir}"
    $process = Start-Process -FilePath "{new_executable_path_in_current_dir}" -PassThru

    # Wait for the process to start
    Start-Sleep -Seconds 2

    # Bring the window to foreground
    Add-Type @"
    using System;
    using System.Runtime.InteropServices;
    public class WindowHelper {{
        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        public static extern bool SetForegroundWindow(IntPtr hWnd);
    }}
"@

    [WindowHelper]::SetForegroundWindow($process.MainWindowHandle)

    Write-Log "Update process completed successfully"
}}
catch {{
    Write-Log "Error during update process: $_"
}}

# Delete the temporary script
# Remove-Item $MyInvocation.MyCommand.Path -Force
"""
        script_extension = ".ps1"
    else:
        # Use the existing Python script content for non-Windows platforms
        script_extension = ".py"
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

log_file = "{update_log_path}"
logger = setup_logging(log_file)
# Remove the script name from the arguments
app_args = sys.argv[1:]

logger.info("Starting update process")
logger.info(f"Current executable path: {current_executable_path}")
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

def is_macos_app_bundle(path):
    return sys.platform == 'darwin' and path.endswith('.app')

try:
    # Archive the current app
    logger.info(f"Archiving current app: {current_executable_path} to {archive_directory_path}")
    archive_app("{current_executable_path}", "{archive_directory_path}")

    # Remove the existing app if it exists
    if os.path.exists("{current_executable_path}"):
        logger.info(f"Removing existing app: {current_executable_path}")
        if os.path.isfile("{current_executable_path}") and not is_macos_app_bundle("{current_executable_path}"):
            os.remove("{current_executable_path}")
        else:
            shutil.rmtree("{current_executable_path}")

    # Copy the new app instead of moving it
    logger.info(f"Copying new app: {new_executable_path} to {current_executable_path}")
    if os.path.isfile("{new_executable_path}") and not is_macos_app_bundle("{new_executable_path}"):
        shutil.copy2("{new_executable_path}", "{current_executable_path}")
    else:
        shutil.copytree("{new_executable_path}", "{current_executable_path}", symlinks=True)

    # Start the new app
    logger.info(f"Starting new app: {current_executable_path}")
    if sys.platform == 'darwin':
        subprocess.Popen(["open", "{current_executable_path}"])
    else:
        subprocess.Popen(["{current_executable_path}"])
    logger.info("Update process completed successfully")
except Exception as e:
    logger.error(f"Error during update process: {{e}}", exc_info=True)

# Delete the temporary script
# os.remove(__file__)
"""

    # Get the version from the new executable path, which looks like sol-desktop-v0.9.2.exe and get the whole version (0.9.2)
    logger.info(f"New executable path: {new_executable_path}")
    version_list = os.path.basename(new_executable_path).split("-v")
    if len(version_list) > 1:
        version = version_list[1]
    else:
        version = os.path.dirname(new_executable_path).split("-v")[1]
    temp_script_name = f"update-sol-desktop-v{version}{script_extension}"
    temp_script_path = os.path.join(archive_directory_path, temp_script_name)

    logger.info(f"Creating temporary update script at: {temp_script_path}")
    with open(temp_script_path, "w") as f:
        f.write(script_content)
    logger.info(f"Created temporary update script at: {temp_script_path}, {len(script_content)} bytes")
    return temp_script_path
