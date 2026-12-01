from __future__ import annotations
from abc import ABC, abstractmethod
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from typing import Literal, Optional
from pydantic import BaseModel, Field

class CarriageType(str, Enum):
    PLAZKART = "PLAZKART"
    COUPE = "COUPE"
    LUX = "LUX"

class SeatStatus(str, Enum):
    FREE = "FREE"
    LOCKED = "LOCKED"
    OCCUPIED = "OCCUPIED"

class TicketStatus(str, Enum):
    ACTIVE = "ACTIVE"
    REFUNDED = "REFUNDED"

class EmployeeRole(str, Enum):
    CASHIER = "CASHIER"
    STATION_DUTY = "STATION_DUTY"
    ADMIN = "ADMIN"

class PaymentType(str, Enum):
    SALE = "SALE"
    REFUND = "REFUND"

class PaymentMethod(str, Enum):
    CASH = "CASH"
    CARD = "CARD"

def round_money(value: Decimal | float | int | str) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

class IReportable(ABC):
    @abstractmethod
    def generate_daily_report(self, report_id: int, report_date: date, payments: list["Payment"], refunds: list["Refund"]) -> "DailyReport":
        raise NotImplementedError

class Employee(ABC):
    def __init__(self, employee_id: int, full_name: str, active: bool = True) -> None:
        self.__employee_id, self.__full_name, self._active = employee_id, full_name, active
    def get_employee_id(self) -> int: return self.__employee_id
    def get_full_name(self) -> str: return self.__full_name
    def is_active(self) -> bool: return self._active
    @abstractmethod
    def get_role(self) -> str: raise NotImplementedError

class Cashier(Employee, IReportable):
    def __init__(self, employee_id: int, full_name: str, terminal_id: str, active: bool = True) -> None:
        super().__init__(employee_id, full_name, active)
        self.__terminal_id = terminal_id
    def get_terminal_id(self) -> str: return self.__terminal_id
    def get_role(self) -> str: return EmployeeRole.CASHIER.value
    def sell_ticket(self, passenger: "Passenger", seat: "Seat", payment: "Payment", server_time: datetime, ticket_id: int, ticket_code: str) -> "Ticket":
        if seat.get_status() != SeatStatus.LOCKED or seat.is_lock_expired(server_time):
            seat.unlock()
            raise ValueError("Час блокування минув. Поверніть кошти без пені")
        if payment.get_amount() < seat.get_base_price() or not payment.process_payment():
            raise ValueError("Оплата не підтверджена або сума недостатня")
        seat.occupy(server_time)
        return Ticket(ticket_id, ticket_code, server_time, seat.get_base_price(), TicketStatus.ACTIVE, passenger, seat)
    def initiate_refund(self, ticket: "Ticket", departure_time: datetime, server_time: datetime) -> "Refund":
        if not ticket.is_valid_for_return():
            raise ValueError("Квиток уже повернено або недійсний")
        refund = Refund(0, server_time, ticket.get_final_price())
        refund.calculate_penalty(departure_time)
        return refund
    def generate_daily_report(self, report_id: int, report_date: date, payments: list["Payment"], refunds: list["Refund"]) -> "DailyReport":
        sales = [p for p in payments if p.get_payment_type() == PaymentType.SALE]
        ref_pays = [p for p in payments if p.get_payment_type() == PaymentType.REFUND]
        return DailyReport(report_id, report_date, len(sales), len(refunds), sum((p.get_amount() for p in sales), Decimal("0.00")), sum((p.get_amount() for p in ref_pays), Decimal("0.00")), payments)

class StationDuty(Employee):
    def __init__(self, employee_id: int, full_name: str, duty_shift_code: str, active: bool = True) -> None:
        super().__init__(employee_id, full_name, active)
        self.__duty_shift_code = duty_shift_code
    def get_role(self) -> str: return EmployeeRole.STATION_DUTY.value
    def authorize_force_majeure_refund(self, refund: "Refund", provided_code: str) -> bool:
        if not self.is_active() or provided_code.strip() != self.__duty_shift_code:
            return False
        refund.apply_force_majeure()
        return True

class Payment(ABC):
    def __init__(self, payment_id: int, amount: Decimal, payment_time: datetime, fiscal_number: str, payment_type: PaymentType = PaymentType.SALE) -> None:
        self.__payment_id, self.__amount, self.__payment_time, self.__fiscal_number, self.__payment_type = payment_id, round_money(amount), payment_time, fiscal_number, payment_type
    def get_payment_id(self) -> int: return self.__payment_id
    def get_amount(self) -> Decimal: return self.__amount
    def get_payment_time(self) -> datetime: return self.__payment_time
    def get_fiscal_number(self) -> str: return self.__fiscal_number
    def get_payment_type(self) -> PaymentType: return self.__payment_type
    @abstractmethod
    def process_payment(self) -> bool: raise NotImplementedError

