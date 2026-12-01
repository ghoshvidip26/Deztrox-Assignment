"""Deterministic matching of customer receipts to invoices.

Only receipts with match_status "matched" or "partial_match" reduce a balance.
Everything else is a proposal or an exception and changes nothing.
"""

import re
from decimal import Decimal
from difflib import SequenceMatcher
from itertools import combinations

from app.core import policy
from app.services.bank_normalization import (
    CUSTOMER_COLLECTION, INTERNAL_TRANSFER, REVIEW_REQUIRED,
    CHEQUE_REF, find_bounced_cheques, invoice_refs, name_key, normalize_name,
)

ZERO = Decimal("0")
CENT = Decimal("0.01")
APPLIED_STATUSES = {"matched", "partial_match"}


def build_ledger(invoices, credit_notes, customers):
    """One entry per unique invoice, with approved credit notes applied."""
    ledger, exceptions = {}, []
    for inv in invoices:
        if inv.get("duplicate_row"):
            exceptions.append(_exception(
                "duplicate_invoice_row", "high", inv["invoice_no"],
                inv["customer_name"], inv["invoice_no"], inv["invoice_amount"],
                "Voucher appears twice in the sales register; counted once",
                "Confirm in Tally and remove the repeated entry"))
            continue
        ledger[inv["invoice_no"]] = {
            **inv, "credit_note_adjustment": ZERO, "receipt_allocation": ZERO,
            "deduction_adjustment": ZERO, "credit_notes": [], "receipts": [],
        }

    gstin_by_code = {c["customer_code"]: c["gstin"] for c in customers.values()}
    for note in credit_notes:
        inv = ledger.get(note["invoice_no"])
        problem = None
        if not note["is_approved"]:
            problem = "Not approved: balance left unreduced"
        elif inv is None:
            problem = "Approved, but the invoice is not in the sales register"
        elif gstin_by_code.get(note["customer_code"]) != inv["customer_gstin"]:
            problem = "Customer code does not match the invoice's customer"
        elif note["amount"] > balance(inv):
            problem = "Exceeds the invoice balance; not applied"
        if problem:
            exceptions.append(_exception(
                "credit_note_not_applied", "high", note["credit_note_no"],
                inv["customer_name"] if inv else note["customer_code"],
                note["invoice_no"], note["amount"], problem,
                "Approver to decide"))
            continue
        inv["credit_note_adjustment"] += note["amount"]
        inv["credit_notes"].append(note["credit_note_no"])
    return ledger, exceptions


def balance(inv):
    return (inv["invoice_amount"] - inv["credit_note_adjustment"]
            - inv["receipt_allocation"] - inv["deduction_adjustment"])


def _exception(kind, severity, reference, customer, invoice, amount, detail, action):
    return {"exception_type": kind, "severity": severity, "reference": reference,
            "customer": customer, "invoice_no": invoice, "amount": amount,
            "detail": detail, "action_required": action}


def _aliases(customers):
    """Narration name -> GSTIN. Records sharing a GSTIN are one legal customer."""
    return {name_key(c["customer_name"]): c["gstin"] for c in customers.values()}


def identify_payer(description, customers):
    """Exact customer identity from the narration, else None."""
    narration = f" {normalize_name(description)} "
    found = {gstin for key, gstin in _aliases(customers).items()
             if f" {key} " in narration}
    return found.pop() if len(found) == 1 else None


def fuzzy_candidates(description, customers, threshold=0.65):
    """Possible payers, for a human to check. Never used to apply money."""
    words = normalize_name(description).split()
    scores = {}
    for customer in customers.values():
        for label in (customer["customer_name"], customer.get("contact_person", "")):
            key = name_key(label)
            size = len(key.split())
            for i in range(len(words) - size + 1) if size else ():
                score = SequenceMatcher(None, " ".join(words[i:i + size]), key).ratio()
                gstin = customer["gstin"]
                if score >= threshold and score > scores.get(gstin, 0):
                    scores[gstin] = score
    return sorted(scores, key=scores.get, reverse=True)


