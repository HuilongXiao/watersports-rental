"""Order application service: the authoritative business workflow layer.

Covers order creation/editing, the 4-state lifecycle, check-in, direct return,
return cancellation and customer/price snapshots. All business validation
lives here, never in the API/frontend.
"""

from datetime import datetime, timedelta, timezone
import logging
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time_utils import (
    ORDER_DURATION_HOURS,
    business_date,
    is_same_business_day,
    utc_now,
)
from app.models.customer import Customer
from app.models.boat import BoatDispatch
from app.models.equipment import EquipmentSpec, EquipmentType, InvoiceTaxItem, SaleItem
from app.models.group import Group
from app.models.inventory import InventoryConfiguration
from app.models.order import Order, OrderItem
from app.models.payment import OrderItemSplit, PaymentItem
from app.models.settings import DEFAULT_AUTO_COMPLETE_MINUTES, Setting
from app.models.user import User
from app.services import payment_method_service
from app.services.inventory_service import occupied_quantity
from app.services.settings_service import get_settings

logger = logging.getLogger(__name__)

ALLOWED_TRANSITIONS = {
    ("active", "in_progress"),
    ("active", "cancelled"),
    ("active", "no_show"),
    ("active", "completed"),
    ("in_progress", "completed"),
    ("cancelled", "active"),
    ("no_show", "active"),
    ("completed", "active"),
}


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _generate_order_number(db: Session) -> str:
    for _ in range(5):
        number = f"O{utc_now().strftime('%Y%m%d%H%M%S')}{uuid4().hex[:4].upper()}"
        if not db.scalar(select(Order.id).where(Order.order_number == number)):
            return number
    raise HTTPException(status_code=500, detail="订单号生成失败，请重试")


def _snapshot(customer: Customer) -> dict:
    return {
        "customer_name": customer.name,
        "customer_gender": customer.gender,
        "customer_wechat_nickname": customer.wechat_nickname,
        "customer_wechat_id": customer.wechat_id,
        "customer_phone": customer.phone,
    }


def validate_people_capacity(
    spec_quantities: list[tuple[EquipmentSpec, int]], adult_count: int, child_count: int
) -> None:
    """Business-rule section 6 capacity/composition checks.

    Paddleboard-style specs have capacity=NULL and impose no extra rule.
    When multiple specs are present, total capacity is the sum of all seat
    counts weighted by each spec's quantity. Each spec allows at most
    `max_adults` adults per unit (falling back to 2 when unset), capped by its
    seat count.
    """
    total = adult_count + child_count
    if total < 1:
        raise HTTPException(status_code=422, detail="至少需要 1 人")
    seated = [(s, q) for s, q in spec_quantities if s.capacity is not None]
    if not seated:
        return
    total_seats = sum(s.capacity * q for s, q in seated)
    max_adults = sum(
        (s.max_adults if s.max_adults is not None else min(2, s.capacity)) * q
        for s, q in seated
    )
    if total > total_seats:
        raise HTTPException(status_code=422, detail=f"总人数不能超过设备承载人数 {total_seats} 人")
    if adult_count < 1:
        raise HTTPException(status_code=422, detail="至少需要 1 名成人")
    if adult_count > max_adults:
        raise HTTPException(status_code=422, detail=f"当前器材组合最多 {max_adults} 名成人")


def _resolve_items(db: Session, payload_items: list) -> list[tuple[str | None, str | None, int, object]]:
    if not payload_items:
        raise HTTPException(status_code=422, detail="订单至少包含一个项目")
    resolved = []
    for item in payload_items:
        has_spec = bool(item.equipment_spec_id)
        has_sale = bool(item.sale_item_id)
        if has_spec == has_sale:
            raise HTTPException(status_code=422, detail="每个订单项目必须且只能引用一个目录项目")
        if has_spec:
            spec = db.get(EquipmentSpec, item.equipment_spec_id)
            if not spec or not spec.is_active:
                raise HTTPException(status_code=422, detail="设备规格不可用或已停用")
            resolved.append((spec.id, None, item.quantity, spec))
        else:
            sale = db.get(SaleItem, item.sale_item_id)
            if not sale or not sale.is_active:
                raise HTTPException(status_code=422, detail="售卖项目不可用或已停用")
            resolved.append((None, sale.id, item.quantity, sale))
    return resolved


def _resolve_invoice_tax_item(
    db: Session, payload, allow_inactive: bool = False
) -> InvoiceTaxItem | None:
    """解析订单选择的发票销售项目（一个订单最多一个）。"""
    invoice_id = getattr(payload, "invoice_tax_item_id", None)
    if not invoice_id:
        return None
    item = db.get(InvoiceTaxItem, invoice_id)
    if not item:
        raise HTTPException(status_code=422, detail="发票销售项目不存在")
    if not item.is_active and not allow_inactive:
        raise HTTPException(status_code=422, detail="发票销售项目已停用")
    return item


def _apply_invoice_tax(price: int, rate_bp: int | None) -> int:
    """按税率（基点）上浮单价，四舍五入到分。"""
    if not rate_bp:
        return price
    return (price * (10000 + rate_bp) + 5000) // 10000