class CashPayment(Payment):
    def __init__(self, payment_id: int, amount: Decimal, payment_time: datetime, fiscal_number: str, cash_received: Optional[Decimal] = None, payment_type: PaymentType = PaymentType.SALE) -> None:
        super().__init__(payment_id, amount, payment_time, fiscal_number, payment_type)
        self.__cash_received = round_money(cash_received if cash_received is not None else amount)
        self.__change_given = Decimal("0.00")
    def get_cash_received(self) -> Decimal: return self.__cash_received
    def get_change_given(self) -> Decimal: return self.__change_given
    def calculate_change(self) -> Decimal:
        self.__change_given = Decimal("0.00") if self.get_payment_type() == PaymentType.REFUND else round_money(self.__cash_received - self.get_amount())
        return self.__change_given
    def process_payment(self) -> bool:
        if self.get_payment_type() == PaymentType.SALE and self.__cash_received < self.get_amount(): return False
        self.calculate_change()
        return True

class CardPayment(Payment):
    def __init__(self, payment_id: int, amount: Decimal, payment_time: datetime, fiscal_number: str, transaction_slip_id: str, card_mask: str, payment_type: PaymentType = PaymentType.SALE) -> None:
        super().__init__(payment_id, amount, payment_time, fiscal_number, payment_type)
        self.__transaction_slip_id, self.__card_mask = transaction_slip_id, card_mask
    def get_transaction_slip_id(self) -> str: return self.__transaction_slip_id
    def get_card_mask(self) -> str: return self.__card_mask
    def process_payment(self) -> bool: return bool(self.__card_mask and self.__transaction_slip_id and self.get_amount() > 0)
    def process_refund_to_card(self) -> bool: return self.get_payment_type() == PaymentType.REFUND and self.process_payment()

class Seat:
    def __init__(self, seat_id: int, carriage_number: int, carriage_type: CarriageType, seat_number: int, base_price: Decimal, status: SeatStatus = SeatStatus.FREE, locked_until: Optional[datetime] = None) -> None:
        self.__seat_id, self.__carriage_number, self.__carriage_type, self.__seat_number = seat_id, carriage_number, carriage_type, seat_number
        self.__base_price, self.__status, self.__locked_until = round_money(base_price), status, locked_until
    def get_seat_id(self) -> int: return self.__seat_id
    def get_base_price(self) -> Decimal: return self.__base_price
    def get_status(self) -> SeatStatus: return self.__status
    def get_locked_until(self) -> Optional[datetime]: return self.__locked_until
    def is_lock_expired(self, server_time: datetime) -> bool: return self.__status == SeatStatus.LOCKED and (self.__locked_until is None or server_time >= self.__locked_until)
    def lock(self, minutes: int = 15, server_time: Optional[datetime] = None) -> bool:
        now = server_time or datetime.now()
        if self.is_lock_expired(now): self.unlock()
        if self.__status != SeatStatus.FREE: return False
        self.__status, self.__locked_until = SeatStatus.LOCKED, now + timedelta(minutes=minutes)
        return True
    def unlock(self) -> None: self.__status, self.__locked_until = SeatStatus.FREE, None
    def occupy(self, server_time: Optional[datetime] = None) -> None:
        now = server_time or datetime.now()
        if self.__status != SeatStatus.LOCKED or self.is_lock_expired(now):
            self.unlock()
            raise ValueError("Час блокування минув. Поверніть кошти без пені")
        self.__status, self.__locked_until = SeatStatus.OCCUPIED, None

class Trip:
    def __init__(self, trip_id: int, train_number: str, route_name: str, departure_time: datetime, arrival_time: datetime, is_delayed: bool = False) -> None:
        self.__trip_id, self.__train_number, self.__route_name, self.__departure_time, self.__arrival_time, self.__is_delayed = trip_id, train_number, route_name, departure_time, arrival_time, is_delayed
    def get_trip_id(self) -> int: return self.__trip_id
    def get_departure_time(self) -> datetime: return self.__departure_time
    def is_train_delayed(self) -> bool: return self.__is_delayed

class Passenger:
    def __init__(self, passenger_id: int, full_name: str, passport_data: str, contact: str) -> None:
        self.__passenger_id, self.__full_name, self.__passport_data, self.__contact = passenger_id, full_name.strip(), passport_data.strip(), contact.strip()
    def get_full_name(self) -> str: return self.__full_name
    def get_passport_data(self) -> str: return self.__passport_data
    def get_contact(self) -> str: return self.__contact

class Ticket:
    def __init__(self, ticket_id: int, ticket_code: str, issued_at: datetime, final_price: Decimal, status: TicketStatus = TicketStatus.ACTIVE, passenger: Optional[Passenger] = None, seat: Optional[Seat] = None) -> None:
        self.__ticket_id, self.__ticket_code, self.__issued_at, self.__final_price, self.__status = ticket_id, ticket_code, issued_at, round_money(final_price), status
        self.__passenger, self.__seat = passenger, seat
    def get_ticket_code(self) -> str: return self.__ticket_code
    def get_final_price(self) -> Decimal: return self.__final_price
    def is_valid_for_return(self) -> bool: return self.__status == TicketStatus.ACTIVE
    def mark_as_refunded(self) -> None:
        if not self.is_valid_for_return(): raise ValueError("Квиток уже повернено")
        self.__status = TicketStatus.REFUNDED

