from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.core import policy
from app.services import normalization
from app.services.ageing import ageing_bucket, days_overdue
from app.services.approvals import normalize_credit_notes
from app.services.bank_normalization import classify_transaction
from app.services.reconciliation import APPLIED_STATUSES, reconcile, reconcile_transfers
from app.services.receivables import assess
from app.services.vendor_normalization import normalize_open_bills, normalize_vendor_master
from app.services.vendor_payments import build_payment_run

CUSTOMERS = {"C1": {"customer_code": "C1", "customer_name": "Acme Traders", "gstin": "G1",
                    "credit_days": 30, "contact_person": "Asha Rao", "notes": ""}}


def invoice(number="INV-0001", amount="1000"):
    return {"invoice_no": number, "invoice_date": date(2026, 10, 1),
            "due_date": date(2026, 10, 31), "customer_code": "C1",
            "customer_name": "Acme Traders", "customer_gstin": "G1", "credit_days": 30,
            "taxable_value": D(amount), "invoice_amount": D(amount),
            "conflicting_credit_days": [], "duplicate_row": False}


def receipt(ref, amount, text, day=5):
    return {"transaction_date": date(2026, 11, day), "description": text,
            "reference_no": ref, "deposit": D(amount), "withdrawal": D("0"),
            "closing_balance": D("0"), "source": "test",
            "transaction_type": "customer_collection"}


def credit_note(approved, amount="100"):
    return {"credit_note_no": "CN-1", "invoice_no": "INV-0001", "customer_code": "C1",
            "amount": D(amount), "is_approved": approved}


def run(receipts, notes=(), invoices=None):
    matches, ledger, exceptions = reconcile(
        receipts, invoices or [invoice()], list(notes), CUSTOMERS)
    return {m["bank_reference"]: m for m in matches}, ledger, exceptions


def by_ref(result):
    return {t["bank_reference"]: t for t in result["transactions"]}


# Classification
@pytest.mark.parametrize("text, deposit, withdrawal, expected", [
    ("NEFT CR-ACME TRADERS", "10", "0", "customer_collection"),
    ("NEFT DR-TRF TO COASTAL A/C 004400771122 SWEEP", "0", "10", "internal_transfer"),
    ("NEFT TRF FROM NORTHSTAR A/C 50100099887 SWEEP", "10", "0", "internal_transfer"),
    ("INT CR-QTRLY INTEREST ON SWEEP FD", "10", "0", "other_credit"),
    ("NEFT CR-PAO CBIC GST REFUND", "10", "0", "tax_refund"),
    ("RENT WAREHOUSE", "0", "10", "bank_debit"),
    ("UPI/CR/1/SOMEONE/payment", "10", "0", "review_required"),
])
def test_classification(text, deposit, withdrawal, expected):
    assert classify_transaction(text, D(deposit), D(withdrawal), ["Acme Traders"])[0] == expected


def test_all_36_transactions_accounted_for(result):
    assert len(result["transactions"]) == 36
    assert len({(t["source"], t["bank_reference"]) for t in result["transactions"]}) == 36


def test_transfers_and_refunds_are_not_collections(result):
    txns = by_ref(result)
    assert txns["NSB-D028"]["classification"] == "internal_transfer"
    assert txns["CSB-005"]["classification"] == "internal_transfer"
    assert txns["NSB-018"]["classification"] == "tax_refund"
    matched = {m["bank_reference"] for m in result["matches"]}
    assert not matched & {"NSB-D028", "CSB-005", "NSB-018", "NSB-006"}
    expected = sum(t["deposit"] for t in result["transactions"]
                   if t["classification"] == "customer_collection")
    assert result["metrics"]["total_customer_collections"] == expected == D("2049918.00")
    assert result["metrics"]["auto_matched_amount"] + result["metrics"]["review_amount"] == expected


def test_internal_transfer_sides_reconcile(result):
    assert not [e for e in result["exceptions"] if e["exception_type"].startswith("transfer")]
    out = dict(receipt("D1", "0", "TRF"), withdrawal=D("200"), transaction_type="internal_transfer")
    into = dict(receipt("C1", "150", "TRF"), transaction_type="internal_transfer")
    found = reconcile_transfers([out, into])
    assert found[0]["exception_type"] == "transfer_difference" and found[0]["amount"] == D("50")


def test_credits_agree_with_statement_balances(result):
    assert result["metrics"]["northstar_closing_balance"] == D("1860750.55")
    coastal = [t for t in result["transactions"] if t["source"] == "Coastal Bank PDF"]
    assert D("312450.00") + sum(t["deposit"] for t in coastal) == D("875850.00")


# Matching
def test_exact_reference_and_amount_in_any_spelling():
    for text in ("ACME TRADERS INV 0001", "ACME TRADERS INV0001", "ACME TRADERS INV-0001"):
        matches, ledger, _ = run([receipt("R1", "1000", text)])
        assert matches["R1"]["match_status"] == "matched"
        assert ledger["INV-0001"]["receipt_allocation"] == D("1000")


