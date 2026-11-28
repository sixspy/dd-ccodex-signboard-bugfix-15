"""变更历史。"""
from __future__ import annotations

from fastapi import APIRouter, Header

from auth import current_user
from db import connect, rows_to_list

router = APIRouter(prefix="/api/history", tags=["history"])

# BUGFIX-15 收口后与过渡链路相关的动作，供历史页按域过滤
TRANSITION_ACTIONS = (
    "patch",
    "transition_promote",
    "transition_mutex_loser",
)


@router.get("")
def list_history(
    limit: int = 100,
    entity_kind: str | None = None,
    action: str | None = None,
    authorization: str | None = Header(default=None),
):
    current_user(authorization)
    sql = "SELECT * FROM change_history WHERE 1=1"
    args: list = []
    if entity_kind:
        sql += " AND entity_kind=?"
        args.append(entity_kind)
    if action:
        sql += " AND action=?"
        args.append(action)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(max(1, min(limit, 300)))
    with connect() as conn:
        rows = rows_to_list(conn.execute(sql, args).fetchall())
    return {"items": rows, "transition_actions": list(TRANSITION_ACTIONS)}
