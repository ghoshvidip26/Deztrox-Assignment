import csv
from pathlib import Path
from datetime import datetime,timedelta
from decimal import Decimal,InvalidOperation

BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR/"data"

def read_csv(filename):
    file_path = DATA_DIR/filename

    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    with open(file_path,mode="r",newline="",encoding="utf-8-sig") as file:
        reader = csv.reader(file)
        headers = [header.strip() for header in next(reader, [])]
        rows = []
        for line_number, row in enumerate(reader, start=2):
            if not row:
                continue
            if len(row) != len(headers):
                raise ValueError(
                    f"{filename} line {line_number}: expected "
                    f"{len(headers)} columns, got {len(row)}"
                )
            rows.append(dict(zip(headers, row)))
    return rows

def parse_date(value):
    if not value or not value.strip():
        return None

    formats = [
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%d-%b-%Y",
        "%d-%B-%Y"
    ]

    for date_format in formats:
        try:
            return datetime.strptime(
                value.strip(), date_format
            ).date()
        except ValueError:
            continue

    raise ValueError(f"Unsupported date format: {value}")

def parse_amount(value):
    if not value or not value.strip():
        return Decimal("0")

    cleaned = value.strip().replace(",","").replace("₹","")
    try: 
        return Decimal(cleaned)
    except InvalidOperation:
        raise ValueError(f"Invalid amount format: {value}")

def normalize_customer_master():
    rows = read_csv("customer_master.csv")
    customer = {}
    for row in rows:
        code = row["Customer Code"].strip()
        customer[code] = {
            "customer_code": code,
            "customer_name": row["Customer Name"].strip(),
            "gstin": row["GSTIN"].strip(),
            "credit_days": int(row["Credit Days"]),
            "contact_person": row["Contact Person"].strip(),
            "notes": row["Notes"].strip()
        }
    return customer

def normalize_sales_register():
    """Return every register row. Repeated voucher numbers are flagged, not removed."""
    rows = read_csv("sales_register_tally_export.csv")
    customers = normalize_customer_master()
    gstin_lookup = {}
    for customer in customers.values():
        if customer["gstin"]:
            gstin_lookup.setdefault(customer["gstin"], []).append(customer)

    normalized = []
    seen = {}
    for row in rows:
        gstin = row["Party GSTIN"].strip()
        party_name = row["Party Name"].strip()
        invoice_date = parse_date(row["Date"])
        candidates = gstin_lookup.get(gstin, [])

        # Several master records can share a GSTIN: use the one whose name
        # matches the invoice. Otherwise do not guess a credit term.
        if len(candidates) == 1:
            customer = candidates[0]
        else:
            named = [c for c in candidates
                     if c["customer_name"].upper() == party_name.upper()]
            customer = named[0] if len(named) == 1 else None

        credit_days = customer["credit_days"] if customer else None
        invoice = {
            "invoice_no": row["Voucher No"].strip(),
            "invoice_date": invoice_date,
            "due_date": (invoice_date + timedelta(days=credit_days)
                         if customer else None),
            "customer_code": customer["customer_code"] if customer else None,
            "customer_name": customer["customer_name"] if customer else party_name,
            "customer_gstin": gstin,
            "credit_days": credit_days,
            "taxable_value": parse_amount(row["Taxable Value"]),
            "invoice_amount": parse_amount(row["Invoice Total"]),
            "conflicting_credit_days": sorted(
                {c["credit_days"] for c in candidates}
            ) if len({c["credit_days"] for c in candidates}) > 1 else [],
            "duplicate_row": False,
        }
        key = invoice["invoice_no"]
        if key in seen:
            if (seen[key]["invoice_amount"] != invoice["invoice_amount"]
                    or seen[key]["customer_gstin"] != gstin):
                raise ValueError(f"Conflicting rows for voucher {key}")
            invoice["duplicate_row"] = True
        else:
            seen[key] = invoice
        normalized.append(invoice)
    return normalized

def normalize_bank_statement():
    rows = read_csv(
        "northstar_bank_current_ac_01-27nov2026.csv"
    )

    normalized = []

    for row in rows:
        normalized.append({
            "transaction_date": parse_date(row["Txn Date"]),
            "description": row["Description"].strip(),
            "reference_no": row["Ref No"].strip(),
            "withdrawal": parse_amount(row["Withdrawal Amt"]),
            "deposit": parse_amount(row["Deposit Amt"]),
            "closing_balance": parse_amount(row["Closing Balance"])
        })

    return normalized

if __name__=="__main__":
    sales = normalize_sales_register()
    bank = normalize_bank_statement()
    print("Normalized invoices:", len(sales))
    print("Normalized bank transactions:", len(bank))

    print("\nFirst normalized invoice:")
    print(sales[0] if sales else "No invoices found")

    print("\nFirst normalized bank transaction:")
    print(bank[0] if bank else "No transactions found")