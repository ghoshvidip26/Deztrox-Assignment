"""Proposed vendor payment run. Proposal only: nothing is paid or posted."""

import re
from datetime import date, timedelta
from decimal import Decimal

from app.core import policy

ZERO = Decimal("0")
CENT = Decimal("0.01")


def _squash(text):
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def find_payments(bills, bank_transactions):
    """Match open bills to bank debits already made. Each debit is used once."""
    used, paid, possible = set(), {}, {}
    debits = [t for t in bank_transactions if t["withdrawal"] > 0]
    for bill in bills:
        vendor = _squash(" ".join(bill["vendor_name"].split()[:2]))
        refs = [_squash(r) for r in (bill["po_no"], bill["vendor_invoice_no"]) if r]
        for txn in debits:
            text = _squash(txn["description"])
            if (txn["reference_no"] in used or vendor not in text
                    or txn["withdrawal"] != bill["amount"]
                    or txn["transaction_date"] < bill["bill_date"]):
                continue
            if any(ref in text for ref in refs):
                paid[bill["bill_no"]] = txn
                used.add(txn["reference_no"])
                break
            possible[bill["bill_no"]] = txn
    return paid, possible


def bank_status(vendor):
    if vendor["bank_details_changed_on"]:
        return "verification_pending"
    return "no_change_recorded"


def bank_warning(vendor):
    note = (f"Bank details changed on {vendor['bank_details_changed_on']} via "
            f"{vendor['change_requested_via']}.")
    sender = re.search(r"[\w.\-]+@([\w.\-]+)", vendor["change_requested_via"])
    known = vendor["accounts_email"].split("@")[-1]
    if sender and sender.group(1).lower() != known.lower():
        note += (f" SENDER DOMAIN '{sender.group(1)}' DOES NOT MATCH the vendor's "
                 f"'{known}': possible payment fraud.")
    return note + " Verify by phone on a number already on file, not one in the email."


def approval_status(bill):
    if not bill["approved_by"]:
        return "not_approved"
    if bill["approved_by"] in policy.RECORDED_APPROVERS:
        return "approval_recorded"
    return "approver_not_recognised"


