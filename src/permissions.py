import logging
import os
import platform
import subprocess
import tempfile

logger = logging.getLogger(__name__)


def linux_pkexec_script(script):
    with tempfile.NamedTemporaryFile(mode="w", delete=False) as temp_script:
        temp_script_name = temp_script.name
        temp_script.write(script)
    # Run the temporary script with pkexec
    return subprocess.run(["pkexec", "sh", temp_script_name], check=True)


def check_device_permissions(device_path):
    if platform.system() == "Windows":
        return True
    elif platform.system() == "Darwin":
        return True

    try:
        # Get the status of the device file
        device_status = os.stat(device_path)
        # Get the permissions of the file
        permissions = oct(device_status.st_mode)[-3:]
        logger.info(f"Permissions for {device_path} are {permissions}")
        # Check if the user has read/write permissions (i.e., 6 in the owner/group/others)
        if int(permissions[-1]) & 6 == 6:
            return True
        return False
    except FileNotFoundError:
        logger.error(f"The device {device_path} does not exist.")
        return False
    except Exception as e:
        logger.error(f"Error checking permissions for {device_path}: {e}")
        return False


def linux_configure_serialports_udev():
    """Configure udev rules for serial ports."""
    udev_rule = 'KERNEL=="ttyUSB[0-9]*", MODE="0666"\nKERNEL=="ttyACM[0-9]*", MODE="0666"'
    rule_file_path = "/etc/udev/rules.d/99-serialports.rules"

    script = f"""
    #!/bin/bash
    echo '{udev_rule}' > '{rule_file_path}'
    udevadm control --reload-rules
    udevadm trigger
    """

    try:
        linux_pkexec_script(script)
        logger.info("udev rule written and reloaded successfully.")
    except subprocess.CalledProcessError:
        logger.error("Failed to write and reload udev rule. The operation was cancelled or pkexec failed.")


def linux_revoke_serialports_udev():
    """Revoke udev rules for serial ports. Useful for debugging."""
    rule_file_path = "/etc/udev/rules.d/99-serialports.rules"

    script = f"""
    #!/bin/bash
    rm -f '{rule_file_path}'
    udevadm control --reload-rules
    udevadm trigger
    """

    try:
        linux_pkexec_script(script)
        logger.info("udev rule revoked and rules reloaded successfully.")
    except subprocess.CalledProcessError:
        logger.error("Failed to revoke and reload udev rule. The operation was cancelled or pkexec failed.")


def request_serial_permissions():
    if platform.system() == "Linux":
        linux_configure_serialports_udev()
    else:
        logger.warning("Fixing serial permissions is only supported on Linux.")
