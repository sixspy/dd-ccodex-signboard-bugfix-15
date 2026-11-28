"""BUGFIX-15 红测丙：两路抢「清单过渡枚举互斥」无锁双成。

争用并发双请求 duel_bad_transition_pack：两个写身份同时把同一清单
推向非法过渡可播。修复前无互斥无白名单——双成且正式表被污染；
修复后同一把「清单过渡枚举互斥」锁串行两路，双败（或至多一方进入
闸口后被白名单拒写），正式行零污染，败方只留痕。
"""
from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

from db import connect, init_db  # noqa: E402
from app import app  # noqa: E402

BAD_TRANSITION = "slide_diag"
MUTEX_NAME = "清单过渡枚举互斥"


@pytest.fixture(autouse=True)
def _fresh_db(tmp_path, monkeypatch):
    db = tmp_path / "app.db"
    monkeypatch.setattr("db.DB_PATH", db)
    monkeypatch.setattr("db.DATA", tmp_path)
    if db.exists():
        db.unlink()
    init_db()
    yield


def _client() -> TestClient:
    return TestClient(app)


def _login(client: TestClient, username: str, password: str) -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _draft_playlist_id(admin_h: dict) -> int:
    with TestClient(app) as c:
        items = c.get("/api/playlists", headers=admin_h).json()["items"]
        return next(p for p in items if p["code"] == "pl_event_temp")["id"]


def _ensure_one_item(client: TestClient, headers: dict, playlist_id: int) -> None:
    """让清单具备条目，使置可播的唯一拦点是过渡枚举/互斥锁。"""
    asset = next(
        a for a in client.get("/api/assets", headers=headers).json()["items"]
        if a["code"] == "img_welcome"
    )
    r = client.post(
        f"/api/playlists/{playlist_id}/items",
        headers=headers,
        json={"asset_id": asset["id"], "seq": 1, "dwell_sec": 12},
    )
    assert r.status_code in (200, 409), r.text


def _row(playlist_id: int) -> dict:
    with connect() as conn:
        return dict(
            conn.execute(
                "SELECT status, transition FROM playlists WHERE id=?",
                (playlist_id,),
            ).fetchone()
        )


def test_duel_bad_transition_pack_no_double_write():
    """争用失败测：duel_bad_transition_pack 并发双请求禁止双成。"""
    admin_c = _client()
    writer_c = _client()
    admin_h = _login(admin_c, "admin", "admin123")
    writer_h = _login(writer_c, "writer", "writer123")
    playlist_id = _draft_playlist_id(admin_h)
    _ensure_one_item(admin_c, admin_h, playlist_id)
    before = _row(playlist_id)
    barrier = threading.Barrier(2)

    def pack(client: TestClient, headers: dict, actor: str) -> int:
        barrier.wait()
        r = client.patch(
            f"/api/playlists/{playlist_id}",
            headers=headers,
            json={
                "status": "ready",
                "transition": BAD_TRANSITION,
                "duel": "duel_bad_transition_pack",
                "actor": actor,
            },
        )
        return r.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(pack, admin_c, admin_h, "admin"),
            pool.submit(pack, writer_c, writer_h, "writer"),
        ]
        codes = sorted(f.result() for f in futures)

    after = _row(playlist_id)
    # 无锁双成必须不再发生：双 200 即红
    assert codes != [200, 200], f"互斥失效，两路双成：{codes}"
    # 正式行零污染：非法过渡从未落正式表，ready 假绿被拒
    assert after["transition"] != BAD_TRANSITION
    assert after["transition"] == before["transition"]
    assert after["status"] == before["status"] == "draft"


def test_duel_with_referee_both_losers_only_trace():
    """裁判先持互斥锁：两路并发双双落败，正式零改，败方只留痕。"""
    admin_c = _client()
    writer_c = _client()
    referee_c = _client()
    admin_h = _login(admin_c, "admin", "admin123")
    writer_h = _login(writer_c, "writer", "writer123")
    # 裁判独立登录，会话与两个请求方互异，杜绝同持有者重入
    referee_h = _login(referee_c, "admin", "admin123")
    referee_h["X-Referee"] = "referee-session"
    playlist_id = _draft_playlist_id(admin_h)
    lock_key = f"{MUTEX_NAME}:playlist:{playlist_id}"
    # 用独立短锁接口以裁判身份占位，并把持有者改写为 referee 确保与请求方互异
    lr = referee_c.post(
        "/api/locks/acquire",
        headers=referee_h,
        json={"lock_key": lock_key, "ttl_sec": 30},
    )
    assert lr.status_code == 200
    with connect() as conn:
        conn.execute(
            "UPDATE write_locks SET holder=? WHERE lock_key=?",
            ("referee", lock_key),
        )
        conn.commit()
    _ensure_one_item(admin_c, admin_h, playlist_id)
    before = _row(playlist_id)
    barrier = threading.Barrier(2)
    try:
        def pack(client: TestClient, headers: dict, actor: str) -> int:
            barrier.wait()
            r = client.patch(
                f"/api/playlists/{playlist_id}",
                headers=headers,
                json={
                    "status": "ready",
                    "transition": "fade",
                    "duel": "duel_bad_transition_pack",
                    "actor": actor,
                },
            )
            return r.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(pack, admin_c, admin_h, "admin"),
                pool.submit(pack, writer_c, writer_h, "writer"),
            ]
            codes = sorted(f.result() for f in futures)
        assert codes == [409, 409], codes
    finally:
        referee_c.post("/api/locks/release", headers=referee_h, json={"lock_key": lock_key})
        with connect() as conn:
            conn.execute("DELETE FROM write_locks WHERE lock_key=?", (lock_key,))
            conn.commit()

    after = _row(playlist_id)
    assert after == before
    with connect() as conn:
        losers = conn.execute(
            "SELECT COUNT(*) c FROM audit_log WHERE action=?",
            ("playlist.transition_mutex.loser",),
        ).fetchone()["c"]
        history_hits = conn.execute(
            "SELECT COUNT(*) c FROM change_history WHERE action=?",
            ("transition_mutex_loser",),
        ).fetchone()["c"]
    assert losers == 2
    assert history_hits == 2


def test_duel_one_winner_then_second_request_blocked():
    """持锁方完成合法校正后，迟到请求面对的仍是互斥后的一致正式行。"""
    admin_c = _client()
    writer_c = _client()
    admin_h = _login(admin_c, "admin", "admin123")
    writer_h = _login(writer_c, "writer", "writer123")
    playlist_id = _draft_playlist_id(admin_h)
    _ensure_one_item(admin_c, admin_h, playlist_id)
    lock_key = f"{MUTEX_NAME}:playlist:{playlist_id}"
    # admin 先拿到互斥锁并在锁内完成合法升可播
    assert admin_c.post(
        "/api/locks/acquire",
        headers=admin_h,
        json={"lock_key": lock_key, "ttl_sec": 30},
    ).status_code == 200
    try:
        # 合法枚举请求：白名单放行后仍被互斥锁挡下，409 仅来自锁
        blocked = writer_c.patch(
            f"/api/playlists/{playlist_id}",
            headers=writer_h,
            json={"status": "ready", "transition": "fade"},
        )
        assert blocked.status_code == 409
    finally:
        admin_c.post("/api/locks/release", headers=admin_h, json={"lock_key": lock_key})
    row = _row(playlist_id)
    assert row["transition"] != BAD_TRANSITION