def _group_note(description, gstin, customers):
    """Payer is a group company that the customer master itself documents."""
    narration = f" {normalize_name(description)} "
    for c in customers.values():
        match = re.search(r"Group company of (.+)", c.get("notes", ""))
        if c["gstin"] == gstin and match and f" {name_key(match.group(1))} " in narration:
            return match.group(1)
    return None


def _has_note(gstin, text, customers):
    return any(text in c.get("notes", "") for c in customers.values()
               if c["gstin"] == gstin)


def _explain_shortfall(inv, shortfall, txn, customers):
    """A deduction documented in the master that equals the shortfall exactly."""
    gstin = inv["customer_gstin"]
    tds = (inv["taxable_value"] * policy.TDS_194Q_RATE).quantize(CENT)
    if _has_note(gstin, "194Q", customers) and shortfall == tds:
        return f"TDS u/s 194Q (0.1% of taxable value) = {tds}; check Form 26AS"
    discount = (inv["invoice_amount"] * policy.EARLY_PAY_RATE).quantize(CENT)
    days = (txn["transaction_date"] - inv["invoice_date"]).days
    if (_has_note(gstin, "2/10", customers) and shortfall == discount
            and days <= policy.EARLY_PAY_DAYS):
        return f"2% early-payment discount = {discount}, paid in {days} days"
    return None


def _record(txn, **values):
    base = {
        "bank_reference": txn["reference_no"], "source": txn["source"],
        "transaction_date": txn["transaction_date"], "description": txn["description"],
        "receipt_amount": txn["deposit"], "customer": "", "customer_gstin": "",
        "invoice_reference": "", "proposed_invoices": "", "matched_amount": ZERO,
        "deduction_amount": ZERO, "match_status": "unmatched", "match_rule": "",
        "confidence": "none", "reason": "", "review_required": True,
    }
    base.update(values)
    return base


def _apply(txn, inv, deduction):
    inv["receipt_allocation"] += txn["deposit"]
    inv["deduction_adjustment"] += deduction
    inv["receipts"].append(txn["reference_no"])


def _match_reference(txn, ref, ledger, customers):
    """Priorities 1 and 2: a single quoted invoice reference."""
    inv = ledger.get(ref)
    payer = identify_payer(txn["description"], customers)
    if inv is None:
        return _record(txn, invoice_reference=ref, customer_gstin=payer or "",
                       reason=f"{ref} is not among the supplied invoices (missing input)")

    who = {"customer": inv["customer_name"], "customer_gstin": inv["customer_gstin"],
           "invoice_reference": ref}
    group = _group_note(txn["description"], inv["customer_gstin"], customers)
    if payer != inv["customer_gstin"] and not group:
        return _record(txn, invoice_reference=ref, customer_gstin=payer or "",
                       match_status="review_required",
                       reason=f"Quotes {ref}, which belongs to {inv['customer_name']}, "
                              "but the narration does not identify that customer")

    due = balance(inv)
    if due <= 0:
        earlier = ", ".join(inv["receipts"]) or "earlier adjustments"
        return _record(txn, **who, match_status="duplicate_suspected",
                       reason=f"{ref} is already settled by {earlier}; not allocated again")
    if txn["deposit"] > due:
        return _record(txn, **who, match_status="review_required",
                       reason=f"Receipt exceeds the balance of {due} on {ref}")

    shortfall = due - txn["deposit"]
    notes, deduction, status, review, confidence = [], ZERO, "matched", False, "high"
    if shortfall == 0 and inv["credit_note_adjustment"]:
        rule = "2: reference + approved credit note"
        notes.append(f"Balance net of {', '.join(inv['credit_notes'])}")
    elif shortfall == 0:
        rule = "1: reference + exact amount"
    else:
        explanation = _explain_shortfall(inv, shortfall, txn, customers)
        if explanation:
            rule = "2: reference + documented deduction"
            deduction = shortfall
            notes.append(explanation)
        else:
            rule = "partial: clear reference and amount"
            status, review, confidence = "partial_match", True, "medium"
            notes.append(f"Short by {shortfall} with no approved reason; still outstanding")
    if inv.get("computed_total", inv["invoice_amount"]) != inv["invoice_amount"]:
        review, confidence = True, "low" if status != "matched" else "medium"
        notes.append(f"{ref} prints {inv['invoice_amount']} but its taxable value and tax "
                     f"add to {inv['computed_total']}; confirm the correct total")
    if group:
        review, confidence = True, "medium"
        notes.append(f"Paid by group company {group} (noted in customer master)")
    if CHEQUE_REF.search(txn["description"].upper()):
        review = True
        notes.append("Replacement for a dishonoured cheque; confirm against the return")
    record = _record(txn, **who, matched_amount=txn["deposit"],
                     deduction_amount=deduction, match_status=status, match_rule=rule,
                     confidence=confidence, review_required=review,
                     reason="; ".join(notes) or "Reference and amount agree")
    _apply(txn, inv, deduction)
    return record


