import serial
import time
import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
from tkinter.ttk import Progressbar

CONTROL_SEQUENCE = "uuddlrlr"

def serial_wait():
    time.sleep(5/1000.0)

def calculate_checksum(data):
    checksum = 0
    for byte in data:
        checksum ^= byte
    return checksum

def send_file(port, baudrate, file_path, progress_bar, root, select_file_button):
    try:
        ser = serial.Serial(port, baudrate, timeout=1)
    except serial.SerialException as e:
        print(f"Error: Could not open serial port {port}. {e}")
        messagebox.showerror("Error", f"Could not open serial port {port}. {e}")
        return

    # Check if the file exists
    if not os.path.isfile(file_path):
        print(f"Error: File {file_path} does not exist.")
        messagebox.showerror("Error", f"File {file_path} does not exist.")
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
        messagebox.showerror("Error", f"Could not read file {file_path}. {e}")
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
        chunk_size = 8192
        total_chunks = len(file_content) // chunk_size + (1 if len(file_content) % chunk_size else 0)
        for i in range(0, len(file_content), chunk_size):
            chunk = file_content[i:i+chunk_size]
            ser.write(chunk)
            serial_wait()
            # Update progress bar
            progress_bar['value'] = (i // chunk_size + 1) * 100 / total_chunks
            root.update_idletasks()
        print("Writing Checksum..." + " " + str(checksum))
        ser.write(bytes([checksum]))
        serial_wait()
        messagebox.showinfo("Success", "File uploaded successfully!")
    except serial.SerialException as e:
        print(f"Error: Failed to write to serial port. {e}")
        messagebox.showerror("Error", f"Failed to write to serial port. {e}")
    finally:
        ser.close()
        select_file_button.config(text="Select File")
        progress_bar['value'] = 0

def select_file():
    file_path = filedialog.askopenfilename()
    if file_path:
        file_name = os.path.basename(file_path)
        select_file_button.config(text=f"Uploading File: {file_name}")
        root.update_idletasks()
        threading.Thread(target=send_file, args=(port_entry.get(), int(baudrate_entry.get()), file_path, progress_bar, root, select_file_button)).start()

# GUI setup
root = tk.Tk()
root.title("Serial File Uploader")

frame = tk.Frame(root, padx=10, pady=10)
frame.pack(padx=10, pady=10)

port_label = tk.Label(frame, text="Serial Port:")
port_label.grid(row=0, column=0, sticky="e")
port_entry = tk.Entry(frame)
port_entry.grid(row=0, column=1, pady=5)
port_entry.insert(0, '/dev/cu.usbmodem40963')  # Default port

baudrate_label = tk.Label(frame, text="Baud Rate:")
baudrate_label.grid(row=1, column=0, sticky="e")
baudrate_entry = tk.Entry(frame)
baudrate_entry.grid(row=1, column=1, pady=5)
baudrate_entry.insert(0, '921600')  # Default baud rate

select_file_button = tk.Button(frame, text="Select File", command=select_file)
select_file_button.grid(row=2, columnspan=2, pady=10)

progress_bar = Progressbar(frame, orient="horizontal", length=300, mode="determinate")
progress_bar.grid(row=3, columnspan=2, pady=5)

root.mainloop()