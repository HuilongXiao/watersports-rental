from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.settings import DEFAULT_AUTO_COMPLETE_MINUTES, Setting
from app.models.user import User


def get_settings(db: Session, group_id: str) -> Setting:
    setting = db.scalar(select(Setting).where(Setting.group_id == group_id))
    if setting is None:
        system = db.scalar(select(User).where(User.is_system.is_(True)))
        setting = Setting(
            id=str(uuid4()),
            group_id=group_id,
            auto_complete_after_minutes=DEFAULT_AUTO_COMPLETE_MINUTES,
            updated_by_user_id=system.id if system else "",
        )
        db.add(setting)
        db.flush()
    return setting


def update_settings(
    db: Session, user: User, auto_complete_after_minutes: int, group_id: str | None = None,
    *, fast_customer_mode: bool = False, boat_numbering_enabled: bool = False,
    auto_complete_enabled: bool = True,
    default_order_duration_minutes: int = DEFAULT_AUTO_COMPLETE_MINUTES,
    shop_latitude: float | None = None, shop_longitude: float | None = None,
    shop_name: str | None = None, shop_phone: str | None = None,
    shop_address: str | None = None,
) -> Setting:
    if auto_complete_after_minutes < 1:
        raise ValueError("auto_complete_after_minutes must be >= 1")
    if default_order_duration_minutes < 1:
        raise ValueError("default_order_duration_minutes must be >= 1")
    effective_group_id = group_id or user.group_id
    if not effective_group_id:
        raise ValueError("当前用户未归属任何 Group")
    setting = get_settings(db, effective_group_id)
    setting.auto_complete_after_minutes = auto_complete_after_minutes
    setting.fast_customer_mode = fast_customer_mode
    setting.boat_numbering_enabled = boat_numbering_enabled
    setting.auto_complete_enabled = auto_complete_enabled
    setting.default_order_duration_minutes = default_order_duration_minutes
    setting.shop_latitude = shop_latitude
    setting.shop_longitude = shop_longitude
    # 门店信息：空字符串按未填写处理
    setting.shop_name = (shop_name or "").strip() or None
    setting.shop_phone = (shop_phone or "").strip() or None
    setting.shop_address = (shop_address or "").strip() or None
    setting.updated_by_user_id = user.id
    db.commit()
    db.refresh(setting)
    return setting
