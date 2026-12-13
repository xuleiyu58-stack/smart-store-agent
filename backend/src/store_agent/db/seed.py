"""Idempotent seed data for demo store products and policies (including expired policies)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from store_agent.db.models import Policy, Product

SEED_PRODUCTS: list[dict] = [
    {
        "sku_code": "XM15P-512",
        "name": "小米15 Pro",
        "brand": "小米",
        "spec": "16GB+512GB 岩石灰",
        "price": Decimal("5499.00"),
        "subsidy_eligible": True,
        "stock": 6,
    },
    {
        "sku_code": "XM15-256",
        "name": "小米15",
        "brand": "小米",
        "spec": "12GB+256GB 浅草绿",
        "price": Decimal("4499.00"),
        "subsidy_eligible": True,
        "stock": 11,
    },
    {
        "sku_code": "RMK80P-512",
        "name": "Redmi K80 Pro",
        "brand": "Redmi",
        "spec": "16GB+512GB 雪岩白",
        "price": Decimal("3999.00"),
        "subsidy_eligible": True,
        "stock": 9,
    },
    {
        "sku_code": "HW-P70P-512",
        "name": "华为 Pura 70 Pro",
        "brand": "华为",
        "spec": "12GB+512GB 羽砂黑",
        "price": Decimal("5999.00"),
        "subsidy_eligible": True,
        "stock": 3,
    },
    {
        "sku_code": "OPPO-FX8-512",
        "name": "OPPO Find X8",
        "brand": "OPPO",
        "spec": "16GB+512GB 星野黑",
        "price": Decimal("4699.00"),
        "subsidy_eligible": True,
        "stock": 5,
    },
    {
        "sku_code": "IP16P-256",
        "name": "iPhone 16 Pro",
        "brand": "Apple",
        "spec": "256GB 沙漠色钛金属",
        "price": Decimal("8999.00"),
        "subsidy_eligible": False,
        "stock": 2,
    },
    {
        "sku_code": "XM-WATCHS4",
        "name": "小米手表 S4",
        "brand": "小米",
        "spec": "47mm 亮银色 氟橡胶带",
        "price": Decimal("999.00"),
        "subsidy_eligible": True,
        "stock": 0,
    },
]

SEED_POLICIES: list[dict] = [
    {
        "policy_code": "POL-01",
        "title": "2026数码国补立减细则",
        "content": (
            "单件销售价格不超过 6000 元的手机、平板、智能手表（手环）可享受国家消费补贴："
            "按最终销售价格的 15% 立减，单件最高立减 500 元。"
            "每位消费者每类产品限享 1 次补贴，需现场核验身份证并现场激活验机。"
        ),
        "effective_from": date(2026, 1, 1),
        "expires_at": date(2026, 12, 31),
        "is_active": True,
    },
    {
        "policy_code": "POL-02",
        "title": "门店7天无理由退换货须知",
        "content": (
            "未拆封且未激活的手机商品支持 7 日内原包装无理由退货；"
            "已拆封激活的设备如无硬件质量问题不支持无理由退货，"
            "出现非人为性能故障凭官方检测单 7 日内可退货、15 日内可换货。"
            "所有退款与退换货申请须经店长审批复核。"
        ),
        "effective_from": date(2026, 1, 1),
        "expires_at": None,
        "is_active": True,
    },
    {
        "policy_code": "POL-03",
        "title": "小米官方延保与碎屏险条款",
        "content": (
            "购机当日或 3 日内（现场验机完好）可加购 1 年碎屏保（199 元起）或 2 年延保服务。"
            "碎屏保生效后享有 1 次免费原厂屏幕更换服务，不收取额外人工费。"
        ),
        "effective_from": date(2026, 2, 1),
        "expires_at": date(2027, 2, 1),
        "is_active": True,
    },
    {
        "policy_code": "POL-04",
        "title": "门店常规以旧换新现场估价流程",
        "content": (
            "门店常年支持手机以旧换新，携带旧机到店由店员现场检测成色与电池健康度并实时报价，"
            "抵扣款可直接冲抵新机尾款，且支持在 6000 元以内机型上叠加使用数码国补。"
        ),
        "effective_from": date(2026, 3, 1),
        "expires_at": None,
        "is_active": True,
    },
    {
        "policy_code": "POL-05",
        "title": "2026双十一以旧换新限时加补方案",
        "content": (
            "双十一活动期间（2026-10-20 至 2026-11-15），旧机回收满 1500 元额外加补 300 元门店红包，"
            "仅限活动期内下单核销，逾期自动失效。"
        ),
        "effective_from": date(2026, 10, 20),
        "expires_at": date(2026, 11, 15),
        "is_active": True,
    },
    {
        "policy_code": "POL-06",
        "title": "2026开学季学生购机赠耳机活动",
        "content": (
            "2026 年 8 月 20 日至 9 月 30 日期间，凭高校录取通知书或学生证购机满 3000 元"
            "赠送无线蓝牙耳机一副，活动截止后不再补发。"
        ),
        "effective_from": date(2026, 8, 20),
        "expires_at": date(2026, 9, 30),
        "is_active": True,
    },
]


def seed_initial_data(session: Session) -> tuple[int, int]:
    """Seed products and policies idempotently when tables are empty.

    Returns (inserted_products_count, inserted_policies_count).
    """
    inserted_products = 0
    inserted_policies = 0

    existing_products = session.scalar(select(func.count()).select_from(Product)) or 0
    if existing_products == 0:
        for item in SEED_PRODUCTS:
            session.add(Product(**item))
            inserted_products += 1

    existing_policies = session.scalar(select(func.count()).select_from(Policy)) or 0
    if existing_policies == 0:
        for item in SEED_POLICIES:
            session.add(Policy(**item))
            inserted_policies += 1

    if inserted_products or inserted_policies:
        session.flush()
    return inserted_products, inserted_policies
