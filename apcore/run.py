import argparse
import sys
import time
from collections import Counter
from pathlib import Path

from sqlalchemy import select

from .config import get_config, path_from_root
from .erp import ERPClient, FakeERP, load_reference, load_snapshot
from .normalize import plain
from .pipeline import process_file
from .reader import make_reader
from .store import Base, Invoice, get_engine, session_factory


def reset_db():
    url = get_config()["store"]["url"]
    if url.startswith("sqlite:///"):
        db = path_from_root(url.removeprefix("sqlite:///"))
        for suffix in ("", "-wal", "-shm"):
            Path(str(db) + suffix).unlink(missing_ok=True)
    else:
        Base.metadata.drop_all(get_engine())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="stored reads + in-memory ERP; no keys needed")
    ap.add_argument("--check-only", action="store_true", help="read and check, post nothing")
    ap.add_argument("--reader", choices=["openai", "fixture"], default=None)
    ap.add_argument("--erp", choices=["live", "fake", "none"], default=None)
    ap.add_argument("--folder", default=get_config()["paths"]["invoices"])
    ap.add_argument("--reset", action="store_true", help="start from an empty database")
    ap.add_argument("--show-browser", action="store_true")
    args = ap.parse_args(argv)

    args.reader = args.reader or ("fixture" if args.offline else "openai")
    args.erp = args.erp or ("none" if args.check_only else "fake" if args.offline else "live")
    if args.reset:
        reset_db()
    reader = make_reader(args.reader)
    history = load_snapshot().invoices
    files = sorted(path_from_root(args.folder).glob("*.pdf"))
    if not files:
        sys.exit(f"No PDFs in {args.folder}")

    started = time.monotonic()
    Session = session_factory()
    if args.erp == "live":
        erp_ctx = ERPClient(headless=not args.show_browser)
    elif args.erp == "fake":
        erp_ctx = FakeERP()
    else:
        erp_ctx = None

    def run(erp):
        ref = erp.read_reference() if erp else load_reference(live=False)
        print(f"Reference data: {ref.source} · {len(ref.vendors)} vendors, {len(ref.pos)} POs, "
              f"{len(ref.invoices)} ERP invoices. {ref.note}\n")
        with Session() as db:
            for f in files:
                inv = process_file(db, f, reader=reader, ref=ref, history=history, erp=erp)
                flags = (" [Manager]" if inv.needs_manager else "") + (" [spot check]" if inv.spot_check else "")
                print(f"{f.name:16} {inv.status:13} {plain(inv.reason)}{flags}")

    if erp_ctx is None:
        run(None)
    else:
        with erp_ctx as erp:
            run(erp)

    with Session() as db:
        rows = db.scalars(select(Invoice)).all()
        counts = Counter(r.status for r in rows)
        cost = sum((r.meta or {}).get("cost_usd", 0) for r in rows)
    print(f"\n{dict(counts)} · {len(files)} files in {time.monotonic() - started:.1f}s · model cost ${cost:.4f}")


if __name__ == "__main__":
    main()
