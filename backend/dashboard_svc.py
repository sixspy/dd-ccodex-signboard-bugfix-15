"""总览。"""
from __future__ import annotations

from fastapi import APIRouter, Header

from auth import current_user
from db import PRODUCT_META, connect
from models import TRANSITION_KINDS
from validators import is_legal_transition

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        screens = conn.execute("SELECT COUNT(*) c FROM screens").fetchone()["c"]
        online = conn.execute("SELECT COUNT(*) c FROM screens WHERE status='online'").fetchone()["c"]
        assets = conn.execute("SELECT COUNT(*) c FROM assets WHERE status='ready'").fetchone()["c"]
        pubs = conn.execute(
            "SELECT COUNT(*) c FROM publications WHERE official=1 AND status='published'"
        ).fetchone()["c"]
        shadows = conn.execute(
            "SELECT COUNT(*) c FROM publish_shadows WHERE status='open'"
        ).fetchone()["c"]
        panics = conn.execute("SELECT COUNT(*) c FROM panic_events").fetchone()["c"]
        overrides = conn.execute(
            "SELECT COUNT(*) c FROM overrides WHERE official=1 AND active=1"
        ).fetchone()["c"]
        # BUGFIX-15 假灯落点（总览服务）：非法过渡清单计数，ready 假绿一屏可见
        playlist_rows = conn.execute("SELECT id, status, transition FROM playlists").fetchall()
        illegal_transition = sum(1 for r in playlist_rows if not is_legal_transition(r["transition"]))
        illegal_ready = sum(
            1 for r in playlist_rows
            if r["status"] == "ready" and not is_legal_transition(r["transition"])
        )
        open_transition_shadows = conn.execute(
            "SELECT COUNT(*) c FROM transition_shadows WHERE status='open'"
        ).fetchone()["c"]
    return {
        "product": PRODUCT_META["name"],
        "domain": PRODUCT_META["domain"],
        "sub": PRODUCT_META["sub"],
        "skeleton": PRODUCT_META["skeleton"],
        "screens": screens,
        "online_screens": online,
        "ready_assets": assets,
        "official_publications": pubs,
        "open_shadows": shadows,
        "panic_events": panics,
        "active_overrides": overrides,
        "illegal_transition_playlists": illegal_transition,
        "illegal_transition_ready": illegal_ready,
        "open_transition_shadows": open_transition_shadows,
        "transition_kinds": list(TRANSITION_KINDS),
    }
