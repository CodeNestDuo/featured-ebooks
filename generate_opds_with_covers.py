import os
import re
import zipfile
import html
from io import BytesIO
from xml.dom import minidom
from datetime import datetime, timezone
from urllib.parse import quote
from PIL import Image
from ebooklib import epub

# --- CONFIG ---
epub_folder = "./ebooks"
images_folder = "./images"
base_url = "https://codenestduo.github.io/featured-ebooks/"
output_file = "catalog.xml"
use_raw_github_links = True
placeholder_cover = "missing_cover.jpg"

# --- Ensure folders ---
os.makedirs(images_folder, exist_ok=True)
if not os.path.exists(".nojekyll"):
    open(".nojekyll", "w").close()

# --- Create placeholder ---
placeholder_path = os.path.join(images_folder, placeholder_cover)
if not os.path.exists(placeholder_path):
    Image.new("RGB", (512, 768), color=(200, 200, 200)).save(placeholder_path, "JPEG")

# --- Helpers ---
def sanitize_filename(filename):
    n, e = os.path.splitext(filename)
    return n.replace(" ", "-") + e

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

# --- Metadata ---
def extract_metadata(path):
    try:
        book = epub.read_epub(path)
    except Exception as e:
        base = os.path.splitext(os.path.basename(path))[0]
        print(f"⚠️ EPUB metadata fail {path}: {e}")
        return base, "Unknown", [], f"An EPUB edition of {base}."
    title = safe_text(book.get_metadata("DC", "title"), os.path.basename(path))
    author = safe_text(book.get_metadata("DC", "creator"), "Unknown")
    subjects = [s[0].strip() for s in book.get_metadata("DC", "subject") if s and s[0].strip()]
    desc = book.get_metadata("DC", "description")
    if desc and desc[0] and desc[0][0].strip():
        summary = html.escape(desc[0][0].strip())
    else:
        summary = f"An EPUB edition of {html.escape(title)} by {html.escape(author)}."
    return title, author, subjects, summary

# --- epub-thumbnailer logic (embedded) ---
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
            return os.path.join(os.path.dirname(rpath), href)
    return None

def get_cover_by_guide(epubzip):
    rpath, root = _get_rootfile_root(epubzip)
    for ref in root.getElementsByTagName("reference"):
        if ref.getAttribute("type") == "cover":
            href = ref.getAttribute("href")
            cfpath = os.path.join(os.path.dirname(rpath), href)
            cover_file = epubzip.open(cfpath)
            dom = minidom.parseString(cover_file.read())
            imgs = dom.getElementsByTagName("img")
            if imgs:
                src = imgs[0].getAttribute("src")
                return os.path.join(os.path.dirname(cfpath), src)
    return None

def get_cover_by_filename(epubzip):
    imgs = []
    for f in epubzip.filelist:
        if cover_regex.match(f.filename):
            return f.filename
        if img_ext_regex.match(f.filename):
            imgs.append(f)
    return max(imgs, key=lambda x: x.file_size).filename if imgs else None

def extract_cover_from_epub(epub_path, dest):
    try:
        with open(epub_path, "rb") as f:
            zf = zipfile.ZipFile(BytesIO(f.read()), "r")
        for strat in (get_cover_from_manifest, get_cover_by_guide, get_cover_by_filename):
            try:
                rel = strat(zf)
                if rel:
                    im = Image.open(BytesIO(zf.read(rel)))
                    if im.mode == "CMYK":
                        im = im.convert("RGB")
                    im.thumbnail((512, 512), Image.LANCZOS)
                    im.save(dest, "JPEG")
                    return True
            except Exception as ex:
                print(f"⚠️ {strat.__name__} failed for {epub_path}: {ex}")
    except Exception as e:
        print(f"⚠️ Cannot read EPUB {epub_path}: {e}")
    return False

