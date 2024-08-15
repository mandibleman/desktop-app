import argparse
import os
import tempfile
import re
from io import BytesIO
import ebooklib
from ebooklib import epub
import uuid
import json
from datetime import datetime
from bs4 import BeautifulSoup
from PIL import Image
from lxml import etree

MAX_EPUB_IMAGE_SIZE = (256, 256)

# TableOfContents and Book classes are basically just stubs to store off
# info as part of reading the epub file and regenerating it for our
# processed version.
#
# Almost all of the code below is pulled directly from models.py in the web-app repo.
class TableOfContents:
    def __init__(self, readable_uuid, href, order, title, item_id, in_subsection_href=None):
        self.uuid = uuid.uuid4()
        self.readable_uuid = readable_uuid
        self.href = href
        self.order = order
        self.title = title
        self.item_id = item_id
        self.in_subsection_href = in_subsection_href
        self.epub_offset = None
        self.end_epub_offset = None

class Book:
    def __init__(self, uuid):
        self.uuid = uuid
        self.toc_items = []

    def add_toc_item(self, toc_item):
        self.toc_items.append(toc_item)

def parse_table_of_contents(book, epub_book):
    """
    Recursively parse the table of contents from the epub and store it in the book object.
    """
    def add_toc_item(toc_item, order, sub_href=None):
        href = toc_item.href.split("#", 1)[0]
        book_item = epub_book.get_item_with_href(href)

        if not toc_item.title or not book_item:
            print(f"No title for ToC item {order}: ({href})")
            return None

        toc_entry = TableOfContents(
            readable_uuid=book.uuid,
            href=href,
            order=order,
            title=toc_item.title[:255].strip(),
            item_id=book_item.get_id(),
            in_subsection_href=sub_href
        )
        book.add_toc_item(toc_entry)
        return toc_entry

    def process_section(toc_items, chapter_count, sub_href=None):
        for i, toc_item in enumerate(toc_items):
            if isinstance(toc_item, ebooklib.epub.Link):
                _ = add_toc_item(toc_item, chapter_count, sub_href)
                chapter_count += 1
            elif isinstance(toc_item, tuple):
                subsection, sub_items = toc_item
                readable_toc = add_toc_item(subsection, chapter_count, sub_href)
                if not readable_toc:
                    continue
                chapter_count += 1
                chapter_count = process_section(sub_items, chapter_count, readable_toc.href)
            else:
                print(f"Found unknown item {toc_item} in TOC of {epub_book}")
        return chapter_count

    chapter_count = process_section(epub_book.toc, 0)

def regenerate_toc(book, epub_book):
    """
    Regenerate the table of contents for the epub book.
    """
    seen_hrefs = set()
    namespaces = {"epub": "http://www.idpf.org/2007/ops"}
    nav_root = etree.Element(
        "nav",
        attrib={"{http://www.idpf.org/2007/ops}type": "toc", "id": "toc", "role": "doc-toc"},
        nsmap=namespaces,
    )
    content_title = etree.SubElement(nav_root, "h2")
    content_title.text = epub_book.title

    ol = etree.SubElement(nav_root, "ol")

    def create_nav_point(item, parent_ol):
        if item.href in seen_hrefs:
            return
        seen_hrefs.add(item.href)

        li = etree.SubElement(parent_ol, "li")

        data_attributes = {
            "href": item.href,
        }

        a = etree.SubElement(li, "a", **data_attributes)
        a.text = item.title

        subsections = [toc for toc in book.toc_items if toc.in_subsection_href == item.href]
        if subsections:
            sub_ol = etree.SubElement(li, "ol")
            for sub_item in sorted(subsections, key=lambda x: x.order):
                create_nav_point(sub_item, sub_ol)

    for item in sorted(book.toc_items, key=lambda x: x.order):
        if not item.in_subsection_href:
            create_nav_point(item, ol)

    nav_doc = epub.EpubHtml(
        title=epub_book.title,
        file_name="nav.xhtml",
        uid="nav",
        lang="en",
        content=etree.tostring(nav_root, pretty_print=True, encoding="utf-8", xml_declaration=True),
    )
    nav_doc.set_language("en")
    nav_doc.properties = ["nav"]

    epub_book.add_item(nav_doc)