def _sole_group_id(db: Session) -> str | None:
    """Return the id of the only existing Group, or None when 0 or 2+ groups exist."""
    groups = db.scalars(select(Group)).all()
    return groups[0].id if len(groups) == 1 else None


def _assert_no_inactive_customer(
    db: Session, column, value: str, group_id: str | None = None
) -> None:
    """停用客户不可再用于新建订单，避免自动创建出重名客户。

    客户昵称/姓名在 Group 内仍然唯一，因此停用后若直接新建同名客户会撞唯一
    约束；这里提前给出明确提示。
    """
    statement = select(Customer.id).where(
        column == value, Customer.is_active.is_(False)
    )
    if group_id is not None:
        statement = statement.where(Customer.group_id == group_id)
    if db.scalar(statement):
        raise HTTPException(status_code=422, detail="该客户已停用，无法创建订单")


def _resolve_fast_customer(
    db: Session, user: User, payload, active_group_id: str | None
) -> Customer:
    """Resolve the customer for an order created/edited in fast customer mode.

    The current fast-mode identifier is the customer's WeChat nickname. If an
    existing customer in the same Group already carries that nickname, the
    order is attached to that customer's profile (no duplicate is created).
    Otherwise a new name-only / nickname-only customer is created.

    ``customer_name`` is kept as a fallback for older clients that still send
    the legacy name-based fast-mode payload.

    超级管理员未选择 Group（active_group_id=None 且 user.group_id=None）时，
    按 Group 作用域查找必然落空，会创建 group_id=None 的“无归属”客户，
    随后支付方式校验回退到该客户的 None Group 而误报 422。因此该场景改为：
    全局查找该昵称/姓名的客户（优先有归属的）；若只存在无归属的历史脏数据
    则归入唯一 Group 修复之；完全不存在且系统恰只有一个 Group 时直接落到该
    Group；有多个 Group 无法判定归属时明确要求先选择 Group。
    """
    group_id = active_group_id or user.group_id
    nickname = (payload.customer_wechat_nickname or "").strip() or None
    name = (payload.customer_name or "").strip() or None
    phone = (payload.customer_phone or "").strip() or None
    wechat_id = (payload.customer_wechat_id or "").strip() or None
    gender = (getattr(payload, "customer_gender", None) or "").strip() or None

    if group_id is None and (nickname or name):
        value = nickname or name
        column = Customer.wechat_nickname if nickname else Customer.name
        existing = db.scalar(
            select(Customer)
            .where(
                column == value,
                Customer.group_id.is_not(None),
                Customer.is_active.is_(True),
            )
            .order_by(Customer.updated_at.desc())
        )
        if existing:
            return existing
        groupless = db.scalar(
            select(Customer)
            .where(
                column == value,
                Customer.group_id.is_(None),
                Customer.is_active.is_(True),
            )
            .order_by(Customer.updated_at.desc())
        )
        fallback_group_id = _sole_group_id(db)
        if fallback_group_id is None:
            raise HTTPException(
                status_code=422,
                detail="超级管理员未选择 Group，无法确定客户归属，请先在右上角切换 Group",
            )
        if groupless:
            # 历史脏数据修复：把无归属的同名客户并入唯一 Group，避免重复客户。
            groupless.group_id = fallback_group_id
            db.flush()
            return groupless
        _assert_no_inactive_customer(db, column, value)
        system = db.scalar(select(User).where(User.is_system.is_(True)))
        customer = Customer(
            id=str(uuid4()),
            name=None if nickname else name,
            gender=gender,
            wechat_nickname=nickname,
            wechat_id=wechat_id,
            phone=phone,
            is_system=False,
            group_id=fallback_group_id,
            created_by_user_id=system.id if system else user.id,
            updated_by_user_id=system.id if system else user.id,
        )
        db.add(customer)
        db.flush()
        return customer

    if nickname:
        existing = db.scalar(
            select(Customer)
            .where(
                Customer.group_id == group_id,
                Customer.wechat_nickname == nickname,
                Customer.is_active.is_(True),
            )
            .order_by(Customer.updated_at.desc())
        )
        if existing:
            return existing
        _assert_no_inactive_customer(
            db, Customer.wechat_nickname, nickname, group_id=group_id
        )
        system = db.scalar(select(User).where(User.is_system.is_(True)))
        customer = Customer(
            id=str(uuid4()),
            name=name,
            gender=gender,
            wechat_nickname=nickname,
            wechat_id=wechat_id,
            phone=phone,
            is_system=False,
            group_id=group_id,
            created_by_user_id=system.id if system else user.id,
            updated_by_user_id=system.id if system else user.id,
        )
        db.add(customer)
        db.flush()
        return customer

    if name:
        existing = db.scalar(
            select(Customer)
            .where(
                Customer.group_id == group_id,
                Customer.name == name,
                Customer.is_active.is_(True),
            )
            .order_by(Customer.updated_at.desc())
        )
        if existing:
            return existing
        _assert_no_inactive_customer(db, Customer.name, name, group_id=group_id)
        system = db.scalar(select(User).where(User.is_system.is_(True)))
        customer = Customer(
            id=str(uuid4()),
            name=name,
            gender=gender,
            wechat_nickname=None,
            wechat_id=wechat_id,
            phone=phone,
            is_system=False,
            group_id=group_id,
            created_by_user_id=system.id if system else user.id,
            updated_by_user_id=system.id if system else user.id,
        )
        db.add(customer)
        db.flush()
        return customer

    raise HTTPException(status_code=422, detail="请提供客户微信昵称或姓名")


