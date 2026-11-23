"""只读营收聚合：到账订单与按包实付成本分开核对。"""
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import httpx

from sqlalchemy import func, select

from .db import RechargeOrder, User, Wallet, WalletEntry

CHINA = timezone(timedelta(hours=8))
ZERO = Decimal(0)


def point(value) -> Decimal:
    if type(value) not in (int, float, Decimal):
        raise ValueError("积分数据类型无效")
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("积分数据无效") from None
    if not result.is_finite() or result < 0 or result > Decimal('1000000000000'):
        raise ValueError("积分超出有效范围")
    return result


def cents(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def pool_snapshot(payload: dict) -> dict:
    packages = []
    total = consumed = remaining = reserved = available = ZERO
    known_cost = ZERO
    purchase = missing = 0
    for item in payload['items']:
        state = item.get('status')
        if state not in {'pending', 'active', 'exhausted', 'expired'}:
            raise ValueError("未知积分包状态")
        if state == 'pending':
            continue
        initial, left, held, usable = (point(item.get(key)) for key in
                                      ('total_points', 'remaining_points', 'reserved_points', 'available_points'))
        if initial <= 0 or left > initial or held > left or usable > left - held:
            raise ValueError("积分包额度不一致")
        price = item.get('total_price')
        free = str(item.get('code', '')).startswith('points_free_')
        if price is None and free:
            price = 0
        if price is not None and (type(price) is not int or price < 0):
            raise ValueError("积分包实付金额无效")
        used = initial - left
        cost = Decimal(price) * used / initial if price is not None else None
        if price is None:
            missing += 1
        else:
            purchase += price
            known_cost += cost
        total += initial
        consumed += used
        remaining += left
        reserved += held
        available += usable
        packages.append({'name': str(item.get('name') or item.get('code') or '积分包'), 'status': state,
                         'total_points': float(initial), 'remaining_points': float(left),
                         'consumed_points': float(used), 'reserved_points': float(held),
                         'available_points': float(usable), 'purchase_cents': price,
                         'consumed_cost_cents': cents(cost) if cost is not None else None,
                         'purchased_at': item.get('purchased_at'), 'expires_at': item.get('expires_at')})
    return {'available': True, 'mock': bool(payload.get('mock')), 'initial_points': float(total),
            'consumed_points': float(consumed), 'remaining_points': float(remaining),
            'reserved_points': float(reserved), 'available_points': float(available),
            'purchase_cents': purchase if not missing else None,
            'consumed_cost_cents': cents(known_cost) if not missing else None,
            'known_consumed_cost_cents': cents(known_cost), 'missing_price_count': missing,
            'packages': packages}


def sum_value(session, expression, *filters) -> int:
    return int(session.scalar(select(func.coalesce(func.sum(expression), 0)).where(*filters)) or 0)


def local_day(value: datetime) -> date:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(CHINA).date()


def iso_time(value: datetime) -> str:
    # SQLite 会返回无时区时间；统一按存储的 UTC 解释，避免浏览器当成本地时间。
    return (value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)).isoformat()


def report(session, upstream, start: date | None, end: date | None, offset: int, limit: int, query: str) -> dict:
    today = datetime.now(CHINA).date()
    end = end or today
    start = start or end - timedelta(days=6)
    if start > end or (end - start).days > 365:
        raise ValueError("请选择首尾顺序正确且不超过 366 天的日期范围")
    lower = datetime.combine(start, time.min, CHINA).astimezone(timezone.utc)
    upper = datetime.combine(end + timedelta(days=1), time.min, CHINA).astimezone(timezone.utc)
    trend_start = min(start, end - timedelta(days=6))
    trend_lower = datetime.combine(trend_start, time.min, CHINA).astimezone(timezone.utc)
    paid_at = func.coalesce(RechargeOrder.reviewed_at, RechargeOrder.created_at)
    confirmed = RechargeOrder.status == 'confirmed'
    totals = {'recharge_cents': sum_value(session, RechargeOrder.amount_cents, confirmed),
              'recharge_points': sum_value(session, RechargeOrder.points, confirmed),
              'gift_points': sum_value(session, WalletEntry.available_delta, WalletEntry.kind == 'gift'),
              'user_consumed_points': sum_value(session, -WalletEntry.available_delta - WalletEntry.reserved_delta,
                                               WalletEntry.kind == 'settle'),
              'wallet_available': sum_value(session, Wallet.available),
              'wallet_reserved': sum_value(session, Wallet.reserved),
              'order_count': session.scalar(select(func.count()).select_from(RechargeOrder).where(confirmed))}
    try:
        pool = pool_snapshot(upstream.point_packages())
    except (RuntimeError, ValueError, KeyError, TypeError, httpx.HTTPError):
        pool = {'available': False, 'error': '优云积分包暂时不可用，成本与收益待核对。', 'packages': []}
    cost, purchase = pool.get('consumed_cost_cents'), pool.get('purchase_cents')
    totals['profit_cents'] = totals['recharge_cents'] - cost if cost is not None else None
    totals['cash_net_cents'] = totals['recharge_cents'] - purchase if purchase is not None else None
    filters = [confirmed, paid_at >= lower, paid_at < upper]
    if query.strip():
        needle = '%' + query.strip().replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'
        filters.append(User.name.ilike(needle, escape='!') | User.email.ilike(needle, escape='!') |
                       RechargeOrder.id.ilike(needle, escape='!'))
    detail_base = select(RechargeOrder, User.name, User.email).join(User, RechargeOrder.user_id == User.id).where(*filters)
    period_row = session.execute(select(func.count(), func.coalesce(func.sum(RechargeOrder.amount_cents), 0),
                                        func.coalesce(func.sum(RechargeOrder.points), 0)).select_from(RechargeOrder)
                                 .join(User, RechargeOrder.user_id == User.id).where(*filters)).one()
    details = session.execute(detail_base.order_by(paid_at.desc(), RechargeOrder.id).offset(offset).limit(limit)).all()
    items = [{'id': order.id, 'user_name': name, 'user_email': email, 'amount_cents': order.amount_cents,
              'points': order.points, 'method': order.method,
              'paid_at': iso_time(order.reviewed_at or order.created_at)} for order, name, email in details]
    days = {trend_start + timedelta(days=i): {'date': (trend_start + timedelta(days=i)).isoformat(),
                                            'recharge_cents': 0, 'order_count': 0}
            for i in range((end-trend_start).days+1)}
    # 趋势只统计到账收入，不用当前积分包余额倒推出历史每日云端成本。
    for paid_time, amount in session.execute(select(paid_at, RechargeOrder.amount_cents)
                                             .where(confirmed, paid_at >= trend_lower, paid_at < upper)):
        day = local_day(paid_time)
        if day in days:
            days[day]['recharge_cents'] += amount
            days[day]['order_count'] += 1
    return {'as_of': datetime.now(timezone.utc).isoformat(), 'totals': totals, 'pool': pool,
            'period': {'start_date': start.isoformat(), 'end_date': end.isoformat(), 'order_count': period_row[0],
                       'recharge_cents': period_row[1], 'recharge_points': period_row[2]},
            'trend': {'start_date': trend_start.isoformat(), 'end_date': end.isoformat(), 'items': list(days.values())},
            'details': {'total': period_row[0], 'items': items, 'offset': offset, 'limit': limit}}
