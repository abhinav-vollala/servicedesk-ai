"""Turn uploaded bytes into clean text, page by page.

Uploaded files are untrusted input: they may be corrupt, encrypted, enormous, or not what their
extension claims. Every failure becomes an `ExtractionError` with a message safe to show a user.
"""
import io
import logging
import re
from dataclasses import dataclass

from pypdf import PdfReader
from pypdf.errors import PyPdfError

logger = logging.getLogger("servicedesk.extraction")

MIN_USEFUL_CHARS = 20


class ExtractionError(Exception):
    """The file cannot be turned into usable text. The message is safe to show the uploader."""


@dataclass
class ExtractedPage:
    number: int | None  # 1-based for PDFs; None for plain text (no pages)
    text: str


@dataclass
class ExtractedDocument:
    pages: list[ExtractedPage]
    page_count: int | None


_LIST_ITEM = re.compile(r"^\s*(?:\d{1,3}[.)]|[-*•])\s+")
_HEADING = re.compile(r"^\s*#{1,6}\s+\S")


def clean_page_text(raw: str) -> str:
    """Normalise whitespace and undo the line wrapping that PDFs and fixed-width text files add.

    - Paragraphs (blank-line separated) stay separate.
    - Lines inside a paragraph are joined with a space, except list items and headings, which keep
      their own line so numbered troubleshooting steps stay readable.
    - Words hyphenated across a line break ("trouble-\\nshooting") are re-joined.
    """
    text = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)  # control characters
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    paragraphs = re.split(r"\n\s*\n", text)
    cleaned: list[str] = []
    for paragraph in paragraphs:
        lines = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in paragraph.split("\n")]
        lines = [ln for ln in lines if ln]
        if not lines:
            continue
        out = [lines[0]]
        for line in lines[1:]:
            if _LIST_ITEM.match(line) or _HEADING.match(line) or _HEADING.match(out[-1]):
                out.append(line)  # keep list items / headings on their own line
            else:
                out[-1] = f"{out[-1]} {line}"
        cleaned.append("\n".join(out))
    return "\n\n".join(cleaned).strip()


def extract_txt(data: bytes, max_chars: int) -> ExtractedDocument:
    if b"\x00" in data[:8192]:
        raise ExtractionError("This looks like a binary file, not plain text.")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - cp1252 can fail on a few undefined bytes
        raise ExtractionError("The text file's encoding is not supported. Save it as UTF-8.")
    text = clean_page_text(text)
    if len(text) > max_chars:
        raise ExtractionError("The text file is too large to index.")
    if len(text) < MIN_USEFUL_CHARS:
        raise ExtractionError("The file contains no usable text.")
    return ExtractedDocument(pages=[ExtractedPage(number=None, text=text)], page_count=None)


def extract_pdf(data: bytes, max_pages: int, max_chars: int) -> ExtractedDocument:
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            # Many "protected" PDFs open with an empty password; anything else we must refuse.
            if not reader.decrypt(""):
                raise ExtractionError("This PDF is password-protected. Remove the password and upload again.")
        page_total = len(reader.pages)
        if page_total == 0:
            raise ExtractionError("This PDF has no pages.")
        if page_total > max_pages:
            raise ExtractionError(f"This PDF has {page_total} pages; the limit is {max_pages}.")
        pages: list[ExtractedPage] = []
        total_chars = 0
        for index, page in enumerate(reader.pages, start=1):
            try:
                text = clean_page_text(page.extract_text() or "")
            except Exception:  # one broken page should not sink the whole document
                logger.warning("Could not extract text from PDF page %s", index)
                text = ""
            total_chars += len(text)
            if total_chars > max_chars:
                raise ExtractionError("The PDF contains too much text to index.")
            if text:
                pages.append(ExtractedPage(number=index, text=text))
    except ExtractionError:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, OSError, RecursionError) as exc:
        logger.info("PDF could not be parsed: %s", exc)
        raise ExtractionError("This file could not be read as a PDF. It may be corrupted.") from exc
    except Exception as exc:  # pypdf can raise odd errors on malformed files
        logger.info("PDF parsing failed unexpectedly: %s", exc)
        raise ExtractionError("This file could not be read as a PDF. It may be corrupted.") from exc

    if sum(len(p.text) for p in pages) < MIN_USEFUL_CHARS:
        raise ExtractionError(
            "No text could be extracted. If this is a scanned document, it needs OCR first (not supported)."
        )
    return ExtractedDocument(pages=pages, page_count=page_total)
