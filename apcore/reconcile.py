import argparse

from sqlalchemy import select

from .erp import ERPClient
from .normalize import fmt_money, invoice_key
from .pipeline import post_to_erp
from .schema import Extraction
from .store import Invoice, Notification, audit, session_factory


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repost", action="store_true", help="post missing invoices again")
    args = ap.parse_args()

    with ERPClient() as erp, session_factory()() as db:
        vendors = erp.read_vendors()
        in_erp = {(k.vendor_id, invoice_key(k.invoice_number)) for k in erp.read_invoices(vendors)}
        posted = db.scalars(select(Invoice).where(Invoice.status == "Posted").order_by(Invoice.id)).all()
        missing = [i for i in posted if (i.vendor_id, invoice_key(i.invoice_number)) not in in_erp]

        print(f"Posted in our records: {len(posted)} · found in the ERP: {len(posted) - len(missing)} · "
              f"missing: {len(missing)}")
        for inv in missing:
            print(f"  missing  #{inv.id:02d}  {inv.vendor_name}  {inv.invoice_number}  {fmt_money(inv.total)}")
            audit(db, "reconcile_missing", "Marked Posted here, but not found in the ERP", invoice_id=inv.id)

        if missing:
            db.add(Notification(kind="erp_missing",
                                message=f"{len(missing)} posted invoice(s) are no longer in the ERP",
                                affected_invoice_ids=[i.id for i in missing]))
        if missing and args.repost:
            for inv in missing:
                post_to_erp(db, erp, inv, Extraction.model_validate(inv.extraction), actor="system", role="system")
                print(f"  #{inv.id:02d} → {inv.status}: {inv.reason.replace('**', '')}")
        db.commit()


if __name__ == "__main__":
    main()
