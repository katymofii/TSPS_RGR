from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from database import db_transaction, init_db
from services import calc_vat, fmt_dt


def seed_database(db_path: Path | None = None) -> bool:
    init_db(db_path)
    with db_transaction(db_path) as conn:
        if conn.execute("SELECT COUNT(*) AS c FROM employees").fetchone()["c"] > 0:
            return False

        now = datetime.now().replace(microsecond=0)

        cashier_a = conn.execute(
            "INSERT INTO employees (full_name, role, active, terminal_id, duty_shift_code) VALUES ('Петренко Олена Вікторівна', 'CASHIER', 1, 'TERM-01', NULL)"
        ).lastrowid
        cashier_b = conn.execute(
            "INSERT INTO employees (full_name, role, active, terminal_id, duty_shift_code) VALUES ('Коваленко Андрій Сергійович', 'CASHIER', 1, 'TERM-02', NULL)"
        ).lastrowid
        conn.execute(
            "INSERT INTO employees (full_name, role, active, terminal_id, duty_shift_code) VALUES ('Бондаренко Ігор Миколайович', 'STATION_DUTY', 1, NULL, 'DUTY-2026')"
        )

        trips_spec = [
            ("705", "Київ — Львів", now + timedelta(days=31, hours=2), timedelta(hours=5, minutes=20), 0, [(4, "COUPE", 20, 1000.0), (2, "PLAZKART", 16, 550.0), (1, "LUX", 8, 1850.0)]),
            ("043", "Київ — Івано-Франківськ", now + timedelta(days=16), timedelta(hours=9, minutes=30), 0, [(3, "COUPE", 16, 1000.0), (5, "PLAZKART", 16, 600.0)]),
            ("081", "Київ — Ужгород", now + timedelta(days=3, minutes=5), timedelta(hours=12, minutes=10), 0, [(2, "COUPE", 16, 1000.0), (6, "PLAZKART", 12, 620.0)]),
            ("105", "Київ — Одеса", now + timedelta(hours=2), timedelta(hours=9, minutes=15), 1, [(6, "COUPE", 16, 1000.0), (1, "LUX", 8, 1950.0)]),
        ]

        trip_ids: dict[str, int] = {}
        for train_no, route, dep, dur, delayed, carriages in trips_spec:
            tid = conn.execute(
                "INSERT INTO trips (train_number, route_name, departure_time, arrival_time, is_delayed) VALUES (?, ?, ?, ?, ?)",
                (train_no, route, fmt_dt(dep), fmt_dt(dep + dur), delayed),
            ).lastrowid
            trip_ids[train_no] = tid
            for c_num, c_type, count, price in carriages:
                for seat_no in range(1, count + 1):
                    conn.execute(
                        "INSERT INTO seats (trip_id, carriage_number, carriage_type, seat_number, base_price, status) VALUES (?, ?, ?, ?, ?, 'FREE')",
                        (tid, c_num, c_type, seat_no, price),
                    )

        pre_sold = [
            ("UZ-705-0001", "705", 4, 18, cashier_a, "Мельник Тарас Олександрович", "КМ 482910", "+380671112233", "CASH", None, None, "FN-S-INIT-0001", 50),
            ("UZ-705-0002", "705", 4, 19, cashier_b, "Ткаченко Ольга Іванівна", "АВ 512094", "+380671112299", "CARD", "**** **** **** 2219", "POS-INIT-0002", "FN-S-INIT-0002", 45),
            ("UZ-043-0003", "043", 3, 5, cashier_a, "Шевченко Ірина Василівна", "ВТ 903412", "+380502223344", "CASH", None, None, "FN-S-INIT-0003", 40),
            ("UZ-043-0004", "043", 3, 6, cashier_b, "Бойко Роман Сергійович", "СН 314820", "+380502223388", "CASH", None, None, "FN-S-INIT-0004", 35),
            ("UZ-081-0005", "081", 2, 7, cashier_a, "Кравченко Дмитро Ігорович", "АА 771204", "+380933334455", "CARD", "**** **** **** 4411", "POS-INIT-0005", "FN-S-INIT-0005", 30),
            ("UZ-081-0006", "081", 2, 8, cashier_b, "Поліщук Ганна Юріївна", "ЕК 604128", "+380933334499", "CASH", None, None, "FN-S-INIT-0006", 25),
            ("UZ-105-0007", "105", 6, 3, cashier_a, "Савченко Наталія Петрівна", "МН 310588", "+380664445566", "CASH", None, None, "FN-S-INIT-0007", 20),
            ("UZ-105-0008", "105", 6, 4, cashier_b, "Литвин Максим Юрійович", "СК 652190", "+380975556677", "CARD", "**** **** **** 5168", "POS-INIT-0008", "FN-S-INIT-0008", 15),
        ]

        for code, train_no, car_no, seat_no, cid, name, passport, contact, method, mask, slip, fiscal, ago in pre_sold:
            tid = trip_ids[train_no]
            srow = conn.execute(
                "SELECT seat_id, base_price FROM seats WHERE trip_id=? AND carriage_number=? AND seat_number=?",
                (tid, car_no, seat_no),
            ).fetchone()
            pid = conn.execute(
                "INSERT INTO passengers (full_name, passport_data, contact) VALUES (?, ?, ?)",
                (name, passport, contact),
            ).lastrowid
            issued = fmt_dt(now - timedelta(minutes=ago))
            price = Decimal(str(srow["base_price"]))
            conn.execute("UPDATE seats SET status='OCCUPIED' WHERE seat_id=?", (srow["seat_id"],))
            tk_id = conn.execute(
                "INSERT INTO tickets (ticket_code, passenger_id, seat_id, trip_id, cashier_id, issued_at, final_price, status) VALUES (?, ?, ?, ?, ?, ?, ?, 'ACTIVE')",
                (code, pid, srow["seat_id"], tid, cid, issued, float(price)),
            ).lastrowid
            conn.execute(
                "INSERT INTO payments (ticket_id, refund_id, cashier_id, type, method, amount, vat_amount, payment_time, fiscal_number, cash_received, change_given, transaction_slip_id, card_mask, report_id) "
                "VALUES (?, NULL, ?, 'SALE', ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
                (tk_id, cid, method, float(price), float(calc_vat(price)), issued, fiscal, float(price) if method == "CASH" else None, 0.0 if method == "CASH" else None, slip, mask),
            )
        return True
