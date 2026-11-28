"""播放清单。

BUGFIX-15 收口（清单过渡方式非法值仍置可播）：
- 过渡枚举白名单强制生效；置可播在同一事务内联查 playlists.transition
  与 playlist_items 账实，非法过渡整笔拒写，正式状态零增、零改（甲路径）。
- 非法过渡草案只能先沉 transition_shadows 影子仓，正式可播标记零改，
  枚举校正升正时同事务原子落正式区（乙路径）。
- 双路共用「清单过渡枚举互斥」锁，败方只留痕，两边不得混用。
"""
from __future__ import annotations

import time
from fastapi import APIRouter, Header, HTTPException

from audit_svc import write_audit, write_history
from auth import current_user, require_writer
from db import connect, rows_to_list
from locks import transition_mutex
from models import TRANSITION_LABEL
from policies import assert_asset_ready
from validators import (
    is_legal_transition,
    require_code,
    require_playlist_status,
    require_positive_int,
    require_title,
    require_transition,
)

router = APIRouter(prefix="/api/playlists", tags=["playlists"])


def _enrich_playlist(conn, row: dict) -> dict:
    row["transition_label"] = TRANSITION_LABEL.get(row["transition"], "未知过渡")
    row["transition_valid"] = is_legal_transition(row["transition"])
    row["item_count"] = conn.execute(
        "SELECT COUNT(*) c FROM playlist_items WHERE playlist_id=?",
        (row["id"],),
    ).fetchone()["c"]
    return row