def _open_invoices(ledger, gstin, on_date):
    return [i for i in ledger.values() if i["customer_gstin"] == gstin
            and balance(i) > 0 and i["invoice_date"] <= on_date]


def _match_amount(txn, ledger, customers):
    """Priority 3: exact identity, exact amount, exactly one dated candidate."""
    payer = identify_payer(txn["description"], customers)
    if not payer:
        return None
    hits = [i for i in _open_invoices(ledger, payer, txn["transaction_date"])
            if balance(i) == txn["deposit"]]
    if len(hits) != 1:
        return None
    inv = hits[0]
    record = _record(
        txn, customer=inv["customer_name"], customer_gstin=payer,
        invoice_reference=inv["invoice_no"], matched_amount=txn["deposit"],
        match_status="matched", match_rule="3: customer + amount + date",
        confidence="medium", review_required=False,
        reason="Only open invoice of this customer with this exact balance")
    _apply(txn, inv, ZERO)
    return record


def _propose(txn, ledger, customers, reason=None):
    """Candidates for a human. Nothing is applied."""
    exact = identify_payer(txn["description"], customers)
    gstins = [exact] if exact else fuzzy_candidates(txn["description"], customers)
    for gstin in gstins:
        open_items = _open_invoices(ledger, gstin, txn["transaction_date"])
        hits = [i["invoice_no"] for i in open_items if balance(i) == txn["deposit"]]
        if hits:
            how = "exact" if exact else "fuzzy"
            return _record(
                txn, customer=open_items[0]["customer_name"], customer_gstin=gstin,
                proposed_invoices=", ".join(hits), match_status="review_required",
                confidence="low",
                reason=reason or f"Candidate from {how} name and amount; confirm payer")
    return _record(txn, customer_gstin=exact or "",
                   reason=reason or "No invoice explains this receipt")


def _multi_invoice(txn, refs, ledger, customers):
    payer = identify_payer(txn["description"], customers)
    proposal = ""
    if payer:
        items = _open_invoices(ledger, payer, txn["transaction_date"])
        if refs:
            items = [i for i in items if i["invoice_no"] in refs]
        fits = [c for size in range(2, len(items) + 1)
                for c in combinations(items, size)
                if sum(balance(i) for i in c) == txn["deposit"]]
        if len(fits) == 1:
            proposal = ", ".join(i["invoice_no"] for i in fits[0])
    return _record(
        txn, customer_gstin=payer or "", proposed_invoices=proposal,
        match_status="review_required", confidence="low",
        reason="Receipt covers several invoices; allocation needs confirmation"
               + (" (one combination sums exactly)" if proposal else ""))


