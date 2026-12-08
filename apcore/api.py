import os
import tempfile
from collections import Counter
from decimal import Decimal
from pathlib import Path

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import pipeline
from .config import ROOT, get_config
from .erp import ERPClient, FakeERP, load_reference, load_snapshot
from .reader import make_reader
from .store import AuditEvent, Invoice, Notification, session_factory

app = FastAPI(title="Halvorsen AP")
SessionLocal = session_factory()
OFFLINE = os.getenv("AP_OFFLINE", "") in ("1", "true", "yes")
ERP_MODE = os.getenv("AP_ERP_MODE", "fake" if OFFLINE else "live")
READER = os.getenv("AP_READER", "fixture" if OFFLINE else "openai")
_fake_erp = FakeERP() if ERP_MODE == "fake" else None


def db():
    with SessionLocal() as session:
        yield session


def current_user(x_user: str = Header(default="")) -> dict:
    user = pipeline.users().get(x_user)
    if not user:
        raise HTTPException(401, "Pick a user")
    return user


class ERPSession:
    """One browser session per action against the live ERP; the fake one is shared."""
    def __enter__(self):
        if _fake_erp:
            return _fake_erp
        self._client = ERPClient()
        return self._client.__enter__()

    def __exit__(self, *exc):
        if not _fake_erp:
            self._client.__exit__(*exc)


def fail(exc: pipeline.ActionError):
    raise HTTPException(409, str(exc))


# ------------------------------------------------------------------------------------------- reads
def row(inv: Invoice) -> dict:
    return {"id": inv.id, "file_name": inv.file_name, "status": inv.status, "reason": inv.reason,
            "vendor_name": inv.vendor_name, "vendor_id": inv.vendor_id, "invoice_number": inv.invoice_number,
            "invoice_date": inv.invoice_date, "po_number": inv.po_number, "total": inv.total,
            "needs_manager": inv.needs_manager, "spot_check": inv.spot_check, "language": inv.language,
            "erp_id": inv.erp_id, "decided_by": inv.decided_by,
            "failed": [c["code"] for c in inv.checks or [] if c["outcome"] == "fail"],
            "security": any(c["code"] == "security" and c["outcome"] == "fail" for c in inv.checks or []),
            "created_at": inv.created_at.isoformat()}


def event(e: AuditEvent) -> dict:
    return {"id": e.id, "invoice_id": e.invoice_id, "at": e.at.isoformat(), "actor": e.actor, "role": e.role,
            "action": e.action, "message": e.message, "config_version": e.config_version}


@app.get("/api/users")
def list_users():
    return [{"id": u["id"], "name": u["name"], "role": u["role"]} for u in get_config()["users"]]


@app.get("/api/config")
def config_info():
    cfg = get_config()
    return {"config_version": cfg["config_version"], "approval_limit": cfg["rules"]["approval_limit"],
            "erp_mode": ERP_MODE, "reader": READER, "erp_url": cfg["erp"]["base_url"]}


@app.get("/api/summary")
def summary(s: Session = Depends(db)):
    rows = s.scalars(select(Invoice)).all()
    by = {k: [r for r in rows if r.status == k] for k in ("Posted", "Needs Review", "Rejected")}
    total = lambda rs: f"{sum((Decimal(r.total) for r in rs if r.total), Decimal('0')):.2f}"  # noqa: E731
    reasons = Counter(c for r in by["Needs Review"] for c in row(r)["failed"])
    auto = sum(1 for r in rows if r.decided_by == "system")
    events = s.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(6)).all()
    notes = s.scalars(select(Notification).where(Notification.read.is_(False)).order_by(Notification.id.desc())).all()
    return {
        "counts": {k: len(v) for k, v in by.items()}, "amounts": {k: total(v) for k, v in by.items()},
        "needs_manager": sum(1 for r in by["Needs Review"] if r.needs_manager),
        "decided_by_system": auto, "total": len(rows),
        "waiting_reasons": reasons.most_common(),
        "queue": [row(r) for r in sorted(by["Needs Review"], key=lambda r: (not r.needs_manager, r.id))],
        "spot_checks": [row(r) for r in rows if r.spot_check],
        "activity": [event(e) for e in events],
        "notifications": [{"id": n.id, "at": n.at.isoformat(), "kind": n.kind, "message": n.message,
                           "affected": n.affected_invoice_ids} for n in notes],
        "model": {
            "cost_usd": round(sum((r.meta or {}).get("cost_usd", 0) for r in rows), 4),
            "reads": sum(1 for r in rows if (r.meta or {}).get("model")),
            "avg_seconds": round(sum((r.meta or {}).get("latency_ms", 0) for r in rows)
                                 / max(1, sum(1 for r in rows if (r.meta or {}).get("latency_ms"))) / 1000, 1),
        },
    }


@app.get("/api/invoices")
def list_invoices(status: str = "", q: str = "", s: Session = Depends(db)):
    stmt = select(Invoice).order_by(Invoice.id)
    if status:
        stmt = stmt.where(Invoice.status == status)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Invoice.vendor_name.ilike(like), Invoice.invoice_number.ilike(like),
                              Invoice.file_name.ilike(like), Invoice.po_number.ilike(like)))
    return [row(r) for r in s.scalars(stmt)]


