import pytest

from app.ai.chunking import chunk_pages, split_sentences
from app.ai.extraction import ExtractionError, ExtractedPage, extract_pdf, extract_txt
from tests.helpers import PASSWORD_TXT, VPN_PAGES, make_pdf


def pages(*texts):
    return [ExtractedPage(number=i, text=t) for i, t in enumerate(texts, start=1)]


def test_pdf_pages_are_extracted_with_numbers():
    doc = extract_pdf(make_pdf(VPN_PAGES), max_pages=50, max_chars=100_000)
    assert doc.page_count == 3
    assert [p.number for p in doc.pages] == [1, 2, 3]
    assert "drops every few minutes" in doc.pages[1].text


def test_txt_extraction_and_encodings():
    assert "forgotten password" in extract_txt(PASSWORD_TXT, 100_000).pages[0].text
    assert "café" in extract_txt(("café au lait " * 5).encode("cp1252"), 100_000).pages[0].text  # not utf-8
    assert "hello world" in extract_txt(b"\xef\xbb\xbf" + b"hello world " * 5, 100_000).pages[0].text


def test_binary_data_in_txt_is_rejected():
    with pytest.raises(ExtractionError):
        extract_txt(b"abc\x00\x01\x02binary", 100_000)


def test_corrupt_pdf_gives_friendly_error():
    with pytest.raises(ExtractionError) as exc:
        extract_pdf(b"%PDF-1.4 this is not really a pdf", 50, 100_000)
    assert "Traceback" not in str(exc.value)


def test_pdf_page_limit_enforced():
    with pytest.raises(ExtractionError):
        extract_pdf(make_pdf(["page"] * 4), max_pages=3, max_chars=100_000)


def test_scanned_pdf_without_text_is_explained():
    with pytest.raises(ExtractionError) as exc:
        extract_pdf(make_pdf([" ", " "]), 50, 100_000)
    assert "scanned" in str(exc.value).lower() or "text" in str(exc.value).lower()


def test_chunks_never_cross_page_boundaries():
    chunks = chunk_pages(pages("Alpha one. Alpha two.", "Beta one. Beta two."))
    assert [c.page_number for c in chunks] == [1, 2]
    assert "Beta" not in chunks[0].text and "Alpha" not in chunks[1].text


def test_chunks_overlap_within_a_page_and_respect_size():
    sentences = [f"Sentence number {i} talks about printers and toner." for i in range(40)]
    chunks = chunk_pages(pages(" ".join(sentences)), max_chars=300, overlap_chars=100)
    assert len(chunks) > 3
    assert all(len(c.text) <= 300 for c in chunks)
    # The tail of one chunk reappears at the start of the next (overlap preserves context).
    assert any(chunks[i].text.split(". ")[-1][:20] in chunks[i + 1].text for i in range(len(chunks) - 1))
    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_headings_start_new_chunks_and_are_recorded():
    chunks = chunk_pages(pages("# Alpha\nFirst section text.\n\n# Beta\nSecond section text."))
    assert [c.heading for c in chunks] == ["Alpha", "Beta"]
    assert "Second" not in chunks[0].text


def test_oversized_sentence_is_split_not_dropped():
    long_sentence = "word " * 600
    chunks = chunk_pages(pages(long_sentence), max_chars=200, overlap_chars=20)
    assert len(chunks) >= 3 and all(len(c.text) <= 200 for c in chunks)


def test_split_sentences_basic():
    assert split_sentences("One thing. Another thing! Third?") == ["One thing.", "Another thing!", "Third?"]