def _resolve_payment_method_code(
    db: Session, payload, user_group_id: str | None = None
) -> str | None:
    """校验并返回要持久化的支付方式 code。

    空字符串视为清除；非法 code（不存在或已停用、或不属于当前 Group）返回 422。
    """
    raw = getattr(payload, "payment_method_code", None)
    if raw is None or not raw.strip():
        return None
    code = raw.strip()
    if not payment_method_service.validate_active_code(
        db, code, user_group_id=user_group_id
    ):
        raise HTTPException(
            status_code=422,
            detail=f"支付方式 '{code}' 不存在、已停用或不属于当前 Group",
        )
    return code


def _fill_customer_missing_fields(db: Session, customer: Customer, payload) -> None:
    """用订单表单里补填的资料，回填客户档案中仍为空的字段。

    仅补空值，不覆盖已有资料；微信昵称/姓名仍需满足 Group 内唯一。
    """
    updates = {
        "wechat_nickname": ((getattr(payload, "customer_wechat_nickname", None) or "").strip() or None, "微信昵称"),
        "name": ((getattr(payload, "customer_name", None) or "").strip() or None, "姓名"),
        "phone": ((getattr(payload, "customer_phone", None) or "").strip() or None, "手机号"),
        "wechat_id": ((getattr(payload, "customer_wechat_id", None) or "").strip() or None, "微信ID"),
        "gender": ((getattr(payload, "customer_gender", None) or "").strip() or None, "性别"),
    }
    for field, (value, label) in updates.items():
        if not value or getattr(customer, field):
            continue
        if field in ("wechat_nickname", "name"):
            conflict = db.scalar(
                select(Customer.id).where(
                    Customer.group_id == customer.group_id,
                    getattr(Customer, field) == value,
                    Customer.is_active.is_(True),
                    Customer.id != customer.id,
                )
            )
            if conflict:
                raise HTTPException(
                    status_code=422, detail=f"客户{label} '{value}' 已被其他客户使用"
                )
        setattr(customer, field, value)
    db.flush()


def create_order(db: Session, user: User, payload, active_group_id: str | None = None) -> Order:
    if not payload.customer_id:
        customer = _resolve_fast_customer(db, user, payload, active_group_id)
    else:
        customer = db.get(Customer, payload.customer_id)
        if not customer:
            raise HTTPException(status_code=404, detail="客户不存在")
        if not customer.is_active:
            raise HTTPException(status_code=422, detail="该客户已停用，无法创建订单")
        # 从客户详情创建订单时，表单里补填的缺项资料直接回填到客户档案
        _fill_customer_missing_fields(db, customer, payload)

    # Group ownership: non-superuser must own the customer.
    if (
        active_group_id is not None
        and customer.group_id is not None
        and customer.group_id != active_group_id
    ):
        raise HTTPException(status_code=403, detail="无权使用其他 Group 的客户")

    start_at = _normalize_utc(payload.start_at)
    end_at = start_at + timedelta(hours=ORDER_DURATION_HOURS)

    if payload.adult_count < 0 or payload.child_count < 0:
        raise HTTPException(status_code=422, detail="人数不能为负")

    resolved = _resolve_items(db, payload.items)
    # 仅新建订单时校验所属类型是否启用；编辑已有订单不做该校验，
    # 以免类型停用后历史订单无法保存（原有项目仍可保留）。
    for _, _, _, ref in resolved:
        if isinstance(ref, EquipmentSpec):
            type_row = db.get(EquipmentType, ref.equipment_type_id)
            if not type_row or not type_row.is_active:
                raise HTTPException(status_code=422, detail="该器材所属类型已停用，无法新建订单")
    spec_quantities = [(ref, qty) for _, _, qty, ref in resolved if isinstance(ref, EquipmentSpec)]
    validate_people_capacity(spec_quantities, payload.adult_count, payload.child_count)

    invoice_tax = _resolve_invoice_tax_item(db, payload)
    tax_rate_bp = invoice_tax.rate_bp if invoice_tax else None

    order = Order(
        id=str(uuid4()),
        group_id=active_group_id if active_group_id else customer.group_id,
        order_number=_generate_order_number(db),
        customer_id=customer.id,
        **_snapshot(customer),
        status="active",
        start_at=start_at,
        end_at=end_at,
        adult_count=payload.adult_count,
        child_count=payload.child_count,
        note=(payload.note.strip() if payload.note and payload.note.strip() else None),
        is_walk_in=bool(getattr(payload, "is_walk_in", False)),
        note_popup=bool(getattr(payload, "note_popup", False)),
        # 支付方式按订单最终归属的 Group 校验：superuser 未选 Group
        # （active_group_id=None）时回退到客户所属 Group，否则会因所有
        # 支付方式都归属具体 Group 而把正常下单误判为 422。
        payment_method_code=_resolve_payment_method_code(
            db, payload, user_group_id=(active_group_id or customer.group_id)
        ),
        invoice_tax_item_id=invoice_tax.id if invoice_tax else None,
        invoice_tax_rate_bp=tax_rate_bp,
        created_by_user_id=user.id,
        updated_by_user_id=user.id,
    )
    db.add(order)
    db.flush()
    for spec_id, sale_id, quantity, catalog in resolved:
        db.add(
            OrderItem(
                id=str(uuid4()),
                order_id=order.id,
                equipment_spec_id=spec_id,
                sale_item_id=sale_id,
                quantity=quantity,
                unit_price=_apply_invoice_tax(catalog.price, tax_rate_bp),
                created_by_user_id=user.id,
                updated_by_user_id=user.id,
            )
        )
    db.commit()
    db.refresh(order)
    return order


