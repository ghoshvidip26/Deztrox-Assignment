
import re
from decimal import Decimal

from app.services.normalization import (
    read_csv,
    parse_date,
    parse_amount,
    normalize_customer_master
)
from app.services.coastal_normalization import (
    normalize_coastal_statement
)


NORTHSTAR_ACCOUNT = "50100099887"
COASTAL_ACCOUNT = "004400771122"

CUSTOMER_COLLECTION = "customer_collection"
INTERNAL_TRANSFER = "internal_transfer"
BANK_DEBIT = "bank_debit"
TAX_REFUND = "tax_refund"
OTHER_CREDIT = "other_credit"
REVIEW_REQUIRED = "review_required"

INVOICE_REF = re.compile(r"\bINV[\s\-]*(\d{3,6})\b")
BRANCH_REF = re.compile(r"\bNGP[\s\-]*(\d+)\b")
CHEQUE_REF = re.compile(r"\bCHQ(?:\s+RTN)?[\s\-]*(\d{5,})")


def normalize_name(text):
    text = text.upper().replace("&", " AND ")
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", text).split())


def name_key(name):
    """Customer name without its legal suffix, for exact narration matching."""
    return re.sub(r"( PVT)?( LTD| LLP)$", "", normalize_name(name))


def invoice_refs(description):
    text = description.upper()
    refs = [f"INV-{int(n):04d}" for n in INVOICE_REF.findall(text)]
    refs += [f"NGP-{int(n):04d}" for n in BRANCH_REF.findall(text)]
    return list(dict.fromkeys(refs))


def find_bounced_cheques(transactions):
    """Map (cheque number, amount) to the bank reference of the return debit."""
    bounced = {}
    for txn in transactions:
        text = txn["description"].upper()
        match = CHEQUE_REF.search(text)
        if "CHQ RTN" in text and match and txn["withdrawal"] > 0:
            bounced[(match.group(1), txn["withdrawal"])] = txn["reference_no"]
    return bounced


def classify_transaction(description, deposit, withdrawal,
                         customer_names=(), bounced_cheques=None):
    """Return (category, reason). Rules run in order; no fuzzy matching here."""
    text = description.upper()

    # "SWEEP" alone is not enough: sweep FD interest is income, not a transfer.
    if re.search(r"\bTRF\s+(TO|FROM)\b", text) and (
        "COASTAL" in text or "NORTHSTAR" in text
        or COASTAL_ACCOUNT in text or NORTHSTAR_ACCOUNT in text
    ):
        return INTERNAL_TRANSFER, "Transfer between own accounts"

    if withdrawal > 0:
        return BANK_DEBIT, "Debit"

    if deposit <= 0:
        return REVIEW_REQUIRED, "No debit or credit amount"

    if "GST REFUND" in text or "CBIC" in text:
        return TAX_REFUND, "Government GST refund, not a customer receipt"

    if re.search(r"\bINT(EREST)?\b", text):
        return OTHER_CREDIT, "Bank interest"

    cheque = CHEQUE_REF.search(text)
    if cheque and bounced_cheques:
        returned_by = bounced_cheques.get((cheque.group(1), deposit))
        if returned_by and "CHQ DEP" in text:
            return REVIEW_REQUIRED, (
                f"Cheque {cheque.group(1)} dishonoured ({returned_by}); "
                "no money was collected"
            )

    narration = f" {normalize_name(description)} "
    known = any(f" {name_key(n)} " in narration for n in customer_names)
    if known:
        return CUSTOMER_COLLECTION, "Narration names a customer in the master"
    if invoice_refs(text):
        return CUSTOMER_COLLECTION, "Narration quotes an invoice reference"

    return REVIEW_REQUIRED, "Payer not identified from narration"


def normalize_northstar_file(filename, source):
    rows = read_csv(filename)
    transactions = []

    for row in rows:
        deposit = parse_amount(row["Deposit Amt"])
        withdrawal = parse_amount(row["Withdrawal Amt"])
        description = row["Description"].strip()

        transactions.append({
            "transaction_date": parse_date(row["Txn Date"]),
            "description": description,
            "reference_no": row["Ref No"].strip(),
            "withdrawal": withdrawal,
            "deposit": deposit,
            "closing_balance": parse_amount(
                row["Closing Balance"]
            ),
            "source": source
        })

    return transactions


def normalize_all_bank_transactions():
    original = normalize_northstar_file(
        "northstar_bank_current_ac_01-27nov2026.csv",
        "Northstar original statement"
    )

    additional = normalize_northstar_file(
        "additional_northstar_transactions.csv",
        "Northstar email update"
    )

    coastal = normalize_coastal_statement()

    transactions = original + additional + coastal

    names = [c["customer_name"] for c in normalize_customer_master().values()]
    bounced = find_bounced_cheques(transactions)
    for txn in transactions:
        txn["transaction_type"], txn["classification_reason"] = (
            classify_transaction(
                txn["description"], txn["deposit"], txn["withdrawal"],
                names, bounced
            )
        )

    keys = [(t["source"], t["reference_no"]) for t in transactions]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate bank reference within a statement")

    transactions.sort(
        key=lambda txn: (
            txn["transaction_date"],
            txn["reference_no"]
        )
    )

    return transactions


def summarize_transactions(transactions):
    customer_collections = Decimal("0")
    internal_transfers = Decimal("0")
    bank_debits = Decimal("0")

    for txn in transactions:
        if txn["transaction_type"] == "customer_collection":
            customer_collections += txn["deposit"]

        elif txn["transaction_type"] == "internal_transfer":
            internal_transfers += txn["deposit"]

        elif txn["transaction_type"] == "bank_debit":
            bank_debits += txn["withdrawal"]

    return {
        "transaction_count": len(transactions),
        "customer_collections": customer_collections,
        "internal_transfer_credits": internal_transfers,
        "bank_debits": bank_debits,
        "tax_refunds": sum((t["deposit"] for t in transactions
                            if t["transaction_type"] == TAX_REFUND), Decimal("0")),
        "other_credits": sum((t["deposit"] for t in transactions
                              if t["transaction_type"] == OTHER_CREDIT), Decimal("0"))
    }


if __name__ == "__main__":
    transactions = normalize_all_bank_transactions()
    summary = summarize_transactions(transactions)

    print("Total transactions:", summary["transaction_count"])
    print("Customer collections:", summary["customer_collections"])
    print("Internal transfer credits:", summary["internal_transfer_credits"])
    print("Bank debits:", summary["bank_debits"])

    print("\nNovember customer collection records:")

    for txn in transactions:
        if txn["transaction_type"] == "customer_collection":
            print(
                txn["transaction_date"],
                txn["reference_no"],
                txn["description"],
                txn["deposit"]
            )
