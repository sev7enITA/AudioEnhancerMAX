"""Turn a local document into an editable manuscript without rendering its markup."""

from html.parser import HTMLParser
from io import BytesIO
import json
from pathlib import PurePosixPath
import posixpath
import re
import subprocess
import sys
import textwrap
import unicodedata
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as XML
from zipfile import BadZipFile, ZipFile

MAX_BYTES = 16 * 1024**2
MAX_CHARS = 160_000
MAX_SECTIONS = 100


def _xml(archive: ZipFile, name: str):
    info = archive.getinfo(name)
    if info.file_size > 1024**2:
        raise ValueError("An EPUB XML document exceeds the import limit.")
    data = archive.read(info).decode("utf-8-sig")
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", data, re.IGNORECASE):
        raise ValueError("EPUB package XML must not declare external types or entities.")
    return XML.fromstring(data)


def _member(base: str, link: str) -> str:
    href = urlsplit(link)
    path = unquote(href.path)
    if href.scheme or href.netloc or not path or path.startswith("/") or "\\" in path:
        raise ValueError("An EPUB chapter must refer to a local archive member.")
    name = posixpath.normpath(posixpath.join(posixpath.dirname(base), path))
    if name == ".." or name.startswith("../"):
        raise ValueError("An EPUB chapter points outside the archive.")
    return name


