from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from models import (
    CloseShiftRequest,
    ForceMajeureRequest,
    RefundConfirmRequest,
    RefundInitiateRequest,
    SeatLockRequest,
    TicketSellRequest,
    TimeSetRequest,
    TimeShiftRequest,
)
from seed import seed_database
from services import (
    ServiceError,
    authorize_force_majeure,
    close_shift,
    confirm_refund,
    get_monitoring_data,
    get_server_time_info,
    get_shift_summary,
    get_trip_seats,
    initiate_refund,
    list_active_tickets,
    list_employees,
    lock_seat,
    search_trips,
    sell_ticket,
    set_server_time,
    shift_server_time,
    unlock_seat,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    seed_database()
    yield


app = FastAPI(title="УЗ КАСА | АРМ", version="2.0.0", lifespan=lifespan)


def run_service(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@app.get("/api/system/time")
def api_get_time():
    return run_service(get_server_time_info)


@app.post("/api/system/time/shift")
def api_shift_time(req: TimeShiftRequest):
    return run_service(shift_server_time, req.delta_minutes)


@app.post("/api/system/time/set")
def api_set_time(req: TimeSetRequest):
    return run_service(set_server_time, req.target_time, req.reset)


@app.get("/api/employees")
def api_list_employees():
    return run_service(list_employees)


@app.get("/api/trips")
def api_search_trips(route: Optional[str] = Query(default=None), date: Optional[str] = Query(default=None), carriage_type: Optional[str] = Query(default=None)):
    return run_service(search_trips, route=route, travel_date=date, carriage_type=carriage_type)


@app.get("/api/trips/{trip_id}/seats")
def api_get_trip_seats(trip_id: int, carriage_type: Optional[str] = Query(default=None)):
    return run_service(get_trip_seats, trip_id=trip_id, carriage_type=carriage_type)


@app.post("/api/seats/{seat_id}/lock")
def api_lock_seat(seat_id: int, req: SeatLockRequest):
    return run_service(lock_seat, seat_id=seat_id, cashier_id=req.cashier_id)


@app.post("/api/seats/{seat_id}/unlock")
def api_unlock_seat(seat_id: int, req: SeatLockRequest):
    return run_service(unlock_seat, seat_id=seat_id, cashier_id=req.cashier_id)


@app.post("/api/tickets/sell")
def api_sell_ticket(req: TicketSellRequest):
    return run_service(sell_ticket, req)


@app.get("/api/tickets/active")
def api_active_tickets():
    return run_service(list_active_tickets)


@app.post("/api/refunds/initiate")
def api_initiate_refund(req: RefundInitiateRequest):
    return run_service(initiate_refund, ticket_query=req.ticket_query, cashier_id=req.cashier_id)


@app.post("/api/refunds/{quote_id}/force-majeure")
def api_force_majeure(quote_id: str, req: ForceMajeureRequest):
    return run_service(authorize_force_majeure, quote_id=quote_id, duty_shift_code=req.duty_shift_code)


@app.post("/api/refunds/{quote_id}/confirm")
def api_confirm_refund(quote_id: str, req: RefundConfirmRequest):
    return run_service(confirm_refund, quote_id=quote_id, req=req)


@app.get("/api/reports/shift-summary")
def api_shift_summary(cashier_id: int = Query(..., gt=0)):
    return run_service(get_shift_summary, cashier_id=cashier_id)


@app.post("/api/reports/close-shift")
def api_close_shift(req: CloseShiftRequest):
    return run_service(close_shift, req)


@app.get("/api/monitoring")
def api_monitoring():
    return run_service(get_monitoring_data)


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_index():
    return FileResponse(str(STATIC_DIR / "index.html"))
