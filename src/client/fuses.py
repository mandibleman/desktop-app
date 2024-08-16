import datetime
import logging
import re
import sys
import tempfile

import espefuse

from src.client import pycli_runner

logger = logging.getLogger(__name__)


def extract_block_usr_data(dump_output, offset: int, length: int):
    # This pattern assumes the BLOCK_USR_DATA lines follow immediately after its header in the dump
    match = re.search(
        r"BLOCK_USR_DATA\s+\(BLOCK3\s+\)\s+\[\d+\s+\]\s+read_regs: ([\da-f\s^]+)\n", dump_output
    )
    data = ""
    if match:
        data = match.group(1)
        reorderd_data = ""
        # This give a value like `00000000 00000000 30435241 33333233 30303032 00003735 00000000 00000000`
        # Each 4 byte block needs to be parsed and reversed
        for part in data.split(" "):
            reorderd_data += part[6:8] + part[4:6] + part[2:4] + part[0:2]

        start = offset * 2
        data = reorderd_data[start : start + length * 2]
    return data


def read_serial_number(port: str) -> str:
    args = [
        "espefuse.py",
        "--port",
        port,
        "--before",
        "default_reset",
        "--chip",
        "esp32s3",
        "dump",
    ]

    def run_espefuse():
        sys.argv = args
        espefuse._main()

    logger.info(f"Running espefuse.py with args: {' '.join(args)}")
    process = pycli_runner.run_cli(run_espefuse)
    for line in iter(process.stderr.readline, ""):
        logger.debug(line.strip())
    returncode = process.wait()
    logger.info("espefuse.py return value " + str(returncode))
    output = process.stdout.read()
    logger.debug(f"espefuse.py dump: {output}")
    if returncode != 0:
        logger.error("Failed to read fuses")
        return ""

    user_data_block = extract_block_usr_data(output, 8, 14)
    if not user_data_block:
        logger.error("Failed to parse user data fuse block")
        return ""

    logger.debug(f"Got user_data_block: {user_data_block}")
    if user_data_block == "0000000000000000000000000000":
        return "00000000000000"
    bytes_object = bytes.fromhex(user_data_block)
    logger.debug(f"Got user_data_block bytes {bytes_object}")
    ascii_string = bytes_object.decode("ascii")
    return ascii_string


def validate_serial_number(serial_number: str) -> str:
    # Check that the length of `serial_number` is 14
    if len(serial_number) != 14:
        return f"Serial number wrong length ({len(serial_number)})"
    # Check that it starts with "SOL" or "INT" or "DEV"
    prefix = serial_number[:3]
    if prefix not in ["ARC", "SOL", "INT", "DEV"]:
        return f"Serial number is invalid prefix ({prefix})"
    # Check that the revision is sane
    revision = serial_number[3:5]
    if revision not in ["03", "08", "09"]:
        return f"Serial number is invalid revision ({revision})"
    # Get the 2-digit year code for the current date
    year_code = serial_number[5:7]
    current_year_code = str(int(str(datetime.datetime.now().year)[2:]))
    if year_code != current_year_code:
        return f"Serial number is not the current year ({year_code})"
    # Check that the next 2 digits are a valid week code
    week_number = serial_number[7:9]
    current_week_number = datetime.datetime.now().isocalendar()[1]
    try:
        week_number_int = int(week_number)
        if week_number_int > current_week_number:
            return f"Week number {week_number} is in the future"
        if week_number_int < 1 or week_number_int > 52:
            return f"Serial number is invalid week ({week_number})"
    except ValueError:
        return f"Serial number is invalid week ({week_number})"
    # Check that the last 5 digits are a valid number
    unit_number = serial_number[9:]
    try:
        int(unit_number)
    except ValueError:
        return f"Serial number is invalid suffix ({unit_number})"

    return f""


def burn_serial_number(port: str, serial_number: str) -> bool:
    serial_error = validate_serial_number(serial_number)
    if serial_error != "":
        # We shouldn't get here since we're validating in the UI, but let's be extra careful
        # since burning the wrong fuse basically destroys the chip
        logging.error(f"Serial number validation failed: {serial_error}")
        return False

    with tempfile.NamedTemporaryFile(mode="w+b", delete=False) as temp_file:
        temp_file.write(serial_number.encode("ascii"))
        temp_file.flush()

        command = [
            "espefuse.py",
            "--do-not-confirm",
            # "--virt",  # Enable for testing
            "--port",
            port,
            "--chip",
            "esp32s3",
            "burn_block_data",
            "--offset",
            "8",
            "BLOCK_USR_DATA",
            temp_file.name,
        ]

        def run_espefuse():
            sys.argv = command
            espefuse.main()

        logger.info(f"Running espefuse.py with command: {' '.join(command)}")
        process = pycli_runner.run_cli(run_espefuse)
        for line in iter(process.stdout.readline, ""):
            logger.debug(line.strip())
        for line in iter(process.stderr.readline, ""):
            logger.warn(line.strip())
        returncode = process.wait()
        logger.info("espefuse.py return value " + str(returncode))
        if returncode != 0:
            logger.error("Failed to burn fuses")
            return False

        return True
