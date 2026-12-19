"""Split extracted pages into overlapping, sentence-aligned chunks.

Design choices (each one protects answer quality or citation accuracy):
  * Chunks never cross a page boundary, so a citation's page number is exactly right.
  * Cuts fall on sentence boundaries, so a chunk never starts or ends mid-sentence.
  * Consecutive chunks share a few sentences (overlap), so an answer that straddles a cut is
    still fully inside at least one chunk. A new heading always starts a new chunk with no overlap,
    so one chunk never blends two topics.
  * A Markdown-style "# Heading" line in text files becomes the `heading` of the chunks below it.
"""
import re
from dataclasses import dataclass

from app.ai.extraction import ExtractedPage

_SENTENCE_END = re.compile(r'(?<=[.!?])\s+(?=[A-Z0-9"“(\[])')
_HEADING = re.compile(r"^\s*#{1,6}\s+(.*\S)\s*$")


@dataclass
class Chunk:
    index: int
    text: str
    page_number: int | None
    heading: str | None


@dataclass
class _Unit:
    text: str
    separator: str  # what to put before this unit when joining (" ", "\n" or "\n\n")
    heading: str | None


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END.split(text) if s.strip()]


def _hard_split(sentence: str, max_chars: int) -> list[str]:
    """A single sentence longer than a whole chunk: cut it at spaces."""
    words, pieces, current = sentence.split(), [], ""
    for word in words:
        if current and len(current) + 1 + len(word) > max_chars:
            pieces.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        pieces.append(current)
    return pieces


def _units(page_text: str, max_chars: int, start_heading: str | None) -> tuple[list[_Unit], str | None]:
    """Break a page into sentence-sized units, remembering how each one was separated from the last."""
    units: list[_Unit] = []
    heading = start_heading
    pending = ""  # separator to use before the next unit
    for p_index, paragraph in enumerate(page_text.split("\n\n")):
        if p_index > 0:
            pending = "\n\n"
        for l_index, line in enumerate(paragraph.split("\n")):
            if l_index > 0 and pending != "\n\n":
                pending = "\n"  # a new line inside a paragraph, e.g. the next numbered step
            match = _HEADING.match(line)
            if match:
                heading = match.group(1)[:200]
                continue
            for sentence in split_sentences(line):
                for piece in _hard_split(sentence, max_chars):
                    units.append(_Unit(piece, pending if units else "", heading))
                    pending = " "
    return units, heading


def _join(units: list[_Unit]) -> str:
    out = ""
    for i, unit in enumerate(units):
        out += (unit.separator if i else "") + unit.text
    return out.strip()


def chunk_pages(pages: list[ExtractedPage], max_chars: int = 900, overlap_chars: int = 150) -> list[Chunk]:
    if overlap_chars >= max_chars:
        raise ValueError("overlap_chars must be smaller than max_chars")
    chunks: list[Chunk] = []
    heading: str | None = None

    for page in pages:
        units, heading = _units(page.text, max_chars, heading)
        current: list[_Unit] = []
        new_units = 0  # units in `current` that were not carried over as overlap
        size = 0

        def flush(carry_overlap: bool = True):
            nonlocal current, new_units, size
            if current and new_units:
                chunks.append(
                    Chunk(index=len(chunks), text=_join(current), page_number=page.number, heading=current[0].heading)
                )
            # Carry the last few sentences into the next chunk as overlap.
            carry: list[_Unit] = []
            total = 0
            for unit in reversed(current if carry_overlap else []):
                if total + len(unit.text) > overlap_chars or len(carry) >= len(current) - 1:
                    break
                carry.insert(0, unit)
                total += len(unit.text) + 1
            current, new_units, size = carry, 0, total

        for unit in units:
            if current and unit.heading != current[-1].heading:
                flush(carry_overlap=False)  # a new section starts: never mix two topics in one chunk
            if current and size + len(unit.text) + len(unit.separator) > max_chars:
                flush()
            current.append(unit)
            new_units += 1
            size += len(unit.text) + len(unit.separator)
        if current and new_units:
            chunks.append(Chunk(index=len(chunks), text=_join(current), page_number=page.number, heading=current[0].heading))
    return chunks