def reconcile(transactions, invoices, credit_notes, customers):
    """Return (match records, invoice ledger, exceptions)."""
    ledger, exceptions = build_ledger(invoices, credit_notes, customers)
    ordered = sorted(transactions,
                     key=lambda t: (t["transaction_date"], t["reference_no"]))
    bounced = find_bounced_cheques(ordered)
    records, later, seen = {}, [], set()
    receipts = []

    for txn in ordered:
        if txn["deposit"] <= 0 or txn["transaction_type"] not in (
                CUSTOMER_COLLECTION, REVIEW_REQUIRED):
            continue
        key = (txn["source"], txn["reference_no"])
        if key in seen:
            exceptions.append(_exception(
                "repeated_bank_line", "high", txn["reference_no"], "", "",
                txn["deposit"], "Same bank line supplied twice; used once",
                "Check the statement files"))
            continue
        seen.add(key)
        receipts.append(txn)

    # Pass 1: quoted references (and receipts that must never auto-match)
    for txn in receipts:
        text = txn["description"].upper()
        cheque = CHEQUE_REF.search(text)
        refs = invoice_refs(text)
        key = (txn["source"], txn["reference_no"])
        returned = bounced.get((cheque.group(1), txn["deposit"])) if cheque else None

        if returned and "CHQ DEP" in text:
            payer = identify_payer(text, customers)
            records[key] = _record(
                txn, customer_gstin=payer or "", match_status="reversed",
                confidence="high",
                reason=f"Cheque {cheque.group(1)} returned unpaid ({returned}); not allocated")
        elif len(refs) > 1 or re.search(r"\bBILLS\b", text):
            records[key] = None
            later.append((txn, refs))
        elif refs:
            records[key] = _match_reference(txn, refs[0], ledger, customers)
        else:
            later.append((txn, None))

    # Pass 2: identity + amount, only after references have claimed their invoices
    leftovers = []
    for txn, refs in later:
        key = (txn["source"], txn["reference_no"])
        if refs is None:
            record = _match_amount(txn, ledger, customers)
            if record:
                records[key] = record
                continue
        leftovers.append((txn, refs))

    # Pass 3: proposals against what is still open
    for txn, refs in leftovers:
        key = (txn["source"], txn["reference_no"])
        records[key] = (_propose(txn, ledger, customers) if refs is None
                        else _multi_invoice(txn, refs, ledger, customers))

    # A reference conflict gets a candidate under the payer who actually appears
    for txn in receipts:
        key = (txn["source"], txn["reference_no"])
        record = records[key]
        if record["match_status"] == "review_required" and record["reason"].startswith("Quotes"):
            candidate = _propose(txn, ledger, customers, reason=record["reason"])
            candidate["invoice_reference"] = record["invoice_reference"]
            candidate["match_status"] = "review_required"
            records[key] = candidate

    names = {}
    for c in customers.values():
        names.setdefault(c["gstin"], c["customer_name"])
    result = [records[(t["source"], t["reference_no"])] for t in receipts]
    for record in result:
        if not record["customer"] and record["customer_gstin"]:
            record["customer"] = names.get(record["customer_gstin"], "")
        if record["review_required"]:
            exceptions.append(_exception(
                record["match_status"],
                "high" if record["match_status"] in
                ("duplicate_suspected", "unmatched", "reversed") else "medium",
                record["bank_reference"], record["customer"],
                record["invoice_reference"] or record["proposed_invoices"],
                record["receipt_amount"], record["reason"], "Finance review"))

    exceptions += reconcile_transfers(ordered)
    return result, ledger, exceptions


def reconcile_transfers(transactions, max_days=3):
    """Pair each internal transfer debit with its credit; report any gap."""
    moves = [t for t in transactions if t["transaction_type"] == INTERNAL_TRANSFER]
    credits = [t for t in moves if t["deposit"] > 0]
    exceptions = []
    for debit in (t for t in moves if t["withdrawal"] > 0):
        near = [c for c in credits
                if abs((c["transaction_date"] - debit["transaction_date"]).days) <= max_days]
        if not near:
            exceptions.append(_exception(
                "transfer_unpaired", "high", debit["reference_no"], "", "",
                debit["withdrawal"], "Transfer out with no matching credit",
                "Confirm with the receiving bank"))
            continue
        credit = min(near, key=lambda c: abs(c["deposit"] - debit["withdrawal"]))
        credits.remove(credit)
        difference = debit["withdrawal"] - credit["deposit"]
        if difference:
            exceptions.append(_exception(
                "transfer_difference", "high",
                f"{debit['reference_no']}/{credit['reference_no']}", "", "",
                difference, "Transfer sides differ", "Investigate"))
    for credit in credits:
        exceptions.append(_exception(
            "transfer_unpaired", "high", credit["reference_no"], "", "",
            credit["deposit"], "Transfer in with no matching debit",
            "Confirm with the sending bank"))
    return exceptions
