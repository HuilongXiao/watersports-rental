"""IP 封禁管理接口（仅超级管理员）。

封禁记录来自登录失败锁定机制 ``app.core.login_guard``，
数据保存在 ``data/login_ip_blocks.json``。
"""

import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.auth import require_role
from app.core import login_guard
from app.models.user import User
from app.services import ip_geo_service

router = APIRouter(prefix="/api/ip-blocks", tags=["ip-blocks"])


class IpBlockItem(BaseModel):
    ip: str
    location: str | None
    attempts: int
    permanent: bool
    blocked_at: str | None
    last_attempt_at: str | None
    blocked_until: str | None
    remaining_seconds: int | None


def _iso(ts: float | None) -> str | None:
    if not ts:
        return None
    return (
        datetime.fromtimestamp(float(ts), tz=timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


@router.get("")
async def list_ip_blocks(_: User = Depends(require_role("superuser"))) -> dict:
    now = time.time()
    entries = login_guard.list_blocks()
    locations = await ip_geo_service.locate_many([entry["ip"] for entry in entries])
    items: list[IpBlockItem] = []
    for entry, location in zip(entries, locations):
        until = entry.get("blocked_until")
        items.append(
            IpBlockItem(
                ip=entry["ip"],
                location=location,
                attempts=entry["attempts"],
                permanent=entry["permanent"],
                blocked_at=_iso(entry.get("blocked_at")),
                last_attempt_at=_iso(entry.get("last_attempt_at")),
                blocked_until=None if entry["permanent"] else _iso(until),
                remaining_seconds=None
                if entry["permanent"]
                else max(0, int(float(until) - now)),
            )
        )
    return {"items": [i.model_dump() for i in items]}


@router.delete("/{client_ip}")
def remove_ip_block(
    client_ip: str, _: User = Depends(require_role("superuser"))
) -> dict:
    return {"removed": login_guard.remove_block(client_ip)}
