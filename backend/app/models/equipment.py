from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.types import UtcDateTime
from app.core.time_utils import utc_now

# Seven palette choices offered to operators when creating an equipment type.
EQUIPMENT_TYPE_COLORS = ("red", "blue", "green", "yellow", "purple", "orange", "cyan")
DEFAULT_EQUIPMENT_TYPE_COLOR = "blue"


class EquipmentType(Base):
    __tablename__ = "equipment_types"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, index=True)
    group_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("groups.id"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    color: Mapped[str] = mapped_column(
        String(16), default=DEFAULT_EQUIPMENT_TYPE_COLOR, nullable=False
    )
    # 类型停用后，其下所有规格在新订单中不可选（规格自身的 is_active 仍单独保留）
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    updated_by_user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[object] = mapped_column(UtcDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[object] = mapped_column(UtcDateTime(), default=utc_now, onupdate=utc_now, nullable=False)

    # V1 never deletes catalog rows (deactivate instead), so no delete cascade.
    equipment_specs: Mapped[list["EquipmentSpec"]] = relationship(back_populates="equipment_type")

    __table_args__ = (
        CheckConstraint(
            "color IN (" + ", ".join(f"'{c}'" for c in EQUIPMENT_TYPE_COLORS) + ")",
            name="ck_equipment_types_color",
        ),
        UniqueConstraint("group_id", "name", name="uq_equipment_types_group_name"),
    )


class EquipmentSpec(Base):
    __tablename__ = "equipment_specs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, index=True)
    group_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("groups.id"), nullable=True, index=True
    )
    equipment_type_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("equipment_types.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    # 营业名称：对外展示用（如预订确认书），留空时回退到规格名称
    business_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    price: Mapped[int] = mapped_column(Integer, nullable=False)
    capacity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 每单位器材最多可乘坐的成人数（1 ≤ max_adults ≤ capacity）
    max_adults: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 操作员自定义的展示顺序（创建订单下拉、预测页等均遵照此顺序）
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # 是否需要为该器材逐件编号（关闭后不参与船只调配，也不要求编号完整）
    boat_numbering_required: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    # 是否在概览的「船只用量」区域展示该器材
    show_in_usage: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    created_by_user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    updated_by_user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[object] = mapped_column(UtcDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[object] = mapped_column(UtcDateTime(), default=utc_now, onupdate=utc_now, nullable=False)

    equipment_type: Mapped[EquipmentType] = relationship(back_populates="equipment_specs")

    __table_args__ = (
        UniqueConstraint("group_id", "equipment_type_id", "name", name="uq_equipment_specs_group_type_name"),
        CheckConstraint("price >= 0", name="ck_equipment_specs_price_non_negative"),
        CheckConstraint("capacity IS NULL OR capacity >= 1", name="ck_equipment_specs_capacity"),
        CheckConstraint(
            "max_adults IS NULL OR max_adults >= 1", name="ck_equipment_specs_max_adults"
        ),
        CheckConstraint(
            "max_adults IS NULL OR capacity IS NULL OR max_adults <= capacity",
            name="ck_equipment_specs_max_adults_capacity",
        ),
    )


class InvoiceTaxItem(Base):
    """发票销售项目：订单选择后使全部项目单价上浮对应税率。

    税率以「基点」整数存储（100 bp = 1%），避免浮点误差；前端按百分数展示。
    """

    __tablename__ = "invoice_tax_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, index=True)
    group_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("groups.id"), nullable=True, index=True
    )
    # 税率名称，如「增值税专票 6%」
    name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    # 税率（基点）：600 = 6%
    rate_bp: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    updated_by_user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[object] = mapped_column(UtcDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[object] = mapped_column(UtcDateTime(), default=utc_now, onupdate=utc_now, nullable=False)

    __table_args__ = (
        CheckConstraint("rate_bp >= 0 AND rate_bp <= 10000", name="ck_invoice_tax_items_rate"),
        UniqueConstraint("group_id", "name", name="uq_invoice_tax_items_group_name"),
    )


class SaleItem(Base):
    __tablename__ = "sale_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, index=True)
    group_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("groups.id"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    price: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    updated_by_user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[object] = mapped_column(UtcDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[object] = mapped_column(UtcDateTime(), default=utc_now, onupdate=utc_now, nullable=False)

    __table_args__ = (
        CheckConstraint("price >= 0", name="ck_sale_items_price_non_negative"),
        UniqueConstraint("group_id", "name", name="uq_sale_items_group_name"),
    )
