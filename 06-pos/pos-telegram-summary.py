#!/usr/bin/env python3
"""OrbitPi POS — Automated Daily (22:05 ICT) & Monthly (1st 08:00 ICT) Telegram Summary.

Reads credentials from /srv/orbit-pi/06-pos-family/.env (no hardcoded secrets).
Uses Python stdlib only with timeouts, pagination (no 1,000-row cap), and Bangkok UTC+7 boundaries.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BKK = timezone(timedelta(hours=7))
DEFAULT_ENV_FILE = "/srv/orbit-pi/06-pos-family/.env"
NON_REVENUE_CATEGORY = "เติมเงินทอนเข้าเก๊ะ"

THAI_MONTHS = [
    "",
    "มกราคม",
    "กุมภาพันธ์",
    "มีนาคม",
    "เมษายน",
    "พฤษภาคม",
    "มิถุนายน",
    "กรกฎาคม",
    "สิงหาคม",
    "กันยายน",
    "ตุลาคม",
    "พฤศจิกายน",
    "ธันวาคม",
]


def load_env_file(path: str) -> None:
    env_path = Path(path)
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def fmt_baht(val: float) -> str:
    return f"{val:,.2f}"


def supabase_get(url_base: str, api_key: str, query_path: str):
    req = urllib.request.Request(
        f"{url_base.rstrip('/')}/rest/v1/{query_path}",
        headers={
            "apikey": api_key,
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_transactions_range(url_base: str, api_key: str, start_iso: str, end_iso: str):
    rows = []
    page_size = 1000
    offset = 0
    start_q = urllib.parse.quote(start_iso, safe="")
    end_q = urllib.parse.quote(end_iso, safe="")

    while True:
        path = (
            f"transactions?select=type,payment_method,amount,category,created_at"
            f"&created_at=gte.{start_q}&created_at=lt.{end_q}"
            f"&order=created_at.asc&limit={page_size}&offset={offset}"
        )
        batch = supabase_get(url_base, api_key, path)
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < page_size:
            break
        offset += page_size
    return rows


def fetch_shop_name(url_base: str, api_key: str) -> str:
    try:
        rows = supabase_get(url_base, api_key, "shop_settings?select=shop_name&id=eq.1")
        if rows and rows[0].get("shop_name"):
            return str(rows[0]["shop_name"])
    except Exception:
        pass
    return "ร้านค้าครอบครัวมีเดช"


def summarize_rows(rows):
    total_income = 0.0
    qr_income = 0.0
    cash_income = 0.0
    total_expense = 0.0
    bill_count = 0
    bank_tx_count = 0

    for r in rows:
        tx_type = r.get("type")
        amt = float(r.get("amount") or 0)
        cat = r.get("category") or ""
        pm = r.get("payment_method") or ""

        if tx_type == "income":
            if cat == NON_REVENUE_CATEGORY:
                continue
            total_income += amt
            bill_count += 1
            if pm == "cash":
                cash_income += amt
            else:
                qr_income += amt
                bank_tx_count += 1
        elif tx_type == "expense":
            total_expense += amt

    return {
        "total_income": round(total_income, 2),
        "qr_income": round(qr_income, 2),
        "cash_income": round(cash_income, 2),
        "total_expense": round(total_expense, 2),
        "net_profit": round(total_income - total_expense, 2),
        "bill_count": bill_count,
        "bank_tx_count": bank_tx_count,
    }


def build_daily_message(url_base: str, api_key: str, now_bkk: datetime) -> str:
    shop_name = fetch_shop_name(url_base, api_key)
    start_day = now_bkk.replace(hour=0, minute=0, second=0, microsecond=0)
    end_day = start_day + timedelta(days=1)

    rows = fetch_transactions_range(url_base, api_key, start_day.isoformat(), end_day.isoformat())
    s = summarize_rows(rows)

    buddhist_year = now_bkk.year + 543
    date_label = f"{now_bkk.day} {THAI_MONTHS[now_bkk.month]} {buddhist_year}"
    time_label = now_bkk.strftime("%H:%M")
    profit_sign = "+" if s["net_profit"] >= 0 else ""

    lines = [
        f"🏪 สรุปยอดปิดร้านประจำวันอัตโนมัติ ({shop_name})",
        f"📅 วันที่: {date_label} (เวลา {time_label} น.)",
        "━━━━━━━━━━━━━━━━━━━━━",
        f"💰 ยอดขายรวมวันนี้: +{fmt_baht(s['total_income'])} บาท",
        f"   📱 สแกน QR/โอน: {fmt_baht(s['qr_income'])} บาท",
        f"   💵 เงินสด: {fmt_baht(s['cash_income'])} บาท",
        f"🧾 จำนวนบิลทั้งหมด: {s['bill_count']:,} บิล",
        f"📉 รายจ่ายรวมวันนี้: -{fmt_baht(s['total_expense'])} บาท",
        "━━━━━━━━━━━━━━━━━━━━━",
        f"🟢 กำไรสุทธิวันนี้: {profit_sign}{fmt_baht(s['net_profit'])} บาท",
        "━━━━━━━━━━━━━━━━━━━━━",
        "✨ ระบบสรุปอัตโนมัติประจำวัน (22:05 น.) เรียบร้อยครับ",
    ]
    return "\n".join(lines)


def build_monthly_message(url_base: str, api_key: str, now_bkk: datetime) -> str:
    shop_name = fetch_shop_name(url_base, api_key)
    # Summarize the previous completed calendar month
    first_of_this_month = now_bkk.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    last_day_prev_month = first_of_this_month - timedelta(days=1)
    first_of_prev_month = last_day_prev_month.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    month_rows = fetch_transactions_range(
        url_base, api_key, first_of_prev_month.isoformat(), first_of_this_month.isoformat()
    )
    m = summarize_rows(month_rows)

    # Also compute Year-to-Date (for the year of the summarized month) for tax quota tracking
    ytd_start = first_of_prev_month.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    ytd_rows = fetch_transactions_range(
        url_base, api_key, ytd_start.isoformat(), first_of_this_month.isoformat()
    )
    y = summarize_rows(ytd_rows)

    buddhist_year = first_of_prev_month.year + 543
    month_label = f"{THAI_MONTHS[first_of_prev_month.month]} {buddhist_year}"
    profit_sign = "+" if m["net_profit"] >= 0 else ""
    rem_tax_free = max(0.0, 525000.0 - y["total_income"])
    rem_vat = max(0.0, 1800000.0 - y["total_income"])

    lines = [
        f"📊 สรุปยอดประจำเดือนอัตโนมัติ ({shop_name})",
        f"🗓️ ประจำเดือน: {month_label}",
        "━━━━━━━━━━━━━━━━━━━━━",
        f"💰 ยอดขายรวมทั้งเดือน: +{fmt_baht(m['total_income'])} บาท",
        f"   📱 สแกน QR/โอน: {fmt_baht(m['qr_income'])} บาท",
        f"   💵 เงินสด: {fmt_baht(m['cash_income'])} บาท",
        f"🧾 จำนวนบิลทั้งหมด: {m['bill_count']:,} บิล",
        f"📉 รายจ่ายรวมทั้งเดือน: -{fmt_baht(m['total_expense'])} บาท",
        f"🟢 กำไรสุทธิประจำเดือน: {profit_sign}{fmt_baht(m['net_profit'])} บาท",
        "━━━━━━━━━━━━━━━━━━━━━",
        f"⚖️ สถานะภาษีสะสมปี {buddhist_year}:",
        f"   • ยอดขายสะสมทั้งปี: {fmt_baht(y['total_income'])} บาท",
        f"   • โควต้าปลอดภาษี (525K) เหลือ: {fmt_baht(rem_tax_free)} บาท",
        f"   • เพดาน VAT (1.8M) เหลือ: {fmt_baht(rem_vat)} บาท",
        f"   • บิลโอนสะสม (e-Payment): {y['bank_tx_count']:,} รายการ",
        "━━━━━━━━━━━━━━━━━━━━━",
        "✨ ระบบสรุปรายเดือนอัตโนมัติ (วันที่ 1 เวลา 08:00 น.)",
    ]
    return "\n".join(lines)


def send_telegram(bot_token: str, chat_id: str, text: str) -> None:
    payload = json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{bot_token}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = json.loads(resp.read().decode("utf-8"))
        if not body.get("ok"):
            raise RuntimeError(f"Telegram API error: {body}")


def main() -> int:
    parser = argparse.ArgumentParser(description="OrbitPi POS Telegram Summary")
    parser.add_argument("mode", choices=["daily", "monthly"], help="Summary period")
    parser.add_argument("--env-file", default=os.getenv("POS_ENV_FILE", DEFAULT_ENV_FILE))
    parser.add_argument("--dry-run", action="store_true", help="Print message without sending to Telegram")
    args = parser.parse_args()

    load_env_file(args.env_file)

    url_base = os.getenv("NEXT_PUBLIC_SUPABASE_URL") or os.getenv("SUPABASE_URL") or ""
    api_key = os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY") or os.getenv("SUPABASE_ANON_KEY") or ""
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN") or ""
    chat_id = os.getenv("TELEGRAM_CHAT_ID") or ""

    if not url_base or not api_key:
        print("[ERROR] Missing Supabase URL or API key", file=sys.stderr)
        return 1

    now_bkk = datetime.now(BKK)
    text = (
        build_daily_message(url_base, api_key, now_bkk)
        if args.mode == "daily"
        else build_monthly_message(url_base, api_key, now_bkk)
    )

    if args.dry_run:
        print(text)
        return 0

    if not bot_token or not chat_id:
        print("[ERROR] Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID", file=sys.stderr)
        return 1

    send_telegram(bot_token, chat_id, text)
    print(f"[OK] Sent POS {args.mode} summary to Telegram at {now_bkk.isoformat()}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (urllib.error.URLError, Exception) as exc:
        print(f"[ERROR] POS summary failed: {exc}", file=sys.stderr)
        sys.exit(1)
