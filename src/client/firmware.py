import logging
import os
import re
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Callable

from lib.espidf.nvs_partition_generator import nvs_partition_gen

# from esptool import _main as esptool_main
from src.assets import resource_path
from src.assets import resource_path as esptool_main
from src.client import pycli_runner

logger = logging.getLogger(__name__)


def find_firmware_in_dir(zip_dir: str) -> str:
    # Check if dir exists
    if not os.path.exists(zip_dir):
        logger.warn(f"Could not find firmware in {zip_dir}")
        return None
    results = []
    results += [each for each in os.listdir(zip_dir) if each.endswith(".zip")]
    if len(results) > 1:
        logger.info("More than one firmware file found")
        return None
    elif len(results) == 0:
        logger.info("No firmware file found")
        return None

    return os.path.join(zip_dir, results[0])


def unzip_firmware(firmware_zip: str, output_dir) -> str:
    # Unzip firmware file
    with zipfile.ZipFile(firmware_zip, "r") as zip_ref:
        zip_ref.extractall(output_dir)
        # Check success
        if not os.path.exists(output_dir):
            return None

    # Firmware bundles can be in two formats:
    # 1. The zip unzips to a directory with the same name as the basename of the zip (e.g. when using 'Compress' on macOS)
    # 2. The zip unzips to the output directory itself (e.g. when getting the bundle directly from GitHub)

    # Check if the directory with the same base name as the zip file exists and return that if it does
    zip_basename, _ = os.path.splitext(os.path.basename(firmware_zip))
    unzipped_dir = os.path.join(output_dir, zip_basename)
    if os.path.exists(unzipped_dir):
        return unzipped_dir
    else:
        return output_dir


def get_version_string(application_bin_filename) -> str:
    with open(application_bin_filename, "rb") as f:
        # version string is located at offset 0x30 within the app partition
        f.seek(0x30)
        return f.read(32).decode().rstrip("\x00")


def parse_flash_script(script_filename: str):
    """Split arguments for esptool command to flash the firmware"""
    with open(script_filename, "r") as f:
        flash_script = f.read()
        flash_script_parts = flash_script.split(" ")
        command = []
        for p in flash_script_parts:
            p = p.strip()
            if len(p) > 0:
                command.append(p)

    # Find the working directory for the script
    script_dir = os.path.dirname(script_filename)

    # For any .bin or .hex files, use the absolute path by prefixing with script_dir
    for i in range(len(command)):
        if command[i].endswith(".bin") or command[i].endswith(".hex"):
            command[i] = os.path.join(script_dir, command[i])

    return command


def esptool_flash_firmware(
    port: str, script_filename, progress_callback: Callable[[int], None] = None
) -> bool:
    """Given a script file containing an esptool command, flash the firmware to the specified port"""
    command = parse_flash_script(script_filename)

    # Add the port to the arguments after first argument (esptool.py)
    command.insert(1, "-p")
    command.insert(2, port)

    # Run esptool.py to flash firmware
    logger.info(f'Flashing device {port} with command: {" ".join(command)}')

    def run_esptool():
        sys.argv = command
        esptool_main()

    process = pycli_runner.run_cli(run_esptool)

    for line in iter(process.stdout.readline, ""):
        logger.debug(line.strip())
        match = re.search(r"\((\d+) %\)", line)
        if match:
            percentage = int(match.group(1))
            if progress_callback:
                progress_callback(percentage)

    return_code = process.wait()
    if return_code != 0:
        logger.error("Failed to flash firmware")
        return False

    logger.info("Firmware flash complete")
    return True


def esptool_read_flash(port: str, address: str, size: str) -> bytes:
    with tempfile.NamedTemporaryFile(mode="w+b", delete=False) as temp_file:
        command = [
            "esptool.py",
            "--port",
            port,
            # "--baud",
            # "115200",
            # "--before",
            # "default_reset",
            # "--after",
            # "hard_reset",
            "read_flash",
            address,
            str(size),
            temp_file.name,
        ]

        def run_esptool():
            sys.argv = command
            esptool_main()

        logger.info(f"Running esptool.py with args: {' '.join(command)}")
        process = pycli_runner.run_cli(run_esptool)
        return_code = process.wait()
        logger.info("esptool.py return value " + str(return_code))
        output = process.stdout.read()
        logger.debug(f"esptool.py stdout: {output}")
        stderr = process.stderr.read()
        logger.debug(f"esptool.py stderr: {stderr}")
        if return_code != 0:
            logger.error("Failed to read flash")
            return b""

        # Rewind the file pointer to the beginning of the file
        temp_file.seek(0)
        # Read the content of the temporary file
        version_data = temp_file.read()
        return version_data


def esptool_verify(port: str, script_filename) -> bool:
    """Given a flash script, verify everything matches"""
    command = parse_flash_script(script_filename)

    # Find the 0x0 and delete all commands before
    for i in range(len(command)):
        if command[i] == "0x0":
            command = command[i:]
            break

    # Always erase otadata before verifying
    # Find ota_data_initial.bin and erase it
    for i in range(len(command)):
        if command[i].endswith("ota_data_initial.bin"):
            address = command[i - 1]
            # Get the size of the file
            size = os.path.getsize(command[i])
            esptool_erase_region(port, address, size, "no_reset")
            break

    # Prepend esptool.py, port, and verify_flash
    command.insert(0, "esptool.py")
    command.insert(1, "--port")
    command.insert(2, port)
    command.insert(3, "verify_flash")

    def run_esptool():
        sys.argv = command
        esptool_main()

    logger.info(f"Running esptool.py with args: {' '.join(command)}")
    process = pycli_runner.run_cli(run_esptool)
    return_code = process.wait()
    logger.info("esptool.py return value " + str(return_code))
    output = process.stdout.read()
    logger.debug(f"esptool.py stdout: {output}")
    stderr = process.stderr.read()
    logger.debug(f"esptool.py stderr: {stderr}")
    if return_code == 0:
        return True
    else:
        logger.error("Failed to verify flash or binary mismatch")
        return False


