"""Metadata for the template library (SQLAlchemy Core): SQLite locally and in tests, Postgres when hosted.

Tables follow docs/persistence.md. Template files live in the object store (objects.py); here we keep
their SHA-256, the manifests (JSON), the edit log, channels, client pins, golden payloads and render history.
The schema is created on first use (create_all); move to Alembic migrations once it settles.
"""
from __future__ import annotations

import datetime as dt
import os
from typing import Any

import sqlalchemy as sa
from sqlalchemy.pool import NullPool

metadata = sa.MetaData()

templates = sa.Table(
    "templates", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("slug", sa.String(80), nullable=False, unique=True),
    sa.Column("name", sa.String(200), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)

versions = sa.Table(
    "template_versions", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("template_id", sa.Integer, sa.ForeignKey("templates.id", ondelete="CASCADE"), nullable=False),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("parent_version", sa.Integer),
    sa.Column("status", sa.String(12), nullable=False),  # draft | published | retired
    sa.Column("template_sha", sa.String(64), nullable=False),
    sa.Column("manifest", sa.JSON, nullable=False),
    sa.Column("migrations", sa.JSON, nullable=False),  # {"old_slot": "new_slot"} vs the parent
    sa.Column("compat", sa.JSON),  # contract diff vs the parent: {"level": none|additive|breaking, "changes": [...]}
    sa.Column("regress", sa.JSON),  # last regression result + the state it was run on
    sa.Column("note", sa.Text, nullable=False, server_default=""),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("published_at", sa.DateTime(timezone=True)),
    sa.UniqueConstraint("template_id", "version", name="uq_template_version"),
)

manifest_ops = sa.Table(
    "manifest_ops", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("version_id", sa.Integer, sa.ForeignKey("template_versions.id", ondelete="CASCADE"), nullable=False),
    sa.Column("op", sa.JSON, nullable=False),
    sa.Column("at", sa.DateTime(timezone=True), nullable=False),
)

channels = sa.Table(
    "channels", metadata,
    sa.Column("template_id", sa.Integer, sa.ForeignKey("templates.id", ondelete="CASCADE"), primary_key=True),
    sa.Column("name", sa.String(40), primary_key=True),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
)

clients = sa.Table(  # per-client override: follow a channel, or pin one version
    "client_pins", metadata,
    sa.Column("template_id", sa.Integer, sa.ForeignKey("templates.id", ondelete="CASCADE"), primary_key=True),
    sa.Column("client_key", sa.String(120), primary_key=True),
    sa.Column("channel", sa.String(40)),
    sa.Column("version", sa.Integer),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
)

golden = sa.Table(
    "golden_payloads", metadata,
    sa.Column("template_id", sa.Integer, sa.ForeignKey("templates.id", ondelete="CASCADE"), primary_key=True),
    sa.Column("name", sa.String(120), primary_key=True),
    sa.Column("payload", sa.JSON, nullable=False),
    sa.Column("payload_sha", sa.String(64), nullable=False),
    sa.Column("source", sa.String(20), nullable=False),  # manual | render
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)

shared_docs = sa.Table(  # covers and disclosures shared by every report: one row per saved revision, never overwritten
    "shared_docs", metadata,
    sa.Column("rev", sa.Integer, primary_key=True),
    sa.Column("doc", sa.JSON, nullable=False),
    sa.Column("change", sa.String(400), nullable=False, default=""),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)

renders = sa.Table(
    "renders", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("template_id", sa.Integer, sa.ForeignKey("templates.id", ondelete="CASCADE"), nullable=False),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("resolved_by", sa.String(80), nullable=False),  # e.g. "channel:published", "client:ACME", "version:3"
    sa.Column("payload_sha", sa.String(64), nullable=False),
    sa.Column("ok", sa.Boolean, nullable=False),
    sa.Column("slides_out", sa.Integer, nullable=False),
    sa.Column("findings", sa.JSON, nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def database_url() -> str | None:
    """OTPL_DATABASE_URL, else what the Vercel Marketplace (Neon / Supabase) injects; local default: SQLite."""
    for var in ("OTPL_DATABASE_URL", "DATABASE_URL", "POSTGRES_URL"):
        url = os.environ.get(var)
        if url:
            return url
    from .hosting import durable_disk

    if not durable_disk():
        return None  # no durable disk (serverless, most containers): require a real database
    return "sqlite:///" + os.environ.get("OTPL_SQLITE_PATH", ".otpl/library.db")


def _normalize(url: str) -> str:
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


_engines: dict[str, sa.Engine] = {}


def engine(url: str | None = None) -> sa.Engine:
    url = url or database_url()
    if not url:
        raise RuntimeError("no database configured: set DATABASE_URL (Postgres) to enable the template library")
    url = _normalize(url)
    if url not in _engines:
        if url.startswith("sqlite:///") and not url.startswith("sqlite:///:memory:"):
            os.makedirs(os.path.dirname(url[len("sqlite:///"):]) or ".", exist_ok=True)
        kwargs: dict[str, Any] = {}
        if url.startswith("postgresql"):
            # Serverless: every invocation is short-lived, so don't hold a pool; use the provider's pooled URL.
            kwargs["poolclass"] = NullPool
            kwargs["connect_args"] = {"prepare_threshold": None}  # transaction poolers can't keep prepared statements
        eng = sa.create_engine(url, **kwargs)
        if url.startswith("sqlite"):
            @sa.event.listens_for(eng, "connect")
            def _fk(conn, _):  # noqa: ANN001
                conn.execute("PRAGMA foreign_keys=ON")
        metadata.create_all(eng)
        _engines[url] = eng
    return _engines[url]


def backend(url: str | None = None) -> str | None:
    url = url or database_url()
    if not url:
        return None
    return "postgres" if _normalize(url).startswith("postgresql") else "sqlite" if url.startswith("sqlite") else url.split(":", 1)[0]


def row(r) -> dict[str, Any] | None:
    return dict(r._mapping) if r is not None else None
