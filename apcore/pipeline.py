import hashlib
import random
import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .checks import FAIL, Context, KnownInvoice, RecentInvoice, route, run_checks
from .config import get_config, path_from_root
from .erp import PostResult, ReferenceData
from .normalize import money
from .schema import Extraction, parse_date
from .store import Invoice, audit, now


PENDING_POST = "Checks passed; not posted yet (no ERP connection or check-only run)"


class ActionError(Exception):
    """A reviewer action that isn't allowed. The message is shown to the user as-is."""


# ------------------------------------------------------------------------------- helpers
def users() -> dict[str, dict]:
    return {u["id"]: u for u in get_config()["users"]}


def user_or_fail(user_id: str) -> dict:
    user = users().get(user_id)
    if not user:
        raise ActionError(f"Unknown user {user_id!r}")
    return user


def erp_reference(inv: Invoice) -> str:
    return f"{inv.file_name} · AP-{inv.id:05d}"


def erp_description(x: Extraction) -> str:
    """The ERP has no line-item fields, so line items are summarised. Notes aimed at the system never go in."""
    parts = []
    for li in x.line_items:
        qty = f"{li.quantity:g} × " if li.quantity is not None else ""
        price = f" @ {li.unit_price:,.2f}" if li.unit_price is not None else ""
        parts.append(f"{qty}{li.description}{price} = {li.amount:,.2f}" if li.amount is not None else li.description)
    return "; ".join(parts)


def build_context(db: Session, ref: ReferenceData, history: list[KnownInvoice], inv: Invoice, raw_text: str) -> Context:
    known = list(ref.invoices) + list(history)
    recent = []
    others = db.scalars(select(Invoice).where(Invoice.id != inv.id, Invoice.status != "Rejected",
                                              Invoice.status != "Processing")).all()
    for o in others:
        if o.vendor_id and o.invoice_number:
            known.append(KnownInvoice(o.vendor_id, o.invoice_number, "batch", str(o.id)))
        d = parse_date(o.invoice_date)
        if o.vendor_id and d and o.total:
            recent.append(RecentInvoice(o.id, o.label, o.vendor_id, d, money(o.total), o.status))
    return Context(vendors=ref.vendors, pos=ref.pos, known_invoices=known, recent=recent,
                   rules=get_config()["rules"], raw_text=raw_text, today=date.today())


def apply_checks(inv: Invoice, x: Extraction, ctx: Context) -> tuple[str, str]:
    results = run_checks(x, ctx)
    status, reason, needs_manager = route(results)
    vendor = ctx.vendor_by_ein(x.vendor_ein)
    inv.checks = [r.to_dict() for r in results]
    inv.needs_manager = needs_manager
    inv.vendor_id = vendor.vendor_id if vendor else None
    inv.vendor_name = vendor.name if vendor else x.vendor_name
    return status, reason


def post_to_erp(db: Session, erp, inv: Invoice, x: Extraction, actor: str, role: str) -> PostResult:
    result = erp.post_invoice(vendor_id=inv.vendor_id, invoice_number=x.invoice_number, invoice_date=x.invoice_date,
                              po_number=x.po_number, subtotal=money(x.subtotal), tax=money(x.tax), total=money(x.total),
                              description=erp_description(x), reference=erp_reference(inv))
    inv.erp_reference = erp_reference(inv)
    data = {"outcome": result.outcome, "erp_id": result.erp_id, "reasons": result.reasons}
    if result.outcome == "posted":
        inv.status, inv.erp_id = "Posted", result.erp_id
        inv.reason = inv.reason if inv.reason and inv.reason != "All checks passed" else "Posted to the ERP"
        audit(db, "posted", f"Posted to ERP as invoice {result.erp_id}", invoice_id=inv.id, actor=actor, role=role, data=data)
    elif result.outcome == "already_there" and ours_in_erp(erp, inv, result.erp_id):
        mark_recovered(db, inv, result.erp_id)
    elif result.outcome == "already_there" or any("duplicate" in r.lower() for r in (result.reasons or [])):
        inv.status, inv.erp_id = "Rejected", result.erp_id
        inv.reason = "Already in the ERP (posted by someone else since we checked)"
        audit(db, "erp_refused", inv.reason, invoice_id=inv.id, actor=actor, role=role, data=data)
    elif result.outcome == "refused":
        inv.status = "Needs Review"
        inv.reason = "The ERP refused it: " + "; ".join(result.reasons or [])
        audit(db, "erp_refused", inv.reason, invoice_id=inv.id, actor=actor, role=role, data=data)
    else:
        inv.status = "Needs Review"
        inv.reason = "Post not confirmed. Search the ERP for this invoice before doing anything else"
        audit(db, "erp_unknown", inv.reason, invoice_id=inv.id, actor=actor, role=role, data=data)
    return result


