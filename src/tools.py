"""Tool functions — the only real Python logic. Everything else is markdown."""

from __future__ import annotations

import datetime as _dt
from typing import Optional

from src.db import get_db


# ── user helper ─────────────────────────────────────────────────────────

async def _ensure_user(db, telegram_id: int) -> dict:
    row = await db.execute_fetchall(
        "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
    )
    if row:
        return dict(row[0])
    await db.execute("INSERT INTO users (telegram_id) VALUES (?)", (telegram_id,))
    await db.commit()
    row = await db.execute_fetchall(
        "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
    )
    return dict(row[0])


# NOTE: All tools use `async with get_db() as db:` to get a fresh connection each call.


# ── inventory tools ─────────────────────────────────────────────────────

async def add_item(telegram_id: int, name: str, quantity: float = 1,
                   location: str = None, category: str = None,
                   unit: str = "pcs", expiry_date: str = None,
                   price: float = None) -> dict:
    async with get_db() as db:
        user = await _ensure_user(db, telegram_id)
        n, loc = name.lower(), (location or "").lower() or None

        rows = await db.execute_fetchall(
            "SELECT * FROM items WHERE user_id=? AND name=? AND (location=? OR (location IS NULL AND ? IS NULL))",
            (user["id"], n, loc, loc),
        )
        if rows:
            old = dict(rows[0])
            new_qty = old["quantity"] + quantity
            await db.execute("UPDATE items SET quantity=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                             (new_qty, old["id"]))
            await db.execute("INSERT INTO item_history (item_id, action, quantity_change, reason) VALUES (?,?,?,?)",
                             (old["id"], "update", quantity, "added more"))
            await db.commit()
            return {"action": "updated", "item": n, "old_quantity": old["quantity"],
                    "new_quantity": new_qty, "location": loc}

        cat = (category or "").lower() or None
        await db.execute(
            "INSERT INTO items (user_id,name,category,location,quantity,unit,expiry_date,price_paid) VALUES (?,?,?,?,?,?,?,?)",
            (user["id"], n, cat, loc, quantity, unit, expiry_date, price),
        )
        item_id = (await db.execute_fetchall("SELECT last_insert_rowid()"))[0][0]
        await db.execute("INSERT INTO item_history (item_id, action, quantity_change) VALUES (?,?,?)",
                         (item_id, "add", quantity))
        await db.commit()
        return {"action": "added", "item": n, "quantity": quantity, "location": loc}


async def update_quantity(telegram_id: int, name: str, quantity: float,
                          location: str = None) -> dict:
    async with get_db() as db:
        user = await _ensure_user(db, telegram_id)
        n = name.lower()
        rows = await db.execute_fetchall(
            "SELECT * FROM items WHERE user_id=? AND name=?", (user["id"], n))
        if not rows:
            return {"error": f"Item '{name}' not found"}
        old = dict(rows[0])
        await db.execute("UPDATE items SET quantity=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                         (quantity, old["id"]))
        await db.execute("INSERT INTO item_history (item_id,action,quantity_change) VALUES (?,?,?)",
                         (old["id"], "update", quantity - old["quantity"]))
        await db.commit()
        return {"action": "updated", "item": n, "old_quantity": old["quantity"],
                "new_quantity": quantity, "location": old["location"]}


async def delete_item(telegram_id: int, name: str, location: str = None) -> dict:
    async with get_db() as db:
        user = await _ensure_user(db, telegram_id)
        n = name.lower()
        rows = await db.execute_fetchall(
            "SELECT * FROM items WHERE user_id=? AND name=?", (user["id"], n))
        if not rows:
            return {"error": f"Item '{name}' not found"}
        await db.execute("DELETE FROM items WHERE id=?", (rows[0]["id"],))
        await db.commit()
        return {"action": "deleted", "item": n}


async def query_items(telegram_id: int, name: str = None,
                      location: str = None, category: str = None) -> list:
    async with get_db() as db:
        user = await _ensure_user(db, telegram_id)
        sql = "SELECT * FROM items WHERE user_id=?"
        params = [user["id"]]
        if name:
            sql += " AND name LIKE ?"
            params.append(f"%{name.lower()}%")
        if location:
            sql += " AND location=?"
            params.append(location.lower())
        if category:
            sql += " AND category=?"
            params.append(category.lower())
        sql += " ORDER BY location, name"
        rows = await db.execute_fetchall(sql, params)
        return [dict(r) for r in rows]


async def get_low_stock(telegram_id: int) -> list:
    async with get_db() as db:
        user = await _ensure_user(db, telegram_id)
        rows = await db.execute_fetchall(
            "SELECT * FROM items WHERE user_id=? AND quantity <= ?",
            (user["id"], user["low_stock_threshold"]),
        )
        return [dict(r) for r in rows]


async def get_expiring(telegram_id: int, days: int = 3) -> list:
    async with get_db() as db:
        user = await _ensure_user(db, telegram_id)
        cutoff = (_dt.date.today() + _dt.timedelta(days=days)).isoformat()
        rows = await db.execute_fetchall(
            "SELECT * FROM items WHERE user_id=? AND expiry_date IS NOT NULL AND expiry_date <= ?",
            (user["id"], cutoff),
        )
        return [dict(r) for r in rows]


# ── budget tools ────────────────────────────────────────────────────────

async def get_budget(telegram_id: int) -> dict:
    async with get_db() as db:
        user = await _ensure_user(db, telegram_id)
        today = _dt.date.today()
        start = (today - _dt.timedelta(days=today.weekday())).isoformat()
        rows = await db.execute_fetchall(
            "SELECT COALESCE(SUM(price_paid),0) as spent FROM items WHERE user_id=? AND price_paid IS NOT NULL AND created_at >= ?",
            (user["id"], start),
        )
        spent = rows[0]["spent"] if rows else 0
        return {"weekly_budget": user["weekly_budget"], "currency": user["currency"],
                "spent_this_week": spent, "remaining": round(user["weekly_budget"] - spent, 2)}


async def set_budget(telegram_id: int, amount: float) -> dict:
    async with get_db() as db:
        user = await _ensure_user(db, telegram_id)
        await db.execute("UPDATE users SET weekly_budget=? WHERE id=?", (amount, user["id"]))
        await db.commit()
        return {"weekly_budget": amount, "currency": user["currency"]}


async def get_spending(telegram_id: int, month: int = None, year: int = None) -> dict:
    async with get_db() as db:
        user = await _ensure_user(db, telegram_id)
        now = _dt.date.today()
        m, y = month or now.month, year or now.year
        rows = await db.execute_fetchall(
            "SELECT category, SUM(price_paid) as total FROM items WHERE user_id=? AND price_paid IS NOT NULL AND strftime('%%m',created_at)=? AND strftime('%%Y',created_at)=? GROUP BY category",
            (user["id"], f"{m:02d}", str(y)),
        )
        by_cat = {(r["category"] or "uncategorized"): round(r["total"], 2) for r in rows}
        return {"month": m, "year": y, "total": round(sum(by_cat.values()), 2),
                "by_category": by_cat, "currency": user["currency"]}


async def check_affordability(telegram_id: int, estimated_cost: float) -> dict:
    b = await get_budget(telegram_id)
    ok = b["remaining"] >= estimated_cost
    return {"can_afford": ok, "remaining_before": b["remaining"],
            "estimated_cost": estimated_cost,
            "remaining_after": round(b["remaining"] - estimated_cost, 2) if ok else None}


# ── analytics tools ─────────────────────────────────────────────────────

async def get_consumption_rate(telegram_id: int, item_name: str) -> dict:
    async with get_db() as db:
        user = await _ensure_user(db, telegram_id)
        items = await db.execute_fetchall(
            "SELECT * FROM items WHERE user_id=? AND name=?", (user["id"], item_name.lower()))
        if not items:
            return {"error": f"Item '{item_name}' not found"}
        item = dict(items[0])
        hist = await db.execute_fetchall(
            "SELECT * FROM item_history WHERE item_id=? ORDER BY timestamp", (item["id"],))
        if len(hist) < 2:
            return {"item": item_name, "rate": None, "message": "Not enough data"}
        consumed = sum(abs(h["quantity_change"]) for h in hist if h["quantity_change"] < 0)
        weeks = max(((_dt.datetime.fromisoformat(hist[-1]["timestamp"]) -
                      _dt.datetime.fromisoformat(hist[0]["timestamp"])).days / 7), 1)
        rate = round(consumed / weeks, 2)
        return {"item": item_name, "weekly_rate": rate, "unit": item["unit"],
                "current_stock": item["quantity"],
                "days_remaining": round(item["quantity"] / (rate / 7), 1) if rate > 0 else None}


async def get_spending_trends(telegram_id: int, months: int = 3) -> dict:
    async with get_db() as db:
        user = await _ensure_user(db, telegram_id)
        today = _dt.date.today()
        results = []
        for i in range(months):
            m = today.month - i
            y = today.year
            if m <= 0:
                m += 12
                y -= 1
            rows = await db.execute_fetchall(
                "SELECT COALESCE(SUM(price_paid),0) as total FROM items WHERE user_id=? AND price_paid IS NOT NULL AND strftime('%%m',created_at)=? AND strftime('%%Y',created_at)=?",
                (user["id"], f"{m:02d}", str(y)))
            results.append({"month": m, "year": y, "total": round(rows[0]["total"], 2)})
        return {"trends": results, "currency": user["currency"]}


async def get_waste_patterns(telegram_id: int) -> dict:
    async with get_db() as db:
        user = await _ensure_user(db, telegram_id)
        today = _dt.date.today().isoformat()
        rows = await db.execute_fetchall(
            "SELECT * FROM items WHERE user_id=? AND expiry_date IS NOT NULL AND expiry_date < ? AND quantity > 0",
            (user["id"], today))
        return {"expired_items": [dict(r) for r in rows], "total_waste_count": len(rows)}


async def get_category_breakdown(telegram_id: int) -> dict:
    async with get_db() as db:
        user = await _ensure_user(db, telegram_id)
        rows = await db.execute_fetchall(
            "SELECT COALESCE(category,'uncategorized') as cat, COUNT(*) as cnt, COALESCE(SUM(price_paid),0) as val FROM items WHERE user_id=? GROUP BY category",
            (user["id"],))
        return {"categories": {r["cat"]: {"count": r["cnt"], "total_value": round(r["val"], 2)} for r in rows}}


# ── notification tools ──────────────────────────────────────────────────

_send_fn = None

def set_send_fn(fn):
    global _send_fn
    _send_fn = fn

async def send_message(telegram_id: int, text: str) -> dict:
    if _send_fn:
        await _send_fn(chat_id=telegram_id, text=text)
        return {"sent": True}
    return {"sent": False, "reason": "bot not connected"}

async def log_event(telegram_id: int, event: str, details: str = "") -> dict:
    return {"logged": True, "event": event}


# ── tool registry (name -> function) ───────────────────────────────────

TOOLS = {
    "add_item": add_item,
    "update_quantity": update_quantity,
    "delete_item": delete_item,
    "query_items": query_items,
    "get_low_stock": get_low_stock,
    "get_expiring": get_expiring,
    "get_budget": get_budget,
    "set_budget": set_budget,
    "get_spending": get_spending,
    "check_affordability": check_affordability,
    "get_consumption_rate": get_consumption_rate,
    "get_spending_trends": get_spending_trends,
    "get_waste_patterns": get_waste_patterns,
    "get_category_breakdown": get_category_breakdown,
    "send_message": send_message,
    "log_event": log_event,
}