def process_and_sanitize_epub_content(book):
    """Processes the given EPUB book to sanitize HTML, resize and tone images, and add alternate text for images.
    Images are converted to greyscale and dithered, then saved as BMP files.
    Each image is replaced with a <picture> tag which includes the greyscale, dithered, and a fallback version of the image.
    The sanitized and processed book is then written to a temporary EPUB file, and the original book file is replaced with this.
    """
    sanitized_book_items, image_renames = process_epub_images(book)
    sanitized_book_items += sanitize_document(book, image_renames)

    # Update the book with sanitized items
    book.items = sanitized_book_items

    update_cover_and_toc_properties(book)

def process_epub_images(book):
    sanitized_book_items = []
    image_renames = {}

    # Process images so we can replace them later in the epub's documents
    for item in book.get_items():
        if item.get_type() in [ebooklib.ITEM_IMAGE, ebooklib.ITEM_COVER]:
            if item.media_type == "image/png" or item.media_type == "image/jpeg":
                # Open image and convert it to RGBA to ensure it has an alpha channel
                image = Image.open(BytesIO(item.get_content())).convert("RGBA")

                # Create a new white background image
                background = Image.new("RGBA", image.size, (255, 255, 255))

                # Combine the original image with the background
                image = Image.alpha_composite(background, image)

                # Resize the image if necessary
                aspect_ratio = image.width / image.height

                max_width, max_height = MAX_EPUB_IMAGE_SIZE

                if image.width > image.height:
                    new_width = max(1, min(max_width, image.width))
                    new_height = max(1, int(new_width / aspect_ratio))
                else:
                    new_height = max(1, min(max_height, image.height))
                    new_width = max(1, int(new_height * aspect_ratio))

                image = image.resize((new_width, new_height))

                # Convert the image to greyscale
                image = image.convert("L")

                # Save the greyscale image
                with tempfile.NamedTemporaryFile(suffix=".bmp", delete=False) as temp:
                    image.save(temp, "BMP")
                    temp.flush()
                    temp.seek(0)
                    binary_content_greyscale = temp.read()

                # Save path to temporary file to delete it later
                greyscale_temp_path = temp.name

                # Convert the image to dithered black and white
                image = image.convert("1")

                # Save the dithered image
                with tempfile.NamedTemporaryFile(suffix=".bmp", delete=False) as temp:
                    image.save(temp, "BMP")
                    temp.flush()
                    temp.seek(0)
                    binary_content_dithered = temp.read()

                # Save path to temporary file to delete it later
                dithered_temp_path = temp.name

                # Extract the original file path
                original_path = os.path.dirname(item.file_name)

                # Get the file name without the extension
                file_name_without_ext = os.path.splitext(os.path.basename(item.file_name))[0]

                # Combine the original path with the new file name and extension
                new_file_name_greyscale = os.path.join(
                    original_path, f"{file_name_without_ext}-greyscale.bmp"
                )
                new_file_name_dithered = os.path.join(
                    original_path, f"{file_name_without_ext}-dithered.bmp"
                )

                # Store new image file paths in dictionary
                image_renames[item.file_name] = {
                    "greyscale": new_file_name_greyscale,
                    "dithered": new_file_name_dithered,
                    "width": new_width,
                    "height": new_height,
                }

                # Create new epub items for both images and add them to the book
                if item.get_type() == ebooklib.ITEM_COVER:
                    uid_greyscale = "cover-image"
                elif item.get_type() == ebooklib.ITEM_IMAGE:
                    uid_greyscale = f"{item.id}-greyscale"
                uid_dithered = f"{item.id}-dithered"

                new_item_greyscale = epub.EpubImage(
                    uid=uid_greyscale,
                    file_name=new_file_name_greyscale,
                    media_type="image/bmp",
                    content=binary_content_greyscale,
                )
                sanitized_book_items.append(new_item_greyscale)

                new_item_dithered = epub.EpubImage(
                    uid=uid_dithered,
                    file_name=new_file_name_dithered,
                    media_type="image/bmp",
                    content=binary_content_dithered,
                )
                sanitized_book_items.append(new_item_dithered)

                # Delete temporary files
                os.unlink(greyscale_temp_path)
                os.unlink(dithered_temp_path)

    return sanitized_book_items, image_renames