def check_duplicate_order(
    db: Session, payload, active_group_id: str | None = None
) -> list[dict]:
    """检查是否存在与当前创建订单雷同的订单。

    雷同条件：同一客户 + 同一业务日期（Asia/Shanghai）+ 船型类型有交集。
    仅检查 active 和 in_progress 状态的订单。不写库，仅预警。
    """
    # 解析客户：有 customer_id 直接用；极速模式按昵称查找已有客户
    if payload.customer_id:
        customer_id = payload.customer_id
    else:
        group_id = active_group_id
        nickname = (payload.customer_wechat_nickname or "").strip() or None
        name = (payload.customer_name or "").strip() or None
        if nickname:
            existing = db.scalar(
                select(Customer)
                .where(
                    Customer.group_id == group_id,
                    Customer.wechat_nickname == nickname,
                    Customer.is_active.is_(True),
                )
                .order_by(Customer.updated_at.desc())
            )
            customer_id = existing.id if existing else None
        elif name:
            existing = db.scalar(
                select(Customer)
                .where(
                    Customer.group_id == group_id,
                    Customer.name == name,
                    Customer.is_active.is_(True),
                )
                .order_by(Customer.updated_at.desc())
            )
            customer_id = existing.id if existing else None
        else:
            customer_id = None

    if customer_id is None:
        return []

    # 提取新订单中的船型 spec_id 集合
    new_spec_ids = {
        item.equipment_spec_id for item in payload.items if item.equipment_spec_id
    }
    if not new_spec_ids:
        return []

    # 按业务日期和客户筛选现有订单
    start_at = _normalize_utc(payload.start_at)
    target_date = business_date(start_at)

    stmt = (
        select(Order)
        .where(Order.customer_id == customer_id)
        .where(Order.status.in_(["active", "in_progress"]))
        .where(Order.is_deleted.is_(False))
    )
    if active_group_id is not None:
        stmt = stmt.where(Order.group_id == active_group_id)

    duplicates: list[dict] = []
    for order in db.scalars(stmt).all():
        if business_date(order.start_at) != target_date:
            continue
        # 检查该订单的船型是否与新订单有交集
        order_items = list(
            db.scalars(
                select(OrderItem).where(OrderItem.order_id == order.id)
            ).all()
        )
        order_spec_ids = {
            oi.equipment_spec_id for oi in order_items if oi.equipment_spec_id
        }
        if order_spec_ids & new_spec_ids:
            # 获取船型名称
            spec_names = {}
            if order_spec_ids:
                specs = db.scalars(
                    select(EquipmentSpec).where(EquipmentSpec.id.in_(order_spec_ids))
                ).all()
                spec_names = {s.id: s.name for s in specs}

            duplicates.append({
                "order_id": order.id,
                "order_number": order.order_number,
                "start_at": _normalize_utc(order.start_at).isoformat(),
                "status": order.status,
                "customer_name": order.customer_name,
                "customer_wechat_nickname": order.customer_wechat_nickname,
                "adult_count": order.adult_count,
                "child_count": order.child_count,
                "items": [
                    {
                        "name": spec_names.get(oi.equipment_spec_id, ""),
                        "quantity": oi.quantity,
                    }
                    for oi in order_items if oi.equipment_spec_id
                ],
            })
    return duplicates


def get_order(
    db: Session, order_id: str, user: User | None = None, active_group_id: str | None = None
) -> Order:
    order = db.get(Order, order_id)
    if not order or order.is_deleted:
        raise HTTPException(status_code=404, detail="订单不存在")
    if (
        active_group_id is not None
        and order.group_id is not None
        and order.group_id != active_group_id
    ):
        raise HTTPException(status_code=403, detail="无权访问其他 Group 的订单")
    return order


def list_items(db: Session, order_id: str) -> list[OrderItem]:
    return list(
        db.scalars(
            select(OrderItem).where(OrderItem.order_id == order_id).order_by(OrderItem.created_at)
        ).all()
    )


