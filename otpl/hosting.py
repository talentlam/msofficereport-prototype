"""Where the app runs, read from the environment: the one place for differences between platforms.

Each answer can be set explicitly, so a new platform (Azure App Service or Container Apps, a Linux VM, a laptop)
needs configuration, not code. Unset, the defaults keep the prototype's behaviour: Vercel is detected from its
`VERCEL` variable; anywhere else is treated like a local machine.

| Variable                | Meaning                                                   | Default                     |
|-------------------------|-----------------------------------------------------------|-----------------------------|
| OTPL_HOSTED             | shared deployment (not someone's own machine)              | on Vercel                   |
| OTPL_REQUEST_LIMIT_MB   | largest request/response body the platform allows          | 4 on Vercel, else no limit  |
| OTPL_DURABLE_DISK       | local disk survives restarts (safe for SQLite and files)   | not on Vercel               |
| OTPL_SERVE_UI           | the app itself serves the built UI in public/              | not on Vercel (CDN does)    |
| OTPL_BUILD_COMMIT/_BRANCH/_ENV | what the build stamp shows                          | Vercel's git variables      |
"""
from __future__ import annotations

import os

MB = 1024 * 1024


def _flag(name: str) -> bool | None:
    v = (os.environ.get(name) or "").strip().lower()
    if not v:
        return None
    return v in ("1", "true", "yes", "on")


def on_vercel() -> bool:
    return bool(os.environ.get("VERCEL"))


def hosted() -> bool:
    f = _flag("OTPL_HOSTED")
    return on_vercel() if f is None else f


def request_limit() -> int | None:
    """Bytes a request or response body may have here (None: no platform limit)."""
    v = (os.environ.get("OTPL_REQUEST_LIMIT_MB") or "").strip()
    if v:
        return int(float(v) * MB) if float(v) > 0 else None
    return 4 * MB if on_vercel() else None


def durable_disk() -> bool:
    f = _flag("OTPL_DURABLE_DISK")
    return (not on_vercel()) if f is None else f


def serve_ui() -> bool:
    f = _flag("OTPL_SERVE_UI")
    return (not on_vercel()) if f is None else f


def build() -> dict:
    sha = os.environ.get("OTPL_BUILD_COMMIT") or os.environ.get("VERCEL_GIT_COMMIT_SHA", "")
    ref = os.environ.get("OTPL_BUILD_BRANCH") or os.environ.get("VERCEL_GIT_COMMIT_REF", "")
    env = os.environ.get("OTPL_BUILD_ENV") or os.environ.get("VERCEL_ENV") or ("local" if not hosted() else None)
    return {"commit": sha[:7] or None, "branch": ref or None, "env": env}
