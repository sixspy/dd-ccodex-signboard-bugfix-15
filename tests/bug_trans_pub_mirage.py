"""BUGFIX-15 红测乙：发布把非法过渡清单当成可引用假绿。

失败测乙盯发布服务（publish_svc._load_refs）与影子过渡草案仓
（playlists_svc 的 transition shadow 仓）两路：
- 甲路径发布：非法过渡清单一律拒引，正式 publications 零增；
- 乙路径过渡：非法值先沉影子过渡草案仓，正式 playlists 行零改，
  枚举校正升正后才原子落正式区。
两路互斥，禁止混用。
"""
from __future__ import annotations

import os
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


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def _login(client, username="writer", password="writer123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _refs(client, h):
    screens = client.get("/api/screens", headers=h).json()["items"]
    windows = client.get("/api/windows", headers=h).json()["items"]
    playlists = client.get("/api/playlists", headers=h).json()["items"]
    screen = next(s for s in screens if s["code"] == "scr_lobby_side")
    window = next(w for w in windows if w["code"] == "win_workday")
    bad = next(p for p in playlists if p["code"] == "pl_bad_slide_diag")
    good = next(p for p in playlists if p["code"] == "pl_lift_loop")
    return screen, window, bad, good


def _official_count() -> int:
    with connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) c FROM publications WHERE official=1"
        ).fetchone()["c"]


def test_official_publish_rejects_illegal_transition_playlist(client):
    """失败测乙（甲路径落点 publish_svc）：假绿清单不得被正式发布引用。"""
    h = _login(client)
    screen, window, bad, _ = _refs(client, h)
    before = _official_count()
    r = client.post(
        "/api/publish/official",
        headers=h,
        json={
            "screen_id": screen["id"],
            "playlist_id": bad["id"],
            "window_id": window["id"],
            "summary": "非法过渡假绿发布",
        },
    )
    assert r.status_code == 409, r.text
    assert _official_count() == before


def test_shadow_publish_rejects_illegal_transition_playlist(client):
    """乙路径发布草案同样拒绝引用非法过渡清单（败方只留痕，不落草案）。"""
    h = _login(client)
    screen, window, bad, _ = _refs(client, h)
    r = client.post(
        "/api/publish/shadow",
        headers=h,
        json={
            "screen_id": screen["id"],
            "playlist_id": bad["id"],
            "window_id": window["id"],
            "summary": "非法过渡影子发布",
        },
    )
    assert r.status_code == 409, r.text
    shadows = client.get("/api/publish/shadows", headers=h).json()["items"]
    assert all(s["playlist_id"] != bad["id"] for s in shadows)


def test_illegal_transition_sinks_to_shadow_repo_official_untouched(client):
    """乙路径落点 playlists_svc：非法过渡先沉影子过渡草案仓，正式行零改。"""
    h = _login(client)
    _, _, bad, _ = _refs(client, h)
    before = client.get(f"/api/playlists/{bad['id']}", headers=h).json()["playlist"]
    r = client.post(
        f"/api/playlists/{bad['id']}/transition-shadows",
        headers=h,
        json={"transition": BAD_TRANSITION},
    )
    assert r.status_code == 201, r.text
    assert r.json()["path"] == "shadow"
    sid = r.json()["id"]
    # 正式区零改
    after = client.get(f"/api/playlists/{bad['id']}", headers=h).json()["playlist"]
    assert after["transition"] == before["transition"] == BAD_TRANSITION
    assert after["status"] == before["status"]
    # 草案仓可见且处于待升正
    listed = client.get("/api/playlists/transition-shadows", headers=h).json()["items"]
    mine = next(s for s in listed if s["id"] == sid)
    assert mine["playlist_id"] == bad["id"]
    assert mine["transition_draft"] == BAD_TRANSITION
    assert mine["status"] == "open"


def test_shadow_promote_fails_while_draft_enum_still_illegal(client):
    """升正闸：影子里的非法枚举不得原子落正式区。"""
    h = _login(client)
    _, _, bad, _ = _refs(client, h)
    r = client.post(
        f"/api/playlists/{bad['id']}/transition-shadows",
        headers=h,
        json={"transition": BAD_TRANSITION},
    )
    sid = r.json()["id"]
    pr = client.post(
        f"/api/playlists/transition-shadows/{sid}/promote",
        headers=h,
        json={},
    )
    assert pr.status_code == 400, pr.text


def test_shadow_corrected_then_promoted_atomically(client):
    """枚举校正后升正：同事务原子更新正式过渡，草案置 promoted。"""
    h = _login(client)
    _, _, bad, _ = _refs(client, h)
    r = client.post(
        f"/api/playlists/{bad['id']}/transition-shadows",
        headers=h,
        json={"transition": BAD_TRANSITION},
    )
    sid = r.json()["id"]
    cr = client.patch(
        f"/api/playlists/transition-shadows/{sid}",
        headers=h,
        json={"transition_draft": "fade"},
    )
    assert cr.status_code == 200, cr.text
    pr = client.post(
        f"/api/playlists/transition-shadows/{sid}/promote",
        headers=h,
        json={},
    )
    assert pr.status_code == 200, pr.text
    row = client.get(f"/api/playlists/{bad['id']}", headers=h).json()["playlist"]
    assert row["transition"] == "fade"
    listed = client.get("/api/playlists/transition-shadows", headers=h).json()["items"]
    mine = next(s for s in listed if s["id"] == sid)
    assert mine["status"] == "promoted"


def test_legal_playlist_still_publishes_and_evaluates(client):
    """回归：合法枚举清单发布链路保持绿色。"""
    h = _login(client)
    screen, window, _, good = _refs(client, h)
    r = client.post(
        "/api/publish/official",
        headers=h,
        json={
            "screen_id": screen["id"],
            "playlist_id": good["id"],
            "window_id": window["id"],
            "summary": "合法过渡正式发布",
        },
    )
    assert r.status_code == 200, r.text
    ev = client.post(
        "/api/evaluate/screen",
        headers=h,
        json={"screen_id": screen["id"], "now_hm": "10:00", "weekday": "1"},
    )
    assert ev.status_code == 200
    assert ev.json()["source"] == "publication"


def test_mutex_name_governs_both_paths_loser_only_traces(client):
    """互斥名「清单过渡枚举互斥」约束双路：败方只留痕。"""
    writer_h = _login(client, "writer", "writer123")
    holder_h = _login(client, "admin", "admin123")
    _, _, bad, _ = _refs(client, writer_h)
    lock_key = f"{MUTEX_NAME}:playlist:{bad['id']}"
    # 第三方持锁占位，甲乙两路写都应被同一把锁拒绝
    lr = client.post(
        "/api/locks/acquire",
        headers=holder_h,
        json={"lock_key": lock_key, "ttl_sec": 30},
    )
    assert lr.status_code == 200, lr.text
    try:
        r1 = client.patch(
            f"/api/playlists/{bad['id']}",
            headers=writer_h,
            json={"status": "ready", "transition": "fade"},
        )
        r2 = client.post(
            f"/api/playlists/{bad['id']}/transition-shadows",
            headers=writer_h,
            json={"transition": BAD_TRANSITION},
        )
        assert r1.status_code == 409
        assert r2.status_code == 409
    finally:
        client.post(
            "/api/locks/release",
            headers=holder_h,
            json={"lock_key": lock_key},
        )
    audits = client.get("/api/audit/recent", headers=writer_h).json()["items"]
    traces = [a for a in audits if a["action"] == "playlist.transition_mutex.loser"]
    assert len(traces) >= 2