def build_payment_run(bills, vendors, bank_transactions, opening_balance,
                      payment_date=policy.PAYMENT_DATE, reserve=policy.MIN_RESERVE):
    """Return (proposed lines, exceptions, summary)."""
    paid, possible = find_payments(bills, bank_transactions)
    window_end = payment_date + timedelta(days=6)
    first_of_invoice, candidates, exceptions, seen_numbers = {}, [], [], set()

    def exception(bill, kind, detail, action):
        vendor = vendors.get(bill["vendor_code"])
        exceptions.append({
            "bill_no": bill["bill_no"], "vendor": bill["vendor_name"],
            "amount": bill["amount"], "due_date": bill["due_date"],
            "msme": bill["msme"], "approval_status": approval_status(bill),
            "bank_verification_status": bank_status(vendor) if vendor else "unknown_vendor",
            "exception_type": kind, "detail": detail, "action_required": action})

    for bill in sorted(bills, key=lambda b: b["bill_no"]):
        vendor = vendors.get(bill["vendor_code"])
        if bill["bill_no"] in seen_numbers:
            exception(bill, "repeated_bill_row", "Bill number listed twice", "Ignore repeat")
            continue
        seen_numbers.add(bill["bill_no"])
        if not vendor:
            exception(bill, "unknown_vendor", "Vendor not in master", "Add and verify vendor")
            continue
        if vendor["bank_details_changed_on"]:
            exception(bill, "bank_verification_pending", bank_warning(vendor),
                      "Independently verify before any release")
        key = (bill["vendor_code"], _squash(bill["vendor_invoice_no"]))
        original = first_of_invoice.setdefault(key, bill["bill_no"])

        if bill["bill_no"] in paid:
            txn = paid[bill["bill_no"]]
            exception(bill, "already_paid",
                      f"Paid on {txn['transaction_date']} by {txn['reference_no']}: "
                      f"{txn['description']}", "Close the bill in Tally; do not pay again")
        elif original != bill["bill_no"]:
            exception(bill, "duplicate_bill",
                      f"Same vendor invoice {bill['vendor_invoice_no']} as {original}",
                      "Cancel the duplicate")
        elif bill["bill_no"] in possible:
            exception(bill, "possible_prior_payment",
                      f"Same vendor and amount in {possible[bill['bill_no']]['reference_no']}",
                      "Confirm before paying")
        elif approval_status(bill) != "approval_recorded":
            exception(bill, approval_status(bill), "No acceptable approval recorded",
                      "Obtain approval")
        elif bill["grn_note"]:
            exception(bill, "goods_receipt_discrepancy", bill["grn_note"],
                      "Agree a debit note or confirm delivery, then pay"
                      + (" (MSME: already time-critical)" if bill["msme"] else ""))
        else:
            overdue = bill["due_date"] < payment_date
            soon = payment_date <= bill["due_date"] <= window_end
            discount_by = bill["bill_date"] + timedelta(days=policy.EARLY_PAY_DAYS)
            discount = ZERO
            if vendor["early_pay_discount"].startswith("2%") and payment_date <= discount_by:
                discount = (bill["amount"] * policy.EARLY_PAY_RATE).quantize(CENT)
            if bill["msme"] and overdue:
                priority, why = 1, "MSME, approved, past due"
            elif bill["msme"] and soon:
                priority, why = 2, "MSME, approved, due before the next run"
            elif overdue:
                priority, why = 3, "Approved, past due"
            elif soon:
                priority, why = 4, "Approved, due before the next run"
            elif discount:
                priority, why = 5, f"2% discount available until {discount_by}"
            else:
                exception(bill, "not_yet_due", f"Due {bill['due_date']}; deferred",
                          "Consider in a later run")
                continue
            candidates.append((priority, bill["due_date"], bill["bill_no"],
                               bill, vendor, discount, why))
            if original == bill["bill_no"] and any(
                    b is not bill and (b["vendor_code"], _squash(b["vendor_invoice_no"])) == key
                    for b in bills):
                exception(bill, "duplicate_to_confirm",
                          f"{bill['vendor_invoice_no']} is booked more than once; "
                          "only this bill is proposed", "Confirm with the vendor before release")

    available = opening_balance - reserve
    lines, committed = [], ZERO
    for priority, _, _, bill, vendor, discount, why in sorted(candidates, key=lambda c: c[:3]):
        amount = bill["amount"] - discount
        if committed + amount > available:
            exception(bill, "deferred_reserve",
                      f"Paying {amount} would breach the minimum reserve",
                      "CFO to decide" + (" (MSME obligation)" if bill["msme"] else ""))
            continue
        committed += amount
        pending = bank_status(vendor) == "verification_pending"
        notes = [why]
        statutory = None
        if bill["msme"]:
            statutory = bill["bill_date"] + timedelta(
                days=min(bill["payment_terms"], policy.MSME_MAX_DAYS))
            if statutory < payment_date:
                notes.append(f"MSME limit {statutory} already passed")
        if discount:
            notes.append(f"Net of 2% discount {discount} (assumed on GST-inclusive amount)")
        if pending:
            notes.append("HOLD: do not pay the changed account until verified; "
                         "amount reserved in the plan")
        lines.append({
            "proposed_payment_date": payment_date, "priority": priority,
            "vendor": bill["vendor_name"], "bill_no": bill["bill_no"],
            "bill_amount": bill["amount"], "discount": discount, "amount": amount,
            "due_date": bill["due_date"], "msme": bill["msme"],
            "msme_statutory_date": statutory,
            "approval_status": approval_status(bill), "approved_by": bill["approved_by"],
            "bank_verification_status": bank_status(vendor),
            "release_status": ("blocked_bank_verification" if pending
                               else "proposed_pending_signoff"),
            "decision_reason": "; ".join(notes)})

    blocked = sum((l["amount"] for l in lines
                   if l["release_status"] == "blocked_bank_verification"), ZERO)
    summary = {
        "opening_balance": opening_balance, "minimum_reserve": reserve,
        "available_for_payments": available, "proposed_total": committed,
        "blocked_pending_verification": blocked,
        "releasable_after_signoff": committed - blocked,
        "closing_balance_if_all_paid": opening_balance - committed,
        "reserve_met": opening_balance - committed >= reserve,
    }
    return lines, exceptions, summary


def bill_register(bills, lines, exceptions, payment_date=policy.PAYMENT_DATE):
    """Every open bill with its approval, due position and outcome in this run."""
    proposed = {line["bill_no"]: line["release_status"] for line in lines}
    window_end = payment_date + timedelta(days=6)
    register = []
    for bill in sorted(bills, key=lambda b: (b["due_date"] or date.max, b["bill_no"])):
        due = bill["due_date"]
        position = ("unknown" if due is None else
                    "past_due" if due < payment_date else
                    "due_before_next_run" if due <= window_end else "due_later")
        flags = [e["exception_type"] for e in exceptions if e["bill_no"] == bill["bill_no"]]
        register.append({
            "bill_no": bill["bill_no"], "vendor": bill["vendor_name"],
            "vendor_invoice_no": bill["vendor_invoice_no"], "amount": bill["amount"],
            "due_date": due, "due_position": position, "msme": bill["msme"],
            "approval_status": approval_status(bill), "approved_by": bill["approved_by"],
            "outcome": proposed.get(bill["bill_no"], "not_proposed"),
            "flags": ", ".join(flags)})
    return register
