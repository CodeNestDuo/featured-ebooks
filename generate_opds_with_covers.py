import os
import re
import json
import zipfile
import html
from io import BytesIO
from xml.dom import minidom
from datetime import datetime, timezone
from urllib.parse import quote, unquote
from PIL import Image
from ebooklib import epub

# --- CONFIG ---
ebooks_folder = "./ebooks"
images_folder = "./images"
base_url = "https://codenestduo.github.io/featured-ebooks/"
output_file = "catalog.xml"
metadata_override_file = "metadata.json"  # Optional overrides for source_url, download_url, etc.
use_raw_github_links = True

SUPPORTED_FORMATS = {
    ".epub": "application/epub+zip",
    ".pdf": "application/pdf",
    ".cbz": "application/vnd.comicbook+zip",
    ".cbr": "application/vnd.comicbook-rar",
    ".txt": "text/plain",
}

# --- Setup ---
os.makedirs(images_folder, exist_ok=True)
if not os.path.exists(".nojekyll"):
    open(".nojekyll", "w").close()

# --- Optional metadata.json loader ---
# Example metadata.json:
# {
#   "Author/book-slug.pdf": {
#     "title": "Custom Title",
#     "author": "Custom Author",
#     "source_url": "https://example.com/book-page",
#     "download_url": "https://example.com/direct-download.pdf",
#     "summary": "Custom description"
#   }
# }
def load_metadata_overrides():
    if os.path.exists(metadata_override_file):
        try:
            with open(metadata_override_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"⚠️ Failed to parse {metadata_override_file}: {e}")
    return {}

# --- Utility functions ---
def sanitize_filename(filename):
    name, ext = os.path.splitext(filename)
    return name.replace(" ", "-") + ext

def safe_text(v, default="Unknown"):
    if not v:
        return default
    try:
        if isinstance(v, list) and v:
            v = v[0]
        if isinstance(v, tuple):
            v = v[0]
        if isinstance(v, str):
            return v.strip() or default
    except Exception:
        pass
    return default

def humanize_slug(slug):
    return slug.replace("-", " ").strip().title()

def parse_filename_fallback(path):
    """Infers (title, author) from 'author-slug_book-title.ext'."""
    base = os.path.splitext(os.path.basename(path))[0]
    if "_" in base:
        author_part, title_part = base.split("_", 1)
        return humanize_slug(title_part), humanize_slug(author_part)
    return humanize_slug(base), "Unknown"

# --- Metadata extraction ---
def extract_metadata(path, ext):
    if ext == ".epub":
        try:
            book = epub.read_epub(path)
            title = safe_text(book.get_metadata("DC", "title"), os.path.basename(path))
            author = safe_text(book.get_metadata("DC", "creator"), "Unknown")

            subjects = []
            for s in book.get_metadata("DC", "subject"):
                if not s:
                    continue
                val = s[0] if isinstance(s, (list, tuple)) else s
                if isinstance(val, str) and val.strip():
                    subjects.append(val.strip())

            desc = book.get_metadata("DC", "description")
            if desc and desc[0] and desc[0][0] and isinstance(desc[0][0], str) and desc[0][0].strip():
                summary = html.escape(desc[0][0].strip())
            else:
                summary = f"An EPUB edition of {html.escape(title)} by {html.escape(author)}."

            return title, author, subjects, summary
        except Exception as e:
            print(f"⚠️ EPUB metadata fail {path}: {e}")

    # Fallback for PDF, CBZ, CBR, TXT (or failed EPUB)
    title, author = parse_filename_fallback(path)
    fmt_label = ext.lstrip(".").upper()
    summary = f"A {fmt_label} edition of {html.escape(title)} by {html.escape(author)}."
    return title, author, [], summary

# --- Embedded epub-thumbnailer logic ---
img_ext_regex = re.compile(r'^.*\.(jpg|jpeg|png)$', re.I)
cover_regex = re.compile(r'.*cover.*\.(jpg|jpeg|png)', re.I)

def _get_rootfile_root(epubzip):
    c = epubzip.open("META-INF/container.xml")
    root = minidom.parseString(c.read())
    elem = root.getElementsByTagName("rootfile")[0]
    rpath = elem.getAttribute("full-path")
    rfile = epubzip.open(rpath)
    return rpath, minidom.parseString(rfile.read())

