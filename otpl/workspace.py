"""Which workspace a request is for. Two, on one data store, and nothing crosses between them:

- ``mine``: a firm's own, empty to start with: no reports, no shared pages. Its clients are those in the data store.
- ``demo``: a made-up firm with about 5,000 clients, standard and custom reports, covers and disclosures.

The caller says so in the ``X-Workspace`` header (or ``?workspace=``, for links). Without it: the demo, as the API always was."""
from __future__ import annotations

from contextvars import ContextVar
from urllib.parse import parse_qs

_NOW: ContextVar[str] = ContextVar("workspace", default="")


def mine() -> bool:
    return _NOW.get() == "mine"


def said() -> str:
    """"mine", "demo", or "" when the caller didn't say."""
    return _NOW.get()


class use:
    """``with use("mine"): ...``"""

    def __init__(self, name: str):
        self.name = name

    def __enter__(self):
        self._was = _NOW.set(self.name)

    def __exit__(self, *_):
        _NOW.reset(self._was)


class Middleware:
    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        name = ""
        if scope["type"] == "http":
            name = next((v.decode("latin-1") for k, v in scope.get("headers", []) if k == b"x-workspace"), "") \
                or (parse_qs(scope.get("query_string", b"").decode("latin-1")).get("workspace") or [""])[0]
        with use(name if name in ("mine", "demo") else ""):
            await self.inner(scope, receive, send)