def sanitize_document(book, image_renames):
    sanitized_book_items = []

    # Process all items in the epub, removing unused elements and sanitizing the HTML
    for item in book.get_items():
        if item.get_type() == ebooklib.ITEM_DOCUMENT:
            text = item.get_content().decode("utf-8")
            soup = BeautifulSoup(text, "html.parser")

            # Convert SVG with <image> to <img> format
            for svg in soup.find_all("svg"):
                image = svg.find("image")
                if image:
                    # Create a new <img> tag with the correct src
                    img_tag = soup.new_tag("img")
                    img_tag["src"] = image.get("xlink:href")
                    img_tag["alt"] = image.get("alt", "")
                    img_tag["width"] = image.get("width")
                    img_tag["height"] = image.get("height")
                    svg.replace_with(img_tag)

            # Find all images and add the alt text below the image tag
            for img in soup.find_all("img"):
                alt_text = img.get("alt", "").strip()
                if not alt_text:
                    alt_text = img.get("title", "")

                # Replace the image with <picture> tag containing greyscale and dithered images
                old_src = img["src"]

                # Normalize the paths
                base_path = os.path.dirname(item.file_name)
                normalized_old_src = os.path.normpath(os.path.join(base_path, old_src))
                image_rename = image_renames.get(normalized_old_src, {})

                if image_rename.get("greyscale") and image_rename.get("dithered"):
                    relative_path_greyscale = os.path.relpath(image_rename["greyscale"], base_path)
                    relative_path_dithered = os.path.relpath(image_rename["dithered"], base_path)

                    picture = soup.new_tag("picture")

                    # Source for greyscale
                    source_greyscale = soup.new_tag("source")
                    source_greyscale["srcset"] = relative_path_greyscale
                    source_greyscale["class"] = "greyscale"
                    source_greyscale["type"] = "image/bmp"
                    if alt_text:
                        source_greyscale["alt"] = alt_text
                    source_greyscale["width"] = image_rename["width"]
                    source_greyscale["height"] = image_rename["height"]
                    picture.append(source_greyscale)

                    # Source for dithered
                    source_dithered = soup.new_tag("source")
                    source_dithered["srcset"] = relative_path_dithered
                    source_dithered["class"] = "dithered"
                    source_dithered["type"] = "image/bmp"
                    if alt_text:
                        source_dithered["alt"] = alt_text
                    source_dithered["width"] = image_rename["width"]
                    source_dithered["height"] = image_rename["height"]
                    picture.append(source_dithered)

                    # Fallback image (greyscale)
                    fallback_img = soup.new_tag("img")
                    fallback_img["src"] = relative_path_greyscale
                    if alt_text:
                        fallback_img["alt"] = alt_text
                    fallback_img["width"] = image_rename["width"]
                    fallback_img["height"] = image_rename["height"]
                    picture.append(fallback_img)

                    img.replace_with(picture)

            # Remove elements with class 'hidden'
            for hidden_element in soup.find_all(class_="hidden"):
                hidden_element.decompose()

            # Turn soup back into html
            text = str(soup)
            text = replace_ligatures(text)
            item.set_content(text.encode("utf-8"))

            # Update the item's content with the sanitized text
            sanitized_book_items.append(item)
        elif item.get_type() == ebooklib.ITEM_NAVIGATION:
            # sanitized_book_items.append(item)
            # Nav is reconstructed in regenerate_toc()
            pass
        elif (item.get_type() in [ebooklib.ITEM_FONT, ebooklib.ITEM_UNKNOWN]) and (
            item.get_name().endswith(".ibmf")
        ):
            sanitized_book_items.append(item)
        elif item.get_type() in [
            ebooklib.ITEM_UNKNOWN,
            ebooklib.ITEM_IMAGE,
            ebooklib.ITEM_STYLE,
            ebooklib.ITEM_SCRIPT,
            # ebooklib.ITEM_NAVIGATION,
            ebooklib.ITEM_VECTOR,
            ebooklib.ITEM_FONT,
            ebooklib.ITEM_VIDEO,
            ebooklib.ITEM_AUDIO,
            # ebooklib.ITEM_DOCUMENT,
            ebooklib.ITEM_COVER,
        ]:
            pass
        else:
            pass

    return sanitized_book_items