def get_version(port: str) -> str:
    version_bytes = esptool_read_flash(port, "0x10030", 32)
    current_version = ""
    try:
        current_version = version_bytes.decode("ASCII").replace("\0", "").strip()
    except UnicodeDecodeError as e:
        logger.error(f"Error decoding version data: {e}")
    return current_version


def flash_firmware(
    port: str,
    firmware_zip: Path,
    application_name: str,
    version_callback: Callable[[str], None] = None,
    progress_callback: Callable[[int], None] = None,
    check_version=False,
) -> bool:
    # Make a tempdir
    with tempfile.TemporaryDirectory() as temp_dir:
        fw_dir = unzip_firmware(firmware_zip, temp_dir)
        version = get_version_string(os.path.join(fw_dir, f"{application_name}.bin"))
        logger.info(f"Found firmware for {application_name} with version {version}")
        if version_callback is not None:
            version_callback(version)
        if check_version is True:
            verify = esptool_verify(port, os.path.join(fw_dir, "flash.sh"))
            if verify:
                logger.debug(f"Skipping firmware update (already on {version})")
                return True
        return esptool_flash_firmware(port, os.path.join(fw_dir, "flash.sh"), progress_callback)


def esptool_erase_region(port: str, start: str, size: str, after: str = None) -> bool:
    logger.info(f"Erasing flash region {start} {size}")
    # TODO: We should probably bundle the partition table CSV in here instead of hardcoding this
    command = ["esptool.py", "-p", port, "erase_region", str(start), str(size)]

    if after is not None:
        command.insert(1, "--after")
        command.insert(2, after)

    def run_esptool():
        sys.argv = command
        esptool_main()

    process = pycli_runner.run_cli(run_esptool)

    for line in iter(process.stdout.readline, ""):
        logger.debug(line.strip())

    return_code = process.wait()
    if return_code != 0:
        logger.error("Failed to erase NVS")
        return False

    logger.info("NVS erase complete")
    return True


def erase_nvs(port: str):
    return esptool_erase_region(port, "0x9000", "0x5000")


def erase_filesystem(port: str):
    return esptool_erase_region(port, "0x820000", "0x20000")


def write_nvs(port, btmac, ict_ssid, ict_pw, cloudtoken) -> bool:
    parts = btmac.split(":")
    hexstr = "".join(parts)
    logger.info("hex string: " + hexstr)
    btmac_int = int(hexstr, 16)
    logger.info(str(btmac_int))

    with tempfile.TemporaryDirectory(delete=False) as temp_dir:
        # create partition csv file
        csvfname = os.path.join(temp_dir, "dutnvs.csv")
        fp = open(csvfname, "w")
        fp.write("key,type,encoding,value\n")
        fp.write("boot-info,namespace,,\n")
        fp.write("sindarin-app,namespace,,\n")
        # write paired tt address
        fp.write("paired-tt,data,u64," + str(btmac_int) + "\n")
        fp.write("no-setup,data,u8,1\n")
        # Write a cloud-token so the glasses don't try to go back into ship mode upon sleep
        fp.write("cloud-token,data,string," + cloudtoken + "\n")

        wifi_settings_json = (
            '"{""settings"":[{""ssid"":""' + ict_ssid + '"",""password"":""' + ict_pw + '""}]}"'
        )

        fp.write("wifi-settings,data,string," + wifi_settings_json + "\n")
        # Skip the onboarding thing since it has a bunch of animations
        fp.write("no-setup,data,u8,1\n")
        fp.close()

        # create partition bin file
        binfname = os.path.join(temp_dir, "dutnvs.bin")
        # TODO: Don't hardcode this
        nvssize = 20480

        # Generate NVS partition
        args = [
            "nvs_partition_gen.py",
            "generate",
            csvfname,
            binfname,
            str(nvssize),
        ]

        def run_nvs_partition_gen():
            sys.argv = args
            nvs_partition_gen.main()

        logger.info(f"Running nvs_partition_gen.py with args: {' '.join(args)}")
        process = pycli_runner.run_cli(run_nvs_partition_gen)
        for line in iter(process.stdout.readline, ""):
            logger.debug(line.strip())
        for line in iter(process.stderr.readline, ""):
            logger.warn(line.strip())
        logger.info("WAITING for process")
        returncode = process.wait()
        logger.info("nvs_partition_gen.py return value " + str(returncode))
        if returncode != 0:
            logger.error("Failed to generate NVS partition")
            return False
        process.check_returncode()

        # Write NVS partition
        args = [
            "esptool.py",
            "-p",
            port,
            "-b",
            "460800",
            "--before",
            "default_reset",
            "--after",
            "hard_reset",
            "--chip",
            "esp32s3",
            "write_flash",
            "--flash_mode",
            "dio",
            "--flash_size",
            "64MB",
            "--flash_freq",
            "80m",
            "0x9000",
            binfname,
        ]

        # Write to DUT
        def run_esptool():
            sys.argv = args
            esptool_main()

        logger.info(f"Running esptool.py with args: {' '.join(args)}")
        process = pycli_runner.run_cli(run_esptool)
        for line in iter(process.stdout.readline, ""):
            logger.debug(line.strip())
        for line in iter(process.stderr.readline, ""):
            logger.warn(line.strip())
        returncode = process.wait()
        logger.info("esptool.py return value " + str(returncode))
        process.check_returncode()
