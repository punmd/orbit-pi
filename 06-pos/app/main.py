"""OrbitPi Self-Hosted POS — FastAPI + SQLite (WAL) + Safe Online Backup."""
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

DB_PATH = Path(os.getenv("POS_DB_PATH", "./data/pos.sqlite"))
BACKUP_DIR = Path(os.getenv("POS_BACKUP_DIR", "./backups"))
BACKUP_KEY = os.getenv("POS_BACKUP_KEY", "changeme")
SHOP_NAME = os.getenv("SHOP_NAME", "OrbitPi Mini-Mart")
PROMPTPAY_ID = os.getenv("PROMPTPAY_ID", "")

app = FastAPI(title="OrbitPi POS", version="1.0.0")


def get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sku TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                price REAL NOT NULL,
                stock INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                payment_method TEXT NOT NULL,
                total REAL NOT NULL,
                received REAL NOT NULL,
                change_amount REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                product_name TEXT NOT NULL,
                qty INTEGER NOT NULL,
                unit_price REAL NOT NULL,
                FOREIGN KEY(order_id) REFERENCES orders(id)
            );
            """
        )
        # Seed sample items if empty
        count = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        if count == 0:
            conn.executemany(
                "INSERT INTO products (sku, name, price, stock) VALUES (?, ?, ?, ?)",
                [
                    ("DRK-001", "Iced Americano", 55.0, 100),
                    ("DRK-002", "Thai Milk Tea", 50.0, 100),
                    ("SNK-001", "Croissant Butter", 65.0, 40),
                    ("WTR-001", "Mineral Water 600ml", 15.0, 200),
                ],
            )


@app.on_event("startup")
def on_startup():
    init_db()


class ProductIn(BaseModel):
    sku: str
    name: str
    price: float = Field(gt=0)
    stock: int = Field(ge=0, default=0)


class CartItem(BaseModel):
    product_id: int
    qty: int = Field(gt=0)


class OrderIn(BaseModel):
    items: List[CartItem]
    payment_method: str = "CASH"  # CASH | PROMPTPAY
    received: float = 0.0


@app.get("/", response_class=HTMLResponse)
def index():
    return (Path(__file__).parent / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/health")
def health():
    return {"status": "ok", "shop_name": SHOP_NAME}


@app.get("/api/config")
def get_config():
    return {"shop_name": SHOP_NAME, "promptpay_id": PROMPTPAY_ID}


@app.get("/api/products")
def list_products():
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM products ORDER BY id ASC").fetchall()
    return [dict(r) for r in rows]


@app.post("/api/products")
def create_product(prod: ProductIn):
    try:
        with get_conn() as conn:
            cur = conn.execute(
                "INSERT INTO products (sku, name, price, stock) VALUES (?, ?, ?, ?)",
                (prod.sku.strip(), prod.name.strip(), prod.price, prod.stock),
            )
            return {"id": cur.lastrowid, **prod.model_dump()}
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="SKU already exists") from exc


@app.post("/api/orders")
def create_order(order: OrderIn):
    if not order.items:
        raise HTTPException(status_code=400, detail="Cart is empty")

    with get_conn() as conn:
        total = 0.0
        resolved = []
        for item in order.items:
            row = conn.execute("SELECT * FROM products WHERE id = ?", (item.product_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail=f"Product {item.product_id} not found")
            if row["stock"] < item.qty:
                raise HTTPException(status_code=400, detail=f"Insufficient stock for {row['name']}")
            total += row["price"] * item.qty
            resolved.append((row, item.qty))

        received = total if order.payment_method == "PROMPTPAY" else order.received
        if received < total:
            raise HTTPException(status_code=400, detail="Received amount is less than total")
        change = round(received - total, 2)
        now_iso = datetime.now().isoformat(timespec="seconds")

        cur = conn.execute(
            "INSERT INTO orders (created_at, payment_method, total, received, change_amount) VALUES (?, ?, ?, ?, ?)",
            (now_iso, order.payment_method, round(total, 2), round(received, 2), change),
        )
        order_id = cur.lastrowid
        for row, qty in resolved:
            conn.execute(
                "INSERT INTO order_items (order_id, product_id, product_name, qty, unit_price) VALUES (?, ?, ?, ?, ?)",
                (order_id, row["id"], row["name"], qty, row["price"]),
            )
            conn.execute("UPDATE products SET stock = stock - ? WHERE id = ?", (qty, row["id"]))

        return {
            "order_id": order_id,
            "created_at": now_iso,
            "payment_method": order.payment_method,
            "total": round(total, 2),
            "received": round(received, 2),
            "change": change,
        }


@app.get("/api/summary/today")
def summary_today():
    today_prefix = datetime.now().strftime("%Y-%m-%d")
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS orders_count, COALESCE(SUM(total), 0) AS revenue FROM orders WHERE created_at LIKE ?",
            (f"{today_prefix}%",),
        ).fetchone()
    return {"date": today_prefix, "orders_count": row["orders_count"], "revenue": round(row["revenue"], 2)}


@app.post("/api/backup")
def create_backup(x_api_key: Optional[str] = Header(default=None)):
    if x_api_key != BACKUP_KEY:
        raise HTTPException(status_code=401, detail="Invalid X-API-Key")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dst_path = BACKUP_DIR / f"pos-{stamp}.sqlite"
    with get_conn() as src, sqlite3.connect(dst_path) as dst:
        src.backup(dst)
    size_kb = round(dst_path.stat().st_size / 1024, 2)
    return {"ok": True, "backup_file": dst_path.name, "size_kb": size_kb}
