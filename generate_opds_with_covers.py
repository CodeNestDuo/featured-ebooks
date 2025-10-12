import os
import io
from urllib.parse import quote
from datetime import datetime, timezone
from ebooklib import epub
from ebooklib import ITEM_IMAGE
from PIL import Image

# --- Configuration ---
epub_folder = "./ebooks"
images_folder = "./images"
base_url = "https://codenestduo.github.io/featured-ebooks/"
# Alternative for guaranteed file access (if GitHub Pages fails):
# base_url = "https://raw.githubusercontent.com/codenestduo/featured-ebooks/main/"

output_file = "catalog.xml"
use_raw_github_links = False  # <-- set True if Pages 404 persists

# --- Ensure folders ---
os.makedirs(images_folder, exist_ok=True)

# --- Auto-create .nojekyll ---
if not os.path.exists(".nojekyll"):
    with open(".nojekyll", "w") as f:
        pass
    print("✅ Created .nojekyll to disable Jekyll filtering")

def sanitize_filename(filename: str) -> str:
    """Replace spaces with hyphens for GitHub Pages friendliness."""
    name, ext = os.path.splitext(filename)
    safe_name = name.replace(" ", "-")
    return safe_name + ext

def extract_cover_image(epub_path, save_folder):
    """Extract cover image from EPUB and save it as JPEG/PNG."""
    try:
        book = epub.read_epub(epub_path)
    except Exception as e:
        print(f"⚠️ Failed to open EPUB {epub_path}: {e}")
        return None

    cover_item = None

    # Try to find cover by id/name
    for item in book.get_items():
        if item.get_type() == ITEM_IMAGE and (
            "cover" in item.get_name().lower() or "cover" in item.id.lower()
        ):
            cover_item = item
            break

    # Fallback: metadata cover id
    if not cover_item:
        cover_meta = book.get_metadata("http://www.idpf.org/2007/opf", "cover")
        if cover_meta:
            cover_id = cover_meta[0][1].get("id", None)
            if cover_id:
                for item in book.get_items():
                    if item.id == cover_id:
                        cover_item = item
                        break

    if not cover_item:
        print(f"❌ No cover found for {epub_path}")
        return None

    ext = os.path.splitext(cover_item.file_name)[1].lower()
    if ext not in [".jpg", ".jpeg", ".png"]:
        ext = ".jpg"

    cover_filename = sanitize_filename(os.path.splitext(os.path.basename(epub_path))[0]) + ext
    cover_path = os.path.join(save_folder, cover_filename)

    try:
        image = Image.open(io.BytesIO(cover_item.get_content()))
        if ext in [".jpg", ".jpeg"]:
            image = image.convert("RGB")
            image.save(cover_path, "JPEG")
        else:
            image.save(cover_path)
    except Exception as e:
        print(f"⚠️ Failed to save cover for {epub_path}: {e}")
        return None

    return cover_filename

def generate_opds_entry(title, epub_url, cover_url=None):
    updated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    cover_link = ""
    if cover_url:
        img_type = "image/jpeg" if cover_url.lower().endswith((".jpg", ".jpeg")) else "image/png"
        cover_link = f'    <link href="{cover_url}" rel="http://opds-spec.org/image" type="{img_type}"/>\n'

    entry = f"""  <entry>
    <title>{title}</title>
    <id>{epub_url}</id>
    <updated>{updated}</updated>
    <link href="{epub_url}" type="application/epub+zip" rel="http://opds-spec.org/acquisition"/>
    <link href="{epub_url}" type="application/epub+zip" rel="http://opds-spec.org/acquisition/open-access"/>
{cover_link}  </entry>
"""
    return entry

def generate_opds_feed(epub_folder, images_folder, base_url):
    entries = []

    for file in sorted(os.listdir(epub_folder)):
        if not file.lower().endswith(".epub"):
            continue
        epub_path = os.path.join(epub_folder, file)

        # Use slug-friendly filename for URLs
        safe_file = sanitize_filename(file)
        if safe_file != file:
            os.rename(epub_path, os.path.join(epub_folder, safe_file))
            epub_path = os.path.join(epub_folder, safe_file)
            file = safe_file

        cover_filename = extract_cover_image(epub_path, images_folder)
        title = os.path.splitext(file)[0].replace("-", " ")

        if use_raw_github_links:
            epub_url = f"https://raw.githubusercontent.com/codenestduo/featured-ebooks/main/ebooks/{quote(file)}"
            cover_url = (
                f"https://raw.githubusercontent.com/codenestduo/featured-ebooks/main/images/{quote(cover_filename)}"
                if cover_filename else None
            )
        else:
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

    print(f"✅ OPDS catalog generated: {output_file}")
    print(f"📘 Cover images saved in: {images_folder}")
    print("🌐 Base URL:", base_url)
    print("💡 Tip: If URLs 404 on GitHub Pages, set use_raw_github_links=True above.")
