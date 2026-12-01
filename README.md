# Dextroz Finance Automation

Read-only reconciliation, ageing, supply-risk review and a proposed vendor
payment run for Saffron Valley Foods. **It moves no money, calls no payment
API and posts nothing to Tally.**

## Run locally

```bash
cd dextroz-finance-automation
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python -m app.services.pipeline      # rebuild every CSV in outputs/
streamlit run streamlit_app.py --server.address localhost
python -m pytest                     # tests
```

Dashboard: http://localhost:8501. The older FastAPI health service still runs
with `uvicorn app.main:app --reload`.

## Deploy to Streamlit Community Cloud (free)

**The repository holds financial data, vendor emails and bank digits.** Use a
private GitHub repository and protect the live link with a password.

1. Create the repository:
   ```bash
   git init && git add . && git status     # confirm .env and venv/ are not listed
   git commit -m "Finance automation"
   git branch -M main
   ```
   Create an empty **private** repository at https://github.com/new, then:
   ```bash
   git remote add origin https://github.com/<your-username>/dextroz-finance-automation.git
   git push -u origin main
   ```
2. At https://share.streamlit.io choose **Create app**, select the repository,
   branch `main`, main file `streamlit_app.py`.
3. Under **Advanced settings** pick Python 3.12 or newer. (Tests pass on 3.12
   and 3.14.)
4. For a link anyone can open, set the app to public in its **Share** settings
   and set the password below.

To password-protect the live link, add this under **Advanced settings → Secrets**
(never commit it):

```toml
APP_PASSWORD = "choose-your-own"
```

## Updating inputs

Nagpur branch invoice PDFs go in `data/nagpur_branch_invoices/`. An image-only
scan also needs a row in `data/nagpur_scan_transcriptions.csv`.

Replace files in `data/` keeping the same names and columns, then press
**Recalculate** (or push the change when deployed). A bank file that fails its
running-balance check, or a CSV row with the wrong number of columns, stops the
run instead of showing wrong figures.

Dates are fixed for this cycle in `app/core/policy.py` (as-of 30 Nov 2026,
payment 4 Dec, supply 7 Dec). Update them there for the next cycle. The CN-0042
override is in `app/services/approvals.py`; the MSME corrections are in
`app/services/vendor_normalization.py`.

## Outputs (`outputs/`)

`matches.csv`, `ageing.csv` and `friday_payment_run.csv` are also copied to the
top level.

| File | Content |
|---|---|
| `matches.csv` | Every candidate customer receipt and its match status |
| `bank_transactions_audit.csv` | All 36 bank lines with source, class and review reason |
| `reconciliation_exceptions.csv` | Review queue, data warnings, missing inputs |
| `ageing.csv` | 32 register rows (repeat marked excluded) + 4 Nagpur branch invoices |
| `customer_summary.csv` | Customer balances, buckets, supply-risk recommendation |
| `friday_payment_run.csv` | Proposed payments, including the blocked one |
| `vendor_payment_exceptions.csv` | Excluded, held and flagged bills |
| `approval_overrides.csv` | Manual overrides and their source |

## Code

| Path | Purpose |
|---|---|
| `app/services/*normalization.py`, `pdf_ingestion.py`, `approvals.py` | Read and clean sources |
| `app/services/reconciliation.py` | Receipt matching |
| `app/services/ageing.py`, `receivables.py` | Ageing and supply risk |
| `app/services/vendor_payments.py` | Payment proposal |
| `app/services/pipeline.py` | Runs everything and writes outputs |
| `app/core/policy.py` | Dates, reserve, thresholds |
| `streamlit_app.py` | Dashboard |

See [DECISIONS.md](DECISIONS.md) and [AI_USE.md](AI_USE.md).
