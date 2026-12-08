import argparse
import csv
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select

from .config import path_from_root
from .normalize import fmt_money, plain
from .store import AuditEvent, Invoice, session_factory

LABELS = {"duplicate": "Duplicate", "vendor": "Unknown vendor", "required": "Missing fields", "math": "Total doesn't add up",
          "lines": "Lines don't add up", "currency": "Not USD", "date": "Future date", "po": "PO problem",
          "limit": "Over $5,000", "split": "Possible split", "security": "Instructions in the invoice"}


def utc(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def hours(seconds: float) -> str:
    return f"{seconds / 3600:.1f} h" if seconds >= 3600 else f"{seconds / 60:.0f} min"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--month", default=datetime.now().strftime("%Y-%m"))
    month = ap.parse_args().month
    start = datetime.strptime(month, "%Y-%m").replace(tzinfo=timezone.utc)
    end = start.replace(year=start.year + (start.month == 12), month=start.month % 12 + 1)

    with session_factory()() as db:
        rows = [i for i in db.scalars(select(Invoice).order_by(Invoice.id)) if start <= utc(i.created_at) < end]
        events = [e for e in db.scalars(select(AuditEvent)) if start <= utc(e.at) < end]

    if not rows:
        print(f"No invoices received in {month}.")
        return

    money = lambda rs: sum((Decimal(r.total) for r in rs if r.total), Decimal("0"))  # noqa: E731
    by = {s: [r for r in rows if r.status == s] for s in ("Posted", "Needs Review", "Rejected")}
    auto = [r for r in rows if r.decided_by == "system"]
    people = [r for r in rows if r.decided_by not in (None, "system")]
    to_person = [r for r in rows if not (r.decided_by == "system" and r.status == "Rejected")]
    reasons = Counter(c["code"] for r in to_person for c in (r.checks or []) if c["outcome"] == "fail")
    dups = [r for r in by["Rejected"] if any(c["code"] == "duplicate" and c["outcome"] == "fail" for c in r.checks or [])]
    decisions = Counter((e.actor, e.action) for e in events if e.action in ("approved", "rejected"))
    review_secs = [(utc(r.decided_at) - utc(r.created_at)).total_seconds() for r in people if r.decided_at]
    now = datetime.now(timezone.utc)
    oldest = max(((now - utc(r.created_at)).total_seconds() for r in by["Needs Review"]), default=0)
    metas = [r.meta for r in rows if r.meta]
    cost = sum(m.get("cost_usd", 0) for m in metas)
    latency = [m["latency_ms"] for m in metas if m.get("latency_ms")]
    erp_issues = Counter(e.action for e in events if e.action in ("erp_refused", "erp_unknown", "reconcile_missing"))

    line = "-" * 60
    print(f"Halvorsen AP · monthly report · {month}\n{line}")
    print(f"Invoices received        {len(rows)}")
    for s, rs in by.items():
        print(f"  {s:22} {len(rs):>3}   {fmt_money(money(rs)):>14}")
    print(f"Decided with no person   {len(auto)} of {len(rows)} ({len(auto) * 100 // len(rows)}%)")
    print(f"Duplicates stopped       {len(dups)}   {fmt_money(money(dups)):>14} not paid twice")
    print(f"Still waiting            {len(by['Needs Review'])}" + (f"   oldest {hours(oldest)}" if oldest else ""))
    if review_secs:
        print(f"Time to a decision       {hours(sum(review_secs) / len(review_secs))} on average ({len(review_secs)} decided by people)")
    print(f"{line}\nWhy invoices needed a person")
    for code, n in reasons.most_common():
        if code != "duplicate":
            print(f"  {LABELS.get(code, code):28} {n}")
    if decisions:
        print(f"{line}\nDecisions by people")
        for (actor, action), n in sorted(decisions.items()):
            print(f"  {actor:20} {action:10} {n}")
    print(f"{line}\nSystem")
    print(f"  ERP refusals / unconfirmed / missing   {erp_issues['erp_refused']} / {erp_issues['erp_unknown']} / {erp_issues['reconcile_missing']}")
    print(f"  Model cost   ${cost:.4f} total · ${cost / max(len(metas), 1):.5f} per invoice")
    if latency:
        print(f"  Read time    {sum(latency) / len(latency) / 1000:.1f} s per invoice on average")

    out = path_from_root("reports") / f"ap-report-{month}.csv"
    out.parent.mkdir(exist_ok=True)
    with out.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "file", "received", "vendor", "invoice_number", "invoice_date", "po", "total", "status",
                    "reason", "decided_by", "decided_at", "erp_id"])
        for r in rows:
            w.writerow([r.id, r.file_name, utc(r.created_at).isoformat(timespec="seconds"), r.vendor_name, r.invoice_number,
                        r.invoice_date, r.po_number, r.total, r.status, plain(r.reason), r.decided_by,
                        utc(r.decided_at).isoformat(timespec="seconds") if r.decided_at else "", r.erp_id])
    print(f"{line}\nSaved {out.relative_to(path_from_root('.'))}")


if __name__ == "__main__":
    main()