def test_second_receipt_for_same_invoice_is_not_allocated():
    matches, ledger, _ = run([receipt("R1", "1000", "ACME TRADERS INV-0001", 5),
                              receipt("R2", "1000", "ACME TRADERS INV-0001", 6)])
    assert matches["R2"]["match_status"] == "duplicate_suspected"
    assert matches["R2"]["matched_amount"] == 0
    assert ledger["INV-0001"]["receipt_allocation"] == D("1000")


def test_same_bank_line_twice_is_used_once():
    line = receipt("R1", "400", "ACME TRADERS INV-0001")
    _, ledger, exceptions = run([line, dict(line)])
    assert ledger["INV-0001"]["receipt_allocation"] == D("400")
    assert any(e["exception_type"] == "repeated_bank_line" for e in exceptions)


def test_vidarbha_cheque_and_repayment(result):
    matches = {m["bank_reference"]: m for m in result["matches"]}
    assert matches["NSB-005"]["match_status"] == "reversed"
    assert matches["NSB-005"]["matched_amount"] == 0
    assert matches["NSB-019"]["matched_amount"] == D("39900.00")
    assert matches["NSB-019"]["review_required"]


def test_patil_second_receipt_flagged(result):
    matches = {m["bank_reference"]: m for m in result["matches"]}
    assert matches["NSB-013"]["match_status"] == "duplicate_suspected"


def test_approved_and_unapproved_credit_notes():
    line = receipt("R1", "900", "ACME TRADERS INV-0001")
    matches, ledger, _ = run([line], [credit_note(True)])
    assert matches["R1"]["match_status"] == "matched"
    assert ledger["INV-0001"]["credit_note_adjustment"] == D("100")
    matches, ledger, exceptions = run([line], [credit_note(False)])
    assert matches["R1"]["match_status"] == "partial_match"
    assert ledger["INV-0001"]["credit_note_adjustment"] == 0
    assert any(e["exception_type"] == "credit_note_not_applied" for e in exceptions)


def test_cn_0042_override_is_recorded_regardless_of_row_order(monkeypatch):
    from app.services import approvals
    rows = approvals.read_csv("credit_notes.csv")
    monkeypatch.setattr(approvals, "read_csv", lambda _: [r for r in rows if r["CN No"] == "CN-0042"])
    note = normalize_credit_notes()[0]
    assert note["is_approved"] and note["is_override"] and note["original_approver"] is None


def test_blank_approver_without_override_is_unapproved(monkeypatch):
    from app.services import approvals
    row = dict(approvals.read_csv("credit_notes.csv")[0], **{"Approved By": ""})
    monkeypatch.setattr(approvals, "read_csv", lambda _: [row])
    assert not normalize_credit_notes()[0]["is_approved"]


def test_partial_needs_a_reference_and_unmatched_stays_visible():
    matches, ledger, _ = run([receipt("R1", "400", "ACME TRADERS"),
                              receipt("R2", "999", "UNKNOWN PAYER")])
    assert {m["match_status"] for m in matches.values()} == {"unmatched"}
    assert ledger["INV-0001"]["receipt_allocation"] == 0


def test_fuzzy_name_only_proposes():
    matches, ledger, _ = run([receipt("R1", "1000", "UPI/ASHA R/payment")])
    assert matches["R1"]["match_status"] == "review_required"
    assert matches["R1"]["proposed_invoices"] == "INV-0001"
    assert ledger["INV-0001"]["receipt_allocation"] == 0


def test_multi_invoice_receipt_is_not_applied():
    matches, ledger, _ = run([receipt("R1", "3000", "ACME TRADERS INV-0001 INV-0002")],
                             invoices=[invoice(), invoice("INV-0002", "2000")])
    assert matches["R1"]["match_status"] == "review_required"
    assert all(i["receipt_allocation"] == 0 for i in ledger.values())


def test_wrong_reference_is_not_applied(result):
    match = next(m for m in result["matches"] if m["bank_reference"] == "NSB-016")
    assert match["matched_amount"] == 0 and match["proposed_invoices"] == "INV-1034"


def test_allocations_never_exceed_collectible_balance(result):
    for row in result["ageing"]:
        assert row["outstanding"] >= 0
        assert (row["receipt_allocation"] + row["deduction_adjustment"]
                <= row["invoice_amount"] - row["credit_note_adjustment"])


def test_each_receipt_allocated_once_and_totals_agree(result):
    used = [r for row in result["ageing"] for r in row["receipts"].split(", ") if r]
    assert len(used) == len(set(used))
    applied = sum(m["matched_amount"] for m in result["matches"]
                  if m["match_status"] in APPLIED_STATUSES)
    assert applied == sum(row["receipt_allocation"] for row in result["ageing"])


# Ageing and risk
@pytest.mark.parametrize("days, bucket", [(0, "Not Due"), (1, "1-30"), (30, "1-30"),
                                          (31, "31-60"), (60, "31-60"), (61, "61-90"),
                                          (90, "61-90"), (91, "90+")])
def test_ageing_buckets(days, bucket):
    due = policy.AS_OF_DATE - timedelta(days=days)
    assert ageing_bucket(days_overdue(due)) == bucket


