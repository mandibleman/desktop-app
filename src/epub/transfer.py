import logging
import os
import tempfile
import uuid

from ebooklib import epub

from src.assets import calculate_sha256
from src.client.client import Client
from src.epub.process import (
    Book,
    create_json_from_epub,
    parse_table_of_contents,
    process_and_sanitize_epub_content,
    regenerate_toc,
)

logger = logging.getLogger(__name__)


# TODO: Instead of returning strings here would probably be a good abstraction to return an error type enum
# and let the UI decide how to show it.
def process_and_transfer_epub(file_path: str, client: Client) -> str:
    if not os.path.isfile(file_path):
        return f"Error: File {file_path} does not exist."

    try:
        with open(file_path, "rb") as file:
            file_content = file.read()
    except IOError as e:
        return f"Error: Could not read file {file_path}. {e}"

    try:
        book = epub.read_epub(file_path)
    except Exception as e:
        return f"Error: Could not read EPUB file"

    # Create a Book object to hold the toc.
    sample_book = Book(uuid.uuid4())
    parse_table_of_contents(sample_book, book)

    # Process and sanitize the EPUB content
    process_and_sanitize_epub_content(book)

    regenerate_toc(sample_book, book)

    temp_file = tempfile.NamedTemporaryFile(delete=False)
    json_path = temp_file.name
    temp_file.close()
    temp_file = tempfile.NamedTemporaryFile(delete=False)
    epub_path = temp_file.name
    temp_file.close()

    # Write the processed EPUB to the output file
    epub.write_epub(epub_path, book)

    book_id = create_json_from_epub(
        file_path, json_path, os.path.getsize(epub_path), calculate_sha256(epub_path)
    )

    file_size = len(file_content)

    device_info_future = client.get_device_info()
    device_info = device_info_future.result(timeout=10)

    if device_info is None or "FREE_SPACE" not in device_info:
        return "Error: Failed to get device info."

    free_space = device_info["FREE_SPACE"]

    if free_space == "SIMULATOR":
        # Max epub size for simulator is 100mb -- haha
        free_space_int = 1000000000
    else:
        free_space_int = int(free_space)

    # leave a 250k bytes as buffer on the device
    if file_size > (free_space_int - 250000):
        return "Error: Not enough space on device to upload file."

    success = False
    with open(json_path, "rb") as json_file:
        with open(epub_path, "rb") as epub_file:
            transfer_book_future = client.transfer_book(book_id, json_file, epub_file)
            success = transfer_book_future.result()

    os.remove(json_path)
    os.remove(epub_path)

    if success:
        client.restart()
        return "Success!"
    else:
        return "Error: Failed to upload file."
