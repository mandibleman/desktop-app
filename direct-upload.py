import serial
import time
import os

CONTROL_SEQUENCE = "uuddlrlr"

def serial_wait():
    time.sleep(10/1000.0)

def calculate_checksum(data):
    checksum = 0
    for byte in data:
        checksum ^= byte
    return checksum

def send_file(port, baudrate, file_path):
    try:
        ser = serial.Serial(port, baudrate, timeout=1)
    except serial.SerialException as e:
        print(f"Error: Could not open serial port {port}. {e}")
        return

    # Check if the file exists
    if not os.path.isfile(file_path):
        print(f"Error: File {file_path} does not exist.")
        ser.close()
        return

    # Wait for the serial connection to initialize
    time.sleep(2)

    file_name = os.path.basename(file_path)
    try:
        with open(file_path, 'rb') as file:
            file_content = file.read()
    except IOError as e:
        print(f"Error: Could not read file {file_path}. {e}")
        ser.close()
        return

    file_size = len(file_content)
    checksum = calculate_checksum(file_content)

    try:
        print("Writing Control Sequence...")
        ser.write((CONTROL_SEQUENCE + '\n').encode('utf-8'))
        serial_wait()
        print("Writing File name..." + " "  + file_name)
        ser.write((file_name).encode('utf-8'))
        serial_wait()
        print("Writing File size..." + " " + str(file_size))
        ser.write((str(file_size) + '\n').encode('utf-8'))
        serial_wait()
        print("Writing File content...")
        chunk_size = 64
        for i in range(0, len(file_content), chunk_size):
           # print ("Writing chunk..." + " " + str(i) + " " + str(i+chunk_size))
            chunk = file_content[i:i+chunk_size]
          #  print (chunk)
            ser.write(chunk)
            serial_wait()
        print("Writing Checksum..." + " " + str(checksum))
        ser.write(bytes([checksum]))
        serial_wait()
    except serial.SerialException as e:
        print(f"Error: Failed to write to serial port. {e}")
    finally:
        ser.close()

if __name__ == "__main__":
    port = '/dev/cu.usbmodem40963'  # Change to your serial port
    baudrate = 115200
    file_path = './direct-eight.txt'
    send_file(port, baudrate, file_path)
