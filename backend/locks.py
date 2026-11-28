"""写入短锁，防并发双写。"""
from __future__ import annotations

import time
from contextlib import contextmanager
from fastapi import APIRouter, Header, HTTPException

from auth import current_user, require_writer
from db import connect
from models import TRANSITION_MUTEX_NAME

router = APIRouter(prefix="/api/locks", tags=["locks"])


def transition_mutex_key(playlist_id: int) -> str:
    return f"{TRANSITION_MUTEX_NAME}:playlist:{playlist_id}"


@contextmanager
def transition_mutex(playlist_id: int, holder: str):
    """清单过渡枚举互斥：甲直写与乙影子升正共用同一把锁，败方只留痕。"""
    key = transition_mutex_key(playlist_id)
    try:
        acquire(key, holder)
    except HTTPException:
        from audit_svc import write_audit, write_history
        write_audit(
            holder,
            "playlist.transition_mutex.loser",
            {"lock_key": key, "playlist_id": playlist_id},
        )
        write_history(
            "playlist",
            playlist_id,
            "transition_mutex_loser",
            f"未取得{TRANSITION_MUTEX_NAME}：{key}",
            holder,
        )
        raise
    try:
        yield key
    finally:
        release(key, holder)


def acquire(lock_key: str, holder: str, ttl_sec: int = 20) -> None:
    now = time.time()
    with connect() as conn:
        row = conn.execute(
            "SELECT holder, expires_at FROM write_locks WHERE lock_key=?",
            (lock_key,),
        ).fetchone()
        if row and row["expires_at"] > now and row["holder"] != holder:
            raise HTTPException(409, f"资源锁定中：{row['holder']}")
        conn.execute(
            "INSERT INTO write_locks(lock_key,holder,expires_at) VALUES(?,?,?) "
            "ON CONFLICT(lock_key) DO UPDATE SET holder=excluded.holder, expires_at=excluded.expires_at",
            (lock_key, holder, now + ttl_sec),
        )
        conn.commit()


def release(lock_key: str, holder: str) -> None:
    with connect() as conn:
        conn.execute(
            "DELETE FROM write_locks WHERE lock_key=? AND holder=?",
            (lock_key, holder),
        )
        conn.commit()


@router.post("/acquire")
def api_acquire(body: dict, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    key = (body.get("lock_key") or "").strip()
    if not key:
        raise HTTPException(400, "缺少 lock_key")
    acquire(key, user["username"], int(body.get("ttl_sec") or 20))
    return {"ok": True, "lock_key": key, "holder": user["username"]}


@router.post("/release")
def api_release(body: dict, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    key = (body.get("lock_key") or "").strip()
    release(key, user["username"])
    return {"ok": True}