def delete_order(
    db: Session, user: User, order_id: str, active_group_id: str | None = None
) -> None:
    """软删除订单（仅 superuser 可调用，鉴权在 API 层）。

    仅置 ``is_deleted = True``，订单、订单项目与支付记录全部保留。所有业务
    查询与普通/管理员导出都会排除这些订单，超管导出会额外标注删除状态。
    正在进行的船只调委会顺手置为已返还，避免已删订单继续占用船只。
    """
    order = get_order(db, order_id, user, active_group_id)

    now = utc_now()
    for dispatch in db.scalars(
        select(BoatDispatch).where(
            BoatDispatch.order_id == order.id,
            BoatDispatch.returned.is_(False),
        )
    ).all():
        dispatch.returned = True
        dispatch.returned_at = now
        dispatch.returned_by_user_id = user.id

    order.is_deleted = True
    order.updated_by_user_id = user.id
    db.commit()


def update_note(
    db: Session, user: User, order_id: str, note: str | None, active_group_id: str | None = None
) -> Order:
    """单独修改订单备注：任何状态（含已完成/已取消）都允许写，不触发订单校验。"""
    order = get_order(db, order_id, user, active_group_id)
    order.note = (note or "").strip() or None
    order.updated_by_user_id = user.id
    db.commit()
    db.refresh(order)
    return order


def _editable(order: Order) -> None:
    """终态订单不可修改；active 与 in_progress 均可修改（进行中仅允许调整销售项目）。"""
    if order.status in ("completed", "cancelled", "no_show"):
        raise HTTPException(status_code=409, detail="终态订单需先恢复为 active 才能修改")


def update_order(
    db: Session, user: User, order_id: str, payload, active_group_id: str | None = None
) -> Order:
    order = get_order(db, order_id, user, active_group_id)
    _editable(order)

    # 订单创建后客户信息不可修改：客户字段仅允许与原值完全一致时通过
    if payload.customer_id and payload.customer_id != order.customer_id:
        raise HTTPException(status_code=409, detail="订单创建后客户信息不可修改")
    if not payload.customer_id:
        nickname = (payload.customer_wechat_nickname or "").strip()
        if nickname != (order.customer_wechat_nickname or ""):
            raise HTTPException(status_code=409, detail="订单创建后客户信息不可修改")
        # 旧客户端仅传姓名的回退路径：双方均无昵称时按姓名比对
        if not nickname and (payload.customer_name or "").strip() != (order.customer_name or ""):
            raise HTTPException(status_code=409, detail="订单创建后客户信息不可修改")
    # 散客标记属于订单属性，签到后仍可修改（不随客户信息锁定）

    # Fast customer mode: re-link or create customer from wechat nickname.
    if not payload.customer_id:
        customer = _resolve_fast_customer(db, user, payload, active_group_id)
        order.customer_id = customer.id
        order.customer_name = customer.name
        order.customer_gender = customer.gender
        order.customer_wechat_nickname = customer.wechat_nickname
        order.customer_wechat_id = customer.wechat_id
        order.customer_phone = customer.phone

    start_at = _normalize_utc(payload.start_at)
    resolved = _resolve_items(db, payload.items)
    spec_quantities = [(ref, qty) for _, _, qty, ref in resolved if isinstance(ref, EquipmentSpec)]
    validate_people_capacity(spec_quantities, payload.adult_count, payload.child_count)
    # 保留原有发票项目可继续使用（即使已停用）；新选择的发票项目必须启用
    invoice_tax = _resolve_invoice_tax_item(
        db,
        payload,
        allow_inactive=(
            bool(payload.invoice_tax_item_id)
            and payload.invoice_tax_item_id == order.invoice_tax_item_id
        ),
    )
    tax_rate_bp = invoice_tax.rate_bp if invoice_tax else None

    # 进行中订单：器材项目必须与原订单完全一致（不可增删改），仅可调整销售项目
    if order.check_in_at is not None:
        existing_eq = {
            (i.equipment_spec_id, i.quantity)
            for i in list_items(db, order.id)
            if i.equipment_spec_id
        }
        new_eq = {
            (spec_id, qty)
            for spec_id, _sale_id, qty, ref in resolved
            if isinstance(ref, EquipmentSpec)
        }
        if existing_eq != new_eq:
            raise HTTPException(status_code=409, detail="签到后不能修改器材项目，仅可添加或调整销售项目")

    order.start_at = start_at
    order.end_at = start_at + timedelta(hours=ORDER_DURATION_HOURS)
    order.adult_count = payload.adult_count
    order.child_count = payload.child_count
    order.note = payload.note.strip() if payload.note and payload.note.strip() else None
    order.is_walk_in = bool(getattr(payload, "is_walk_in", False))
    order.note_popup = bool(getattr(payload, "note_popup", False))
    new_pm = _resolve_payment_method_code(
        db, payload, user_group_id=(active_group_id or order.group_id)
    )
    if new_pm != order.payment_method_code:
        logger.info(
            "order payment_method changed operator=%s order_id=%s old=%s new=%s",
            user.id, order.id, order.payment_method_code, new_pm,
        )
    order.payment_method_code = new_pm
    order.invoice_tax_item_id = invoice_tax.id if invoice_tax else None
    order.invoice_tax_rate_bp = tax_rate_bp
    order.updated_by_user_id = user.id

    # 编辑订单：优先复用原有订单项目行（保持 id 不变），
    # 避免船只调配/支付调整等引用因「删除重建」而外键失败；
    # 仅新增缺失项、更新存活项的数量与单价快照、删除多余项。
    old_items = list_items(db, order.id)
    pools: dict[tuple[str | None, str | None], list[OrderItem]] = {}
    for item in old_items:
        pools.setdefault((item.equipment_spec_id, item.sale_item_id), []).append(item)
    reused: list[tuple[OrderItem, int, int]] = []
    to_create: list[tuple[str | None, str | None, int, int]] = []
    for spec_id, sale_id, quantity, catalog in resolved:
        unit_price = _apply_invoice_tax(catalog.price, tax_rate_bp)
        bucket = pools.get((spec_id, sale_id))
        if bucket:
            reused.append((bucket.pop(0), quantity, unit_price))
        else:
            to_create.append((spec_id, sale_id, quantity, unit_price))
    leftover = [item for bucket in pools.values() for item in bucket]
    if leftover:
        # 被船只调配或按行退款/调价引用的项目不能删除，先给出明确提示
        leftover_ids = [item.id for item in leftover]
        referenced = db.scalar(
            select(BoatDispatch.id).where(BoatDispatch.order_item_id.in_(leftover_ids)).limit(1)
        ) or db.scalar(
            select(PaymentItem.id).where(PaymentItem.order_item_id.in_(leftover_ids)).limit(1)
        )
        if referenced:
            raise HTTPException(
                status_code=409,
                detail="该项目已有船只调配或退款/调价记录，不能删除；请先撤销相关记录",
            )
    # 清空旧项目的拆分记录，避免残留（项目行本身尽量保留）
    if old_items:
        db.query(OrderItemSplit).filter(
            OrderItemSplit.order_item_id.in_([item.id for item in old_items])
        ).delete(synchronize_session=False)
    for item, quantity, unit_price in reused:
        item.quantity = quantity
        item.unit_price = unit_price
        item.updated_by_user_id = user.id
    for item in leftover:
        db.delete(item)
    db.flush()
    for spec_id, sale_id, quantity, unit_price in to_create:
        db.add(
            OrderItem(
                id=str(uuid4()),
                order_id=order.id,
                equipment_spec_id=spec_id,
                sale_item_id=sale_id,
                quantity=quantity,
                unit_price=unit_price,
                created_by_user_id=user.id,
                updated_by_user_id=user.id,
            )
        )
    db.commit()
    db.refresh(order)
    return order


