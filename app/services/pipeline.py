"""Run every calculation from the source files and write the output CSVs.

Usage: python -m app.services.pipeline
"""

import csv
from decimal import Decimal
from pathlib import Path

from app.core import policy
from app.services import normalization
from app.services.ageing import invoice_ageing
from app.services.approvals import normalize_credit_notes
from app.services.bank_normalization import (
    CUSTOMER_COLLECTION, normalize_all_bank_transactions, summarize_transactions,
)
from app.services.nagpur_ingestion import normalize_nagpur_invoices
from app.services.receivables import customer_summary
from app.services.reconciliation import APPLIED_STATUSES, reconcile
from app.services.vendor_normalization import (
    normalize_open_bills, normalize_vendor_master,
)
from app.services.vendor_payments import bill_register, build_payment_run

OUTPUT_DIR = Path(__file__).resolve().parents[2] / "outputs"
ZERO = Decimal("0")


def northstar_closing(transactions, as_of=policy.AS_OF_DATE):
    """Check every running balance, then return the balance at the cut-off."""
    rows = [t for t in transactions
            if t["source"].startswith("Northstar") and t["transaction_date"] <= as_of]
    # Originals first, then the email update; each file is already in bank order.
    rows.sort(key=lambda t: (t["transaction_date"], t["source"] != "Northstar original statement"))
    previous = None
    pool = list(rows)
    while pool:
        # Same-day lines are taken in the order that continues the balance.
        step = next((t for t in pool if previous is None or
                     previous + t["deposit"] - t["withdrawal"] == t["closing_balance"]), None)
        if step is None:
            raise ValueError(f"Northstar balance breaks near {pool[0]['reference_no']}")
        pool.remove(step)
        previous = step["closing_balance"]
    return previous


def input_exceptions(customers, matches, branch_invoices):
    """Problems with the source data itself, including inputs we do not have."""
    rows = []

    def add(kind, severity, reference, customer, amount, detail, action):
        rows.append({"exception_type": kind, "severity": severity,
                     "reference": reference, "customer": customer, "invoice_no": "",
                     "amount": amount, "detail": detail, "action_required": action})

    by_gstin = {}
    for customer in customers.values():
        by_gstin.setdefault(customer["gstin"], []).append(customer)
    for gstin, group in by_gstin.items():
        if len(group) > 1:
            add("duplicate_customer_master", "high",
                ", ".join(c["customer_code"] for c in group),
                " / ".join(c["customer_name"] for c in group), "",
                f"Share GSTIN {gstin}; credit days "
                + " vs ".join(str(c["credit_days"]) for c in group)
                + ". Each invoice uses the record whose name matches it",
                "Merge records and confirm the agreed credit term")

    missing = [m for m in matches
               if m["match_status"] == "unmatched" and m["invoice_reference"]]
    for m in missing:
        add("missing_input", "high", m["invoice_reference"], m["customer"],
            m["receipt_amount"], "Receipt quotes an invoice that was not supplied",
            "Obtain the invoice")
    for inv in branch_invoices:
        add("branch_invoice_check", "high", inv["invoice_no"], inv["customer_name"],
            inv["invoice_amount"], "; ".join(inv["issues"]) + f" ({inv['source_file']})",
            "Verify with the branch and book in head office")
    return rows