@app.get("/api/invoices/{invoice_id}")
def get_invoice(invoice_id: int, user: dict = Depends(current_user), s: Session = Depends(db)):
    inv = s.get(Invoice, invoice_id) or (_ for _ in ()).throw(HTTPException(404, "Not found"))
    events = s.scalars(select(AuditEvent).where(AuditEvent.invoice_id == invoice_id).order_by(AuditEvent.id)).all()
    return {**row(inv), "extraction": inv.extraction, "meta": inv.meta, "checks": inv.checks,
            "reference_source": inv.reference_source, "erp_reference": inv.erp_reference,
            "uploaded_by": inv.uploaded_by, "config_version": inv.config_version,
            "approval_blockers": pipeline.approval_blockers(inv, user) if inv.status == "Needs Review" else [],
            "related_ids": sorted(pipeline.related_ids(inv)), "history": [event(e) for e in events]}


@app.get("/api/invoices/{invoice_id}/pdf")
def get_pdf(invoice_id: int, s: Session = Depends(db)):
    inv = s.get(Invoice, invoice_id)
    if not inv:
        raise HTTPException(404, "Not found")
    return FileResponse(inv.stored_path, media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{inv.file_name}"'})


def _page_png(inv: Invoice) -> Path:
    """First page as an image, cached next to the PDF. Works in every browser, phones included."""
    out = Path(inv.stored_path).with_suffix(".png")
    if not out.exists():
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(inv.stored_path)
        doc[0].render(scale=2).to_pil().save(out)
    return out


@app.get("/api/invoices/{invoice_id}/page.png")
def get_page(invoice_id: int, s: Session = Depends(db)):
    inv = s.get(Invoice, invoice_id)
    if not inv:
        raise HTTPException(404, "Not found")
    return FileResponse(_page_png(inv), media_type="image/png")


@app.get("/api/invoices/{invoice_id}/related/{related_id}/page.png")
def get_related_page(invoice_id: int, related_id: int, s: Session = Depends(db)):
    inv = s.get(Invoice, invoice_id)
    if not inv or related_id not in pipeline.related_ids(inv):
        raise HTTPException(404, "Not linked to this invoice")
    return get_page(related_id, s)


@app.get("/api/invoices/{invoice_id}/related/{related_id}")
def get_related(invoice_id: int, related_id: int, user: dict = Depends(current_user), s: Session = Depends(db)):
    try:
        return pipeline.related_view(s, invoice_id, related_id, user["id"])
    except pipeline.ActionError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/invoices/{invoice_id}/related/{related_id}/pdf")
def get_related_pdf(invoice_id: int, related_id: int, s: Session = Depends(db)):
    inv = s.get(Invoice, invoice_id)
    if not inv or related_id not in pipeline.related_ids(inv):
        raise HTTPException(404, "Not linked to this invoice")
    return get_pdf(related_id, s)


# ------------------------------------------------------------------------------------------- actions
class Note(BaseModel):
    text: str


@app.post("/api/invoices/{invoice_id}/approve")
def approve(invoice_id: int, body: Note, user: dict = Depends(current_user), s: Session = Depends(db)):
    try:
        with ERPSession() as erp:
            return row(pipeline.approve(s, invoice_id, user["id"], body.text, erp))
    except pipeline.ActionError as exc:
        fail(exc)


@app.post("/api/invoices/{invoice_id}/reject")
def reject(invoice_id: int, body: Note, user: dict = Depends(current_user), s: Session = Depends(db)):
    try:
        return row(pipeline.reject(s, invoice_id, user["id"], body.text))
    except pipeline.ActionError as exc:
        fail(exc)


@app.post("/api/invoices/{invoice_id}/recheck")
def recheck(invoice_id: int, user: dict = Depends(current_user), s: Session = Depends(db)):
    try:
        with ERPSession() as erp:
            ref = erp.read_reference()
            return row(pipeline.recheck(s, invoice_id, user["id"], ref, load_snapshot().invoices, erp))
    except pipeline.ActionError as exc:
        fail(exc)


@app.post("/api/upload")
def upload(files: list[UploadFile] = File(...), user: dict = Depends(current_user), s: Session = Depends(db)):
    reader = make_reader(READER)
    out = []
    with ERPSession() as erp, tempfile.TemporaryDirectory() as tmp:
        ref = erp.read_reference()
        for f in files:
            if not (f.filename or "").lower().endswith(".pdf"):
                raise HTTPException(400, f"{f.filename}: only PDF files")
            path = Path(tmp) / Path(f.filename).name
            path.write_bytes(f.file.read())
            out.append(row(pipeline.process_file(s, path, reader=reader, ref=ref, history=load_snapshot().invoices,
                                                 erp=erp, uploaded_by=user["id"])))
    return out


@app.get("/api/audit")
def audit_log(limit: int = 200, s: Session = Depends(db)):
    return [event(e) for e in s.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit))]


@app.post("/api/notifications/{note_id}/read")
def mark_read(note_id: int, user: dict = Depends(current_user), s: Session = Depends(db)):
    n = s.get(Notification, note_id)
    if n:
        n.read = True
        s.commit()
    return {"ok": True}


# The built UI, if present
_dist = ROOT / "ui" / "dist"
if _dist.exists():
    app.mount("/", StaticFiles(directory=_dist, html=True), name="ui")