def _transition(order: Order, target: str) -> None:
    if (order.status, target) not in ALLOWED_TRANSITIONS:
        raise HTTPException(
            status_code=409,
            detail=f"不允许的订单状态转换：{order.status} → {target}",
        )
    order.status = target


def cancel_order(
    db: Session, user: User, order_id: str, active_group_id: str | None = None
) -> Order:
    order = get_order(db, order_id, user, active_group_id)
    if order.check_in_at is not None:
        raise HTTPException(status_code=409, detail="已签到订单请先取消签到再取消订单")
    _transition(order, "cancelled")
    order.updated_by_user_id = user.id
    db.commit()
    db.refresh(order)
    return order


def mark_no_show(
    db: Session, user: User, order_id: str, active_group_id: str | None = None
) -> Order:
    order = get_order(db, order_id, user, active_group_id)
    if order.check_in_at is not None:
        raise HTTPException(status_code=409, detail="已签到订单不能标记为爽约")
    _transition(order, "no_show")
    order.updated_by_user_id = user.id
    db.commit()
    db.refresh(order)
    return order


def complete_order(
    db: Session, user: User, order_id: str, active_group_id: str | None = None
) -> Order:
    """Active → completed without check-in/complete (e.g. forgotten records)."""
    order = get_order(db, order_id, user, active_group_id)
    if order.check_in_at is not None:
        raise HTTPException(status_code=409, detail="已签到订单请使用完成操作")
    _transition(order, "completed")
    order.updated_by_user_id = user.id
    db.commit()
    db.refresh(order)
    return order


def restore_order(
    db: Session, user: User, order_id: str, active_group_id: str | None = None
) -> Order:
    order = get_order(db, order_id, user, active_group_id)
    # 已完成订单保留完成时间，直接回退会产生“预订但已完成”的矛盾状态；
    # 这类订单应走 cancel_complete（取消完成），由它清空完成信息并回到活动状态。
    if order.status == "completed":
        raise HTTPException(status_code=409, detail="已完成订单请使用「取消完成」恢复")
    _transition(order, "active")
    order.updated_by_user_id = user.id
    db.commit()
    db.refresh(order)
    return order


def _assert_order_business_day(order: Order) -> None:
    if not is_same_business_day(order.start_at):
        today = business_date(utc_now()).isoformat()
        order_day = business_date(order.start_at).isoformat()
        raise HTTPException(
            status_code=409,
            detail=f"只能操作当天订单（订单日期 {order_day}，今天 {today}）",
        )


