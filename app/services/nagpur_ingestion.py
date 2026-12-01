"""Nagpur branch invoices. These are NOT yet in the head office sales register.

Text PDFs are parsed. An image-only scan is taken from
data/nagpur_scan_transcriptions.csv, which is tied to the file's SHA-256.
"""

import hashlib
import re
from datetime import datetime, timedelta

import pdfplumber

from app.services import normalization

FOLDER = "nagpur_branch_invoices"
TRANSCRIPTIONS = "nagpur_scan_transcriptions.csv"
SOURCE = "Nagpur branch (not in head office books)"

FIELDS = {
    "Invoice No": r"Invoice No:\s*(NGP-\d+)",
    "Date": r"Date:\s*(\d{2}-\d{2}-\d{4})",
    "Bill To": r"Bill To:\s*(.+?)\s*(?:\n|Buyer)",
    "Buyer GSTIN": r"Buyer GSTIN:\s*([A-Z0-9]+)",
    "Taxable Value": r"Taxable value\s+([\d,]+\.\d{2})",
    "CGST": r"CGST\s+[\d.]+%\s+([\d,]+\.\d{2})",
    "SGST": r"SGST\s+[\d.]+%\s+([\d,]+\.\d{2})",
    "Invoice Total": r"Invoice Total\s+([\d,]+\.\d{2})",
}


def parse_text(text, filename):
    values = {}
    for field, pattern in FIELDS.items():
        match = re.search(pattern, text)
        if not match:
            raise ValueError(f"{filename}: could not read '{field}'")
        values[field] = match.group(1).strip()
    return values


def _transcription(path):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    for row in normalization.read_csv(TRANSCRIPTIONS):
        if row["File"] == path.name and row["SHA256"] == digest:
            return row
    raise ValueError(
        f"{path.name} has no readable text and no transcription matching this "
        f"exact file in data/{TRANSCRIPTIONS}")


def normalize_nagpur_invoices(customers):
    folder = normalization.DATA_DIR / FOLDER
    by_gstin = {}
    for customer in customers.values():
        by_gstin.setdefault(customer["gstin"], []).append(customer)

    invoices, numbers = [], set()
    for path in sorted(folder.glob("*.pdf")):
        with pdfplumber.open(path) as pdf:
            text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        transcription = None
        if text.strip():
            values = parse_text(text, path.name)
        else:
            values = transcription = _transcription(path)

        number = values["Invoice No"]
        if number in numbers:
            raise ValueError(f"{number} appears in more than one file")
        numbers.add(number)

        amount = normalization.parse_amount
        taxable = amount(values["Taxable Value"])
        total = amount(values["Invoice Total"])
        computed = taxable + amount(values["CGST"]) + amount(values["SGST"])
        gstin = values["Buyer GSTIN"]
        records = by_gstin.get(gstin, [])
        customer = records[0] if len(records) == 1 else None
        invoice_date = datetime.strptime(values["Date"], "%d-%m-%Y").date()

        issues = ["Not yet entered in head office books"]
        if computed != total:
            issues.append(f"Printed total {total} differs from taxable + tax "
                          f"{computed} by {total - computed}")
        if not customer:
            issues.append("Customer not in master: no credit term, due date unknown")
        if len(gstin) != 15:
            issues.append(f"Buyer GSTIN has {len(gstin)} characters, not 15")
        if transcription and not transcription["Verified By"].strip():
            issues.append("Scan transcribed by AI; human verification pending")

        invoices.append({
            "invoice_no": number,
            "invoice_date": invoice_date,
            "due_date": (invoice_date + timedelta(days=customer["credit_days"])
                         if customer else None),
            "customer_code": customer["customer_code"] if customer else None,
            "customer_name": customer["customer_name"] if customer else values["Bill To"],
            "customer_gstin": gstin,
            "credit_days": customer["credit_days"] if customer else None,
            "taxable_value": taxable,
            "invoice_amount": total,
            "computed_total": computed,
            "conflicting_credit_days": [],
            "duplicate_row": False,
            "source": SOURCE,
            "source_file": path.name,
            "issues": issues,
        })
    return invoices