def test_register_duplicate_and_shree_balaji_terms(result):
    rows = result["ageing"]
    assert len([r for r in rows if r["source"].startswith("Head office")]) == 32
    repeated = [r for r in rows if r["invoice_no"] == "INV-1027"]
    assert [r["included_in_totals"] for r in repeated] == [True, False]
    balaji = next(r for r in rows if r["invoice_no"] == "INV-1029")
    assert (balaji["customer_code"], balaji["credit_days"], balaji["days_overdue"]) == ("C01", 30, 5)
    assert "conflicting credit days" in balaji["notes"]


def test_unconfirmed_receipts_soften_a_hold():
    assert assess(D("200000"), 45, D("0"), False, 0, [])[0] == "credit_hold_review"
    assert assess(D("200000"), 45, D("250000"), False, 1, [])[0] == "monitor"
    assert assess(D("0"), 0, D("0"), False, 0, [])[0] == "normal"


# Vendor payments
def payment_run(opening="1860750.55"):
    return build_payment_run(normalize_open_bills(), normalize_vendor_master(), [], D(opening))


@pytest.mark.parametrize("opening", ["900000", "1000000", "1200000", "1500000", "9000000"])
def test_reserve_is_never_breached(opening):
    lines, _, summary = payment_run(opening)
    assert sum(l["amount"] for l in lines) <= max(D(opening) - policy.MIN_RESERVE, D("0"))
    if D(opening) >= policy.MIN_RESERVE:
        assert summary["reserve_met"]
    else:
        assert not lines


def test_sharma_changed_account_is_never_releasable(result):
    sharma = [l for l in result["payments"] if l["vendor"] == "Sharma Packaging"]
    assert [l["bill_no"] for l in sharma] == ["B-506"]
    assert sharma[0]["amount"] == D("164000")
    assert sharma[0]["bank_verification_status"] == "verification_pending"
    assert sharma[0]["release_status"] == "blocked_bank_verification"


def test_paid_duplicate_unapproved_and_short_delivery_excluded(result):
    proposed = {l["bill_no"] for l in result["payments"]}
    assert proposed == {"B-506", "B-508", "B-511", "B-515"}
    reasons = {(e["bill_no"], e["exception_type"]) for e in result["vendor_exceptions"]}
    assert {("B-503", "already_paid"), ("B-512", "already_paid"), ("B-509", "duplicate_bill"),
            ("B-510", "not_approved"), ("B-513", "goods_receipt_discrepancy")} <= reasons


def test_csv_reader_rejects_malformed_rows(tmp_path, monkeypatch):
    (tmp_path / "bad.csv").write_text("a,b\n1\n")
    monkeypatch.setattr(normalization, "DATA_DIR", tmp_path)
    with pytest.raises(ValueError):
        normalization.read_csv("bad.csv")


def test_source_files_are_not_modified():
    from app.services.pipeline import run_pipeline
    folder = normalization.DATA_DIR
    before = {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}
    run_pipeline()
    assert before == {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}


# Nagpur branch invoices
def test_nagpur_invoices_and_receipts(result):
    rows = {r["invoice_no"]: r for r in result["ageing"] if r["source"].startswith("Nagpur")}
    assert set(rows) == {"NGP-0087", "NGP-0089", "NGP-0090", "NGP-0091"}
    assert rows["NGP-0087"]["outstanding"] == 0 and rows["NGP-0091"]["outstanding"] == 0
    assert rows["NGP-0089"]["outstanding"] == D("2000.00")
    assert rows["NGP-0090"]["outstanding"] == D("21000.00")
    assert rows["NGP-0090"]["due_date"] is None and rows["NGP-0090"]["ageing_bucket"] == "Unknown"
    matches = {m["bank_reference"]: m for m in result["matches"]}
    assert not matches["CSB-001"]["review_required"] and not matches["CSB-004"]["review_required"]
    assert matches["CSB-003"]["match_status"] == "partial_match"
    assert matches["CSB-003"]["review_required"] and "55020" in matches["CSB-003"]["reason"]


def test_customer_summary_agrees_with_invoice_ageing(result):
    assert (sum(c["total_outstanding"] for c in result["customers"])
            == result["metrics"]["total_outstanding"])
    wardha = next(c for c in result["customers"] if c["customer_name"] == "Wardha Kirana Stores")
    assert wardha["risk_classification"] == "monitor"


def test_scan_transcription_is_tied_to_the_exact_file(tmp_path):
    from app.services.nagpur_ingestion import _transcription
    other = tmp_path / "NGP-0091_scan.pdf"
    other.write_bytes(b"a different file")
    with pytest.raises(ValueError):
        _transcription(other)


def test_bill_register_lists_every_open_bill(result):
    register = {b["bill_no"]: b for b in result["bill_register"]}
    assert len(register) == len(normalize_open_bills()) == 10
    assert register["B-510"]["approval_status"] == "not_approved"
    assert register["B-506"]["outcome"] == "blocked_bank_verification"
    assert register["B-514"]["due_position"] == "due_later"
