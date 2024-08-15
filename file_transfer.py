import serial
import time
import hashlib

from port_tool import find_control_port

def wait_for_bytes_with_timeout(ser, num_bytes, timeout):
    start_time = time.time()
    while (time.time() - start_time) < timeout:
        if ser.in_waiting >= num_bytes:
            return True
        time.sleep(0.02)
    return False

def calculate_sha256(file_path):
    hash_sha256 = hashlib.sha256()
    with open(file_path, 'rb') as file:
        for chunk in iter(lambda: file.read(4096), b""):
            hash_sha256.update(chunk)
    return hash_sha256.hexdigest()

class FileTransfer:
    def __init__(self, progress_signal=None, timeout=3, incomingSerial=None):
        self.timeout = timeout
        # We already have done the checking on this port
        self.command_port = incomingSerial
        self.progress_signal = progress_signal
        self.json_size = 0
        self.epub_size = 0

    def send_command(self, wait_first, command, *args):
        ret_val = False, ""
        command_str = f"{command} {' '.join(map(str, args))}\n"
        if not wait_first:
            self.command_port.write(command_str.encode())
        #print ("Just sent command: ", command_str, flush=True)
        #print ("waiting for receipt with size at least ", len(command_str) - 1, flush=True)
        # The minus 1 is because the device does not send a newline character necessarily
        # This shouldn't be necessary any more with the new txLine in embedded which always sends
        # a newline character
        if not wait_for_bytes_with_timeout(self.command_port, len(command_str) - 1, 10):
            print("Failed to get response and timing out")
            return False, ""
        # before removing the above, be sure that a timeout is set before this readline so  this will 
        # not hang forever
        response_raw = self.command_port.readline()
        response = response_raw.decode('utf-8').strip()
        #print ("received response: ", response, flush=True)
        if response.startswith(command_str.strip()):
            parts_send = command_str.split(' ')
            parts_response = response.split(' ')
            payload = ""
            if len(parts_response) > len(parts_send):
                # take all the parts that are at the end and make them a string
                payload = ' '.join(parts_response[len(parts_send):])
            ret_val = True, payload
        elif response.endswith("ERROR"):
            ret_val = False, ""
        else:
            print ("Got this unexpected response: ", response)
            print("Expected response: ", command_str)
            raise ValueError(f"Unexpected response: {response}")

        if wait_first:
            self.command_port.write(command_str.encode())
           # print ("Just sent command: ", command_str, flush=True)
            ret_val = True, ""

        return ret_val

    # This seems like it needs a rewrite. are both in_waiting and wait_for_bytes_with_timeout necessary?
    # For readline, a timeout should handle it. Seems like this is trying to do too much with state (e.g., readline sometimes versus read)
    def wait_for_response(self, num_bytes=0):
        start_time = time.time()
        while (time.time() - start_time) < self.timeout:
            try:
                if self.command_port.in_waiting:
                    if (num_bytes > 0):
                        if not wait_for_bytes_with_timeout(self.command_port, num_bytes, 10):
                            return False
                        response = self.command_port.read(num_bytes).decode().strip()
                    else:
                        response = self.command_port.readline().decode().strip()
                    if response.endswith("ERROR"):
                        return False
                    return response
            except (serial.SerialException, AttributeError, IOError) as e:
                return False
        return False

    def transfer_put_file(self, file_path, file_type, checksum):
        file_size = self.get_file_size(file_path)
        bytes_transferred = 0
        with open(file_path, 'rb') as file:
            chunk_size = 1024
            chunk_count = 0
            while True:
                chunk = file.read(chunk_size)
                if not chunk:
                    break
                self.command_port.write(chunk)
                chunk_count += 1
                bytes_transferred += len(chunk)
                #print(f"Transferred {bytes_transferred} bytes", flush=True)
                if (file_type == "EPUB"):
                    if self.progress_signal: 
                        progress = int(((bytes_transferred) / (file_size)) * 100)
                        self.progress_signal.emit(int(progress * 7 / 10 + 30))
                if chunk_count % 25 == 0:
                     response = self.wait_for_response()
                     if not response:
                         return False
                     if not response.startswith("CONTINUE"):
                         return False
                     self.command_port.write("CONTINUE\n".encode())
                     response = self.wait_for_response()
                     if not response:
                        return False
                     if not response.startswith("CONTINUE"):
                         return False
        self.total_previous_bytes = bytes_transferred
        return (calculate_sha256(file_path) == checksum)
    
    def transfer_get_file(self, dest_file_name, file_size, checksum):
        # read a file from serial and every time you get through 25 chunks of 1024, send
        # an CONTINUE and wait for a CONTINUE back before continuing the read. The print the 
        # file to the screen
        total_read = 0
        tx_size = 64
        local_path = dest_file_name
        # open local file local_path to write the data to
        with open(local_path, "wb") as file:
            while (total_read < file_size):
                timeout = 100 # 10 seconds
                # read the file from the serial port
                while self.command_port.in_waiting == 0 and timeout > 0:
                    time.sleep(0.1)
                    timeout -= 1
                    if timeout == 0:
                        print ("Timed out waiting for file data")
                        self.command_port.close()
                        return False
                        
                size_to_read = min(tx_size, self.command_port.in_waiting)
                # we've gone past the 25 chunks of 1024 bytes
                if ((total_read % (1024 * 25)) > ((total_read + size_to_read) % (1024 * 25))):
                    size_to_read = 1024*25 - (total_read % (1024 * 25))

                chunk = self.command_port.read(size_to_read)
                #print ("Just chunked out ", len(chunk), " bytes and tried to read ", size_to_read, " bytes")
                total_read += len(chunk)
                file.write(chunk)
                # print (chunk)
                if ((total_read % (1024 * 25)) == 0):
                    #print ("Sending CONTINUE")
                    #print ("We have read ", total_read, " bytes")
                    self.command_port.write("CONTINUE\n".encode('utf-8'))
                    if not wait_for_bytes_with_timeout(self.command_port, len("CONTINUE"), 15):
                        print ("Failed to get continue ack")
                        self.command_port.close()
                        return False
                    response = self.command_port.readline()
                    response_str = response.decode('utf-8').strip()
                    if not response_str.startswith("CONTINUE"):
                        print ("Failed to continue, got string",  response_str)
                        self.command_port.close()
                        return False
            file.close()
            hash = calculate_sha256(local_path)
            if not (hash == checksum):
                print ("Checksums don't match")
                print ("File checksum: ", checksum)
                print ("received checksum: ", hash)
                self.command_port.close()
                return False
            else:
                print("Checksums match -- successully wrote file to " + local_path)
                self.command_port.write("FILE GET SUCCESS\n".encode('utf-8'))
            
            return True


    def get_file_size(self, file_path):
        with open(file_path, 'rb') as file:
            file.seek(0, 2)
            return file.tell()

    def handle_file_put(self, file_type, file_path, file_size, checksum):
        try:
            if not self.send_command(False, "FILE", "PUT", file_type, file_size, checksum)[0]:
                return False
            if not self.transfer_put_file(file_path, file_type, checksum):
                self.send_command(False, "FILE", "PUT", "ERROR")
                return False
            return self.send_command(True, "FILE", "PUT", "SUCCESS")[0]
        except:
            return False

    def handle_file_get(self, src_file_name, dest_file_name):
        try:
            success, payload = self.send_command(False, "FILE", "GET", src_file_name)
            print ("Got response: ", success, " " , payload)
            if not success:
                print ("Failed to get file")
                return False
            size_str, checksum = payload.split(' ')
            size = int(size_str)
            print ("Size: ", size, " checksum: ", checksum)
            return self.transfer_get_file(dest_file_name, size, checksum)
        except:
            print ("Failed to get file and threw an exception")
            return False

    def handle_dir_ls(self, dir_name):
        try:
            success, payload = self.send_command(False, "FILE", "LS", dir_name)
            print ("Got response: ", success, " " , payload)
            if not success:
                print ("Failed to do ls and got bad response")
                return False
            return payload
        except:
            print ("Failed to get file and threw an exception")
            return False
        

    def handle_transfer_book(self, book_id, json_path, epub_path):
        self.json_size = self.get_file_size(json_path)
        self.epub_size = self.get_file_size(epub_path)
        if self.progress_signal:
            self.progress_signal.emit(10)
        if not self.send_command(False, "TRANSFER", "BOOK", book_id)[0]:
            return False
        if self.progress_signal:
            self.progress_signal.emit(20)
        if not self.handle_file_put("JSON", json_path, self.get_file_size(json_path), calculate_sha256(json_path)):
            return False
        if self.progress_signal:
            self.progress_signal.emit(30)
        if not self.handle_file_put("EPUB", epub_path, self.get_file_size(epub_path), calculate_sha256(epub_path)):
            return False
        return True

# Example usage
if __name__ == "__main__":
    app = FileTransfer()
    
    # Example: Sending a file
    json_path = "path/to/readable.json"
    epub_path = "path/to/book.epub"
    book_id = "1234-5678-9012"

    if app.handle_transfer_book(book_id, json_path, epub_path):
        print("Book transferred successfully.")
    else:
        print("Failed to transfer book.")