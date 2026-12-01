from sqlalchemy import create_engine, text, inspect
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import sessionmaker, Session
from app.models.models import Base
import os
import sys

# Dev: packaging.db sits next to the app/ package folder.
# Frozen (PyInstaller etc.): __file__ points into a temp extraction dir that is
# wiped on exit, which would silently lose every edit — keep the DB next to
# the executable instead.
if getattr(sys, "frozen", False):
    _DB_DIR = os.path.dirname(sys.executable)
else:
    _DB_DIR = os.path.join(os.path.dirname(__file__), "..", "..")
DB_PATH = os.path.join(_DB_DIR, "packaging.db")
DB_URL = f"sqlite:///{os.path.abspath(DB_PATH)}"

engine = create_engine(DB_URL, echo=False)
SessionLocal = sessionmaker(bind=engine)


def init_db():
    Base.metadata.create_all(engine)   # creates missing TABLES only
    _run_migrations()                  # adds missing COLUMNS on existing tables


def get_session() -> Session:
    return SessionLocal()


# ── Lightweight migrations ──────────────────────────────────────────────────
# create_all() never alters an existing table, so any new column added to a
# model (e.g. LayerPad.length / LayerPad.width, added for Fix #4 — pad/box
# footprint fit checking) needs to be added by hand to a DB file that
# already exists on disk. This project has no Alembic setup, so this is a
# small hand-rolled, idempotent migration step: safe to run on every
# startup, a no-op once the columns already exist.

def _run_migrations():
    insp = inspect(engine)
    if "layer_pads" not in insp.get_table_names():
        return  # fresh DB — create_all() already built the current schema

    existing_cols = {c["name"] for c in insp.get_columns("layer_pads")}
    with engine.begin() as conn:
        if "length" not in existing_cols:
            conn.execute(text("ALTER TABLE layer_pads ADD COLUMN length FLOAT"))
        if "width" not in existing_cols:
            conn.execute(text("ALTER TABLE layer_pads ADD COLUMN width FLOAT"))

    if "length" not in existing_cols or "width" not in existing_cols:
        _backfill_layer_pad_dims()


def _backfill_layer_pad_dims():
    """
    Best-effort one-time backfill for existing rows: many pad descriptions
    in the wild encode their size as free text, e.g.
    "PACKING LAYER PAD 380x280mm". Where that pattern is confidently
    parseable, use it to populate the new length/width columns so existing
    data isn't left entirely blank. Anything that can't be confidently
    parsed is left NULL — the optimizer treats NULL length/width as
    "unknown fit" and will not auto-select that pad (Fix #4), rather than
    silently guessing. Review/complete these values via the Materials
    dialog after upgrade.
    """
    import re
    from app.models.models import LayerPad

    pattern = re.compile(r"(\d+(?:\.\d+)?)\s*[xX×]\s*(\d+(?:\.\d+)?)\s*mm", re.IGNORECASE)

    session = SessionLocal()
    try:
        pads = session.query(LayerPad).filter(
            (LayerPad.length.is_(None)) | (LayerPad.width.is_(None))
        ).all()
        parsed, unparsed = [], []
        for p in pads:
            m = pattern.search(p.description or "")
            if m:
                p.length = float(m.group(1))
                p.width = float(m.group(2))
                parsed.append(p.item_code)
            else:
                unparsed.append(p.item_code)
        session.commit()
        if parsed:
            print(f"[migration] Backfilled length/width for pads from description: {parsed}")
        if unparsed:
            print(f"[migration] Could NOT parse dimensions for pads (left NULL, "
                  f"please set manually in Materials > Layer Pads): {unparsed}")
    finally:
        session.close()


# ── Shared safe-commit helper (Fix #8) ──────────────────────────────────────
# Every dialog's _save()/_delete() previously called session.commit() with
# no error handling at all, so a duplicate primary key (or a locked DB file)
# raised an unhandled exception straight out of Qt's event loop. This
# centralizes commit + rollback-on-failure + close, and returns whether it
# succeeded so callers can decide what to do (show a warning, keep the
# dialog open, etc.) instead of crashing.

def safe_commit(session: Session, parent_widget=None,
                 conflict_message: str = "This item code / revision already exists.",
                 generic_message: str = "Could not save changes to the database.") -> bool:
    """
    Commit `session`, always closing it afterwards. On failure, rolls back
    and (if `parent_widget` is given) shows a QMessageBox warning instead of
    letting the exception propagate. Returns True on success, False on
    failure.
    """
    try:
        session.commit()
        return True
    except IntegrityError:
        session.rollback()
        _warn(parent_widget, "Save failed", conflict_message)
        return False
    except OperationalError as e:
        session.rollback()
        _warn(parent_widget, "Save failed", f"{generic_message}\n\n{e}")
        return False
    finally:
        session.close()


def _warn(parent_widget, title, message):
    if parent_widget is None:
        print(f"[{title}] {message}")
        return
    # Imported lazily so app/database has no hard dependency on PySide6 —
    # the engine layer (which also imports this module indirectly via
    # models) should stay usable without a Qt installation, e.g. in tests.
    from PySide6.QtWidgets import QMessageBox
    QMessageBox.warning(parent_widget, title, message)