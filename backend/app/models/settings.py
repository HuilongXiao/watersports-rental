from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UtcDateTime
from app.core.time_utils import utc_now

# Kept for backward compatibility with existing rows; new rows use UUID ids.
SETTINGS_SINGLETON_ID = "singleton"
DEFAULT_AUTO_COMPLETE_MINUTES = 120


class Setting(Base):
    """Per-group system settings table.

    Only genuine settings live here. Order duration, business timezone and the
    daily forced return window are fixed business rules, not settings.
    """

    __tablename__ = "settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    group_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("groups.id"), nullable=True, index=True
    )
    auto_complete_after_minutes: Mapped[int] = mapped_column(
        Integer, default=DEFAULT_AUTO_COMPLETE_MINUTES, nullable=False
    )
    auto_export_orders_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    auto_export_customers_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    fast_customer_mode: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    # 船只编号 / 船只调配功能总开关
    boat_numbering_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    # 自动完成总开关：关闭后签到不再写入自动完成时限，后台任务也不再自动完成
    auto_complete_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    # 默认订单时长（分钟）：自动完成关闭时，签到超过该时长视为超时，列表中标红提示
    default_order_duration_minutes: Mapped[int] = mapped_column(
        Integer, default=DEFAULT_AUTO_COMPLETE_MINUTES, nullable=False
    )
    # 店铺坐标：用于顶部天气信息（每个 Group 独立）
    shop_latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    shop_longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 门店信息：用于预订确认书等对外展示
    shop_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    shop_phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    shop_address: Mapped[str | None] = mapped_column(String(200), nullable=True)
    updated_by_user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    updated_at: Mapped[object] = mapped_column(UtcDateTime(), default=utc_now, onupdate=utc_now, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "auto_complete_after_minutes >= 1", name="ck_settings_auto_complete_minutes_positive"
        ),
    )