def get_cover_from_manifest(epubzip):
    rpath, root = _get_rootfile_root(epubzip)
    cover_id = None
    for meta in root.getElementsByTagName("meta"):
        if meta.getAttribute("name") == "cover":
            cover_id = meta.getAttribute("content")
            break
    manifest = root.getElementsByTagName("manifest")[0]
    for item in manifest.getElementsByTagName("item"):
        iid = item.getAttribute("id")
        props = item.getAttribute("properties")
        href = item.getAttribute("href")
        if not href:
            continue
        if (iid == cover_id or "cover" in iid or "cover" in props) and img_ext_regex.match(href):
            return os.path.join(os.path.dirname(rpath), unquote(href))
    return None

def get_cover_by_guide(epubzip):
    rpath, root = _get_rootfile_root(epubzip)
    for ref in root.getElementsByTagName("reference"):
        if ref.getAttribute("type") == "cover":
            href = ref.getAttribute("href")
            cfpath = os.path.join(os.path.dirname(rpath), unquote(href))
            cover_file = epubzip.open(cfpath)
            dom = minidom.parseString(cover_file.read())
            imgs = dom.getElementsByTagName("img")
            if imgs:
                src = imgs[0].getAttribute("src")
                return os.path.join(os.path.dirname(cfpath), unquote(src))
    return None

def get_cover_by_filename(epubzip):
    imgs = []
    for f in epubzip.filelist:
        if cover_regex.match(f.filename):
            return f.filename
        if img_ext_regex.match(f.filename):
            imgs.append(f)
    return max(imgs, key=lambda x: x.file_size).filename if imgs else None

def _save_thumbnail(raw_bytes, dest):
    im = Image.open(BytesIO(raw_bytes))
    if im.mode in ("RGBA", "LA", "P", "CMYK"):
        im = im.convert("RGB")
    im.thumbnail((512, 512), Image.LANCZOS)
    im.save(dest, "JPEG")

def extract_cover_from_epub(epub_path, dest):
    try:
        with open(epub_path, "rb") as f:
            zf = zipfile.ZipFile(BytesIO(f.read()), "r")
        for strat in (get_cover_from_manifest, get_cover_by_guide, get_cover_by_filename):
            try:
                rel = strat(zf)
                if rel:
                    _save_thumbnail(zf.read(unquote(rel)), dest)
                    return True
            except Exception as ex:
                print(f"⚠️ {strat.__name__} failed for {epub_path}: {ex}")
    except Exception as e:
        print(f"⚠️ Cannot read EPUB {epub_path}: {e}")
    return False

def extract_cover_from_cbz(cbz_path, dest):
    """Uses the first sorted image inside a CBZ archive as its cover."""
    try:
        with zipfile.ZipFile(cbz_path, "r") as zf:
            imgs = sorted(
                f.filename for f in zf.filelist
                if img_ext_regex.match(f.filename) and "__MACOSX" not in f.filename
            )
            if imgs:
                _save_thumbnail(zf.read(imgs[0]), dest)
                return True
    except Exception as e:
        print(f"⚠️ Cannot extract CBZ cover {cbz_path}: {e}")
    return False

def extract_cover_from_pdf(pdf_path, dest):
    """Renders the first page of a PDF as a JPEG thumbnail."""
    try:
        import fitz  # pymupdf
        doc = fitz.open(pdf_path)
        if len(doc) == 0:
            return False
        page = doc[0]
        pix = page.get_pixmap(dpi=150)
        _save_thumbnail(pix.tobytes("png"), dest)
        doc.close()
        return True
    except Exception as e:
        print(f"⚠️ Cannot extract PDF cover {pdf_path}: {e}")
    return False

def _create_flop_image(path):
    img = Image.new("RGB", (512, 768), color=(230, 230, 230))
    img.save(path, "JPEG")

def extract_cover_image(file_path, ext, images_folder):
    base = os.path.splitext(os.path.basename(file_path))[0]
    cover_name = sanitize_filename(base) + ".jpg"
    cover_path = os.path.join(images_folder, cover_name)
    flop_path = os.path.join(images_folder, sanitize_filename(base) + "(flop).jpg")

    if os.path.exists(cover_path):
        print(f"🟢 Custom cover for {file_path}, skipping extraction")
        return cover_name, False

    if ext == ".epub" and extract_cover_from_epub(file_path, cover_path):
        print(f"✅ Extracted EPUB cover for {file_path}")
        return cover_name, False

    if ext == ".cbz" and extract_cover_from_cbz(file_path, cover_path):
        print(f"✅ Extracted CBZ cover for {file_path}")
        return cover_name, False

    if ext == ".pdf" and extract_cover_from_pdf(file_path, cover_path):
        print(f"✅ Extracted PDF cover for {file_path}")
        return cover_name, False

    _create_flop_image(flop_path)
    print(f"⚠️ No cover extracted ({ext}), created flop {flop_path}")
    return cover_name, True

