import os
from urllib.parse import quote
from datetime import datetime, timezone
from ebooklib import epub
from ebooklib import ITEM_IMAGE
from PIL import Image
import io

# --- Configuration ---
epub_folder = "./ebooks"
images_folder = "./images"
base_url = "https://codenestduo.github.io/featured-ebooks/"
output_file = "catalog.xml"

os.makedirs(images_folder, exist_ok=True)

def extract_cover_image(epub_path, save_folder):
    book = epub.read_epub(epub_path)

    cover_item = None
    # Try to find cover image by common naming/id
    for item in book.get_items():
        if item.get_type() == ITEM_IMAGE:
            if 'cover' in item.get_name().lower() or 'cover' in item.id.lower():
                cover_item = item
                break

    # Fallback: check metadata for cover id
    if not cover_item:
        cover_meta = book.get_metadata('http://www.idpf.org/2007/opf', 'cover')
        if cover_meta:
            cover_id = cover_meta[0][1].get('id', None)
            if cover_id:
                for item in book.get_items():
                    if item.id == cover_id:
                        cover_item = item
                        break

    if not cover_item:
        return None  # No cover found

    ext = os.path.splitext(cover_item.file_name)[1].lower()
    if ext not in ['.jpg', '.jpeg', '.png']:
        ext = '.jpg'  # default extension

    cover_filename = os.path.splitext(os.path.basename(epub_path))[0] + ext
    cover_path = os.path.join(save_folder, cover_filename)

    # Convert/save image properly
    image = Image.open(io.BytesIO(cover_item.get_content()))
    if ext in ['.jpg', '.jpeg']:
        image = image.convert("RGB")  # JPG doesn't support transparency
        image.save(cover_path, "JPEG")
    else:
        image.save(cover_path)

    return cover_filename

def generate_opds_entry(title, epub_url, cover_url=None):
    updated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    cover_link = ''
    if cover_url:
        img_type = "image/jpeg" if cover_url.lower().endswith(('.jpg', '.jpeg')) else "image/png"
        cover_link = f'<link href="{cover_url}" rel="http://opds-spec.org/image" type="{img_type}"/>'

    entry = f"""  <entry>
    <title>{title}</title>
    <id>{epub_url}</id>
    <updated>{updated}</updated>
    <!-- Link to open/read -->
    <link href="{epub_url}" type="application/epub+zip" rel="http://opds-spec.org/acquisition"/>
    <!-- Direct download link -->
    <link href="{epub_url}" type="application/epub+zip" rel="http://opds-spec.org/acquisition/open-access"/>
    {cover_link}
  </entry>
"""
    return entry

def generate_opds_feed(epub_folder, images_folder, base_url):
    entries = []
    for file in sorted(os.listdir(epub_folder)):
        if file.lower().endswith(".epub"):
            epub_path = os.path.join(epub_folder, file)
            cover_filename = extract_cover_image(epub_path, images_folder)
            title = os.path.splitext(file)[0]
            epub_url = base_url + "ebooks/" + quote(file)
            cover_url = base_url + "images/" + quote(cover_filename) if cover_filename else None
            entries.append(generate_opds_entry(title, epub_url, cover_url))

    updated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    feed = f"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"
      xmlns:opds="http://opds-spec.org/2010/catalog">
  <id>{base_url}</id>
  <title>CodeNestDuo Featured Ebooks</title>
  <updated>{updated}</updated>
  <author>
    <name>CodeNestDuo</name>
  </author>
{''.join(entries)}</feed>
"""
    return feed

# --- Run the generator ---
if __name__ == "__main__":
    xml_feed = generate_opds_feed(epub_folder, images_folder, base_url)
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(xml_feed)
    print(f"OPDS catalog generated: {output_file}")
    print(f"Cover images saved in: {images_folder}")