def run_pipeline():
    customers = normalization.normalize_customer_master()
    branch_invoices = normalize_nagpur_invoices(customers)
    invoices = normalization.normalize_sales_register() + branch_invoices
    credit_notes = normalize_credit_notes()
    transactions = normalize_all_bank_transactions()

    matches, ledger, exceptions = reconcile(transactions, invoices, credit_notes, customers)
    exceptions += input_exceptions(customers, matches, branch_invoices)
    ageing = invoice_ageing(invoices, ledger, matches)
    summary_rows = customer_summary(ageing, matches, customers)

    closing = northstar_closing(transactions)
    bills = normalize_open_bills()
    payments, vendor_exceptions, payment_summary = build_payment_run(
        bills, normalize_vendor_master(), transactions, closing)

    by_key = {(m["source"], m["bank_reference"]): m for m in matches}
    audit = []
    for txn in transactions:
        match = by_key.get((txn["source"], txn["reference_no"]))
        review = ""
        if match and match["review_required"]:
            review = match["reason"]
        elif txn["transaction_type"] == "review_required":
            review = txn["classification_reason"]
        audit.append({
            "transaction_date": txn["transaction_date"],
            "bank_reference": txn["reference_no"], "source": txn["source"],
            "description": txn["description"], "withdrawal": txn["withdrawal"],
            "deposit": txn["deposit"], "statement_balance": txn["closing_balance"],
            "classification": txn["transaction_type"],
            "classification_reason": txn["classification_reason"],
            "match_status": match["match_status"] if match else "not_applicable",
            "matched_customer": match["customer"] if match else "",
            "matched_invoice": match["invoice_reference"] if match else "",
            "review_reason": review})

    collected = {(t["source"], t["reference_no"]) for t in transactions
                 if t["transaction_type"] == CUSTOMER_COLLECTION}
    collections = [m for m in matches if (m["source"], m["bank_reference"]) in collected]
    included = [r for r in ageing if r["included_in_totals"]]
    totals = summarize_transactions(transactions)
    metrics = {
        "total_customer_collections": totals["customer_collections"],
        "auto_matched_amount": sum((m["receipt_amount"] for m in collections
                                    if m["match_status"] in APPLIED_STATUSES
                                    and not m["review_required"]), ZERO),
        "auto_matched_count": sum(1 for m in collections
                                  if m["match_status"] in APPLIED_STATUSES
                                  and not m["review_required"]),
        "review_amount": sum((m["receipt_amount"] for m in collections
                              if m["review_required"]), ZERO),
        "review_count": sum(1 for m in collections if m["review_required"]),
        "total_outstanding": sum((r["outstanding"] for r in included), ZERO),
        "overdue_outstanding": sum((r["outstanding"] for r in included
                                    if r["days_overdue"]), ZERO),
        "northstar_closing_balance": closing,
        "proposed_payments": payment_summary["proposed_total"],
        "reserve_met": payment_summary["reserve_met"],
    }
    overrides = [{
        "item": n["credit_note_no"], "type": "credit_note_approval",
        "original_value": n["original_approver"] or "(blank)",
        "effective_value": f"Approved by {n['effective_approver']}",
        "source": n["approval_source"], "reason": n["override_reason"]}
        for n in credit_notes if n["is_override"]]
    overrides += [{
        "item": f"{v['vendor_code']} {v['vendor_name']}", "type": "msme_status",
        "original_value": "Unknown / master value", "effective_value": f"MSME={v['msme']}",
        "source": v["msme_source"], "reason": "MSME status supplied by Meera"}
        for v in normalize_vendor_master().values()
        if v["msme_source"] != "Original vendor master"]

    return {
        "transactions": audit, "matches": matches, "exceptions": exceptions,
        "ageing": ageing, "customers": summary_rows, "credit_notes": credit_notes,
        "payments": payments, "vendor_exceptions": vendor_exceptions,
        "payment_summary": payment_summary, "metrics": metrics,
        "bill_register": bill_register(bills, payments, vendor_exceptions),
        "overrides": overrides,
    }


OUTPUT_FILES = {
    "matches.csv": "matches",
    "bank_transactions_audit.csv": "transactions",
    "reconciliation_exceptions.csv": "exceptions",
    "ageing.csv": "ageing",
    "customer_summary.csv": "customers",
    "friday_payment_run.csv": "payments",
    "vendor_payment_exceptions.csv": "vendor_exceptions",
    "approval_overrides.csv": "overrides",
}


SUBMISSION_FILES = {"matches.csv", "ageing.csv", "friday_payment_run.csv"}


def write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as file:
        if not rows:
            return
        writer = csv.writer(file)
        writer.writerow(rows[0].keys())
        writer.writerows(row.values() for row in rows)


def export(result, output_dir=OUTPUT_DIR):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    for filename, key in OUTPUT_FILES.items():
        write_csv(output_dir / filename, result[key])
        # The submission asks for these three at the top of the repository.
        if output_dir == OUTPUT_DIR and filename in SUBMISSION_FILES:
            write_csv(output_dir.parent / filename, result[key])


if __name__ == "__main__":
    result = run_pipeline()
    export(result)
    for name, value in result["metrics"].items():
        print(f"{name:28} {value}")
    print("\nReceipts")
    for m in result["matches"]:
        print(f"{m['bank_reference']:8} {m['receipt_amount']:>10} {m['match_status']:19} "
              f"review={'Y' if m['review_required'] else 'N'} "
              f"{m['invoice_reference'] or '[' + m['proposed_invoices'] + ']'}")
    print("\nCustomers")
    for c in result["customers"]:
        print(f"{c['customer_codes']:8} {c['total_outstanding']:>10} "
              f"{c['overdue_outstanding']:>10} {c['oldest_overdue_days']:>3} {c['risk_classification']}")
    print("\nPayments")
    for p in result["payments"]:
        print(p["priority"], p["bill_no"], p["vendor"], p["amount"], p["release_status"])
    print(result["payment_summary"])
    for e in result["vendor_exceptions"]:
        print("  X", e["bill_no"], e["exception_type"])
    print("exceptions", len(result["exceptions"]), "transactions", len(result["transactions"]))