def check_in(
    db: Session, user: User, order_id: str, active_group_id: str | None = None
) -> tuple[Order, list[dict]]:
    order = get_order(db, order_id, user, active_group_id)
    if order.status != "active":
        raise HTTPException(status_code=409, detail="只有 active 订单可以签到")
    if order.complete_at is not None:
        raise HTTPException(status_code=409, detail="订单已完成，请先取消完成")
    _assert_order_business_day(order)

    now = utc_now()
    if now < order.start_at - timedelta(hours=1):
        raise HTTPException(status_code=409, detail="签到时间不能早于订单开始时间超过1小时")

    # Re-check-in overwrites the current check-in (rule 10.2) and resets markers.
    effective_group_id = order.group_id
    if effective_group_id is None:
        # Legacy/superuser-created order: fall back to the default group's settings.
        from app.models.group import Group
        first_group = db.scalar(select(Group))
        effective_group_id = first_group.id if first_group else None
    if effective_group_id is not None:
        settings: Setting = get_settings(db, effective_group_id)
        # 自动完成关闭时不写入时限，订单只有人工完成才会结束
        auto_complete_minutes = (
            settings.auto_complete_after_minutes if settings.auto_complete_enabled else None
        )
    else:
        auto_complete_minutes = DEFAULT_AUTO_COMPLETE_MINUTES
    order.check_in_at = now
    order.check_in_by_user_id = user.id
    order.auto_complete_after_minutes = auto_complete_minutes
    order.auto_complete_occurred = False
    order.auto_complete_at = None
    order.daily_forced_complete_occurred = False
    # 预订 → 进行中（正式状态：已签到未完成）
    order.status = "in_progress"
    order.updated_by_user_id = user.id
    db.commit()
    db.refresh(order)

    # Warnings only: shortage never hard-blocks check-in.
    warnings = []
    for item in list_items(db, order.id):
        if not item.equipment_spec_id:
            continue
        config = db.scalar(
            select(InventoryConfiguration).where(
                InventoryConfiguration.equipment_spec_id == item.equipment_spec_id
            )
        )
        total_config = config.total_quantity if config else 0
        occupied = occupied_quantity(db, item.equipment_spec_id)
        available_after = total_config - occupied
        if available_after < 0:
            warnings.append(
                {
                    "equipment_spec_id": item.equipment_spec_id,
                    "message": f"库存不足：签到后可用 {available_after}（总量 {total_config}，已占用 {occupied}）",
                }
            )
    return order, warnings


def cancel_check_in(
    db: Session, user: User, order_id: str, active_group_id: str | None = None
) -> Order:
    order = get_order(db, order_id, user, active_group_id)
    if order.check_in_at is None:
        raise HTTPException(status_code=409, detail="订单未签到")
    if order.complete_at is not None:
        raise HTTPException(status_code=409, detail="订单已完成，请先取消完成")
    order.check_in_at = None
    order.check_in_by_user_id = None
    order.auto_complete_after_minutes = None
    order.auto_complete_at = None
    order.auto_complete_occurred = False
    # 取消签到后订单不再处于使用中，重新签到时恢复系统的自动完成规则
    order.auto_complete_disabled = False
    # 进行中 → 预订（取消签到回到未签到状态）
    if order.status == "in_progress":
        order.status = "active"
    order.updated_by_user_id = user.id
    db.commit()
    db.refresh(order)
    return order


def complete_order(
    db: Session, user: User, order_id: str, active_group_id: str | None = None
) -> Order:
    order = get_order(db, order_id, user, active_group_id)
    if order.status not in ("active", "in_progress"):
        raise HTTPException(status_code=409, detail="只有进行中或预订的订单可以完成")
    # 完成订单：只要求完成日期不早于订单日期（当天或之后都可以），不要求签到
    today_date = business_date(utc_now())
    order_date = business_date(order.start_at)
    if today_date < order_date:
        raise HTTPException(
            status_code=409,
            detail=(
                "只能完成订单日期当天及之后的订单"
                f"（订单日期 {order_date.isoformat()}，今天 {today_date.isoformat()}）"
            ),
        )

    now = utc_now()
    system_user = None
    if order.complete_at is not None:
        # Allowed only as a human correction after an automatic (System User) completion.
        system_user = db.scalar(select(User).where(User.is_system.is_(True)))
        if order.complete_by_user_id != (system_user.id if system_user else None):
            raise HTTPException(status_code=409, detail="订单已完成")
        if order.auto_complete_at is not None and now <= order.auto_complete_at:
            raise HTTPException(status_code=409, detail="人工完成修正时间必须晚于自动完成时间")
    else:
        if order.check_in_at is not None:
            if now <= order.check_in_at:
                raise HTTPException(status_code=409, detail="完成时间必须晚于签到时间")

    # 完成历史日期（非当天）的订单时，完成时间记为开始时间 + 2 小时，
    # 而不是操作当下的时间，避免补录旧订单时出现明显不合理的完成时刻。
    completed_at = now
    if order.complete_at is None and order_date < today_date:
        completed_at = order.start_at + timedelta(hours=2)
        # 若该订单签到时间晚于「开始 + 2 小时」，完成时间仍需晚于签到时间
        if order.check_in_at is not None and completed_at <= order.check_in_at:
            completed_at = order.check_in_at + timedelta(minutes=1)

    # 订单完成时，仍未操作返还的出发船只一并标记返还（释放库存并记录返还时间）
    outstanding = list(
        db.scalars(
            select(BoatDispatch).where(
                BoatDispatch.order_id == order.id,
                BoatDispatch.returned.is_(False),
            )
        ).all()
    )
    for dispatch in outstanding:
        dispatch.returned = True
        dispatch.returned_at = completed_at
        dispatch.returned_by_user_id = user.id

    order.complete_at = completed_at
    order.complete_by_user_id = user.id
    order.status = "completed"
    order.updated_by_user_id = user.id
    db.commit()
    db.refresh(order)
    return order


