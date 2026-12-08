# Halvorsen AP

Reads supplier invoices (PDF), checks them against ACME ERP, posts the clean ones to the ERP through its web pages, and sends the rest to a reviewer with the reason.

## Setup

Requires Python 3.11+.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env        # add OPENAI_API_KEY, ERP_EMAIL, ERP_PASSWORD
```

## Run

| What | Command |
| --- | --- |
| Process the 14 invoices: read, check, post to ACME ERP | `python -m apcore.run --reset` |
| Read and check only, post nothing | `python -m apcore.run --check-only --reset` |
| Watch the browser while it posts | add `--show-browser` |
| Offline, no keys (stored reads, in-memory ERP) | `python -m apcore.run --offline --reset` |
| Review app at http://localhost:8000 | `uvicorn apcore.api:app --port 8000` |
| Review app, offline | `AP_OFFLINE=1 uvicorn apcore.api:app --port 8000` |
| Monthly report (also saves a CSV in `reports/`) | `python -m apcore.report --month 2026-12` |
| Check that every Posted invoice is still in the ERP | `python -m apcore.reconcile` (add `--repost` to fix) |
| Watch the ERP for new vendors and POs | `python -m apcore.sync --loop` |

Leave out `--reset` to keep earlier results. Files that were already processed are skipped.

## Results on the 14 sample invoices

**6 Posted · 6 Needs Review · 2 Rejected**

| # | Vendor | Total | Status | Why |
| --- | --- | ---: | --- | --- |
| 01 | Lakeshore Electric | $3,144.66 | Posted | |
| 02 | Summit Office | $888.73 | Posted | |
| 03 | Granite & Pine | $5,000.00 | Posted | Exactly at the limit is allowed |
| 04 | Ridgeline Steel | $63,001.50 | Needs Review | Over $5,000: Manager |
| 05 | Ridgeline Steel | $5,447.68 | Rejected | Duplicate of RS-88104 (already paid) |
| 06 | Lakeshore Electric | $3,144.66 | Rejected | Duplicate of #01 |
| 07 | Gulf Coast Marine | $2,002.63 | Needs Review | Vendor not in the ERP; instructions aimed at the automation |
| 08 | TechNova | $2,498.00 | Needs Review | Total off by $100.00 |
| 09 | Lakeshore Electric | $904.97 | Needs Review | 10% over PO-26-0107 |
| 10 | Summit Office | $156.96 | Needs Review | PO-26-0199 not found |
| 11 | Plains Freight (scan) | $1,342.30 | Posted | |
| 12 | Alamo (Spanish) | $912.11 | Posted | |
| 13 | Granite & Pine | $1,001.31 | Needs Review | No invoice number; with #03 adds up to $6,001.31 in 4 days: Manager |
| 14 | Ridgeline Steel | $3,301.63 | Posted | 1.67% over its PO, within 2% |

Demo users: **Marcus Lee** (Clerk) and **Danielle Ross** (Manager); switch in the top right of the app. Rules, roles and model settings are in `config.yaml`.

## Before production

- **Riskiest part:** posting through ERP web pages we don't control. A changed page or a timed-out submit can break posting or leave its outcome unclear. The system searches the ERP before every post, tags each post with its own reference, and sends unclear results to a person rather than retrying. `reconcile` runs daily to catch drift. Ask ACME for an API.
- **What to test:** run the model against a few hundred invoices the team has already keyed in (invoice number, EIN, amounts, PO at 99.5% or better), replay a month with `--check-only`, then a shadow week before posting for real.
- **What to monitor:** share auto-posted and Needs Review by reason, ERP refusals and unconfirmed posts, reconcile gaps, time waiting for review, model cost and errors.
- **Client data:** use a zero-retention model agreement or Azure OpenAI in a US region, mask bank details, keep invoice text out of logs (already the case), encrypt stored PDFs, and replace the demo sign-in with the client's single sign-on.