def update_cover_and_toc_properties(book):
    # Check for cover image and ToC and set properties accordingly
    cover_exists = False
    nav_exists = False

    for item in book.items:
        if not cover_exists and item.get_type() == ebooklib.ITEM_COVER:
            # Set properties attribute to 'cover-image'
            item.properties = ["cover-image"]
            cover_exists = item.get_id()
    for item in book.items:
        # if both are found, no need to keep searching
        if cover_exists and nav_exists:
            break

        # Check for "cover" in the id
        if not cover_exists and item.get_type() == ebooklib.ITEM_IMAGE and "cover" in item.id.lower():
            item.properties = ["cover-image"]
            cover_exists = item.get_id()

    if cover_exists:
        # Ensure cover is set in metadata to the uid of the cover only once
        book.set_unique_metadata("OPF", "cover", "", {"name": "cover", "content": cover_exists})

def replace_ligatures(text):
    ligatures = {
        "ﬁ": "fi",
        "ﬂ": "fl",
        "ĳ": "ij",
        "œ": "oe",
        "ﬀ": "ff",
        "ﬃ": "ffi",
        "ﬄ": "ffl",
    }
    for ligature, replacement in ligatures.items():
        text = text.replace(ligature, replacement)
    return text


def extract_metadata(epub_path):
    book = epub.read_epub(epub_path)
    title = book.get_metadata('DC', 'title')[0][0] if book.get_metadata('DC', 'title') else "Unknown Title"
    author = book.get_metadata('DC', 'creator')[0][0] if book.get_metadata('DC', 'creator') else "Unknown Author"
    return title, author


# create the json metadata necessary for the readables.json
# file
def create_json_from_epub(epub_path, json_path, file_size, file_hash):
    book_uuid = str(uuid.uuid4())
    author_uuid = str(uuid.uuid4())
    epub_uuid = str(uuid.uuid4())
    epub_original_uuid = str(uuid.uuid4())
    epub_txt_uuid = str(uuid.uuid4())
    epub_utf8_txt_uuid = str(uuid.uuid4())
    
    now = datetime.now().isoformat()
    
    title, author = extract_metadata(epub_path)
    
    json_data = {
        "uuid": book_uuid,
        "title": title,
        "date_created": now,
        "date_modified": now,
        "date_published": "null",
        "readable_type": "book",
        "authors": [
            {
                "uuid": author_uuid,
                "name": author,
                "description": "null"
            }
        ],
        "files": [
            {
                "uuid": epub_uuid,
                "name": f"{book_uuid}.epub",
                "size": file_size,
                "filetype": "epub",
                "sha_hash": file_hash,
                "readable_type": "book"
            }
        ],
        "toc": [],
        "processed_by": "desktop_app v1.0",
        "local": True
    }
    
    with open(json_path, 'w') as json_file:
        json.dump(json_data, json_file, indent=4)

    return book_uuid


def main(input_epub, output_epub):
    # Read the input EPUB file
    try:
        book = epub.read_epub(input_epub)
    except (KeyError, IndexError, AttributeError, epub.EpubException) as e:
        print(f"Could not read epub {input_epub}: {e}")
        return 

    parse_table_of_contents(book)

    # Process and sanitize the EPUB content
    process_and_sanitize_epub_content(book)

    regenerate_toc(book)

    # Write the processed EPUB to the output file
    epub.write_epub(output_epub, book)

    print(f"Processed EPUB saved to {output_epub}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Process and sanitize an EPUB file.")
    parser.add_argument("input_epub", help="The path to the input EPUB file to be processed.")
    parser.add_argument("output_epub", help="The path to save the processed EPUB file.")
    args = parser.parse_args()

    main(args.input_epub, args.output_epub)