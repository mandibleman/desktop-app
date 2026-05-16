import logging
import platform
import re
import time
from typing import Optional, Tuple

import serial
from serial.tools import list_ports
from serial.tools.list_ports_common import ListPortInfo

logger = logging.getLogger(__name__)


def find_windows_com_ports(vid, pid, serial_number=None):
    import win32com.client

    # Caution: GPT says `Win32_SerialPort` isn't reliable with USB devices.
    # But using `Win32_PnPEntity` requires parsing the COM port out of the
    # `Name`` which seems like it might break on Chinese language systems.
    # Seems to work for me.
    wmi = win32com.client.GetObject("winmgmts:")
    query = f"SELECT * FROM Win32_SerialPort"
    serial_ports = []

    for device in wmi.ExecQuery(query):
        logger.info(f"Found COM port: {device.DeviceID} {device.PNPDeviceID}")
        if device.PNPDeviceID and f"VID_{vid}&PID_{pid}" in device.PNPDeviceID:
            com_port = device.DeviceID
            # Extract MI_ number from DeviceID
            # Not exactly sure what this is but it seems to consistently enumerate in a
            # consistent order for the two USB devices, regardless of the COM port order
            mi_match = re.search(r"MI_([0-9A-F]+)", device.PNPDeviceID)
            mi = mi_match.group(1) if mi_match else "Unknown"

            # If we had a way to get the "Bus reported device description" here that'd work too
            # and be more consistent with other platforms. But we don't, and I guess it's hard?
            # See also: https://github.com/pyserial/pyserial/pull/338
            if serial_number is not None:
                ports = list_ports.grep(com_port)
                port = next(ports)
                if port.serial_number != serial_number:
                    logger.info(f"Skipping {com_port} ({serial_number} != {port.serial_number})")
                    continue

            serial_ports.append((com_port, mi))

    # Sort by the second field (MI number)
    serial_ports.sort(key=lambda x: x[1])

    return [port[0] for port in serial_ports]


def find_ports_matching(match_func: callable, sort: callable = None) -> list[str]:
    ports: ListPortInfo = list_ports.comports()
    matching_ports: ListPortInfo = []
    for port in ports:
        if match_func(port):
            matching_ports.append(port)
    if sort is not None:
        matching_ports.sort(key=sort)

    if not matching_ports:
        # Log what was actually seen so port-detection mismatches (wrong
        # description, unexpected serial-number casing, etc.) are easy to spot.
        candidates = [
            f"{p.device} (desc={p.description!r}, serial={p.serial_number!r}, hwid={p.hwid!r})"
            for p in ports
        ]
        logger.debug(f"No matching ports. Candidates: {candidates}")

    return [port.device for port in matching_ports]


def find_ports_by_device_name(device_name) -> list[str]:
    return find_ports_matching(lambda port: device_name in port.description, lambda p: p.device)


def find_ports_by_hwid(hwid) -> list[str]:
    return find_ports_matching(lambda port: hwid in port.hwid, lambda p: p.device)


def find_ports_by_serial_number(serial_number) -> list[str]:
    # Sort by usb_info which is something like:
    # 'USB VID:PID=303A:4002 SER=SOLTEST' - for the tester control interface
    # 'USB VID:PID=303A:4002 SER=SOLTEST LOCATION=1-2.4.4:x.2' - for the tester logging interface
    # Hopefully this is more reliable than Windows' COM port enumeration order
    # (which reversed the order on one NED machine)
    # Match case-insensitively: on Linux, the Sol Reader firmware reports its
    # USB iSerial as "solreader" (lowercase), while on Windows it appears as
    # "SOLREADER". Comparing in a single case keeps both platforms working.
    needle = serial_number.lower()
    return find_ports_matching(
        lambda port: port.serial_number is not None and needle in port.serial_number.lower(),
        lambda p: p.usb_info(),
    )


def port_by_index(ports: list[str], index=0) -> Optional[str]:
    if len(ports) > index:
        return ports[index]

    return None


def wait_for_not_none(find_port: callable, timeout) -> Optional[str]:
    start_time = time.time()
    while True:
        port = find_port()
        if port is not None:
            return port
        if time.time() - start_time < timeout:
            time.sleep(0.1)
        else:
            break
    return None


def find_usb_jtag_ports() -> list[str]:
    if platform.system() == "Windows":
        return find_ports_by_hwid("USB VID:PID=303A:1001")
    elif platform.system() == "Linux":
        # Prefer the VID:PID match; fall back to description in case udev provides
        # a different product string.
        ports = find_ports_by_hwid("USB VID:PID=303A:1001")
        if ports:
            return ports
        return find_ports_by_device_name("USB JTAG/serial debug unit")
    else:
        return find_ports_by_device_name("USB JTAG/serial debug unit")


def find_usb_jtag_port() -> Optional[str]:
    return port_by_index(find_usb_jtag_ports())


def wait_for_usb_jtag_port(timeout=10) -> Optional[str]:
    port = wait_for_not_none(find_usb_jtag_port, timeout)
    if port is None:
        logger.warn(f"USB JTAG not found")
    return port