class Refund:
    SECONDS_PER_DAY = 86400
    def __init__(self, refund_id: int, refund_time: datetime, ticket_price: Decimal) -> None:
        self.__refund_id, self.__refund_time, self.__ticket_price = refund_id, refund_time, round_money(ticket_price)
        self.__penalty_percent, self.__penalty_amount, self.__payout_amount, self.__is_force_majeure = Decimal("0"), Decimal("0.00"), self.__ticket_price, False
    def get_penalty_percent(self) -> Decimal: return self.__penalty_percent
    def get_penalty_amount(self) -> Decimal: return self.__penalty_amount
    def get_payout_amount(self) -> Decimal: return self.__payout_amount
    def calculate_penalty(self, departure_time: datetime) -> Decimal:
        delta = (departure_time - self.__refund_time).total_seconds()
        percent = Decimal("1") if delta >= 30 * self.SECONDS_PER_DAY else Decimal("5") if delta >= 15 * self.SECONDS_PER_DAY else Decimal("10") if delta >= 3 * self.SECONDS_PER_DAY else Decimal("30")
        self.__is_force_majeure, self.__penalty_percent = False, percent
        self.__penalty_amount = round_money(self.__ticket_price * percent / Decimal("100"))
        self.__payout_amount = round_money(self.__ticket_price - self.__penalty_amount)
        return self.__penalty_amount
    def apply_force_majeure(self) -> None:
        self.__is_force_majeure, self.__penalty_percent, self.__penalty_amount, self.__payout_amount = True, Decimal("0"), Decimal("0.00"), self.__ticket_price
    def execute_refund(self, ticket: Ticket, seat: Seat) -> bool:
        if not ticket.is_valid_for_return(): return False
        ticket.mark_as_refunded(); seat.unlock()
        return True

class DailyReport:
    def __init__(self, report_id: int, report_date: date, tickets_sold: int, tickets_refunded: int, total_revenue: Decimal, total_refunded: Decimal, payments: list[Payment]) -> None:
        self.__report_id, self.__report_date, self.__tickets_sold, self.__tickets_refunded = report_id, report_date, tickets_sold, tickets_refunded
        self.__total_revenue, self.__total_refunded, self.__payments = round_money(total_revenue), round_money(total_refunded), payments
        self.__cash_discrepancy, self.__discrepancy_note, self.__sent_to_central = Decimal("0.00"), "", False
    def get_tickets_sold(self) -> int: return self.__tickets_sold
    def get_tickets_refunded(self) -> int: return self.__tickets_refunded
    def get_total_revenue(self) -> Decimal: return self.__total_revenue
    def get_total_refunded(self) -> Decimal: return self.__total_refunded
    def get_discrepancy_note(self) -> str: return self.__discrepancy_note
    def calculate_expected_cash(self) -> Decimal:
        total = Decimal("0.00")
        for p in self.__payments:
            if isinstance(p, CashPayment): total += p.get_amount() if p.get_payment_type() == PaymentType.SALE else -p.get_amount()
        return round_money(total)
    def check_discrepancy(self, actual_cash: Decimal) -> Decimal:
        self.__cash_discrepancy = round_money(round_money(actual_cash) - self.calculate_expected_cash())
        return self.__cash_discrepancy
    def add_discrepancy_note(self, note: str) -> None: self.__discrepancy_note = note.strip()
    def send_to_central_db(self) -> bool: self.__sent_to_central = True; return True

class TimeShiftRequest(BaseModel):
    delta_minutes: int

class TimeSetRequest(BaseModel):
    target_time: Optional[str] = None
    reset: bool = False

class SeatLockRequest(BaseModel):
    cashier_id: int = Field(..., gt=0)

class TicketSellRequest(BaseModel):
    seat_id: int = Field(..., gt=0)
    cashier_id: int = Field(..., gt=0)
    full_name: str = Field(..., min_length=2, max_length=120)
    passport_data: str = Field(..., min_length=4, max_length=60)
    contact: str = Field(..., min_length=3, max_length=120)
    payment_method: Literal["CASH", "CARD"]
    cash_received: Optional[float] = Field(default=None, ge=0)
    card_mask: Optional[str] = Field(default=None, max_length=32)

class RefundInitiateRequest(BaseModel):
    ticket_query: str = Field(..., min_length=1, max_length=120)
    cashier_id: int = Field(..., gt=0)

class ForceMajeureRequest(BaseModel):
    duty_shift_code: str = Field(..., min_length=1, max_length=64)

class RefundConfirmRequest(BaseModel):
    cashier_id: int = Field(..., gt=0)
    refund_method: Literal["CASH", "CARD"] = "CASH"
    card_mask: Optional[str] = Field(default=None, max_length=32)

class CloseShiftRequest(BaseModel):
    cashier_id: int = Field(..., gt=0)
    actual_cash: float = Field(..., ge=0)
    discrepancy_note: str = Field(default="", max_length=500)