def ours_in_erp(erp, inv: Invoice, erp_id: str | None) -> bool:
    if erp is None or not erp_id or not hasattr(erp, "reference_of"):
        return False
    ref = erp.reference_of(erp_id) or ""
    return inv.file_name in ref and "AP-" in ref


def mark_recovered(db: Session, inv: Invoice, erp_id: str):
    inv.status, inv.erp_id = "Posted", erp_id
    inv.reason = f"Already in the ERP from an earlier run (ERP invoice {erp_id})"
    inv.decided_by, inv.decided_at = "system", now()
    audit(db, "recognised_own_post", inv.reason, invoice_id=inv.id, data={"erp_id": erp_id})


# ------------------------------------------------------------------------------- pipeline
def process_file(db: Session, path: Path, *, reader, ref: ReferenceData, history: list[KnownInvoice],
                 erp=None, uploaded_by: str = "system", rng: random.Random | None = None) -> Invoice:
    cfg = get_config()
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    existing = db.scalar(select(Invoice).where(Invoice.file_sha256 == digest))
    if existing:
        # The same file twice is one invoice. Only a clean invoice that never reached the ERP is picked up again.
        if existing.reason == PENDING_POST and erp is not None:
            post_to_erp(db, erp, existing, Extraction.model_validate(existing.extraction), actor="system", role="system")
            if existing.status == "Posted":
                existing.decided_by, existing.decided_at = "system", now()
            db.commit()
        return existing

    files_dir = path_from_root(cfg["paths"]["files"])
    files_dir.mkdir(parents=True, exist_ok=True)
    stored = files_dir / f"{digest[:16]}.pdf"
    if not stored.exists():
        shutil.copyfile(path, stored)
    try:
        import pypdfium2 as pdfium
        if not stored.with_suffix(".png").exists():
            pdfium.PdfDocument(str(stored))[0].render(scale=2).to_pil().save(stored.with_suffix(".png"))
    except Exception:  # noqa: BLE001 - the preview is optional; the app renders it on demand
        pass

    inv = Invoice(file_name=path.name, file_sha256=digest, stored_path=str(stored), status="Processing",
                  uploaded_by=uploaded_by, config_version=cfg["config_version"], reference_source=ref.source)
    db.add(inv)
    db.flush()
    audit(db, "received", f"Received {path.name}", invoice_id=inv.id, actor=uploaded_by,
          role="system" if uploaded_by == "system" else users().get(uploaded_by, {}).get("role", "clerk"),
          data={"sha256": digest, "reference_source": ref.source, "reference_note": ref.note})

    try:
        x, meta, raw_text = reader.read(path)
    except Exception as exc:  # noqa: BLE001
        inv.status, inv.reason = "Needs Review", f"Could not read the invoice: {exc.__class__.__name__}"
        audit(db, "read_failed", inv.reason, invoice_id=inv.id, data={"error": str(exc)[:500]})
        db.commit()
        return inv

    inv.extraction, inv.meta = x.model_dump(), meta.model_dump()
    inv.invoice_number, inv.invoice_date, inv.po_number = x.invoice_number, x.invoice_date, x.po_number
    inv.total = str(money(x.total)) if x.total is not None else None
    inv.language = x.language
    # The log records how it was read and what it cost. Never the invoice's text.
    how = "stored read (offline)" if meta.method == "fixture" else f"{meta.model}, from the {meta.method}"
    audit(db, "extracted", f"Read: {how}", invoice_id=inv.id,
          data=meta.model_dump())

    ctx = build_context(db, ref, history, inv, raw_text)
    status, reason = apply_checks(inv, x, ctx)
    failed = [c["code"] for c in inv.checks if c["outcome"] == FAIL]
    audit(db, "checked", f"{status}: {reason}", invoice_id=inv.id, data={"failed": failed, "status": status})

    if status == "Posted":
        inv.reason = reason
        if erp is None:
            inv.status, inv.reason = "Needs Review", PENDING_POST
            audit(db, "erp_unavailable", inv.reason, invoice_id=inv.id)
        else:
            post_to_erp(db, erp, inv, x, actor="system", role="system")
            if inv.status == "Posted":
                inv.decided_by, inv.decided_at = "system", now()
                rng = rng or random.Random()
                if rng.random() * 100 < cfg["review"]["spot_check_pct"]:
                    inv.spot_check = True
                    audit(db, "spot_check", "Picked for a Manager spot check", invoice_id=inv.id)
    else:
        inv.status, inv.reason = status, reason
        if status == "Rejected":
            inv.decided_by, inv.decided_at = "system", now()
            dup = next((c for c in inv.checks if c["code"] == "duplicate" and c["outcome"] == FAIL), None)
            if dup and dup["data"].get("source") == "erp" and ours_in_erp(erp, inv, dup["data"].get("ref")):
                mark_recovered(db, inv, dup["data"]["ref"])
    db.commit()
    return inv


# ------------------------------------------------------------------------------- reviewer actions
def _require_review(inv: Invoice):
    if inv.status != "Needs Review":
        raise ActionError(f"Invoice is {inv.status}; only invoices that need review can be decided")