class ChapterText(HTMLParser):
    blocks = {"p", "div", "section", "article", "li", "blockquote", "br", "h1", "h2", "h3", "h4", "h5", "h6", "td"}
    ignored = {"head", "script", "style", "nav", "svg", "math"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skipped: list[str] = []
        self.heading_parts: list[str] = []
        self.heading = ""
        self.heading_tag = ""

    def handle_starttag(self, tag, attrs):
        tag = tag.split(":")[-1]
        if tag in self.ignored:
            self.skipped.append(tag)
        if not self.skipped and tag in {"h1", "h2", "h3"} and not self.heading:
            self.heading_tag = tag
            self.heading_parts.clear()
        if not self.skipped and tag in self.blocks:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        tag = tag.split(":")[-1]
        if self.skipped and tag == self.skipped[-1]:
            self.skipped.pop()
        if not self.skipped and self.heading_tag == tag:
            self.heading = "".join(self.heading_parts).strip()[:120]
            self.heading_tag = ""
        if not self.skipped and tag in self.blocks:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skipped:
            normalized = re.sub(r"\s+", " ", data)
            self.parts.append(normalized)
            if self.heading_tag:
                self.heading_parts.append(normalized)


def _epub(data: bytes) -> tuple[str, list[tuple[str, str]], list[int]]:
    with ZipFile(BytesIO(data)) as archive:
        members = archive.infolist()
        if len(members) > 4000 or len({item.filename for item in members}) != len(members):
            raise ValueError("The EPUB has too many members or duplicate paths.")
        container = _xml(archive, "META-INF/container.xml")
        package = _member("", next(container.iterfind(".//{*}rootfile")).attrib["full-path"])
        opf = _xml(archive, package)
        title = opf.findtext(".//{*}metadata/{*}title", default="").strip()
        manifest = {item.attrib["id"]: item.attrib for item in opf.iterfind("./{*}manifest/{*}item")}
        spine = [item.attrib["idref"] for item in opf.iterfind("./{*}spine/{*}itemref")
                 if item.get("linear") != "no"]
        if not 1 <= len(spine) <= MAX_SECTIONS:
            raise ValueError("Import an EPUB with 1–100 reading sections.")
        chapters = []
        skipped = []
        total = 0
        for number, identity in enumerate(spine, 1):
            item = manifest[identity]
            if item.get("media-type") not in {"application/xhtml+xml", "text/html"}:
                raise ValueError(f"EPUB reading section {number} is not an HTML text chapter.")
            info = archive.getinfo(_member(package, item["href"]))
            total += info.file_size
            if info.file_size > 2 * 1024**2 or total > MAX_BYTES:
                raise ValueError("The EPUB reading sections exceed the expanded import limit.")
            parser = ChapterText()
            parser.feed(archive.read(info).decode("utf-8-sig"))
            parser.close()
            lines = [line.strip() for line in "".join(parser.parts).splitlines() if line.strip()]
            if lines:
                chapters.append((parser.heading or f"Section {number}", "\n".join(lines)))
            else:
                skipped.append(number)
        return title, chapters, skipped


def _pdf_text(data: bytes) -> tuple[str, list[tuple[str, str]], list[int]]:
    try:
        from Foundation import NSData
        from Quartz import PDFDocument
    except ImportError as error:
        raise ValueError("PDF import requires macOS PDFKit.") from error
    document = PDFDocument.alloc().initWithData_(NSData.dataWithBytes_length_(data, len(data)))
    if document is None or document.isLocked():
        raise ValueError("Choose a readable, unlocked PDF.")
    count = document.pageCount()
    if not 1 <= count <= MAX_SECTIONS:
        raise ValueError("Import a PDF with 1–100 pages.")
    chapters, skipped = [], []
    length = 0
    for number in range(1, count + 1):
        page = document.pageAtIndex_(number - 1)
        extracted = str(page.string() or "").strip() if page is not None else ""
        length += len(extracted)
        if length > MAX_CHARS:
            raise ValueError("Import a PDF with at most 160,000 characters of text.")
        if extracted:
            chapters.append((f"Page {number}", extracted))
        else:
            skipped.append(number)
    metadata = document.documentAttributes() or {}
    return str(metadata.get("Title") or ""), chapters, skipped


def pdf_worker() -> int:
    data = sys.stdin.buffer.read(MAX_BYTES + 1)
    try:
        if not data or len(data) > MAX_BYTES:
            raise ValueError("Choose a non-empty PDF up to 16 MB.")
        answer = {"document": _pdf_text(data)}
    except (ValueError, RuntimeError) as error:
        answer = {"error": str(error)}
    print(json.dumps(answer, ensure_ascii=False))
    return 0


def _pdf(data: bytes):
    command = [sys.executable, "--manuscript-pdf"] if getattr(sys, "frozen", False) else [
        sys.executable, "-m", "app.services.manuscript_import"]
    if sys.platform == "darwin":
        command = ["/usr/bin/sandbox-exec", "-p", "(version 1) (allow default) (deny network*)", *command]
    try:
        result = subprocess.run(command, input=data, capture_output=True, timeout=30, check=True)
        answer = json.loads(result.stdout)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        raise ValueError("PDF extraction stopped before completion. Try a smaller, readable PDF.") from error
    if "error" in answer:
        raise ValueError(answer["error"])
    return answer["document"]


def preview(filename: str, data: bytes) -> dict:
    path = PurePosixPath(filename)
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Choose a non-empty PDF or EPUB up to 16 MB.")
    extractor = {".epub": _epub, ".pdf": _pdf}.get(path.suffix.lower())
    if extractor is None:
        raise ValueError("Choose a PDF or EPUB manuscript.")
    try:
        title, chapters, skipped = extractor(data)
    except (BadZipFile, KeyError, XML.ParseError, UnicodeError, StopIteration, RuntimeError) as error:
        raise ValueError("Could not read the document's text structure. Check the source file.") from error
    if not chapters:
        raise ValueError("No selectable text was found. Use an EPUB with text or a PDF with a text layer.")
    script = []
    turns = 0
    for heading, content in chapters:
        heading = unicodedata.normalize("NFC", heading)
        content = unicodedata.normalize("NFC", content).replace("\u00ad", "")
        script.append(f"# {heading}")
        for paragraph in content.splitlines():
            if paragraph.strip():
                lines = textwrap.wrap(paragraph, width=1500, break_long_words=False, break_on_hyphens=False)
                if any(len(line) > 2000 for line in lines):
                    raise ValueError("The document contains a word longer than the narration limit.")
                script.extend(f"\\{line}" if line.startswith(("# ", "## ", "[voice:")) else line for line in lines)
                turns += len(lines)
        script.append("")
    text = "\n".join(script).strip()
    if len(text) > MAX_CHARS or turns > 800:
        raise ValueError("The extracted manuscript exceeds the narration limit of 160,000 characters or 800 paragraphs.")
    return {"title": (title.strip() or path.stem)[:100], "script": text,
            "sections": len(chapters), "empty_sections": skipped}


if __name__ == "__main__":
    raise SystemExit(pdf_worker())
