from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.auth import get_active_group_id, get_current_user, require_role
from app.db.session import get_db
from app.models.user import User
from app.services import catalog_service
from app.services.catalog_service import _UNSET

router = APIRouter(prefix="/api/catalog", tags=["catalog"])

EquipmentColor = Literal["red", "blue", "green", "yellow", "purple", "orange", "cyan"]


class EquipmentTypeInput(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    color: EquipmentColor = "blue"
    is_active: bool = True


class EquipmentSpecInput(BaseModel):
    equipment_type_id: str
    name: str = Field(min_length=1, max_length=128)
    # 营业名称：对外展示用（预订确认书），留空则使用规格名称
    business_name: str | None = Field(default=None, max_length=128)
    price: int = Field(ge=0)
    capacity: int | None = Field(default=None, ge=1)
    # 每单位器材最多可乘坐的成人数：1 ≤ max_adults ≤ capacity
    max_adults: int | None = Field(default=None, ge=1)
    is_active: bool = True
    # 新建规格时直接写入库存总量（0 表示暂未投入）
    quantity: int = Field(default=0, ge=0)
    # 是否需要为该器材逐件编号（关闭后不参与船只调配）
    boat_numbering_required: bool = True
    # 是否在概览「船只用量」中展示该器材
    show_in_usage: bool = True


class EquipmentSpecUpdate(BaseModel):
    equipment_type_id: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=128)
    business_name: str | None = Field(default=None, max_length=128)
    price: int | None = Field(default=None, ge=0)
    # Use an explicit sentinel so that PATCH can set capacity to NULL (paddleboard).
    capacity: int | None = Field(default=None, ge=1)
    clear_capacity: bool = False
    # 每单位器材最多可乘坐的成人数：1 ≤ max_adults ≤ capacity
    max_adults: int | None = Field(default=None, ge=1)
    is_active: bool | None = None
    boat_numbering_required: bool | None = None
    show_in_usage: bool | None = None


class SaleItemInput(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    price: int = Field(ge=0)
    is_active: bool = True


class SaleItemUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    price: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


class InvoiceTaxItemInput(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    # 税率（基点）：100 = 1%，600 = 6%
    rate_bp: int = Field(ge=0, le=10000)
    is_active: bool = True


class InvoiceTaxItemUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    rate_bp: int | None = Field(default=None, ge=0, le=10000)
    is_active: bool | None = None


@router.get("")
def list_catalog(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    active_group_id: str | None = Depends(get_active_group_id),
):
    return catalog_service.list_catalog(db, user, active_group_id)


@router.post("/equipment-types")
def create_equipment_type(
    payload: EquipmentTypeInput,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("superuser", "admin")),
    active_group_id: str | None = Depends(get_active_group_id),
):
    item = catalog_service.create_equipment_type(
        db, user, payload.name, payload.color, payload.is_active, active_group_id
    )
    return {
        "id": item.id,
        "name": item.name,
        "color": item.color,
        "is_active": item.is_active,
    }


@router.put("/equipment-types/{type_id}")
def update_equipment_type(
    type_id: str,
    payload: EquipmentTypeInput,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("superuser", "admin")),
    active_group_id: str | None = Depends(get_active_group_id),
):
    item = catalog_service.update_equipment_type(
        db, user, type_id, payload.name, payload.color, payload.is_active
    )
    return {
        "id": item.id,
        "name": item.name,
        "color": item.color,
        "is_active": item.is_active,
    }


@router.post("/equipment-specs")
def create_equipment_spec(
    payload: EquipmentSpecInput,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("superuser", "admin")),
    active_group_id: str | None = Depends(get_active_group_id),
):
    catalog_service.create_equipment_spec(
        db, user, payload.equipment_type_id, payload.name, payload.price,
        payload.capacity, payload.is_active, payload.quantity,
        payload.boat_numbering_required, payload.show_in_usage,
        payload.business_name,
        max_adults=payload.max_adults,
    )
    return catalog_service.list_catalog(db, user, active_group_id)


@router.put("/equipment-specs/{spec_id}")
def update_equipment_spec(
    spec_id: str,
    payload: EquipmentSpecUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("superuser", "admin")),
    active_group_id: str | None = Depends(get_active_group_id),
):
    if payload.clear_capacity:
        capacity = None
    elif "capacity" in payload.model_fields_set:
        capacity = payload.capacity
    else:
        capacity = _UNSET
    catalog_service.update_equipment_spec(
        db, user, spec_id,
        name=payload.name,
        price=payload.price,
        capacity=capacity,
        is_active=payload.is_active,
        equipment_type_id=payload.equipment_type_id,
        boat_numbering_required=payload.boat_numbering_required,
        show_in_usage=payload.show_in_usage,
        # 未传该字段表示不改动；显式传 null/空串表示清空
        business_name=payload.business_name
        if "business_name" in payload.model_fields_set
        else _UNSET,
        # 未传该字段表示不改动
        max_adults=payload.max_adults
        if "max_adults" in payload.model_fields_set
        else _UNSET,
    )
    return catalog_service.list_catalog(db, user, active_group_id)


class EquipmentSpecReorder(BaseModel):
    # 按目标展示顺序排列的规格 ID 全量列表
    ids: list[str]


@router.post("/equipment-specs/reorder")
def reorder_equipment_specs(
    payload: EquipmentSpecReorder,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("superuser", "admin")),
    active_group_id: str | None = Depends(get_active_group_id),
):
    catalog_service.reorder_equipment_specs(db, user, payload.ids, active_group_id)
    return catalog_service.list_catalog(db, user, active_group_id)


@router.post("/sale-items")
def create_sale_item(
    payload: SaleItemInput,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("superuser", "admin")),
    active_group_id: str | None = Depends(get_active_group_id),
):
    catalog_service.create_sale_item(
        db, user, payload.name, payload.price, payload.is_active, active_group_id
    )
    return catalog_service.list_catalog(db, user, active_group_id)


@router.put("/sale-items/{item_id}")
def update_sale_item(
    item_id: str,
    payload: SaleItemUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("superuser", "admin")),
    active_group_id: str | None = Depends(get_active_group_id),
):
    catalog_service.update_sale_item(
        db, user, item_id, name=payload.name, price=payload.price, is_active=payload.is_active
    )
    return catalog_service.list_catalog(db, user, active_group_id)


@router.post("/invoice-tax-items")
def create_invoice_tax_item(
    payload: InvoiceTaxItemInput,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("superuser", "admin")),
    active_group_id: str | None = Depends(get_active_group_id),
):
    catalog_service.create_invoice_tax_item(
        db, user, payload.name, payload.rate_bp, payload.is_active, active_group_id
    )
    return catalog_service.list_catalog(db, user, active_group_id)


@router.put("/invoice-tax-items/{item_id}")
def update_invoice_tax_item(
    item_id: str,
    payload: InvoiceTaxItemUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("superuser", "admin")),
    active_group_id: str | None = Depends(get_active_group_id),
):
    catalog_service.update_invoice_tax_item(
        db, user, item_id,
        name=payload.name, rate_bp=payload.rate_bp, is_active=payload.is_active,
    )
    return catalog_service.list_catalog(db, user, active_group_id)
