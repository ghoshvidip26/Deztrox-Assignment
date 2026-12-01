from datetime import timedelta
from app.services.normalization import read_csv,parse_date,parse_amount

MSME_OVERRIDES = {
    "V01": True,  # Nashik Spice Mills
    "V02": True,  # Sharma Packaging
    "V06": True,  # Rathi Chillies Traders
}

def normalize_vendor_master():
    rows = read_csv("vendor_master.csv")
    vendors = {}

    for row in rows:
        code = row["Vendor Code"].strip()

        original_msme = row["MSME (Udyam)"].strip().lower()

        if code in MSME_OVERRIDES:
            is_msme = MSME_OVERRIDES[code]
            msme_source = "CFO-provided correction"
        else:
            is_msme = original_msme in ["yes", "true", "registered"]
            msme_source = "Original vendor master"
        vendors[code] = {
            "vendor_code": code,
            "vendor_name": row["Vendor Name"].strip(),
            "gstin": row["GSTIN"].strip(),
            "payment_terms": int(row["Payment Terms (days)"]),
            "msme": is_msme,
            "msme_source": msme_source,
            "bank_account_last4": row["Bank A/c (last 4)"].strip(),
            "bank_details_changed_on": parse_date(
                row["Bank Details Changed On"]
            ),
            "change_requested_via": row["Change Requested Via"].strip(),
            "accounts_email": row["Accounts Email"].strip(),
            "early_pay_discount": row["Early Pay Discount"].strip()
        }
    return vendors

def normalize_open_bills():
    rows = read_csv("ap_open_bills.csv")
    vendors = normalize_vendor_master()

    normalized = []

    for row in rows:
        vendor_code = row["Vendor Code"].strip()
        vendor = vendors.get(vendor_code)

        bill_date = parse_date(row["Bill Date"])

        if vendor:
            payment_terms = vendor["payment_terms"]
            due_date = bill_date + timedelta(days=payment_terms)
        else:
            payment_terms = None
            due_date = None

        normalized.append({
            "bill_no": row["Bill No"].strip(),
            "vendor_code": vendor_code,
            "vendor_name": (
                vendor["vendor_name"] if vendor else None
            ),
            "vendor_invoice_no": row["Vendor Invoice No"].strip(),
            "bill_date": bill_date,
            "due_date": due_date,
            "payment_terms": payment_terms,
            "amount": parse_amount(row["Amount (incl GST)"]),
            "approved_by": row["Approved By"].strip() or None,
            "is_approved": bool(row["Approved By"].strip()),
            "msme": vendor["msme"] if vendor else None,
            "po_no": row["PO No"].strip(),
            "grn_note": row["GRN Note"].strip(),
            "bank_details_verified": (
                False
                if vendor and vendor["bank_details_changed_on"]
                else None
            )
        })

    return normalized


if __name__ == "__main__":
    vendors = normalize_vendor_master()
    bills = normalize_open_bills()

    print("Total vendors:", len(vendors))
    print("Total open bills:", len(bills))

    print("\nVendor details:")

    for vendor in vendors.values():
        print(
            vendor["vendor_code"],
            "|",
            vendor["vendor_name"],
            "| MSME:",
            vendor["msme"]
        )

    print("\nFirst 3 open bills:")

    for bill in bills[:3]:
        print(bill)