@router.get("")
def list_playlists(authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        rows = rows_to_list(conn.execute("SELECT * FROM playlists ORDER BY id DESC").fetchall())
        rows = [_enrich_playlist(conn, r) for r in rows]
    return {"items": rows}


@router.get("/transition-shadows")
def list_transition_shadows(authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        rows = rows_to_list(
            conn.execute(
                """
                SELECT sh.*, pl.code playlist_code, pl.transition official_transition,
                       pl.status official_status
                FROM transition_shadows sh
                JOIN playlists pl ON pl.id=sh.playlist_id
                ORDER BY sh.id DESC
                """
            ).fetchall()
        )
        for r in rows:
            r["transition_draft_valid"] = is_legal_transition(r["transition_draft"])
            r["official_transition_valid"] = is_legal_transition(r["official_transition"])
    return {"items": rows}


@router.get("/{playlist_id}")
def get_playlist(playlist_id: int, authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        pl = conn.execute("SELECT * FROM playlists WHERE id=?", (playlist_id,)).fetchone()
        if not pl:
            raise HTTPException(404, "清单不存在")
        pl = _enrich_playlist(conn, dict(pl))
        items = rows_to_list(
            conn.execute(
                """
                SELECT i.*, a.code asset_code, a.title asset_title, a.kind, a.resolution
                FROM playlist_items i JOIN assets a ON a.id=i.asset_id
                WHERE i.playlist_id=? ORDER BY i.seq
                """,
                (playlist_id,),
            ).fetchall()
        )
    return {"playlist": pl, "items": items}


@router.post("")
def create_playlist(body: dict, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    code = require_code(body.get("code"), "清单编码")
    title = require_title(body.get("title"), "清单标题")
    status = require_playlist_status(body.get("status") or "draft")
    # 白名单先于写库：非法过渡整笔拒写，正式表零增
    transition = require_transition(body.get("transition") or "cut")
    if status == "ready":
        raise HTTPException(409, "新建清单须先落草稿，备齐条目后再置可播")
    loop_flag = 1 if body.get("loop", True) else 0
    with connect() as conn:
        try:
            cur = conn.execute(
                "INSERT INTO playlists(code,title,status,transition,loop_flag,owner,created_at) VALUES(?,?,?,?,?,?,?)",
                (code, title, status, transition, loop_flag, user["username"], time.time()),
            )
            pid = cur.lastrowid
            conn.commit()
        except Exception as exc:
            raise HTTPException(409, f"清单编码冲突: {exc}") from exc
    write_history("playlist", pid, "create", f"创建清单 {code}", user["username"])
    write_audit(user["username"], "playlist.create", {"id": pid})
    return {"id": pid, "code": code}


@router.post("/{playlist_id}/items")
def add_item(playlist_id: int, body: dict, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    asset_id = require_positive_int(body.get("asset_id"), "素材编号")
    seq = require_positive_int(body.get("seq"), "序号", 1, 999)
    dwell = require_positive_int(body.get("dwell_sec", 10), "停留秒", 1, 3600)
    with connect() as conn:
        pl = conn.execute("SELECT * FROM playlists WHERE id=?", (playlist_id,)).fetchone()
        if not pl:
            raise HTTPException(404, "清单不存在")
        asset = conn.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone()
        if not asset:
            raise HTTPException(404, "素材不存在")
        assert_asset_ready(asset["status"])
        try:
            conn.execute(
                "INSERT INTO playlist_items(playlist_id,asset_id,seq,dwell_sec) VALUES(?,?,?,?)",
                (playlist_id, asset_id, seq, dwell),
            )
            conn.commit()
        except Exception as exc:
            raise HTTPException(409, f"序号冲突: {exc}") from exc
    write_history("playlist", playlist_id, "add_item", f"加入素材 {asset_id} seq={seq}", user["username"])
    return {"ok": True}


@router.patch("/{playlist_id}")
def patch_playlist(playlist_id: int, body: dict, authorization: str | None = Header(default=None)):
    """甲路径：同事务联查过渡枚举与条目账实，非法过渡整笔拒写。"""
    user = current_user(authorization)
    require_writer(user)
    # 入参白名单先验：非法枚举不进锁、不进事务
    status = require_playlist_status(body.get("status")) if body.get("status") is not None else None
    title = body.get("title")
    transition = require_transition(body["transition"]) if body.get("transition") is not None else None
    with transition_mutex(playlist_id, user["username"]):
        with connect() as conn:
            pl = conn.execute(
                "SELECT * FROM playlists WHERE id=?", (playlist_id,)
            ).fetchone()
            if not pl:
                raise HTTPException(404, "清单不存在")
            new_status = status or pl["status"]
            new_title = require_title(title if title is not None else pl["title"], "清单标题")
            new_transition = transition or pl["transition"]
            require_playlist_status(new_status)
            # 同事务跨表账实：置可播必须同时满足条目存在与过渡枚举合法
            if new_status == "ready":
                cnt = conn.execute(
                    "SELECT COUNT(*) c FROM playlist_items WHERE playlist_id=?",
                    (playlist_id,),
                ).fetchone()["c"]
                if cnt < 1:
                    raise HTTPException(409, "空清单不可置为可播")
                if not is_legal_transition(new_transition):
                    raise HTTPException(400, "过渡方式不合法，禁止置为可播")
            conn.execute(
                "UPDATE playlists SET title=?, status=?, transition=? WHERE id=?",
                (new_title, new_status, new_transition, playlist_id),
            )
            conn.commit()
    write_history(
        "playlist",
        playlist_id,
        "patch",
        f"清单状态={new_status} 过渡={new_transition}",
        user["username"],
    )
    write_audit(
        user["username"],
        "playlist.patch",
        {"id": playlist_id, "status": new_status, "transition": new_transition},
    )
    return {"ok": True}


@router.post("/{playlist_id}/transition-shadows", status_code=201)
def create_transition_shadow(playlist_id: int, body: dict, authorization: str | None = Header(default=None)):
    """乙路径第一步：非法/待定过渡先沉影子草案仓，正式可播标记零改。"""
    user = current_user(authorization)
    require_writer(user)
    draft = (body.get("transition") or "").strip()
    if not draft:
        raise HTTPException(400, "缺少过渡草案")
    with transition_mutex(playlist_id, user["username"]):
        with connect() as conn:
            pl = conn.execute(
                "SELECT * FROM playlists WHERE id=?", (playlist_id,)
            ).fetchone()
            if not pl:
                raise HTTPException(404, "清单不存在")
            open_row = conn.execute(
                "SELECT id FROM transition_shadows WHERE playlist_id=? AND status='open'",
                (playlist_id,),
            ).fetchone()
            if open_row:
                raise HTTPException(409, "该清单已有待升正过渡草案")
            cur = conn.execute(
                "INSERT INTO transition_shadows(playlist_id,transition_draft,status,created_at,created_by) "
                "VALUES(?,?,?,?,?)",
                (playlist_id, draft, "open", time.time(), user["username"]),
            )
            sid = cur.lastrowid
            conn.commit()
    write_history(
        "transition_shadow",
        sid,
        "create",
        f"清单 {playlist_id} 过渡草案 {draft}（待枚举校正升正）",
        user["username"],
    )
    write_audit(
        user["username"],
        "playlist.transition_shadow.create",
        {"id": sid, "playlist_id": playlist_id, "transition_draft": draft},
    )
    return {"id": sid, "path": "shadow", "status": "open", "transition_draft": draft}


@router.patch("/transition-shadows/{shadow_id}")
def correct_transition_shadow(shadow_id: int, body: dict, authorization: str | None = Header(default=None)):
    """枚举校正：只改影子草案，正式区零改。"""
    user = current_user(authorization)
    require_writer(user)
    draft = require_transition(body.get("transition_draft"))
    with connect() as conn:
        sh = conn.execute(
            "SELECT * FROM transition_shadows WHERE id=?", (shadow_id,)
        ).fetchone()
        if not sh:
            raise HTTPException(404, "过渡草案不存在")
        if sh["status"] != "open":
            raise HTTPException(409, "草案不可校正")
        playlist_id = sh["playlist_id"]
    with transition_mutex(playlist_id, user["username"]):
        with connect() as conn:
            conn.execute(
                "UPDATE transition_shadows SET transition_draft=? WHERE id=? AND status='open'",
                (draft, shadow_id),
            )
            conn.commit()
    write_history(
        "transition_shadow",
        shadow_id,
        "correct",
        f"过渡草案校正为 {draft}",
        user["username"],
    )
    return {"id": shadow_id, "transition_draft": draft}


@router.post("/transition-shadows/{shadow_id}/promote")
def promote_transition_shadow(shadow_id: int, authorization: str | None = Header(default=None)):
    """乙路径升正：枚举合法后同事务原子落正式区，草案置 promoted。"""
    user = current_user(authorization)
    require_writer(user)
    with connect() as conn:
        sh = conn.execute(
            "SELECT * FROM transition_shadows WHERE id=?", (shadow_id,)
        ).fetchone()
        if not sh:
            raise HTTPException(404, "过渡草案不存在")
        if sh["status"] != "open":
            raise HTTPException(409, "草案不可升正")
        playlist_id = sh["playlist_id"]
        draft = sh["transition_draft"]
    # 升正闸：影子里的非法枚举不得落正式区
    require_transition(draft)
    with transition_mutex(playlist_id, user["username"]):
        with connect() as conn:
            sh = conn.execute(
                "SELECT * FROM transition_shadows WHERE id=?", (shadow_id,)
            ).fetchone()
            if sh["status"] != "open":
                raise HTTPException(409, "草案不可升正")
            if not is_legal_transition(sh["transition_draft"]):
                raise HTTPException(400, "过渡方式不合法，禁止升正")
            pl = conn.execute(
                "SELECT * FROM playlists WHERE id=?", (playlist_id,)
            ).fetchone()
            if not pl:
                raise HTTPException(404, "清单不存在")
            # 同事务跨表：正式过渡更新 + 草案状态翻转，账实一致
            conn.execute(
                "UPDATE playlists SET transition=? WHERE id=?",
                (sh["transition_draft"], playlist_id),
            )
            conn.execute(
                "UPDATE transition_shadows SET status='promoted', promoted_at=?, promoted_by=? WHERE id=?",
                (time.time(), user["username"], shadow_id),
            )
            conn.commit()
    write_history(
        "playlist",
        playlist_id,
        "transition_promote",
        f"影子过渡 {shadow_id} 升正为 {draft}",
        user["username"],
    )
    write_audit(
        user["username"],
        "playlist.transition_shadow.promote",
        {"id": shadow_id, "playlist_id": playlist_id, "transition": draft},
    )
    return {"id": shadow_id, "playlist_id": playlist_id, "transition": draft, "path": "shadow_promote"}
