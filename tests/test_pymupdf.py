import fitz


def test_pymupdf_open(sample_pdf):
    doc = fitz.open(sample_pdf)
    page = doc[0]
    page_dict = page.get_text("dict", sort=True)
    assert "blocks" in page_dict
