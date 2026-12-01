"""Read-only finance dashboard. Every rerun recalculates from the files in data/."""

import hmac
from datetime import date
from decimal import Decimal

import pandas as pd
import streamlit as st

from app.core import policy
from app.services.ageing import BUCKETS
from app.services.pipeline import run_pipeline

st.set_page_config(page_title="Dextroz Finance", layout="wide")


def inr(value):
    """Indian digit grouping, e.g. Rs 14,21,890.00."""
    if value is None or value == "":
        return ""
    sign = "-" if value < 0 else ""
    whole, paise = f"{abs(Decimal(value)):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return f"{sign}₹{','.join(groups + [tail])}.{paise}"


def show(rows, columns=None, key=None):
    """Display rows; money is formatted as text so Decimal precision is kept."""
    if not rows:
        st.caption("Nothing to show.")
        return
    def cell(value):
        if isinstance(value, Decimal):
            return inr(value)
        if isinstance(value, bool):
            return "Yes" if value else "No"
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, list):
            return ", ".join(map(str, value))
        return "" if value is None else str(value)
    columns = columns or list(rows[0])
    st.dataframe(pd.DataFrame([{c: cell(r.get(c)) for c in columns} for r in rows]),
                 hide_index=True, width="stretch", key=key)


def pick(rows, field, label, key):
    options = sorted({str(r[field]) for r in rows})
    chosen = st.multiselect(label, options, key=key, placeholder="All")
    return [r for r in rows if not chosen or str(r[field]) in chosen]


def require_password():
    """Ask for a password only when APP_PASSWORD is set in Streamlit secrets."""
    try:
        expected = st.secrets.get("APP_PASSWORD", "")
    except FileNotFoundError:
        expected = ""
    if not expected:
        return
    entered = st.text_input("Password", type="password")
    if not hmac.compare_digest(entered.encode(), str(expected).encode()):
        if entered:
            st.error("Wrong password.")
        st.stop()


require_password()

try:
    data = run_pipeline()
except (ValueError, FileNotFoundError, KeyError) as error:
    st.error(f"Source data problem, so no figures are shown: {error}")
    st.stop()

metrics, pay = data["metrics"], data["payment_summary"]
st.title("Saffron Valley Foods: finance review")
st.caption(f"Balances as of {policy.AS_OF_DATE:%d %b %Y}. Proposal and review only: "
           "no money is moved and nothing is posted to Tally.")
if st.sidebar.button("Recalculate from source files"):
    st.rerun()
st.sidebar.caption("Figures are rebuilt from data/ on every interaction.")

tabs = st.tabs(["Overview", "Bank reconciliation", "Customer ageing",
                "Vendor payments", "Audit and decisions"])

with tabs[0]:
    cards = [
        ("Customer collections (Nov)", inr(metrics["total_customer_collections"])),
        (f"Auto-matched ({metrics['auto_matched_count']})", inr(metrics["auto_matched_amount"])),
        (f"Needs review ({metrics['review_count']})", inr(metrics["review_amount"])),
        ("Customer outstanding", inr(metrics["total_outstanding"])),
        ("Overdue outstanding", inr(metrics["overdue_outstanding"])),
        ("Northstar closing balance", inr(metrics["northstar_closing_balance"])),
        ("Proposed Friday payments", inr(metrics["proposed_payments"])),
        ("Balance after proposal", inr(pay["closing_balance_if_all_paid"])),
    ]
    for start in (0, 4):
        for column, (label, value) in zip(st.columns(4), cards[start:start + 4]):
            column.metric(label, value)
    if metrics["reserve_met"]:
        st.success(f"Minimum reserve of {inr(policy.MIN_RESERVE)} is met by the proposal.")
    else:
        st.error(f"Minimum reserve of {inr(policy.MIN_RESERVE)} is NOT met.")
    branch = sum((r["outstanding"] for r in data["ageing"]
                  if r["source"].startswith("Nagpur")), Decimal("0"))
    st.warning(f"Outstanding includes {inr(branch)} from Nagpur branch invoices that are not "
               "yet in head office books. It is not reduced by receipts that were not applied.")
    for item in data["vendor_exceptions"]:
        if item["exception_type"] == "bank_verification_pending" and "DOMAIN" in item["detail"]:
            st.error(f"{item['vendor']} ({item['bill_no']}): {item['detail']}")