def find_tester_port() -> Optional[str]:
    if platform.system() == "Windows":
        return port_by_index(find_windows_com_ports("303A", "4002", "SOLTEST"), 0)
    elif platform.system() == "Linux":
        return port_by_index(find_ports_by_serial_number("SOLTEST"), 0)
    else:
        return port_by_index(find_ports_by_device_name("SOL Mainframe ICT"), 0)


def wait_for_tester_port(timeout=10) -> Optional[str]:
    port = wait_for_not_none(find_tester_port, timeout)
    if port is None:
        logger.warn(f"Sol ICT not found")
    return port


def find_tester_logging_port() -> Optional[str]:
    if platform.system() == "Windows":
        return port_by_index(find_windows_com_ports("303A", "4002", "SOLTEST"), 1)
    elif platform.system() == "Linux":
        return port_by_index(find_ports_by_serial_number("SOLTEST"), 1)
    else:
        return port_by_index(find_ports_by_device_name("SOL Mainframe ICT"), 1)


def wait_for_tester_logging_port(timeout=10) -> Optional[str]:
    port = wait_for_not_none(find_tester_logging_port, timeout)
    if port is None:
        logger.warn(f"Sol ICT logger not found")
    return port


def find_solreader_control_port() -> Optional[str]:
    if platform.system() == "Windows":
        return port_by_index(find_windows_com_ports("303A", "4002", "SOLREADER"), 0)
    elif platform.system() == "Linux":
        return port_by_index(find_ports_by_serial_number("SOLREADER"), 0)
    else:
        return port_by_index(find_ports_by_device_name("Sol Reader"), 0)


def wait_for_solreader_control_port(timeout=10) -> Optional[str]:
    port = wait_for_not_none(find_solreader_control_port, timeout)
    if port is None:
        logger.warn(f"Sol Reader control not found")
    return port


def find_solreader_logging_port() -> Optional[str]:
    if platform.system() == "Windows":
        return port_by_index(find_windows_com_ports("303A", "4002", "SOLREADER"), 1)
    elif platform.system() == "Linux":
        return port_by_index(find_ports_by_serial_number("SOLREADER"), 1)
    else:
        return port_by_index(find_ports_by_device_name("Sol Reader"), 1)


def wait_for_solreader_logging_port(timeout=10) -> Optional[str]:
    port = wait_for_not_none(find_solreader_logging_port, timeout)
    if port is None:
        logger.warn(f"Sol Reader logger not found")
    return port


def reset_usb_jtag_port(ser: serial.Serial, programming_mode: bool = False):
    """Useful to reset out of programming mode"""
    if ser.is_open:
        if programming_mode:
            # Programming mode
            ser.setDTR(True)
            ser.setRTS(True)
            ser.setDTR(False)
            ser.setRTS(False)
        else:
            # Just reboot
            ser.setDTR(True)
            ser.setRTS(False)
            ser.setDTR(False)
            ser.setRTS(True)


def wait_for_solreader_ports(timeout=10) -> Tuple[str, str]:
    start_time = time.time()
    control_port = None
    logging_port = None
    while control_port is None or logging_port is None:
        control_port = find_solreader_control_port()
        logging_port = find_solreader_logging_port()
        if time.time() - start_time > timeout:
            logger.warning("Timeout finding solreader ports")
            break
        time.sleep(0.1)
    return control_port, logging_port


def wait_for_and_enable_solreader_programming_port(timeout=15) -> Optional[str]:
    start_time = time.time()
    end_time = start_time + timeout

    control_port = None
    while True:
        jtag_port = find_usb_jtag_port()
        if jtag_port is not None:
            logger.info("Found jtag")
            break
        control_port = find_solreader_control_port()
        if control_port is not None:
            logger.info("Found control")
            break
        if time.time() > end_time:
            logger.error("Unable to find Sol Reader to enable programming")
            break
        time.sleep(0.1)
    if control_port:
        ser = serial.Serial(control_port, 115200)
        logger.debug(f"DUT: -> PROGRAM")
        ser.write(b"\nPROGRAM\n")
        ser.flush()
        ser.close()
    return wait_for_usb_jtag_port(end_time - time.time())


def enable_solreader_logging_and_restart(timeout=15) -> Tuple[str, str]:
    start_time = time.time()
    end_time = start_time + timeout

    control_port, logging_port = wait_for_solreader_ports(end_time - time.time())
    if logging_port is None or control_port is None:
        return None, None

    control_ser = serial.Serial(control_port, 115200)
    logger.debug(f"DUT: -> LOGGING_ON")
    control_ser.write(b"\nLOGGING_ON\n")
    logger.debug(f"DUT: -> RESTART")
    control_ser.write(b"\nRESTART\n")
    control_ser.flush()

    # Wait for the port to disconnect from rebooting
    while time.time() < end_time:
        try:
            control_ser.read()
        except serial.SerialException:
            break
        time.sleep(0.1)

    # Wait for the ports to come back
    return wait_for_solreader_ports(end_time - time.time())