# --- OPDS Entry ---
def generate_opds_entry(title, author, cats, summary, download_url, mime_type, cover_url, source_url=None):
    upd = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cat_xml = "".join(f'    <category term="{c.lower().replace(" ","-")}" label="{html.escape(c)}"/>\n' for c in cats)

    links = [
        f'    <link href="{download_url}" type="{mime_type}" rel="http://opds-spec.org/acquisition/open-access"/>',
        f'    <link href="{cover_url}" rel="http://opds-spec.org/image" type="image/jpeg"/>',
    ]
    if source_url:
        links.append(f'    <link href="{html.escape(source_url)}" rel="alternate" type="text/html" title="Source"/>')

    return f"""  <entry>
    <title>{html.escape(title)}</title>
    <author><name>{html.escape(author)}</name></author>
{cat_xml.strip()}
    <id>{download_url}</id>
    <updated>{upd}</updated>
    <summary>{summary}</summary>
{chr(10).join(links)}
  </entry>
"""

# --- Feed builder ---
def generate_opds_feed(ebooks_folder, images_folder, base_url):
    overrides = load_metadata_overrides()
    entries = []
    all_files = []
    flops = []
    covers = []
    counts_by_ext = {}

    for root, _, files in os.walk(ebooks_folder):
        for file in sorted(files):
            ext = os.path.splitext(file)[1].lower()
            if ext not in SUPPORTED_FORMATS:
                continue

            file_path = os.path.join(root, file)
            safe_file = sanitize_filename(file)
            if safe_file != file:
                os.rename(file_path, os.path.join(root, safe_file))
                file_path = os.path.join(root, safe_file)
                file = safe_file

            rel = os.path.relpath(file_path, ebooks_folder).replace("\\", "/")
            category = os.path.dirname(rel).split("/")[-1] if "/" in rel else None
            all_files.append(rel)
            counts_by_ext[ext] = counts_by_ext.get(ext, 0) + 1

            meta_override = overrides.get(rel, {})
            title, author, subjects, summary = extract_metadata(file_path, ext)
            title = meta_override.get("title", title)
            author = meta_override.get("author", author)
            summary = html.escape(meta_override["summary"]) if "summary" in meta_override else summary

            cats = subjects or []
            if category and category not in cats:
                cats.insert(0, category)

            cover_filename, is_flop = extract_cover_image(file_path, ext, images_folder)
            if is_flop:
                flops.append(cover_filename)
            else:
                covers.append(cover_filename)

            cover_file = quote(cover_filename)
            enc_rel = quote(rel)
            if use_raw_github_links:
                default_dl_url = f"https://raw.githubusercontent.com/codenestduo/featured-ebooks/main/ebooks/{enc_rel}"
                cover_url = f"https://raw.githubusercontent.com/codenestduo/featured-ebooks/main/images/{cover_file}"
                default_src_url = None
            else:
                default_dl_url = base_url + "ebooks/" + enc_rel
                cover_url = base_url + "images/" + cover_file
                default_src_url = None

            download_url = meta_override.get("download_url", default_dl_url)
            source_url = meta_override.get("source_url", default_src_url)
            mime_type = meta_override.get("type", SUPPORTED_FORMATS[ext])

            entries.append(
                generate_opds_entry(
                    title, author, cats, summary,
                    download_url, mime_type, cover_url, source_url
                )
            )

    upd = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    xml_feed = f"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"
      xmlns:opds="http://opds-spec.org/2010/catalog">
  <id>{base_url}</id>
  <title>CodeNestDuo Featured Ebooks</title>
  <updated>{upd}</updated>
  <author><name>CodeNestDuo</name></author>
{''.join(entries)}</feed>
"""

    print("\n====== SUMMARY ======")
    print(f"📚 Total files: {len(all_files)} ({counts_by_ext})")
    print(f"🖼️ Covers extracted/custom: {len(covers)}")
    print(f"⚪ Flops created: {len(flops)}")
    if flops:
        print("\n--- Flops ---")
        for f in flops:
            print(f"  ⚠️ {f}")
    print("=====================\n")

    return xml_feed

# --- Main ---
if __name__ == "__main__":
    xml = generate_opds_feed(ebooks_folder, images_folder, base_url)
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(xml)
    print(f"✅ OPDS catalog generated: {output_file}")
    print(f"📘 Cover images saved in: {images_folder}")