# --- Cover extraction wrapper ---
def extract_cover_image(epub_path, images_folder):
    base = os.path.splitext(os.path.basename(epub_path))[0]
    cover_name = sanitize_filename(base) + ".jpg"
    cover_path = os.path.join(images_folder, cover_name)
    flop_path = os.path.join(images_folder, sanitize_filename(base) + "(flop).jpg")

    # 🟢 skip existing cover
    if os.path.exists(cover_path):
        print(f"🟢 Existing/custom cover for {epub_path}, skip")
        return cover_name

    # 🧩 try extract
    if extract_cover_from_epub(epub_path, cover_path):
        print(f"✅ Extracted cover for {epub_path}")
        return cover_name

    # ❌ failed — create placeholder flop
    if not os.path.exists(flop_path):
        img = Image.new("RGB", (512, 768), color=(230, 230, 230))
        img.save(flop_path, "JPEG")
        print(f"⚠️ Flop placeholder created for {epub_path}")
    return cover_name  # use real name in feed

# --- OPDS entry ---
def generate_opds_entry(title, author, cats, summary, epub_url, cover_url):
    upd = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cat_xml = "".join(f'    <category term="{c.lower().replace(" ","-")}" label="{html.escape(c)}"/>\n' for c in cats)
    return f"""  <entry>
    <title>{html.escape(title)}</title>
    <author><name>{html.escape(author)}</name></author>
{cat_xml.strip()}
    <id>{epub_url}</id>
    <updated>{upd}</updated>
    <summary>{summary}</summary>
    <link href="{epub_url}" type="application/epub+zip" rel="http://opds-spec.org/acquisition"/>
    <link href="{epub_url}" type="application/epub+zip" rel="http://opds-spec.org/acquisition/open-access"/>
    <link href="{cover_url}" rel="http://opds-spec.org/image" type="image/jpeg"/>
  </entry>
"""

# --- Feed builder ---
def generate_opds_feed(epub_folder, images_folder, base_url):
    entries=[]
    for root,_,files in os.walk(epub_folder):
        for file in sorted(files):
            if not file.lower().endswith(".epub"): continue
            epub_path=os.path.join(root,file)
            rel=os.path.relpath(epub_path,epub_folder).replace("\\","/")
            category=os.path.dirname(rel).split("/")[-1] if "/" in rel else None

            safe_file=sanitize_filename(file)
            if safe_file!=file:
                os.rename(epub_path,os.path.join(root,safe_file))
                epub_path=os.path.join(root,safe_file)
                file=safe_file

            title,author,subjects,summary=extract_metadata(epub_path)
            cats=subjects or []
            if category and category not in cats:
                cats.insert(0,category)

            cover_filename=extract_cover_image(epub_path,images_folder)
            cover_file=quote(cover_filename)
            enc_rel=quote(rel)
            if use_raw_github_links:
                epub_url=f"https://raw.githubusercontent.com/codenestduo/featured-ebooks/main/ebooks/{enc_rel}"
                cover_url=f"https://raw.githubusercontent.com/codenestduo/featured-ebooks/main/images/{cover_file}"
            else:
                epub_url=base_url+"ebooks/"+enc_rel
                cover_url=base_url+"images/"+cover_file

            entries.append(generate_opds_entry(title,author,cats,summary,epub_url,cover_url))
    upd=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"
      xmlns:opds="http://opds-spec.org/2010/catalog">
  <id>{base_url}</id>
  <title>CodeNestDuo Featured Ebooks</title>
  <updated>{upd}</updated>
  <author><name>CodeNestDuo</name></author>
{''.join(entries)}</feed>
"""

# --- Main ---
if __name__=="__main__":
    xml=generate_opds_feed(epub_folder,images_folder,base_url)
    with open(output_file,"w",encoding="utf-8") as f:f.write(xml)
    print(f"✅ OPDS catalog generated: {output_file}")
    print(f"📘 Cover images saved in: {images_folder}")
