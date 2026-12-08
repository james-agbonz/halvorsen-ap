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

The commands:

python -m apcore.run runs the pipeline: read, check, post.
uvicorn apcore.api:app --port 8000 starts the app at localhost:8000.
python -m apcore.reconcile checks that everything you posted is still in the ERP.
python -m apcore.report prints the monthly summary and saves a CSV.

The flags:

--offline: stored reads and a fake ERP. No keys, no posting.
--check-only: reads and checks, but posts nothing.
--reset: starts from an empty database.
--show-browser: lets you watch Playwright work.
--repost, on reconcile: puts missing posts back.
