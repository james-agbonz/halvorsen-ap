from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from .config import get_config, path_from_root


def now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[int] = mapped_column(primary_key=True)
    file_name: Mapped[str] = mapped_column(String(255))
    file_sha256: Mapped[str] = mapped_column(String(64), unique=True)   # the same file twice is one invoice
    stored_path: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), index=True)          # Processing | Posted | Needs Review | Rejected
    reason: Mapped[str] = mapped_column(Text, default="")
    needs_manager: Mapped[bool] = mapped_column(Boolean, default=False)
    spot_check: Mapped[bool] = mapped_column(Boolean, default=False)
    # Flat copies for the list view and search
    vendor_id: Mapped[str | None] = mapped_column(String(20), index=True)
    vendor_name: Mapped[str | None] = mapped_column(String(255))
    invoice_number: Mapped[str | None] = mapped_column(String(100))
    invoice_date: Mapped[str | None] = mapped_column(String(10))
    po_number: Mapped[str | None] = mapped_column(String(50))
    total: Mapped[str | None] = mapped_column(String(20))
    language: Mapped[str | None] = mapped_column(String(8))
    # Full records
    extraction: Mapped[dict | None] = mapped_column(JSON)
    meta: Mapped[dict | None] = mapped_column(JSON)
    checks: Mapped[list | None] = mapped_column(JSON)
    reference_source: Mapped[str | None] = mapped_column(String(20))   # live | snapshot
    # ERP
    erp_id: Mapped[str | None] = mapped_column(String(50))
    erp_reference: Mapped[str | None] = mapped_column(String(255))
    # Who and when
    uploaded_by: Mapped[str] = mapped_column(String(100), default="system")
    decided_by: Mapped[str | None] = mapped_column(String(100))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    config_version: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    @property
    def label(self) -> str:
        return f"#{self.id:02d} {self.invoice_number or '(no number)'}"


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoices.id"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    actor: Mapped[str] = mapped_column(String(100))        # "system" or a user id
    role: Mapped[str] = mapped_column(String(20))
    action: Mapped[str] = mapped_column(String(40))        # received, extracted, checked, posted, approved, rejected, viewed_related, ...
    message: Mapped[str] = mapped_column(Text)
    data: Mapped[dict | None] = mapped_column(JSON)
    config_version: Mapped[str] = mapped_column(String(64))


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    kind: Mapped[str] = mapped_column(String(40))          # vendor_added, po_changed, ...
    message: Mapped[str] = mapped_column(Text)
    data: Mapped[dict | None] = mapped_column(JSON)
    affected_invoice_ids: Mapped[list | None] = mapped_column(JSON)
    read: Mapped[bool] = mapped_column(Boolean, default=False)


class ReferenceSnapshot(Base):
    """The last vendor/PO lists we saw, so the sync job can tell what changed."""
    __tablename__ = "reference_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    source: Mapped[str] = mapped_column(String(20))
    vendors: Mapped[list] = mapped_column(JSON)
    pos: Mapped[list] = mapped_column(JSON)
    invoice_count: Mapped[int] = mapped_column(Integer, default=0)


APPEND_ONLY = [
    "CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_events "
    "BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;",
    "CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_events "
    "BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;",
]

_engines: dict[str, object] = {}


def get_engine(url: str | None = None):
    url = url or get_config()["store"]["url"]
    if url.startswith("sqlite:///") and not url.startswith("sqlite:////") and ":memory:" not in url:
        db_path = path_from_root(url.removeprefix("sqlite:///"))
        db_path.parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite:///{db_path}"
    if url not in _engines:
        engine = create_engine(url, future=True)
        if url.startswith("sqlite"):
            @event.listens_for(engine, "connect")
            def _pragmas(conn, _):
                conn.execute("PRAGMA foreign_keys=ON")
                conn.execute("PRAGMA journal_mode=WAL")
        Base.metadata.create_all(engine)
        if url.startswith("sqlite"):
            with engine.begin() as conn:
                for stmt in APPEND_ONLY:
                    conn.execute(text(stmt))
        _engines[url] = engine
    return _engines[url]


def session_factory(url: str | None = None) -> sessionmaker[Session]:
    return sessionmaker(get_engine(url), expire_on_commit=False)


def audit(db: Session, action: str, message: str, *, invoice_id: int | None = None, actor: str = "system",
          role: str = "system", data: dict | None = None) -> AuditEvent:
    event_row = AuditEvent(invoice_id=invoice_id, actor=actor, role=role, action=action, message=message,
                           data=data, config_version=get_config()["config_version"])
    db.add(event_row)
    return event_row