with tabs[1]:
    rows = pick(data["transactions"], "classification", "Classification", "f_class")
    rows = pick(rows, "source", "Source", "f_source")
    rows = pick(rows, "match_status", "Match status", "f_match")
    st.caption(f"{len(rows)} of {len(data['transactions'])} transactions")
    show(rows, key="bank")
    st.subheader("Receipt matching")
    st.caption("Only 'matched' and 'partial_match' reduce a balance. "
               "'proposed_invoices' are suggestions and are not applied.")
    show(data["matches"], ["bank_reference", "transaction_date", "receipt_amount", "customer",
                           "invoice_reference", "proposed_invoices", "matched_amount",
                           "deduction_amount", "match_status", "match_rule", "confidence",
                           "review_required", "reason"], key="matches")
    st.subheader("Duplicates, reversals and unmatched receipts")
    show([m for m in data["matches"]
          if m["match_status"] in ("duplicate_suspected", "reversed", "unmatched")],
         ["bank_reference", "receipt_amount", "customer", "invoice_reference",
          "match_status", "reason"], key="problems")

with tabs[2]:
    st.subheader("Supply-risk review before "
                 f"{policy.NEXT_SUPPLY_DATE:%A %d %b}")
    st.caption("A recommendation to review, not a block. Thresholds are in app/core/policy.py.")
    risk = pick(data["customers"], "risk_classification", "Risk", "f_risk")
    show(risk, ["risk_classification", "customer_codes", "customer_name", "credit_days",
                "total_outstanding", "overdue_outstanding", "oldest_overdue_days",
                "overdue_invoice_count", "unconfirmed_receipts", "evidence"], key="risk")
    st.subheader("Ageing by customer")
    show([c for c in risk if c["total_outstanding"]],
         ["customer_name"] + [f"bucket_{b}" for b in BUCKETS + ["Unknown"]]
         + ["total_outstanding"],
         key="buckets")
    st.subheader("Invoices")
    invoices = pick(data["ageing"], "customer_name", "Customer", "f_cust")
    invoices = pick(invoices, "source", "Invoice source", "f_isource")
    invoices = pick(invoices, "ageing_bucket", "Ageing bucket", "f_bucket")
    show(invoices, key="ageing")

with tabs[3]:
    for column, (label, value) in zip(st.columns(4), [
            ("Available above reserve", inr(pay["available_for_payments"])),
            ("Proposed", inr(pay["proposed_total"])),
            ("Of which blocked (bank check)", inr(pay["blocked_pending_verification"])),
            ("Releasable after sign-off", inr(pay["releasable_after_signoff"]))]):
        column.metric(label, value)
    st.subheader("Who gets paid first")
    st.markdown(
        "**First, a bill must qualify:** not already paid, not a duplicate, approval recorded, "
        "no goods-receipt shortfall.\n\n"
        "**Then, in this order** (oldest due date first within each):\n"
        "1. MSME, past due on the payment date\n"
        "2. MSME, due before the next run\n"
        "3. Other vendors, past due\n"
        "4. Other vendors, due before the next run\n"
        "5. Early-payment discount still available\n\n"
        f"A bill that would take Northstar below {inr(policy.MIN_RESERVE)} is deferred. "
        "A vendor whose bank details changed stays **blocked** until independently verified.")
    st.subheader(f"Proposed run: {policy.PAYMENT_DATE:%A %d %b %Y}")
    if st.toggle("MSME only", key="msme_only"):
        show([p for p in data["payments"] if p["msme"]], key="run")
    else:
        show(data["payments"], key="run")
    st.subheader("All open bills: approval and due position")
    st.caption("Due position is measured at the proposed payment date. A recorded approver "
               "is not proof of authority.")
    bills = pick(data["bill_register"], "approval_status", "Approval", "f_approval")
    bills = pick(bills, "due_position", "Due position", "f_due")
    show(bills, key="register")
    st.subheader("Excluded, held or flagged bills")
    show(pick(data["vendor_exceptions"], "exception_type", "Reason", "f_vex"), key="vex")
    st.subheader("Bank verification warnings")
    for item in data["vendor_exceptions"]:
        if item["exception_type"] == "bank_verification_pending":
            st.warning(f"{item['bill_no']} {item['vendor']}: {item['detail']}")

with tabs[4]:
    st.subheader("Approval and master-data overrides")
    show(data["overrides"], key="overrides")
    st.subheader("Credit notes")
    show(data["credit_notes"], ["credit_note_no", "invoice_no", "amount", "is_approved",
                                "original_approver", "effective_approver",
                                "approval_source"], key="cn")
    st.subheader("Matching rules")
    st.markdown(
        "1. Invoice reference + exact balance, payer identified.\n"
        "2. Reference + difference explained by an approved credit note, 194Q TDS, "
        "or an eligible 2/10 discount.\n"
        "3. Exact customer + exact balance + dated before receipt, only one candidate.\n"
        "4. Fuzzy name: suggests candidates only. Nothing is applied.\n\n"
        "Short payments quoting one invoice are applied and flagged. Multi-invoice "
        "receipts, conflicts and duplicates are never applied automatically.")
    st.subheader("Manual review queue and data-quality warnings")
    show(pick(data["exceptions"], "exception_type", "Type", "f_ex"), key="exceptions")
