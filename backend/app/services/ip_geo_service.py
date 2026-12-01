"""IP 归属地查询（国家 + 城市），用于 IP 管理页面展示。

优先使用 ipwho.is（HTTPS，支持中文），失败时回退 ip-api.com（HTTP，中文）。
结果缓存在内存中：成功缓存 7 天，失败缓存 10 分钟；内网地址不查询。
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import time

import httpx

logger = logging.getLogger(__name__)

SUCCESS_TTL_SECONDS = 7 * 24 * 3600
FAILURE_TTL_SECONDS = 10 * 60
REQUEST_TIMEOUT_SECONDS = 2.5

# ip -> (归属地文案 | None, 过期时间戳)
_cache: dict[str, tuple[str | None, float]] = {}


def _is_private(ip: str) -> bool | None:
    """内网/保留地址返回 True，非法 IP 返回 None。"""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    return addr.is_private or addr.is_loopback or addr.is_link_local


def _format(country: str | None, city: str | None, region: str | None) -> str | None:
    parts = [p for p in (country, city or region) if p]
    return " ".join(parts) if parts else None


async def _fetch(client: httpx.AsyncClient, ip: str) -> str | None:
    try:
        response = await client.get(f"https://ipwho.is/{ip}", params={"lang": "zh-CN"})
        data = response.json()
        if data.get("success"):
            location = _format(data.get("country"), data.get("city"), data.get("region"))
            if location:
                return location
    except Exception:  # noqa: BLE001 - 归属地失败不影响页面
        logger.info("ipwho.is lookup failed for %s", ip)

    try:
        response = await client.get(
            f"http://ip-api.com/json/{ip}",
            params={"lang": "zh-CN", "fields": "status,country,regionName,city"},
        )
        data = response.json()
        if data.get("status") == "success":
            return _format(data.get("country"), data.get("city"), data.get("regionName"))
    except Exception:  # noqa: BLE001
        logger.info("ip-api lookup failed for %s", ip)
    return None


async def _locate(client: httpx.AsyncClient, ip: str) -> str | None:
    private = _is_private(ip)
    if private is None:
        return None
    if private:
        return "内网"
    now = time.time()
    cached = _cache.get(ip)
    if cached and cached[1] > now:
        return cached[0]
    location = await _fetch(client, ip)
    _cache[ip] = (
        location,
        now + (SUCCESS_TTL_SECONDS if location else FAILURE_TTL_SECONDS),
    )
    return location


async def locate_many(ips: list[str]) -> list[str | None]:
    """并发查询多个 IP 的归属地，顺序与入参一致。"""
    if not ips:
        return []
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
        return list(await asyncio.gather(*(_locate(client, ip) for ip in ips)))
