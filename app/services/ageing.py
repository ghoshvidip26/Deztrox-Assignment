"""Invoice and customer ageing as of the cut-off date."""

from decimal import Decimal

from app.core import policy
from app.services.reconciliation import balance

ZERO = Decimal("0")
BUCKETS = ["Not Due", "1-30", "31-60", "61-90", "90+"]


def days_overdue(due_date, as_of=policy.AS_OF_DATE):
    return max((as_of - due_date).days, 0)


def ageing_bucket(days):
    if days <= 0:
        return "Not Due"
    if days <= 30:
        return "1-30"
    if days <= 60:
        return "31-60"
    if days <= 90:
        return "61-90"
    return "90+"


def invoice_ageing(invoices, ledger, matches, as_of=policy.AS_OF_DATE):
    """One row per register row. Repeated rows stay visible with zero balance."""
    pending = {}
    for record in matches:
        if record["review_required"] and not record["matched_amount"]:
            for ref in filter(None, record["proposed_invoices"].split(", ")):
                pending.setdefault(ref, []).append(record["bank_reference"])

    rows = []
    for inv in invoices:
        entry = ledger[inv["invoice_no"]]
        excluded = inv.get("duplicate_row", False)
        outstanding = ZERO if excluded else balance(entry)
        known = inv["due_date"] is not None
        days = days_overdue(inv["due_date"], as_of) if known else None
        notes = []
        if excluded:
            notes.append("Repeated register row: excluded from all totals")
        notes += inv.get("issues", [])
        if not known:
            notes.append("Credit term ambiguous: due date unknown")
        if inv["conflicting_credit_days"]:
            notes.append(
                "Customer master has conflicting credit days "
                f"{inv['conflicting_credit_days']}; used {inv['credit_days']}")
        if not excluded and inv["invoice_no"] in pending:
            notes.append("Unconfirmed receipt(s) may apply: "
                         + ", ".join(pending[inv["invoice_no"]]))
        rows.append({
            "invoice_no": inv["invoice_no"],
            "source": inv.get("source", "Head office sales register"),
            "customer_code": inv["customer_code"],
            "customer_name": inv["customer_name"],
            "customer_gstin": inv["customer_gstin"],
            "invoice_date": inv["invoice_date"],
            "credit_days": inv["credit_days"],
            "due_date": inv["due_date"],
            "invoice_amount": inv["invoice_amount"],
            "credit_note_adjustment": ZERO if excluded else entry["credit_note_adjustment"],
            "receipt_allocation": ZERO if excluded else entry["receipt_allocation"],
            "deduction_adjustment": ZERO if excluded else entry["deduction_adjustment"],
            "outstanding": outstanding,
            "days_overdue": days,
            "ageing_bucket": ("Excluded" if excluded else "Settled" if outstanding == 0
                              else ageing_bucket(days) if known else "Unknown"),
            "credit_notes": "" if excluded else ", ".join(entry["credit_notes"]),
            "receipts": "" if excluded else ", ".join(entry["receipts"]),
            "included_in_totals": not excluded,
            "notes": "; ".join(notes),
        })
    return rows
