"""BUGFIX-15 红测甲：清单过渡方式非法值仍置可播（假绿）。

夹具埋点：fixtures/playlists.json 中 pl_bad_slide_diag 以非法枚举
slide_diag 且 status=ready 落库——上屏播放器无此过渡可执行。
修复口径（甲路径）：非法过渡则整笔拒写，正式状态零增、零改。
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

from db import init_db  # noqa: E402
from app import app  # noqa: E402

BAD_TRANSITION = "slide_diag"
LEGAL_TRANSITIONS = ("cut", "fade", "slide_left", "slide_up")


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


def _get_playlist(client, h, playlist_id: int) -> dict:
    r = client.get(f"/api/playlists/{playlist_id}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()["playlist"]


def _ensure_one_item(client, h, playlist_code: str) -> None:
    """让清单具备条目，置可播的唯一拦点只剩过渡枚举。"""
    playlists = client.get("/api/playlists", headers=h).json()["items"]
    pid = next(p["id"] for p in playlists if p["code"] == playlist_code)
    asset = next(
        a for a in client.get("/api/assets", headers=h).json()["items"]
        if a["code"] == "img_welcome"
    )
    r = client.post(
        f"/api/playlists/{pid}/items",
        headers=h,
        json={"asset_id": asset["id"], "seq": 1, "dwell_sec": 12},
    )
    assert r.status_code in (200, 409), r.text  # 409：序号已存在即已具备条目


def test_fixture_seeds_illegal_transition_ready_fake_green(client):
    """夹具复现假绿：非法过渡清单在正式区已是 ready。"""
    h = _login(client)
    items = client.get("/api/playlists", headers=h).json()["items"]
    bad = next(p for p in items if p["code"] == "pl_bad_slide_diag")
    assert bad["transition"] == BAD_TRANSITION
    assert bad["status"] == "ready"
    # 读模型必须显式点破这是非法枚举，禁止静默当作可播
    assert bad.get("transition_valid") is False
    legal = [p for p in items if p["code"] != "pl_bad_slide_diag"]
    assert all(p.get("transition_valid") is True for p in legal)


def test_patch_illegal_transition_to_ready_is_rejected(client):
    """失败测甲：盯非法过渡正式仍 ready——整笔拒写，正式行零改。"""
    h = _login(client)
    _ensure_one_item(client, h, "pl_event_temp")
    playlists = client.get("/api/playlists", headers=h).json()["items"]
    pl = next(p for p in playlists if p["code"] == "pl_event_temp")
    before = _get_playlist(client, h, pl["id"])
    r = client.patch(
        f"/api/playlists/{pl['id']}",
        headers=h,
        json={"status": "ready", "transition": BAD_TRANSITION},
    )
    assert r.status_code == 400, r.text
    after = _get_playlist(client, h, pl["id"])
    assert after["status"] == before["status"] == "draft"
    assert after["transition"] == before["transition"] == "slide_left"


def test_create_playlist_rejects_illegal_transition_enum(client):
    """建单同样走白名单：非法过渡不得进入正式表。"""
    h = _login(client)
    r = client.post(
        "/api/playlists",
        headers=h,
        json={
            "code": "pl_bad_create_enum",
            "title": "非法过渡建单",
            "status": "draft",
            "transition": BAD_TRANSITION,
        },
    )
    assert r.status_code == 400, r.text
    items = client.get("/api/playlists", headers=h).json()["items"]
    assert all(p["code"] != "pl_bad_create_enum" for p in items)


def test_legal_transition_can_be_set_ready_same_transaction(client):
    """合法枚举后才可播；置可播同事务联查过渡枚举与条目账实。"""
    h = _login(client)
    _ensure_one_item(client, h, "pl_event_temp")
    playlists = client.get("/api/playlists", headers=h).json()["items"]
    pl = next(p for p in playlists if p["code"] == "pl_event_temp")
    for kind in LEGAL_TRANSITIONS:
        r = client.patch(
            f"/api/playlists/{pl['id']}",
            headers=h,
            json={"status": "ready", "transition": kind},
        )
        assert r.status_code == 200, r.text
        row = _get_playlist(client, h, pl["id"])
        assert row["status"] == "ready"
        assert row["transition"] == kind
        # 回置草稿便于下一轮枚举
        client.patch(f"/api/playlists/{pl['id']}", headers=h, json={"status": "draft"})


def test_seeded_bad_playlist_can_only_be_fixed_not_republished(client):
    """存量假绿行：继续以非法过渡落任何 PATCH 都拒，校正为合法枚举后才可播。"""
    h = _login(client)
    playlists = client.get("/api/playlists", headers=h).json()["items"]
    bad = next(p for p in playlists if p["code"] == "pl_bad_slide_diag")
    r = client.patch(
        f"/api/playlists/{bad['id']}",
        headers=h,
        json={"status": "ready", "transition": BAD_TRANSITION},
    )
    assert r.status_code == 400, r.text
    r = client.patch(
        f"/api/playlists/{bad['id']}",
        headers=h,
        json={"status": "ready", "transition": "fade"},
    )
    assert r.status_code == 200, r.text
    fixed = _get_playlist(client, h, bad["id"])
    assert fixed["transition"] == "fade"
    assert fixed["status"] == "ready"
