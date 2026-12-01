from __future__ import annotations
import re
import sqlite3
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional
from database import db_read, db_transaction
from models import (
    CardPayment, CarriageType, Cashier, CashPayment, CloseShiftRequest, Passenger, Payment,
    PaymentMethod, PaymentType, Refund, RefundConfirmRequest, Seat, SeatStatus, StationDuty,
    Ticket, TicketSellRequest, TicketStatus, round_money,
)

DT_FMT = "%Y-%m-%d %H:%M:%S"
LOCK_TIMEOUT_MINUTES = 15

class ServiceError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail

def calc_vat(amount: Decimal) -> Decimal: return round_money(amount * Decimal("20") / Decimal("120"))
def fmt_dt(dt: datetime) -> str: return dt.replace(microsecond=0).strftime(DT_FMT)
def gen_fiscal(prefix: str, now: datetime) -> str: return f"FN-{prefix}-{now.strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"

def parse_dt(value: str) -> datetime:
    cleaned = value.strip().replace("T", " ")
    for fmt in (DT_FMT, "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try: return datetime.strptime(cleaned, fmt)
        except ValueError: continue
    raise ServiceError(400, f"Некоректний формат часу: {value}")

def normalize_card_mask(raw: Optional[str]) -> str:
    if not raw: return "**** **** **** 4242"
    digits = re.sub(r"\D", "", raw)
    if len(digits) < 4: raise ServiceError(400, "Введіть щонайменше останні 4 цифри картки")
    return f"**** **** **** {digits[-4:]}"

def get_offset(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT value FROM system_state WHERE key='time_offset_seconds'").fetchone()
    return int(row["value"]) if row else 0

def server_now(conn: sqlite3.Connection) -> datetime:
    return (datetime.now() + timedelta(seconds=get_offset(conn))).replace(microsecond=0)

def release_expired_locks(conn: sqlite3.Connection, now: datetime) -> int:
    return conn.execute("UPDATE seats SET status='FREE', locked_until=NULL, locked_by_employee_id=NULL, locked_by_terminal_id=NULL WHERE status='LOCKED' AND (locked_until IS NULL OR locked_until <= ?)", (fmt_dt(now),)).rowcount

def load_cashier(conn: sqlite3.Connection, cashier_id: int) -> Cashier:
    row = conn.execute("SELECT * FROM employees WHERE employee_id=? AND role='CASHIER' AND active=1", (cashier_id,)).fetchone()
    if not row: raise ServiceError(404, "Активного касира не знайдено")
    return Cashier(row["employee_id"], row["full_name"], row["terminal_id"] or "TERM-01", True)

def row_to_seat(row: sqlite3.Row) -> Seat:
    return Seat(row["seat_id"], row["carriage_number"], CarriageType(row["carriage_type"]), row["seat_number"], round_money(row["base_price"]), SeatStatus(row["status"]), parse_dt(row["locked_until"]) if row["locked_until"] else None)

def get_server_time_info(db_path: Path | None = None) -> dict[str, Any]:
    with db_read(db_path) as conn:
        offset = get_offset(conn)
        now = (datetime.now() + timedelta(seconds=offset)).replace(microsecond=0)
        return {"server_time": fmt_dt(now), "offset_seconds": offset, "is_simulated": offset != 0}

def shift_server_time(delta_minutes: int, db_path: Path | None = None) -> dict[str, Any]:
    with db_transaction(db_path) as conn:
        new_offset = get_offset(conn) + int(delta_minutes) * 60
        conn.execute("INSERT OR REPLACE INTO system_state (key, value) VALUES ('time_offset_seconds', ?)", (str(new_offset),))
        now = (datetime.now() + timedelta(seconds=new_offset)).replace(microsecond=0)
        return {"server_time": fmt_dt(now), "offset_seconds": new_offset, "is_simulated": new_offset != 0, "released_locks": release_expired_locks(conn, now)}

def set_server_time(target_time: Optional[str] = None, reset: bool = False, db_path: Path | None = None) -> dict[str, Any]:
    with db_transaction(db_path) as conn:
        real_now = datetime.now().replace(microsecond=0)
        new_offset = 0 if (reset or not target_time) else int((parse_dt(target_time) - real_now).total_seconds())
        conn.execute("INSERT OR REPLACE INTO system_state (key, value) VALUES ('time_offset_seconds', ?)", (str(new_offset),))
        now = (real_now + timedelta(seconds=new_offset)).replace(microsecond=0)
        return {"server_time": fmt_dt(now), "offset_seconds": new_offset, "is_simulated": new_offset != 0, "released_locks": release_expired_locks(conn, now)}

def list_employees(db_path: Path | None = None) -> list[dict[str, Any]]:
    with db_read(db_path) as conn:
        return [{**dict(r), "active": bool(r["active"])} for r in conn.execute("SELECT employee_id, full_name, role, active, terminal_id FROM employees ORDER BY employee_id").fetchall()]

def search_trips(route: Optional[str] = None, travel_date: Optional[str] = None, carriage_type: Optional[str] = None, db_path: Path | None = None) -> dict[str, Any]:
    with db_transaction(db_path) as conn:
        now = server_now(conn); release_expired_locks(conn, now)
        all_trips = conn.execute("SELECT * FROM trips ORDER BY departure_time ASC").fetchall()
        routes = sorted({r["route_name"] for r in all_trips})
        total_free = conn.execute("SELECT COUNT(*) AS c FROM seats WHERE status='FREE'").fetchone()["c"]
        items = []
        for tr in all_trips:
            if route and route != "ALL" and route.lower() not in tr["route_name"].lower(): continue
            if travel_date and tr["departure_time"][:10] != travel_date: continue
            q, params = "SELECT * FROM seats WHERE trip_id=?", [tr["trip_id"]]
            if carriage_type and carriage_type != "ALL": q += " AND carriage_type=?"; params.append(carriage_type)
            srows = conn.execute(q, params).fetchall()
            if carriage_type and carriage_type != "ALL" and not srows: continue
            items.append({**dict(tr), "is_delayed": bool(tr["is_delayed"]), "free_seats": sum(1 for s in srows if s["status"] == "FREE"), "total_seats": len(srows)})
        return {"server_time": fmt_dt(now), "routes": routes, "total_free_seats": total_free, "trips": items}

def get_trip_seats(trip_id: int, carriage_type: Optional[str] = None, db_path: Path | None = None) -> dict[str, Any]:
    with db_transaction(db_path) as conn:
        now = server_now(conn); release_expired_locks(conn, now)
        trip = conn.execute("SELECT * FROM trips WHERE trip_id=?", (trip_id,)).fetchone()
        if not trip: raise ServiceError(404, "Рейс не знайдено")
        q, params = "SELECT * FROM seats WHERE trip_id=?", [trip_id]
        if carriage_type and carriage_type != "ALL": q += " AND carriage_type=?"; params.append(carriage_type)
        carriages: dict[int, dict[str, Any]] = {}
        for r in conn.execute(q + " ORDER BY carriage_number, seat_number", params).fetchall():
            c = carriages.setdefault(r["carriage_number"], {"carriage_number": r["carriage_number"], "carriage_type": r["carriage_type"], "base_price": float(r["base_price"]), "seats": []})
            rem = max(0, int((parse_dt(r["locked_until"]) - now).total_seconds())) if r["status"] == "LOCKED" and r["locked_until"] else 0
            c["seats"].append({**dict(r), "base_price": float(r["base_price"]), "remaining_seconds": rem})
        return {"server_time": fmt_dt(now), "trip": {**dict(trip), "is_delayed": bool(trip["is_delayed"])}, "carriages": list(carriages.values())}

def lock_seat(seat_id: int, cashier_id: int, db_path: Path | None = None) -> dict[str, Any]:
    with db_transaction(db_path) as conn:
        now = server_now(conn); release_expired_locks(conn, now)
        cashier = load_cashier(conn, cashier_id)
        row = conn.execute("SELECT s.*, t.train_number, t.route_name, t.departure_time FROM seats s JOIN trips t ON t.trip_id=s.trip_id WHERE s.seat_id=?", (seat_id,)).fetchone()
        if not row: raise ServiceError(404, "Місце не знайдено")
        if row["status"] == "OCCUPIED": raise ServiceError(409, "Місце вже продане")
        if row["status"] == "LOCKED":
            if row["locked_by_employee_id"] != cashier.get_employee_id(): raise ServiceError(409, "Місце заблоковане іншим оператором")
            rem = max(0, int((parse_dt(row["locked_until"]) - now).total_seconds()))
            return {**dict(row), "base_price": float(row["base_price"]), "remaining_seconds": rem, "server_time": fmt_dt(now)}
        seat = row_to_seat(row)
        if not seat.lock(LOCK_TIMEOUT_MINUTES, now): raise ServiceError(409, "Місце заблоковане іншим оператором")
        until_str = fmt_dt(seat.get_locked_until())
        conn.execute("UPDATE seats SET status='LOCKED', locked_until=?, locked_by_employee_id=?, locked_by_terminal_id=? WHERE seat_id=?", (until_str, cashier.get_employee_id(), cashier.get_terminal_id(), seat_id))
        return {**dict(row), "base_price": float(row["base_price"]), "status": "LOCKED", "locked_until": until_str, "locked_by_employee_id": cashier.get_employee_id(), "locked_by_terminal_id": cashier.get_terminal_id(), "remaining_seconds": LOCK_TIMEOUT_MINUTES * 60, "server_time": fmt_dt(now)}

def unlock_seat(seat_id: int, cashier_id: int, db_path: Path | None = None) -> dict[str, Any]:
    with db_transaction(db_path) as conn:
        now = server_now(conn); release_expired_locks(conn, now)
        cashier = load_cashier(conn, cashier_id)
        row = conn.execute("SELECT * FROM seats WHERE seat_id=?", (seat_id,)).fetchone()
        if not row: raise ServiceError(404, "Місце не знайдено")
        if row["status"] == "LOCKED" and row["locked_by_employee_id"] != cashier.get_employee_id(): raise ServiceError(403, "Блокування належить іншому оператору")
        if row["status"] == "OCCUPIED": raise ServiceError(409, "Місце вже продане")
        conn.execute("UPDATE seats SET status='FREE', locked_until=NULL, locked_by_employee_id=NULL, locked_by_terminal_id=NULL WHERE seat_id=?", (seat_id,))
        return {"seat_id": seat_id, "status": "FREE"}

def sell_ticket(req: TicketSellRequest, db_path: Path | None = None) -> dict[str, Any]:
    with db_transaction(db_path) as conn:
        now, cashier = server_now(conn), load_cashier(conn, req.cashier_id)
        row = conn.execute("SELECT s.*, t.train_number, t.route_name, t.departure_time FROM seats s JOIN trips t ON t.trip_id=s.trip_id WHERE s.seat_id=?", (req.seat_id,)).fetchone()
        if not row: raise ServiceError(404, "Місце не знайдено")
        if row["status"] == "OCCUPIED": raise ServiceError(409, "Місце вже продане")
        if row["status"] == "LOCKED" and (not row["locked_until"] or now >= parse_dt(row["locked_until"])):
            release_expired_locks(conn, now); conn.execute("COMMIT;")
            raise ServiceError(409, "Час блокування минув. Поверніть кошти без пені")
        if row["status"] == "FREE": raise ServiceError(409, "Час блокування минув. Поверніть кошти без пені")
        if row["locked_by_employee_id"] != cashier.get_employee_id(): raise ServiceError(409, "Місце заблоковане іншим оператором")
        seat, price, fiscal = row_to_seat(row), round_money(row["base_price"]), gen_fiscal("S", now)
        cash_in = change = slip_id = card_mask = None
        if req.payment_method == PaymentMethod.CASH.value:
            if req.cash_received is None or round_money(req.cash_received) < price: raise ServiceError(400, "Недостатня сума готівки (часткова оплата заборонена)")
            cash_in = round_money(req.cash_received)
            pay_obj: Payment = CashPayment(0, price, now, fiscal, cash_in, PaymentType.SALE)
            pay_obj.process_payment(); change = pay_obj.get_change_given()
        else:
            card_mask, slip_id = normalize_card_mask(req.card_mask), f"POS-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
            pay_obj = CardPayment(0, price, now, fiscal, slip_id, card_mask, PaymentType.SALE)
        pid = conn.execute("INSERT INTO passengers (full_name, passport_data, contact) VALUES (?, ?, ?)", (req.full_name.strip(), req.passport_data.strip(), req.contact.strip())).lastrowid
        passenger = Passenger(pid, req.full_name, req.passport_data, req.contact)
        seq = conn.execute("SELECT COALESCE(MAX(ticket_id), 0) + 1 AS n FROM tickets").fetchone()["n"]
        code = f"UZ-{row['train_number']}-{seq:04d}"
        try: cashier.sell_ticket(passenger, seat, pay_obj, now, seq, code)
        except ValueError as exc: raise ServiceError(409, str(exc)) from exc
        conn.execute("UPDATE seats SET status='OCCUPIED', locked_until=NULL, locked_by_employee_id=NULL, locked_by_terminal_id=NULL WHERE seat_id=?", (req.seat_id,))
        tid = conn.execute("INSERT INTO tickets (ticket_code, passenger_id, seat_id, trip_id, cashier_id, issued_at, final_price, status) VALUES (?, ?, ?, ?, ?, ?, ?, 'ACTIVE')", (code, pid, req.seat_id, row["trip_id"], cashier.get_employee_id(), fmt_dt(now), float(price))).lastrowid
        vat = calc_vat(price)
        conn.execute("INSERT INTO payments (ticket_id, refund_id, cashier_id, type, method, amount, vat_amount, payment_time, fiscal_number, cash_received, change_given, transaction_slip_id, card_mask, report_id) VALUES (?, NULL, ?, 'SALE', ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)", (tid, cashier.get_employee_id(), req.payment_method, float(price), float(vat), fmt_dt(now), fiscal, float(cash_in) if cash_in is not None else None, float(change) if change is not None else None, slip_id, card_mask))
        return {"ticket_id": tid, "ticket_code": code, "status": "ACTIVE", "issued_at": fmt_dt(now), "passenger": {"full_name": passenger.get_full_name(), "passport_data": passenger.get_passport_data()}, "trip": {"train_number": row["train_number"], "route_name": row["route_name"], "departure_time": row["departure_time"]}, "seat": {"carriage_number": row["carriage_number"], "carriage_type": row["carriage_type"], "seat_number": row["seat_number"]}, "payment": {"method": req.payment_method, "amount": float(price), "vat_amount": float(vat), "fiscal_number": fiscal, "cash_received": float(cash_in) if cash_in is not None else None, "change_given": float(change) if change is not None else None, "card_mask": card_mask}}

def list_active_tickets(db_path: Path | None = None) -> list[dict[str, Any]]:
    with db_read(db_path) as conn:
        rows = conn.execute("SELECT tk.ticket_id, tk.ticket_code, tk.final_price, p.full_name AS passenger_name, tr.train_number, tr.route_name, tr.departure_time, tr.is_delayed, s.carriage_number, s.carriage_type, s.seat_number FROM tickets tk JOIN passengers p ON p.passenger_id=tk.passenger_id JOIN trips tr ON tr.trip_id=tk.trip_id JOIN seats s ON s.seat_id=tk.seat_id WHERE tk.status='ACTIVE' ORDER BY tr.departure_time ASC, tk.ticket_id ASC").fetchall()
        return [{**dict(r), "final_price": float(r["final_price"]), "is_delayed": bool(r["is_delayed"])} for r in rows]

def initiate_refund(ticket_query: str, cashier_id: int, db_path: Path | None = None) -> dict[str, Any]:
    with db_transaction(db_path) as conn:
        now, cashier = server_now(conn), load_cashier(conn, cashier_id)
        raw = ticket_query.strip()
        m = re.search(r"UZ-[A-Za-z0-9-]+", raw, flags=re.IGNORECASE)
        code = m.group(0).upper() if m else raw.upper()
        row = conn.execute("SELECT tk.*, p.full_name AS passenger_name, p.passport_data, tr.train_number, tr.route_name, tr.departure_time, tr.is_delayed, s.carriage_number, s.carriage_type, s.seat_number, pay.method AS original_method, pay.card_mask AS original_card FROM tickets tk JOIN passengers p ON p.passenger_id=tk.passenger_id JOIN trips tr ON tr.trip_id=tk.trip_id JOIN seats s ON s.seat_id=tk.seat_id LEFT JOIN payments pay ON pay.ticket_id=tk.ticket_id AND pay.type='SALE' WHERE UPPER(tk.ticket_code)=? OR CAST(tk.ticket_id AS TEXT)=?", (code, raw)).fetchone()
        if not row: raise ServiceError(404, f"Квиток «{raw}» не знайдено")
        if row["status"] == TicketStatus.REFUNDED.value: raise ServiceError(409, "Квиток уже повернено раніше")
        dep_dt = parse_dt(row["departure_time"])
        refund = cashier.initiate_refund(Ticket(row["ticket_id"], row["ticket_code"], parse_dt(row["issued_at"]), round_money(row["final_price"]), TicketStatus.ACTIVE), dep_dt, now)
        delta_sec, qid = int((dep_dt - now).total_seconds()), uuid.uuid4().hex
        conn.execute("INSERT INTO refund_quotes (quote_id, ticket_id, cashier_id, request_time, delta_seconds, penalty_percent, penalty_amount, payout_amount, is_force_majeure, authorized_by_id, used) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, 0)", (qid, row["ticket_id"], cashier.get_employee_id(), fmt_dt(now), delta_sec, float(refund.get_penalty_percent()), float(refund.get_penalty_amount()), float(refund.get_payout_amount())))
        days, rem = divmod(max(0, delta_sec), 86400)
        return {"quote_id": qid, "ticket_code": row["ticket_code"], "request_time": fmt_dt(now), "departure_time": row["departure_time"], "delta_human": f"{days} д. {rem // 3600} год. {(rem % 3600) // 60} хв." if delta_sec > 0 else "0 хв.", "final_price": float(row["final_price"]), "penalty_percent": float(refund.get_penalty_percent()), "penalty_amount": float(refund.get_penalty_amount()), "payout_amount": float(refund.get_payout_amount()), "is_force_majeure": False, "passenger_name": row["passenger_name"], "passport_data": row["passport_data"], "train_number": row["train_number"], "route_name": row["route_name"], "is_delayed": bool(row["is_delayed"]), "carriage_number": row["carriage_number"], "carriage_type": row["carriage_type"], "seat_number": row["seat_number"], "original_method": row["original_method"] or "CASH", "original_card": row["original_card"]}

def authorize_force_majeure(quote_id: str, duty_shift_code: str, db_path: Path | None = None) -> dict[str, Any]:
    with db_transaction(db_path) as conn:
        q = conn.execute("SELECT q.*, tk.final_price, tk.status AS ticket_status FROM refund_quotes q JOIN tickets tk ON tk.ticket_id=q.ticket_id WHERE q.quote_id=?", (quote_id,)).fetchone()
        if not q or q["used"] or q["ticket_status"] != "ACTIVE": raise ServiceError(404, "Активну сесію повернення не знайдено")
        refund = Refund(0, parse_dt(q["request_time"]), round_money(q["final_price"]))
        authorized = next((d for r in conn.execute("SELECT * FROM employees WHERE role='STATION_DUTY' AND active=1").fetchall() if (d := StationDuty(r["employee_id"], r["full_name"], r["duty_shift_code"] or "", True)).authorize_force_majeure_refund(refund, duty_shift_code)), None)
        if not authorized: raise ServiceError(403, "Недостатньо прав для скасування пені")
        conn.execute("UPDATE refund_quotes SET is_force_majeure=1, penalty_percent=0, penalty_amount=0, payout_amount=?, authorized_by_id=? WHERE quote_id=?", (float(refund.get_payout_amount()), authorized.get_employee_id(), quote_id))
        return {"quote_id": quote_id, "is_force_majeure": True, "penalty_percent": 0.0, "penalty_amount": 0.0, "payout_amount": float(refund.get_payout_amount()), "authorized_by_name": authorized.get_full_name()}

def confirm_refund(quote_id: str, req: RefundConfirmRequest, db_path: Path | None = None) -> dict[str, Any]:
    with db_transaction(db_path) as conn:
        now, cashier = server_now(conn), load_cashier(conn, req.cashier_id)
        q = conn.execute("SELECT q.*, tk.ticket_code, tk.final_price, tk.status AS ticket_status, tk.seat_id, s.carriage_number, s.carriage_type, s.seat_number, s.base_price, s.status AS seat_status, auth.full_name AS authorized_by_name FROM refund_quotes q JOIN tickets tk ON tk.ticket_id=q.ticket_id JOIN seats s ON s.seat_id=tk.seat_id LEFT JOIN employees auth ON auth.employee_id=q.authorized_by_id WHERE q.quote_id=?", (quote_id,)).fetchone()
        if not q or q["used"] or q["ticket_status"] == "REFUNDED": raise ServiceError(409, "Квиток уже повернено раніше")
        Refund(0, parse_dt(q["request_time"]), round_money(q["final_price"])).execute_refund(Ticket(q["ticket_id"], q["ticket_code"], now, round_money(q["final_price"]), TicketStatus.ACTIVE), Seat(q["seat_id"], q["carriage_number"], CarriageType(q["carriage_type"]), q["seat_number"], round_money(q["base_price"]), SeatStatus(q["seat_status"])))
        payout, fiscal, slip_id, card_mask = round_money(q["payout_amount"]), gen_fiscal("R", now), None, None
        if req.refund_method == PaymentMethod.CARD.value:
            card_mask, slip_id = normalize_card_mask(req.card_mask), f"POS-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
            CardPayment(0, payout, now, fiscal, slip_id, card_mask, PaymentType.REFUND).process_refund_to_card()
        ref_id = conn.execute("INSERT INTO refunds (ticket_id, cashier_id, authorized_by_id, refund_time, confirmed_at, penalty_percent, penalty_amount, payout_amount, is_force_majeure) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (q["ticket_id"], cashier.get_employee_id(), q["authorized_by_id"], q["request_time"], fmt_dt(now), float(q["penalty_percent"]), float(q["penalty_amount"]), float(payout), int(q["is_force_majeure"]))).lastrowid
        conn.execute("UPDATE tickets SET status='REFUNDED' WHERE ticket_id=?", (q["ticket_id"],))
        conn.execute("UPDATE seats SET status='FREE', locked_until=NULL, locked_by_employee_id=NULL, locked_by_terminal_id=NULL WHERE seat_id=?", (q["seat_id"],))
        conn.execute("UPDATE refund_quotes SET used=1 WHERE ticket_id=?", (q["ticket_id"],))
        vat = calc_vat(payout)
        conn.execute("INSERT INTO payments (ticket_id, refund_id, cashier_id, type, method, amount, vat_amount, payment_time, fiscal_number, cash_received, change_given, transaction_slip_id, card_mask, report_id) VALUES (?, ?, ?, 'REFUND', ?, ?, ?, ?, ?, NULL, NULL, ?, ?, NULL)", (q["ticket_id"], ref_id, cashier.get_employee_id(), req.refund_method, float(payout), float(vat), fmt_dt(now), fiscal, slip_id, card_mask))
        return {"refund_id": ref_id, "ticket_code": q["ticket_code"], "ticket_status": "REFUNDED", "seat_status": "FREE", "request_time": q["request_time"], "confirmed_at": fmt_dt(now), "original_price": float(q["final_price"]), "penalty_percent": float(q["penalty_percent"]), "penalty_amount": float(q["penalty_amount"]), "payout_amount": float(payout), "is_force_majeure": bool(q["is_force_majeure"]), "authorized_by_name": q["authorized_by_name"], "carriage_number": q["carriage_number"], "seat_number": q["seat_number"], "payment": {"method": req.refund_method, "amount": float(payout), "vat_amount": float(vat), "fiscal_number": fiscal, "card_mask": card_mask}}

def collect_shift(conn: sqlite3.Connection, cashier: Cashier, now: datetime) -> dict[str, Any]:
    rows = conn.execute("SELECT p.*, r.penalty_amount FROM payments p LEFT JOIN refunds r ON r.refund_id=p.refund_id WHERE p.cashier_id=? AND p.report_id IS NULL", (cashier.get_employee_id(),)).fetchall()
    payments, refunds = [], []
    cash_rev = card_rev = cash_ref = card_ref = total_pen = Decimal("0.00")
    for r in rows:
        pt, amt, tm = PaymentType(r["type"]), round_money(r["amount"]), parse_dt(r["payment_time"])
        if r["method"] == "CASH":
            payments.append(CashPayment(r["payment_id"], amt, tm, r["fiscal_number"], amt, pt))
            if pt == PaymentType.SALE: cash_rev += amt
            else: cash_ref += amt
        else:
            payments.append(CardPayment(r["payment_id"], amt, tm, r["fiscal_number"], r["transaction_slip_id"] or "POS", r["card_mask"] or "****", pt))
            if pt == PaymentType.SALE: card_rev += amt
            else: card_ref += amt
        if pt == PaymentType.REFUND:
            total_pen += round_money(r["penalty_amount"] or 0)
            refunds.append(Refund(r["refund_id"] or 0, tm, amt))
    report = cashier.generate_daily_report(0, now.date(), payments, refunds)
    return {"report": report, "payment_ids": [r["payment_id"] for r in rows], "summary": {"cashier_id": cashier.get_employee_id(), "cashier_name": cashier.get_full_name(), "terminal_id": cashier.get_terminal_id(), "report_date": now.strftime("%Y-%m-%d"), "tickets_sold": report.get_tickets_sold(), "tickets_refunded": report.get_tickets_refunded(), "total_revenue": float(report.get_total_revenue()), "cash_revenue": float(cash_rev), "card_revenue": float(card_rev), "total_refunded": float(report.get_total_refunded()), "cash_refunded": float(cash_ref), "card_refunded": float(card_ref), "total_penalty": float(total_pen), "expected_cash": float(report.calculate_expected_cash())}}

def get_shift_summary(cashier_id: int, db_path: Path | None = None) -> dict[str, Any]:
    with db_read(db_path) as conn:
        return collect_shift(conn, load_cashier(conn, cashier_id), server_now(conn))["summary"]

def close_shift(req: CloseShiftRequest, db_path: Path | None = None) -> dict[str, Any]:
    with db_transaction(db_path) as conn:
        now, cashier = server_now(conn), load_cashier(conn, req.cashier_id)
        data = collect_shift(conn, cashier, now)
        report, summary, actual = data["report"], data["summary"], round_money(req.actual_cash)
        diff = report.check_discrepancy(actual)
        if diff != Decimal("0.00") and not req.discrepancy_note.strip(): raise ServiceError(400, "Виявлено розбіжність готівки. Внесіть примітку для акту бухгалтеру")
        report.add_discrepancy_note(req.discrepancy_note); report.send_to_central_db()
        z_fn = gen_fiscal("Z", now)
        rid = conn.execute("INSERT INTO daily_reports (cashier_id, report_date, created_at, tickets_sold, tickets_refunded, total_revenue, cash_revenue, card_revenue, total_refunded, cash_refunded, card_refunded, total_penalty, expected_cash, actual_cash, cash_discrepancy, discrepancy_note, sent_to_central, z_report_fiscal_number) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)", (cashier.get_employee_id(), summary["report_date"], fmt_dt(now), summary["tickets_sold"], summary["tickets_refunded"], summary["total_revenue"], summary["cash_revenue"], summary["card_revenue"], summary["total_refunded"], summary["cash_refunded"], summary["card_refunded"], summary["total_penalty"], summary["expected_cash"], float(actual), float(diff), report.get_discrepancy_note() or None, z_fn)).lastrowid
        for pid in data["payment_ids"]: conn.execute("UPDATE payments SET report_id=? WHERE payment_id=?", (rid, pid))
        return {**summary, "report_id": rid, "created_at": fmt_dt(now), "actual_cash": float(actual), "cash_discrepancy": float(diff), "discrepancy_note": report.get_discrepancy_note(), "sent_to_central": True, "z_report_fiscal_number": z_fn}

def get_monitoring_data(db_path: Path | None = None) -> dict[str, Any]:
    with db_transaction(db_path) as conn:
        now = server_now(conn); release_expired_locks(conn, now)
        return {
            "server_time": fmt_dt(now),
            "tickets": [dict(r) for r in conn.execute("SELECT tk.ticket_code, tk.status, tk.final_price, tk.issued_at, p.full_name AS passenger_name, tr.train_number, tr.route_name, s.carriage_number, s.seat_number, e.terminal_id FROM tickets tk JOIN passengers p ON p.passenger_id=tk.passenger_id JOIN trips tr ON tr.trip_id=tk.trip_id JOIN seats s ON s.seat_id=tk.seat_id JOIN employees e ON e.employee_id=tk.cashier_id ORDER BY tk.ticket_id DESC").fetchall()],
            "refunds": [{**dict(r), "is_force_majeure": bool(r["is_force_majeure"])} for r in conn.execute("SELECT r.refund_id, tk.ticket_code, r.refund_time, r.penalty_percent, r.penalty_amount, r.payout_amount, r.is_force_majeure, auth.full_name AS authorized_by_name FROM refunds r JOIN tickets tk ON tk.ticket_id=r.ticket_id LEFT JOIN employees auth ON auth.employee_id=r.authorized_by_id ORDER BY r.refund_id DESC").fetchall()],
            "payments": [dict(r) for r in conn.execute("SELECT pay.payment_id, pay.type, pay.method, pay.amount, pay.vat_amount, pay.fiscal_number, pay.report_id, tk.ticket_code FROM payments pay JOIN tickets tk ON tk.ticket_id=pay.ticket_id ORDER BY pay.payment_id DESC").fetchall()],
            "daily_reports": [dict(r) for r in conn.execute("SELECT dr.*, e.terminal_id FROM daily_reports dr JOIN employees e ON e.employee_id=dr.cashier_id ORDER BY dr.report_id DESC").fetchall()],
        }