def cancel_complete(
    db: Session, user: User, order_id: str, active_group_id: str | None = None
) -> Order:
    order = get_order(db, order_id, user, active_group_id)
    if order.complete_at is None:
        raise HTTPException(status_code=409, detail="订单没有可取消的完成")
    # 本次取消的是否为系统自动完成（超时自动完成 / 日终强制完成）：
    # 若是，则关闭该订单的后续自动完成，避免取消后又被系统立刻完成
    system_user = _get_system_user(db)
    cancelled_system_completion = bool(
        system_user is not None and order.complete_by_user_id == system_user.id
    )
    order.complete_at = None
    order.complete_by_user_id = None
    order.daily_forced_complete_occurred = False
    if cancelled_system_completion:
        order.auto_complete_disabled = True
    # Historical auto completion snapshot fields are intentionally preserved.
    if order.status == "completed":
        # Cancelled completion: back to 进行中 if checked in, otherwise back to 预订.
        order.status = "in_progress" if order.check_in_at is not None else "active"
    order.updated_by_user_id = user.id
    db.commit()
    db.refresh(order)
    return order


def _get_system_user(db: Session) -> User | None:
    return db.scalar(select(User).where(User.is_system.is_(True)))


def auto_complete_overdue_orders(db: Session) -> list[Order]:
    """Scan for checked-in in_progress orders past their auto-complete deadline.

    Evaluates against the *current* (last-effective) check_in_at. Orders whose
    previous system auto-completion was cancelled by a user are skipped, so the
    system will not complete them again until a user completes them manually.
    Performed by the System User as a background safety mechanism. Returns the
    list of orders that were auto-completed in this scan.
    """
    system_user = _get_system_user(db)
    if system_user is None:
        return []
    now = utc_now()
    stmt = (
        select(Order)
        .where(Order.status == "in_progress")
        .where(Order.check_in_at.is_not(None))
        .where(Order.complete_at.is_(None))
        .where(Order.auto_complete_after_minutes.is_not(None))
        .where(Order.auto_complete_disabled.is_(False))
        .where(Order.is_deleted.is_(False))
    )
    returned: list[Order] = []
    # 关闭了自动完成的 Group 整体跳过
    auto_complete_disabled_groups = set(
        db.scalars(
            select(Setting.group_id).where(Setting.auto_complete_enabled.is_(False))
        ).all()
    )
    # 已经操作过船只出发的订单由「船只调配」流程负责完成，不做超时自动完成
    dispatched_order_ids = set(
        db.scalars(select(BoatDispatch.order_id).distinct()).all()
    )
    for order in db.scalars(stmt).all():
        if order.group_id in auto_complete_disabled_groups:
            continue
        if order.id in dispatched_order_ids:
            continue
        deadline = order.check_in_at + timedelta(minutes=order.auto_complete_after_minutes)
        if now < deadline:
            continue
        order.complete_at = now
        order.complete_by_user_id = system_user.id
        order.auto_complete_at = now
        order.auto_complete_occurred = True
        order.status = "completed"
        order.updated_by_user_id = system_user.id
        returned.append(order)
    if returned:
        db.commit()
        for order in returned:
            db.refresh(order)
    return returned


def daily_forced_complete(db: Session) -> list[Order]:
    """End-of-day safety net: force-complete every active checked-in order.

    Performed by the System User at 23:59 Asia/Shanghai. Returns the list of
    orders that were force-completed in this run.
    """
    system_user = _get_system_user(db)
    if system_user is None:
        return []
    now = utc_now()
    stmt = (
        select(Order)
        .where(Order.status == "in_progress")
        .where(Order.check_in_at.is_not(None))
        .where(Order.complete_at.is_(None))
        .where(Order.is_deleted.is_(False))
    )
    returned: list[Order] = []
    for order in db.scalars(stmt).all():
        order.complete_at = now
        order.complete_by_user_id = system_user.id
        order.daily_forced_complete_occurred = True
        order.status = "completed"
        order.updated_by_user_id = system_user.id
        returned.append(order)
    if returned:
        db.commit()
        for order in returned:
            db.refresh(order)
    return returned
