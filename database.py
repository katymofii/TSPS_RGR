from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "railway.db"

SCHEMA_SQL = (
    "CREATE TABLE IF NOT EXISTS employees ("
    "employee_id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "full_name TEXT NOT NULL,"
    "role TEXT NOT NULL CHECK (role IN ('CASHIER', 'STATION_DUTY', 'ADMIN')),"
    "active INTEGER NOT NULL DEFAULT 1,"
    "terminal_id TEXT,"
    "duty_shift_code TEXT"
    ");"
    "CREATE TABLE IF NOT EXISTS trips ("
    "trip_id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "train_number TEXT NOT NULL,"
    "route_name TEXT NOT NULL,"
    "departure_time TEXT NOT NULL,"
    "arrival_time TEXT NOT NULL,"
    "is_delayed INTEGER NOT NULL DEFAULT 0"
    ");"
    "CREATE TABLE IF NOT EXISTS seats ("
    "seat_id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "trip_id INTEGER NOT NULL REFERENCES trips(trip_id) ON DELETE CASCADE,"
    "carriage_number INTEGER NOT NULL,"
    "carriage_type TEXT NOT NULL CHECK (carriage_type IN ('PLAZKART', 'COUPE', 'LUX')),"
    "seat_number INTEGER NOT NULL,"
    "base_price REAL NOT NULL CHECK (base_price > 0),"
    "status TEXT NOT NULL DEFAULT 'FREE' CHECK (status IN ('FREE', 'LOCKED', 'OCCUPIED')),"
    "locked_until TEXT,"
    "locked_by_employee_id INTEGER REFERENCES employees(employee_id),"
    "locked_by_terminal_id TEXT,"
    "UNIQUE (trip_id, carriage_number, seat_number)"
    ");"
    "CREATE TABLE IF NOT EXISTS passengers ("
    "passenger_id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "full_name TEXT NOT NULL,"
    "passport_data TEXT NOT NULL,"
    "contact TEXT NOT NULL"
    ");"
    "CREATE TABLE IF NOT EXISTS tickets ("
    "ticket_id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "ticket_code TEXT NOT NULL UNIQUE,"
    "passenger_id INTEGER NOT NULL REFERENCES passengers(passenger_id),"
    "seat_id INTEGER NOT NULL REFERENCES seats(seat_id),"
    "trip_id INTEGER NOT NULL REFERENCES trips(trip_id),"
    "cashier_id INTEGER NOT NULL REFERENCES employees(employee_id),"
    "issued_at TEXT NOT NULL,"
    "final_price REAL NOT NULL,"
    "status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'REFUNDED'))"
    ");"
    "CREATE TABLE IF NOT EXISTS refund_quotes ("
    "quote_id TEXT PRIMARY KEY,"
    "ticket_id INTEGER NOT NULL REFERENCES tickets(ticket_id),"
    "cashier_id INTEGER NOT NULL REFERENCES employees(employee_id),"
    "request_time TEXT NOT NULL,"
    "delta_seconds INTEGER NOT NULL,"
    "penalty_percent REAL NOT NULL,"
    "penalty_amount REAL NOT NULL,"
    "payout_amount REAL NOT NULL,"
    "is_force_majeure INTEGER NOT NULL DEFAULT 0,"
    "authorized_by_id INTEGER REFERENCES employees(employee_id),"
    "used INTEGER NOT NULL DEFAULT 0"
    ");"
    "CREATE TABLE IF NOT EXISTS refunds ("
    "refund_id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "ticket_id INTEGER NOT NULL UNIQUE REFERENCES tickets(ticket_id),"
    "cashier_id INTEGER NOT NULL REFERENCES employees(employee_id),"
    "authorized_by_id INTEGER REFERENCES employees(employee_id),"
    "refund_time TEXT NOT NULL,"
    "confirmed_at TEXT NOT NULL,"
    "penalty_percent REAL NOT NULL,"
    "penalty_amount REAL NOT NULL,"
    "payout_amount REAL NOT NULL,"
    "is_force_majeure INTEGER NOT NULL DEFAULT 0"
    ");"
    "CREATE TABLE IF NOT EXISTS payments ("
    "payment_id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "ticket_id INTEGER NOT NULL REFERENCES tickets(ticket_id),"
    "refund_id INTEGER REFERENCES refunds(refund_id),"
    "cashier_id INTEGER NOT NULL REFERENCES employees(employee_id),"
    "type TEXT NOT NULL CHECK (type IN ('SALE', 'REFUND')),"
    "method TEXT NOT NULL CHECK (method IN ('CASH', 'CARD')),"
    "amount REAL NOT NULL,"
    "vat_amount REAL NOT NULL,"
    "payment_time TEXT NOT NULL,"
    "fiscal_number TEXT NOT NULL UNIQUE,"
    "cash_received REAL,"
    "change_given REAL,"
    "transaction_slip_id TEXT,"
    "card_mask TEXT,"
    "report_id INTEGER REFERENCES daily_reports(report_id)"
    ");"
    "CREATE TABLE IF NOT EXISTS daily_reports ("
    "report_id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "cashier_id INTEGER NOT NULL REFERENCES employees(employee_id),"
    "report_date TEXT NOT NULL,"
    "created_at TEXT NOT NULL,"
    "tickets_sold INTEGER NOT NULL,"
    "tickets_refunded INTEGER NOT NULL,"
    "total_revenue REAL NOT NULL,"
    "cash_revenue REAL NOT NULL,"
    "card_revenue REAL NOT NULL,"
    "total_refunded REAL NOT NULL,"
    "cash_refunded REAL NOT NULL,"
    "card_refunded REAL NOT NULL,"
    "total_penalty REAL NOT NULL,"
    "expected_cash REAL NOT NULL,"
    "actual_cash REAL NOT NULL,"
    "cash_discrepancy REAL NOT NULL,"
    "discrepancy_note TEXT,"
    "sent_to_central INTEGER NOT NULL DEFAULT 1,"
    "z_report_fiscal_number TEXT NOT NULL UNIQUE"
    ");"
    "CREATE TABLE IF NOT EXISTS system_state ("
    "key TEXT PRIMARY KEY,"
    "value TEXT NOT NULL"
    ");"
    "CREATE INDEX IF NOT EXISTS idx_seats_trip ON seats(trip_id, carriage_number, seat_number);"
    "CREATE INDEX IF NOT EXISTS idx_seats_status ON seats(status, locked_until);"
    "CREATE INDEX IF NOT EXISTS idx_tickets_code ON tickets(ticket_code);"
    "CREATE INDEX IF NOT EXISTS idx_payments_shift ON payments(cashier_id, report_id);"
)


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(
        str(db_path or DB_PATH),
        timeout=15.0,
        isolation_level=None,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 10000;")
    return conn


@contextmanager
def db_read(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def db_transaction(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE;")
        yield conn
        conn.execute("COMMIT;")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK;")
        raise
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.executescript(SCHEMA_SQL)
        conn.execute(
            "INSERT OR IGNORE INTO system_state (key, value) VALUES ('time_offset_seconds', '0');"
        )
    finally:
        conn.close()
