"""Customer-level balances and supply-risk recommendation.

A recommendation is a prompt to review. Nothing here blocks supply.
"""

from decimal import Decimal

from app.core import policy
from app.services.ageing import BUCKETS

ZERO = Decimal("0")


def assess(overdue, oldest_days, unconfirmed, has_bounce, review_items, data_issues):
    """Return (classification, reasons) from confirmed figures only."""
    reasons = []
    serious = overdue > 0 and (
        oldest_days > policy.HOLD_OLDEST_DAYS
        or (oldest_days > policy.HOLD_MATERIAL_DAYS
            and overdue >= policy.HOLD_MATERIAL_AMOUNT)
        or has_bounce)
    if overdue > 0:
        reasons.append(f"Overdue {overdue}, oldest {oldest_days} days")
    if has_bounce:
        reasons.append("Cheque dishonoured in November")
    if review_items:
        reasons.append(f"{review_items} receipt(s) awaiting review")
    reasons += data_issues

    if serious and unconfirmed >= overdue:
        level = "monitor"
        reasons.append(f"Unconfirmed receipts of {unconfirmed} could clear the overdue; "
                       "resolve them before considering a hold")
    elif serious:
        level = "credit_hold_review"
        if unconfirmed:
            reasons.append(f"Unconfirmed receipts of {unconfirmed} would not clear the overdue")
    elif overdue > 0 or review_items or data_issues:
        level = "monitor"
    else:
        level = "normal"
        reasons.append("No overdue balance or open exceptions")
    return level, "; ".join(reasons)


def customer_summary(ageing_rows, matches, customers):
    groups = {}
    for customer in customers.values():
        groups.setdefault(customer["gstin"], []).append(customer)
    # Invoiced parties missing from the master must still appear in the totals.
    for row in ageing_rows:
        groups.setdefault(row["customer_gstin"], [])

    summary = []
    for gstin, records in groups.items():
        rows = [r for r in ageing_rows
                if r["customer_gstin"] == gstin and r["included_in_totals"]]
        open_rows = [r for r in rows if r["outstanding"] > 0]
        late = [r for r in open_rows if r["days_overdue"]]
        receipts = [m for m in matches if m["customer_gstin"] == gstin]
        # Receipts for invoices we do not have cannot be counted as cover.
        unconfirmed = sum(
            (m["receipt_amount"] for m in receipts
             if m["match_status"] in ("review_required", "duplicate_suspected")), ZERO)
        missing = sum((m["receipt_amount"] for m in receipts
                       if m["match_status"] == "unmatched"
                       and m["invoice_reference"]), ZERO)

        issues = []
        if len(records) > 1:
            terms = sorted({c["credit_days"] for c in records})
            issues.append("Duplicate master records "
                          f"{', '.join(c['customer_code'] for c in records)} share a GSTIN"
                          + (f" with credit terms {terms}" if len(terms) > 1 else ""))
        if missing:
            issues.append(f"Receipts of {missing} quote invoices not supplied")
        if not records:
            issues.append("Not in the customer master")
        if any(r["due_date"] is None for r in rows):
            issues.append("Some due dates unknown")
        if not rows:
            issues.append("No invoices in the sales register")

        overdue = sum((r["outstanding"] for r in late), ZERO)
        oldest = max((r["days_overdue"] for r in late), default=0)
        level, reason = assess(
            overdue, oldest, unconfirmed,
            any(m["match_status"] == "reversed" for m in receipts),
            sum(1 for m in receipts if m["review_required"]), issues)

        entry = {
            "customer_codes": ", ".join(c["customer_code"] for c in records) or "NEW",
            "customer_name": (" / ".join(c["customer_name"] for c in records)
                              or rows[0]["customer_name"]),
            "gstin": gstin,
            "credit_days": " / ".join(str(d) for d in sorted({c["credit_days"] for c in records})),
            "total_outstanding": sum((r["outstanding"] for r in open_rows), ZERO),
            "overdue_outstanding": overdue,
            "oldest_overdue_days": oldest,
            "overdue_invoice_count": len(late),
            "unconfirmed_receipts": unconfirmed,
            "receipts_for_missing_invoices": missing,
        }
        for bucket in BUCKETS + ["Unknown"]:
            entry[f"bucket_{bucket}"] = sum(
                (r["outstanding"] for r in open_rows if r["ageing_bucket"] == bucket), ZERO)
        entry["risk_classification"] = level
        entry["evidence"] = reason
        summary.append(entry)

    order = {"credit_hold_review": 0, "monitor": 1, "normal": 2}
    return sorted(summary, key=lambda r: (order[r["risk_classification"]],
                                          -r["overdue_outstanding"],
                                          -r["total_outstanding"]))
