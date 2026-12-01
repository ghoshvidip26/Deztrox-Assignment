
import pdfplumber
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]

PDF_DIR = BASE_DIR / "data"


def read_pdf(filename):
    file_path = PDF_DIR / filename

    if not file_path.exists():
        raise FileNotFoundError(file_path)

    pages_data = []

    with pdfplumber.open(file_path) as pdf:
        for page_number, page in enumerate(pdf.pages, start=1):

            text = page.extract_text() or ""

            pages_data.append({
                "page": page_number,
                "text": text
            })

    return pages_data


if __name__ == "__main__":
    pages = read_pdf("coastal_bank_collections_nov2026.pdf")

    for page in pages:
        print(f"\n--- PAGE {page['page']} ---")
        print(page["text"])
