from decimal import Decimal
from app.services.normalization import read_csv,parse_date,parse_amount

APPROVAL_OVERRIDES = {
    "CN-0042": {
        "approved": True,
        "approved_by": "Meera Iyer (CFO)",
        "approval_source": "Meera's follow-up email",
        "approval_reason": "Explicit approval of CN-0042"
    }
}

def normalize_credit_notes():
    rows = read_csv("credit_notes.csv")
    normalized = []
    for row in rows:
        cn_no = row["CN No"].strip()
        originalApprover = row["Approved By"].strip()
        override = APPROVAL_OVERRIDES.get(cn_no)

        if override:
            is_approved = override["approved"]
            effective_approver = override["approved_by"]
            approval_source = override["approval_source"]
        else:
            is_approved = bool(originalApprover)
            effective_approver = originalApprover or None
            approval_source = (
                "Original credit notes CSV"
                if is_approved
                else None
            )
        normalized.append({
            "credit_note_no": cn_no,
            "credit_note_date": parse_date(row["Date"]),
            "customer_code": row["Customer Code"].strip(),
            "invoice_no": row["Against Invoice"].strip(),
            "amount": parse_amount(row["Amount (incl GST)"]),
            "reason": row["Reason"].strip(),
            "original_approver": originalApprover or None,
            "effective_approver": effective_approver,
            "is_approved": is_approved,
            "approval_source": approval_source,
            "is_override": bool(override),
            "override_reason": override["approval_reason"] if override else None
        })
    return normalized

def get_approved_credit_notes():
    return [
        note
        for note in normalize_credit_notes()
        if note["is_approved"]
    ]

if __name__ == "__main__":
    notes = normalize_credit_notes()

    for note in notes:
        print(
            note["credit_note_no"],
            "| Amount:", note["amount"],
            "| Approved:", note["is_approved"],
            "| Approver:", note["effective_approver"]
        )

    approved_total = sum(
        (note["amount"] for note in notes if note["is_approved"]),
        Decimal("0")
    )

    print("\nTotal approved credit notes:", approved_total)