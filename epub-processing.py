from ebooklib import epub
import os

def get_epub_metadata(epub_path):
    if not os.path.isfile(epub_path):
        raise FileNotFoundError(f"The file '{epub_path}' does not exist.")
    
    try:
        book = epub.read_epub(epub_path)
    except Exception as e:
        raise ValueError(f"Error reading EPUB file: {e}")

    try:
        title = book.get_metadata('DC', 'title')[0][0]
    except IndexError:
        title = "Unknown Title"
    
    try:
        author = book.get_metadata('DC', 'creator')[0][0]
    except IndexError:
        author = "Unknown Author"

    return title, author

# Replace 'your_epub_file.epub' with the path to your EPUB file
epub_file_path = '/Users/bchelf/Downloads/christmas-camelot.epub'

try:
    title, author = get_epub_metadata(epub_file_path)
    print(f"Title: {title}")
    print(f"Author: {author}")
except (FileNotFoundError, ValueError) as e:
    print(e)