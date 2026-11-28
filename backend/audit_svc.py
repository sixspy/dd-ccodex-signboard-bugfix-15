"""审计与辅助查询。"""
from __future__ import annotations

import json
import time
from fastapi import APIRouter, Header

from auth import current_user
from db import connect, rows_to_list
from validators import is_legal_transition

router = APIRouter(prefix="/api/audit", tags=["audit"])


def write_audit(actor: str, action: str, payload: dict) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(actor,action,payload,created_at) VALUES(?,?,?,?)",
            (actor, action, json.dumps(payload, ensure_ascii=False), time.time()),
        )
        conn.commit()


def write_history(entity_kind: str, entity_id: int, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO change_history(entity_kind,entity_id,action,detail,actor,created_at) VALUES(?,?,?,?,?,?)",
            (entity_kind, entity_id, action, detail, actor, time.time()),
        )
        conn.commit()


@router.get("/recent")
def recent(limit: int = 50, authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?",
            (max(1, min(limit, 200)),),
        ).fetchall()
    return {"items": rows_to_list(rows)}


@router.get("/transition-violations")
def transition_violations(authorization: str | None = Header(default=None)):
    """BUGFIX-15 假灯落点（审计服务）：非法过渡清单与互斥败方留痕同页可查。"""
    current_user(authorization)
    with connect() as conn:
        bad_playlists = rows_to_list(
            conn.execute("SELECT * FROM playlists ORDER BY id DESC").fetchall()
        )
        bad_playlists = [
            dict(p, transition_valid=is_legal_transition(p["transition"]))
            for p in bad_playlists
            if not is_legal_transition(p["transition"])
        ]
        losers = rows_to_list(
            conn.execute(
                "SELECT * FROM audit_log WHERE action='playlist.transition_mutex.loser' ORDER BY id DESC"
            ).fetchall()
        )
    return {"illegal_playlists": bad_playlists, "mutex_losers": losers}
