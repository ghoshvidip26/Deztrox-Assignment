"""Business rules in one place. Change them here, and record why in DECISIONS.md."""

from datetime import date
from decimal import Decimal

AS_OF_DATE = date(2026, 11, 30)        # ageing and balance cut-off
PAYMENT_DATE = date(2026, 12, 4)       # proposed Friday run
NEXT_SUPPLY_DATE = date(2026, 12, 7)   # Monday supply cycle
MIN_RESERVE = Decimal("1000000")       # Northstar balance to keep after payments

# Names seen in the AP "Approved By" column. This records WHO approved; no
# authority matrix or approval limits were available to verify they may.
RECORDED_APPROVERS = {"P. Kulkarni (Plant Head)", "A. Menon (Logistics)"}

TDS_194Q_RATE = Decimal("0.001")       # 0.1% of taxable value
EARLY_PAY_RATE = Decimal("0.02")       # "2/10" terms, customer and vendor
EARLY_PAY_DAYS = 10
MSME_MAX_DAYS = 45                     # MSMED Act s.15 ceiling

# Supply-risk thresholds (assumptions, not company policy)
HOLD_OLDEST_DAYS = 60
HOLD_MATERIAL_DAYS = 30
HOLD_MATERIAL_AMOUNT = Decimal("100000")
