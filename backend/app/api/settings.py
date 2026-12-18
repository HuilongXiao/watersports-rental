from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import get_active_group_id, get_current_user, require_role
from app.core.time_utils import to_iso_z
from app.db.session import get_db
from app.models.group import Group
from app.models.user import User
from app.services import boat_service, payment_method_service, settings_service

router = APIRouter(prefix="/api/settings", tags=["settings"])


class SettingsInput(BaseModel):
    auto_complete_after_minutes: int = Field(ge=1)
    auto_complete_enabled: bool = True
    # 默认订单时长（分钟）：自动完成关闭时，签到超过该时长即视为超时
    default_order_duration_minutes: int = Field(default=120, ge=1)
    fast_customer_mode: bool = False
    boat_numbering_enabled: bool = False
    # 店铺坐标（每个 Group 独立），用于顶部天气信息；未填写为 None
    shop_latitude: float | None = Field(default=None, ge=-90, le=90)
    shop_longitude: float | None = Field(default=None, ge=-180, le=180)
    # 门店信息（预订确认书等对外展示）
    shop_name: str | None = None
    shop_phone: str | None = None
    shop_address: str | None = None


def _resolve_group_id(db: Session, user: User, active_group_id: str | None) -> str:
    """Return the effective group id for fetching settings.

    Superuser (no group) manages the default group's settings. Other roles use
    their own group. When ``active_group_id`` is provided (superuser switching
    group), it takes precedence over the fallback first-group behaviour.
    """
    if active_group_id:
        return active_group_id
    if user.group_id:
        return user.group_id
    group = db.scalar(select(Group))
    if group is None:
        raise HTTPException(status_code=409, detail="尚无 Group，无法读取设置")
    return group.id


@router.get("")
def get_settings(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    active_group_id: str | None = Depends(get_active_group_id),
):
    group_id = _resolve_group_id(db, user, active_group_id)
    setting = settings_service.get_settings(db, group_id)
    result = {
        "auto_complete_after_minutes": setting.auto_complete_after_minutes,
        "auto_complete_enabled": setting.auto_complete_enabled,
        "default_order_duration_minutes": setting.default_order_duration_minutes,
        "fast_customer_mode": setting.fast_customer_mode,
        "boat_numbering_enabled": setting.boat_numbering_enabled,
        "shop_latitude": setting.shop_latitude,
        "shop_longitude": setting.shop_longitude,
        "shop_name": setting.shop_name,
        "shop_phone": setting.shop_phone,
        "shop_address": setting.shop_address,
        "updated_at": to_iso_z(setting.updated_at),
    }
    # 支付方式随设置一起返回（active 列表 + 默认 code），
    # 前端 SettingsContext 一次请求取齐，避免额外往返
    methods = payment_method_service.list_methods(
        db, active_only=True, user_group_id=group_id
    )
    result["payment_methods"] = [
        {"id": m.id, "code": m.code, "name": m.name, "is_default": m.is_default}
        for m in methods
    ]
    default_method = next((m for m in methods if m.is_default), None)
    result["default_payment_method"] = default_method.code if default_method else None
    return result


@router.put("")
def update_settings(
    payload: SettingsInput,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("superuser", "admin")),
    active_group_id: str | None = Depends(get_active_group_id),
):
    group_id = _resolve_group_id(db, user, active_group_id)
    if (payload.shop_latitude is None) != (payload.shop_longitude is None):
        raise HTTPException(status_code=422, detail="店铺坐标需要同时填写经度与纬度")
    if payload.boat_numbering_enabled and not boat_service.all_specs_numbered(db, group_id):
        raise HTTPException(
            status_code=422,
            detail="还有器材未完成编号，请先在「器材编号」中为所有器材填写完整编号",
        )
    try:
        setting = settings_service.update_settings(
            db, user, payload.auto_complete_after_minutes, group_id,
            fast_customer_mode=payload.fast_customer_mode,
            boat_numbering_enabled=payload.boat_numbering_enabled,
            auto_complete_enabled=payload.auto_complete_enabled,
            default_order_duration_minutes=payload.default_order_duration_minutes,
            shop_latitude=payload.shop_latitude,
            shop_longitude=payload.shop_longitude,
            shop_name=payload.shop_name,
            shop_phone=payload.shop_phone,
            shop_address=payload.shop_address,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "auto_complete_after_minutes": setting.auto_complete_after_minutes,
        "auto_complete_enabled": setting.auto_complete_enabled,
        "default_order_duration_minutes": setting.default_order_duration_minutes,
        "fast_customer_mode": setting.fast_customer_mode,
        "boat_numbering_enabled": setting.boat_numbering_enabled,
        "shop_latitude": setting.shop_latitude,
        "shop_longitude": setting.shop_longitude,
        "shop_name": setting.shop_name,
        "shop_phone": setting.shop_phone,
        "shop_address": setting.shop_address,
        "updated_at": to_iso_z(setting.updated_at),
    }
