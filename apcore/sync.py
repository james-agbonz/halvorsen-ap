import argparse
import time
from dataclasses import asdict

from sqlalchemy import select

from .config import get_config
from .erp import ReferenceData, load_reference
from .normalize import ein_key
from .store import Invoice, Notification, ReferenceSnapshot, audit, session_factory


def diff(old: ReferenceSnapshot | None, ref: ReferenceData) -> list[tuple[str, str, dict]]:
    if old is None:
        return []
    changes = []
    old_v = {v["vendor_id"]: v for v in old.vendors}
    for v in ref.vendors:
        if v.vendor_id not in old_v:
            changes.append(("vendor_added", f"New vendor {v.name} ({v.vendor_id})", asdict(v)))
        elif old_v[v.vendor_id]["ein"] != v.ein:
            changes.append(("vendor_changed", f"{v.name}: tax id changed", asdict(v)))
    old_p = {p["po_number"]: p for p in old.pos}
    for po in ref.pos.values():
        prev = old_p.get(po.po_number)
        if not prev:
            changes.append(("po_added", f"New PO {po.po_number} ({po.vendor_id}, {po.approved_amount:,.2f})",
                            {"po_number": po.po_number}))
        elif str(prev["approved_amount"]) != str(po.approved_amount):
            changes.append(("po_changed", f"{po.po_number} approved amount {prev['approved_amount']} → {po.approved_amount}",
                            {"po_number": po.po_number}))
    return changes


def affected(db, kind: str, data: dict) -> list[int]:
    waiting = db.scalars(select(Invoice).where(Invoice.status == "Needs Review")).all()
    out = []
    for inv in waiting:
        x = inv.extraction or {}
        if kind.startswith("vendor") and ein_key(x.get("vendor_ein")) == data.get("ein"):
            out.append(inv.id)
        if kind.startswith("po") and (x.get("po_number") or "").upper() == data.get("po_number", "").upper():
            out.append(inv.id)
    return out


def sync_once() -> list[Notification]:
    ref = load_reference(live=True)
    Session = session_factory()
    with Session() as db:
        last = db.scalar(select(ReferenceSnapshot).order_by(ReferenceSnapshot.id.desc()))
        notes = []
        for kind, message, data in diff(last, ref):
            n = Notification(kind=kind, message=message, data=data, affected_invoice_ids=affected(db, kind, data))
            db.add(n)
            notes.append(n)
            audit(db, "reference_changed", message, data={"kind": kind, "affected": n.affected_invoice_ids})
        db.add(ReferenceSnapshot(source=ref.source, invoice_count=len(ref.invoices),
                                 vendors=[asdict(v) for v in ref.vendors],
                                 pos=[{"po_number": p.po_number, "vendor_id": p.vendor_id,
                                       "approved_amount": str(p.approved_amount)} for p in ref.pos.values()]))
        db.commit()
        return notes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", action="store_true")
    args = ap.parse_args()
    while True:
        for n in sync_once():
            print(n.message, "→ affects", n.affected_invoice_ids)
        if not args.loop:
            break
        time.sleep(get_config()["sync"]["every_minutes"] * 60)


if __name__ == "__main__":
    main()
