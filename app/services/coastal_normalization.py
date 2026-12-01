
import re
from decimal import Decimal
from datetime import datetime
from pathlib import Path

import pdfplumber


BASE_DIR = Path(__file__).resolve().parents[2]
PDF_PATH = BASE_DIR / "data" / "coastal_bank_collections_nov2026.pdf"


def parse_amount(value):
    return Decimal(value.replace(",", "").strip())


def normalize_coastal_statement():
    if not PDF_PATH.exists():
        raise FileNotFoundError(PDF_PATH)

    transactions = []
    opening_balance = None

    transaction_pattern = re.compile(
        r"^(\d{2}/\d{2}/\d{2})\s+"
        r"(.*?)\s+"
        r"(CSB-\d+)\s+"
        r"([\d,]+\.\d{2})\s+"
        r"([\d,]+\.\d{2})$"
    )

    with pdfplumber.open(PDF_PATH) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""

            for line in text.splitlines():
                line = line.strip()

                if line.startswith("Opening balance"):
                    opening_balance = parse_amount(line.split()[-1])

                match = transaction_pattern.match(line)

                if not match:
                    continue

                date_str, description, reference, credit, balance = (
                    match.groups()
                )

                transaction_date = datetime.strptime(
                    date_str, "%d/%m/%y"
                ).date()

                credit_amount = parse_amount(credit)

                # Internal account transfer, not customer revenue/collection.
                is_internal_transfer = (
                    "TRF FROM NORTHSTAR" in description.upper()
                    or "SWEEP" in description.upper()
                )

                transactions.append({
                    "transaction_date": transaction_date,
                    "description": description.strip(),
                    "reference_no": reference,
                    "withdrawal": Decimal("0"),
                    "deposit": credit_amount,
                    "closing_balance": parse_amount(balance),
                    "transaction_type": (
                        "internal_transfer"
                        if is_internal_transfer
                        else "customer_collection"
                    ),
                    "is_customer_collection": not is_internal_transfer,
                    "source": "Coastal Bank PDF"
                })

    # A line the pattern failed to read would break the running balance.
    if opening_balance is None:
        raise ValueError("Coastal statement: opening balance not found")
    balance = opening_balance
    for txn in transactions:
        balance += txn["deposit"]
        if balance != txn["closing_balance"]:
            raise ValueError(
                f"Coastal statement does not reconcile at {txn['reference_no']}"
            )

    return transactions


if __name__ == "__main__":
    transactions = normalize_coastal_statement()

    print("Total transactions:", len(transactions))

    customer_total = Decimal("0")
    internal_total = Decimal("0")

    for txn in transactions:
        print(txn)

        if txn["is_customer_collection"]:
            customer_total += txn["deposit"]
        else:
            internal_total += txn["deposit"]

    print("\nCustomer collections:", customer_total)
    print("Internal transfers:", internal_total)
    print("Total credits:", customer_total + internal_total)