def approval_blockers(inv: Invoice, user: dict) -> list[str]:
    """Why this user can't approve this invoice. Empty list = allowed. The UI shows these too."""
    out = []
    if inv.status != "Needs Review":
        out.append(f"Invoice is {inv.status}")
    for c in inv.checks or []:
        if c["outcome"] == FAIL and c.get("blocks_approval"):
            out.append(c["message"])
    if inv.needs_manager and user["role"] != "manager":
        out.append("A Manager must approve this invoice")
    if inv.uploaded_by == user["id"]:
        out.append("You uploaded this invoice, so someone else must approve it")
    limit = get_config()["roles"][user["role"]]["can_approve_up_to"]
    if limit is not None and inv.total and Decimal(inv.total) > Decimal(str(limit)):
        out.append(f"Your approval limit is ${limit:,.2f}")
    return list(dict.fromkeys(out))


def approve(db: Session, invoice_id: int, user_id: str, note: str, erp) -> Invoice:
    user = user_or_fail(user_id)
    inv = db.get(Invoice, invoice_id)
    if not inv:
        raise ActionError("Invoice not found")
    blockers = approval_blockers(inv, user)
    if blockers:
        raise ActionError("Can't approve: " + "; ".join(blockers))
    if not note.strip():
        raise ActionError("Add a short note saying why it's OK to pay")
    audit(db, "approved", note.strip(), invoice_id=inv.id, actor=user["id"], role=user["role"],
          data={"overrode": [c["code"] for c in inv.checks if c["outcome"] == FAIL]})
    x = Extraction.model_validate(inv.extraction)
    post_to_erp(db, erp, inv, x, actor=user["id"], role=user["role"])
    if inv.status == "Posted":
        inv.decided_by, inv.decided_at = user["id"], now()
    db.commit()
    return inv


def reject(db: Session, invoice_id: int, user_id: str, reason: str) -> Invoice:
    user = user_or_fail(user_id)
    inv = db.get(Invoice, invoice_id)
    if not inv:
        raise ActionError("Invoice not found")
    _require_review(inv)
    if not reason.strip():
        raise ActionError("A reason is required to reject")
    inv.status, inv.reason = "Rejected", reason.strip()
    inv.decided_by, inv.decided_at = user["id"], now()
    audit(db, "rejected", reason.strip(), invoice_id=inv.id, actor=user["id"], role=user["role"])
    db.commit()
    return inv


def recheck(db: Session, invoice_id: int, user_id: str, ref: ReferenceData, history: list[KnownInvoice], erp=None) -> Invoice:
    """Run the checks again with fresh ERP data, e.g. after Procurement adds a vendor."""
    user = user_or_fail(user_id)
    inv = db.get(Invoice, invoice_id)
    if not inv or not inv.extraction:
        raise ActionError("Invoice not found or never read")
    _require_review(inv)
    x = Extraction.model_validate(inv.extraction)
    ctx = build_context(db, ref, history, inv, raw_text="\n".join(x.notes_to_processor))
    before = inv.reason
    status, reason = apply_checks(inv, x, ctx)
    inv.reference_source = ref.source
    audit(db, "rechecked", f"{status}: {reason}", invoice_id=inv.id, actor=user["id"], role=user["role"],
          data={"before": before})
    if status == "Posted" and erp is not None:
        post_to_erp(db, erp, inv, x, actor="system", role="system")
    else:
        inv.status, inv.reason = status, reason
    db.commit()
    return inv


# ------------------------------------------------------------------------------- read-only related view
RELATED_FIELDS = ("id", "file_name", "status", "vendor_name", "invoice_number", "invoice_date", "po_number", "total",
                  "erp_id", "decided_by", "decided_at")


def related_ids(inv: Invoice) -> set[int]:
    ids = set()
    for c in inv.checks or []:
        for r in c.get("data", {}).get("related", []) or []:
            ids.add(int(r["id"]))
        if c["code"] == "duplicate" and c["outcome"] == FAIL and c.get("data", {}).get("source") == "batch":
            ids.add(int(c["data"]["ref"]))
    return ids


def related_view(db: Session, invoice_id: int, related_id: int, user_id: str) -> dict:
    user = user_or_fail(user_id)
    inv = db.get(Invoice, invoice_id)
    if not inv or related_id not in related_ids(inv):
        raise ActionError("Not linked to this invoice")
    other = db.get(Invoice, related_id)
    audit(db, "viewed_related", f"Viewed #{related_id:02d} (read only) from #{invoice_id:02d}", invoice_id=invoice_id,
          actor=user["id"], role=user["role"], data={"related_id": related_id})
    db.commit()
    view = {k: getattr(other, k) for k in RELATED_FIELDS}
    view["decided_at"] = other.decided_at.isoformat() if other.decided_at else None
    view["read_only"] = True
    return view
