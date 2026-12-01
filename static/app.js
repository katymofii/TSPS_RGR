const CAR_NAMES = { PLAZKART: "Плацкарт", COUPE: "Купе", LUX: "Люкс" };
const state = { cashiers: [], activeCashier: null, offsetSec: 0, trips: [], tripId: null, tripDetail: null, carNum: null, lockedSeat: null, refundQuote: null, shift: null, dbData: null, dbTab: "tickets", copyCode: "" };
const $ = (id) => document.getElementById(id);
const fmtMoney = (v) => `${Number(v || 0).toFixed(2)} грн`;
const parseDt = (s) => (s ? new Date(s.replace(" ", "T")) : null);
const vNow = () => new Date(Date.now() + state.offsetSec * 1000);
const fmtDt = (d) => { const p = (n) => String(n).padStart(2, "0"); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`; };
const fmtCd = (s) => `${String(Math.floor(Math.max(0, s) / 60)).padStart(2, "0")}:${String(Math.max(0, s) % 60).padStart(2, "0")}`;
const esc = (t) => String(t ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

async function api(url, opts = {}) {
  const res = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opts });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
}
function toast(msg, type = "info") {
  const el = document.createElement("div"); el.className = `toast toast-${type}`; el.textContent = msg;
  $("toastContainer").appendChild(el); setTimeout(() => el.remove(), 4000);
}
function qrSvg(text, size = 112) {
  const n = 21, g = Array.from({ length: n }, () => Array(n).fill(false));
  const box = (r0, c0) => { for (let r = 0; r < 7; r++) for (let c = 0; c < 7; c++) g[r0 + r][c0 + c] = r === 0 || r === 6 || c === 0 || c === 6 || (r >= 2 && r <= 4 && c >= 2 && c <= 4); };
  box(0, 0); box(0, n - 7); box(n - 7, 0);
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
  for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) if (!((r < 8 && c < 8) || (r < 8 && c >= n - 8) || (r >= n - 8 && c < 8))) { h = Math.imul(h ^ (r * 31 + c * 17), 16777619); g[r][c] = (h & 1) === 1; }
  const s = size / n; let rects = "";
  for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) if (g[r][c]) rects += `<rect x="${(c * s).toFixed(1)}" y="${(r * s).toFixed(1)}" width="${s.toFixed(1)}" height="${s.toFixed(1)}" fill="#33302e"/>`;
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}"><rect width="100%" height="100%" fill="#ffffff"/>${rects}</svg>`;
}
async function syncClock() {
  const info = await api("/api/system/time");
  state.offsetSec = Math.round((parseDt(info.server_time).getTime() - Date.now()) / 1000);
  $("serverTimeDisplay").textContent = fmtDt(vNow());
}
async function shiftClock(mins) {
  try {
    const info = await api("/api/system/time/shift", { method: "POST", body: JSON.stringify({ delta_minutes: mins }) });
    state.offsetSec = Math.round((parseDt(info.server_time).getTime() - Date.now()) / 1000);
    $("serverTimeDisplay").textContent = fmtDt(vNow());
    toast(`Час ЦБД змінено (${mins >= 1440 ? "+1 доба" : `+${mins} хв`})`, "info");
    await loadTrips(); if (state.tripId) await loadSeats(state.tripId, false);
  } catch (e) { toast(e.message, "err"); }
}
async function setClock(target, reset = false) {
  try {
    const info = await api("/api/system/time/set", { method: "POST", body: JSON.stringify({ target_time: target, reset }) });
    state.offsetSec = Math.round((parseDt(info.server_time).getTime() - Date.now()) / 1000);
    $("serverTimeDisplay").textContent = fmtDt(vNow());
    toast(reset ? "Скинуто на реальний час" : `Встановлено: ${info.server_time}`, "info");
    await loadTrips(); if (state.tripId) await loadSeats(state.tripId, false);
  } catch (e) { toast(e.message, "err"); }
}
async function loadEmployees() {
  const list = await api("/api/employees");
  state.cashiers = list.filter((e) => e.role === "CASHIER" && e.active);
  if (!state.activeCashier && state.cashiers.length) state.activeCashier = state.cashiers[0];
  renderCashiers();
}
function renderCashiers() {
  const letters = ["А", "Б"];
  $("cashierSwitcher").innerHTML = state.cashiers.map((c, i) => {
    const act = state.activeCashier && state.activeCashier.employee_id === c.employee_id;
    if (act) $("activeCashierName").textContent = `${c.full_name.split(" ").slice(0, 2).join(" ")} (${c.terminal_id})`;
    return `<button type="button" class="c-btn ${act ? "active" : ""}" data-cid="${c.employee_id}">Касир ${letters[i] || i + 1}</button>`;
  }).join("");
  $("cashierSwitcher").querySelectorAll(".c-btn").forEach((b) => {
    b.onclick = async () => {
      state.activeCashier = state.cashiers.find((c) => c.employee_id === Number(b.dataset.cid));
      state.lockedSeat = null; renderCashiers(); await loadShift();
      if (state.tripId) await loadSeats(state.tripId, false);
      toast(`Оператор: ${state.activeCashier.full_name}`, "info");
    };
  });
}
async function loadShift() {
  if (!state.activeCashier) return;
  const s = await api(`/api/reports/shift-summary?cashier_id=${state.activeCashier.employee_id}`);
  state.shift = s;
  $("kpiShiftSold").textContent = s.tickets_sold; $("kpiShiftRefunded").textContent = s.tickets_refunded;
  $("kpiShiftCash").textContent = `${s.expected_cash.toFixed(0)} ₴`; $("kpiShiftTerminal").textContent = `${s.terminal_id} • ${s.report_date}`;
  $("shiftHeader").textContent = `Зміна: ${s.cashier_name} (${s.terminal_id})`;
  $("repSold").textContent = s.tickets_sold; $("repRef").textContent = s.tickets_refunded;
  $("repCashRev").textContent = fmtMoney(s.cash_revenue); $("repCardRev").textContent = fmtMoney(s.card_revenue);
  $("repCashRef").textContent = fmtMoney(s.cash_refunded); $("repCardRef").textContent = fmtMoney(s.card_refunded);
  $("repPenalty").textContent = fmtMoney(s.total_penalty); $("repExpected").textContent = fmtMoney(s.expected_cash);
  updateDiscrepancy();
}
async function loadTrips() {
  const p = new URLSearchParams();
  if ($("filterRoute").value !== "ALL") p.set("route", $("filterRoute").value);
  if ($("filterDate").value) p.set("date", $("filterDate").value);
  if ($("filterCarriageType").value !== "ALL") p.set("carriage_type", $("filterCarriageType").value);
  const data = await api(`/api/trips?${p.toString()}`);
  state.trips = data.trips; $("kpiFreeSeats").textContent = data.total_free_seats;
  const prev = $("filterRoute").value;
  $("filterRoute").innerHTML = `<option value="ALL">Всі напрямки</option>` + data.routes.map((r) => `<option value="${esc(r)}">${esc(r)}</option>`).join("");
  if ([...$("filterRoute").options].some((o) => o.value === prev)) $("filterRoute").value = prev;
  $("tripsList").innerHTML = state.trips.map((t) => `<div class="trip-item ${t.trip_id === state.tripId ? "selected" : ""}" data-tid="${t.trip_id}"><div class="trip-top"><strong>№${esc(t.train_number)}</strong>${t.is_delayed ? `<span class="badge-delay">ЗАПІЗНЕННЯ</span>` : `<span class="badge-ok">Вчасно</span>`}</div><div><strong>${esc(t.route_name)}</strong></div><div class="muted mono">${esc(t.departure_time)}</div><div class="muted">Вільно: ${t.free_seats}/${t.total_seats}</div></div>`).join("") || `<div class="empty-box">Рейсів не знайдено</div>`;
  $("tripsList").querySelectorAll(".trip-item").forEach((el) => { el.onclick = () => loadSeats(Number(el.dataset.tid), true); });
  if (!state.tripId && state.trips.length) await loadSeats(state.trips[0].trip_id, true);
}
async function loadSeats(tripId, resetCar) {
  const ct = $("filterCarriageType").value;
  state.tripDetail = await api(`/api/trips/${tripId}/seats${ct !== "ALL" ? `?carriage_type=${ct}` : ""}`);
  state.tripId = tripId;
  if (resetCar || !state.tripDetail.carriages.some((c) => c.carriage_number === state.carNum)) state.carNum = state.tripDetail.carriages[0]?.carriage_number || null;
  $("tripsList").querySelectorAll(".trip-item").forEach((el) => el.classList.toggle("selected", Number(el.dataset.tid) === state.tripId));
  renderSeatGrid(); syncLockedSeat(); renderCheckout();
}
function renderSeatGrid() {
  const { trip, carriages } = state.tripDetail;
  $("selectedTripTitle").textContent = `Поїзд №${trip.train_number} «${trip.route_name}»`;
  $("selectedTripMeta").textContent = `Відправлення: ${trip.departure_time} • Прибуття: ${trip.arrival_time}`;
  $("carriageTabs").innerHTML = carriages.map((c) => `<button type="button" class="car-btn ${c.carriage_number === state.carNum ? "active" : ""}" data-c="${c.carriage_number}">Вагон ${c.carriage_number} (${CAR_NAMES[c.carriage_type]}, ${c.base_price.toFixed(0)} ₴)</button>`).join("");
  $("carriageTabs").querySelectorAll(".car-btn").forEach((b) => { b.onclick = () => { state.carNum = Number(b.dataset.c); renderSeatGrid(); }; });
  const car = carriages.find((c) => c.carriage_number === state.carNum);
  if (!car) { $("seatGrid").innerHTML = `<div class="empty-box">Немає вагонів</div>`; return; }
  const now = vNow();
  $("seatGrid").innerHTML = car.seats.map((s) => {
    const cls = s.status === "FREE" ? "seat-free" : s.status === "LOCKED" ? "seat-locked" : "seat-occupied";
    const info = s.status === "FREE" ? `${s.base_price.toFixed(0)} ₴` : s.status === "OCCUPIED" ? "Продане" : `${esc(s.locked_by_terminal_id)} <span class="mono cd" data-until="${esc(s.locked_until)}">${fmtCd(Math.floor((parseDt(s.locked_until) - now) / 1000))}</span>`;
    return `<button type="button" class="seat ${cls}" data-sid="${s.seat_id}" data-st="${s.status}"><span class="seat-num">№${s.seat_number}</span><span>${info}</span></button>`;
  }).join("");
  $("seatGrid").querySelectorAll(".seat").forEach((btn) => {
    btn.onclick = async () => {
      if (btn.dataset.st === "OCCUPIED") return;
      try {
        const res = await api(`/api/seats/${btn.dataset.sid}/lock`, { method: "POST", body: JSON.stringify({ cashier_id: state.activeCashier.employee_id }) });
        state.lockedSeat = { ...res, expired: false }; toast(`Місце №${res.seat_number} заблоковано на 15 хв`, "ok");
        await loadSeats(state.tripId, false); $("cashInput").value = Number(res.base_price).toFixed(2); validateCash();
      } catch (e) { toast(e.message, "err"); await loadSeats(state.tripId, false); }
    };
  });
}
function syncLockedSeat() {
  if (!state.tripDetail || !state.activeCashier) return;
  const seats = state.tripDetail.carriages.flatMap((c) => c.seats);
  const mine = seats.find((s) => s.status === "LOCKED" && s.locked_by_employee_id === state.activeCashier.employee_id);
  if (mine) state.lockedSeat = { ...mine, train_number: state.tripDetail.trip.train_number, route_name: state.tripDetail.trip.route_name, expired: false };
  else if (state.lockedSeat) {
    const cur = seats.find((s) => s.seat_id === state.lockedSeat.seat_id);
    if (cur?.status === "OCCUPIED") state.lockedSeat = null; else if (cur?.status === "FREE") state.lockedSeat.expired = true;
  }
}
function renderCheckout() {
  const has = Boolean(state.lockedSeat);
  $("checkoutEmpty").classList.toggle("hidden", has); $("checkoutWrap").classList.toggle("hidden", !has);
  if (!has) return;
  const s = state.lockedSeat;
  $("checkoutRoute").textContent = `№${s.train_number} ${s.route_name}`; $("checkoutPrice").textContent = fmtMoney(s.base_price);
  $("checkoutSeat").textContent = `Вагон ${s.carriage_number} (${CAR_NAMES[s.carriage_type]}) • Місце №${s.seat_number}`;
  if (!$("cashInput").value) $("cashInput").value = Number(s.base_price).toFixed(2);
  tickTimers(); validateCash();
}
function validateCash() {
  if (!state.lockedSeat) return;
  if (document.querySelector('input[name="payMethod"]:checked').value === "CARD") { $("cashErr").classList.add("hidden"); $("sellSubmitBtn").disabled = false; return; }
  const ok = Number($("cashInput").value || 0) >= Number(state.lockedSeat.base_price);
  $("changeDisplay").textContent = ok ? fmtMoney(Number($("cashInput").value) - Number(state.lockedSeat.base_price)) : "Недостатньо";
  $("cashErr").classList.toggle("hidden", ok); $("sellSubmitBtn").disabled = !ok;
}
function tickTimers() {
  const now = vNow(); $("serverTimeDisplay").textContent = fmtDt(now);
  document.querySelectorAll(".cd[data-until]").forEach((el) => { el.textContent = fmtCd(Math.floor((parseDt(el.dataset.until) - now) / 1000)); });
  if (state.lockedSeat) {
    const rem = Math.floor((parseDt(state.lockedSeat.locked_until) - now) / 1000);
    const exp = rem <= 0 || state.lockedSeat.expired;
    $("checkoutTimer").textContent = exp ? "00:00 (ЧАС МИНУВ)" : fmtCd(rem); $("lockBanner").classList.toggle("expired", exp);
  }
}
async function loadActiveTickets() {
  const list = await api("/api/tickets/active");
  $("activeTicketsSelect").innerHTML = `<option value="">— Активні квитки (${list.length}) —</option>` + list.map((t) => `<option value="${esc(t.ticket_code)}">${esc(t.ticket_code)} | №${esc(t.train_number)} ${esc(t.route_name)} | М.${t.seat_number} | ${t.final_price.toFixed(0)} ₴${t.is_delayed ? " [ЗАПІЗН.]" : ""}</option>`).join("");
}
function renderRefund(q) {
  $("refundCard").classList.remove("hidden"); $("refCode").textContent = q.ticket_code;
  $("refTripInfo").textContent = `• №${q.train_number} ${q.route_name} (Ваг.${q.carriage_number}, М.${q.seat_number})`;
  $("refPassInfo").textContent = `${q.passenger_name} (${q.passport_data})`;
  $("refTime").textContent = q.request_time; $("refDelta").textContent = `До відправлення: ${q.delta_human}`;
  $("refOrigPrice").value = fmtMoney(q.final_price); $("refPenPct").value = `${q.penalty_percent.toFixed(0)}%`;
  $("refPenAmt").value = fmtMoney(q.penalty_amount); $("refPayout").value = fmtMoney(q.payout_amount);
  $("refDelayAlert").classList.toggle("hidden", !q.is_delayed);
  $("fmCheck").checked = q.is_force_majeure; $("fmPanel").classList.toggle("hidden", !q.is_force_majeure);
  $("fmStatus").className = "hidden"; $("dutyCodeInput").value = "";
  $("refMethod").value = q.original_method === "CARD" ? "CARD" : "CASH";
  $("refCardWrap").classList.toggle("hidden", $("refMethod").value !== "CARD"); $("refCardInput").value = q.original_card || "4242";
}
function updateDiscrepancy() {
  if (!state.shift || $("actualCashInput").value === "") { $("discAlert").className = "alert hidden"; $("discReq").classList.add("hidden"); $("discNote").required = false; return; }
  const diff = Math.round((Number($("actualCashInput").value) - Number(state.shift.expected_cash)) * 100) / 100;
  $("discReq").classList.toggle("hidden", diff === 0); $("discNote").required = diff !== 0;
  $("discAlert").className = diff === 0 ? "alert alert-ok" : diff < 0 ? "alert alert-danger" : "alert alert-warn";
  $("discAlert").textContent = diff === 0 ? "Каса сходиться (0.00 грн)." : `${diff < 0 ? "НЕСТАЧА" : "НАДЛИШОК"}: ${fmtMoney(Math.abs(diff))}. Потрібна примітка для акту бухгалтеру.`;
}
async function loadMonitoring() { state.dbData = await api("/api/monitoring"); renderDbTable(state.dbTab); }
function renderDbTable(tab) {
  state.dbTab = tab;
  $("dbTabs").querySelectorAll("button").forEach((b) => { b.className = b.dataset.db === tab ? "btn btn-primary btn-xs" : "btn btn-neutral btn-xs"; });
  const d = state.dbData; if (!d) return;
  const make = (h, rows) => rows.length ? `<table class="tbl"><thead><tr>${h.map((x) => `<th>${x}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>` : `<div class="empty-box">Записів немає</div>`;
  if (tab === "tickets") $("dbTableWrap").innerHTML = make(["Код", "Статус", "Пасажир", "Рейс", "Місце", "Ціна", "Термінал"], d.tickets.map((r) => [`<strong class="mono">${esc(r.ticket_code)}</strong>`, r.status, esc(r.passenger_name), `№${esc(r.train_number)} ${esc(r.route_name)}`, `В.${r.carriage_number} М.${r.seat_number}`, fmtMoney(r.final_price), esc(r.terminal_id)]));
  if (tab === "refunds") $("dbTableWrap").innerHTML = make(["ID", "Квиток", "Час звернення", "Пеня", "Утримано", "Виплата", "Форс-мажор"], d.refunds.map((r) => [r.refund_id, `<strong class="mono">${esc(r.ticket_code)}</strong>`, `<span class="mono">${esc(r.refund_time)}</span>`, `${r.penalty_percent}%`, fmtMoney(r.penalty_amount), `<strong>${fmtMoney(r.payout_amount)}</strong>`, r.is_force_majeure ? esc(r.authorized_by_name || "Так") : "Ні"]));
  if (tab === "payments") $("dbTableWrap").innerHTML = make(["ID", "Тип", "Метод", "Квиток", "Сума", "ПДВ", "ФН РРО", "Звіт"], d.payments.map((r) => [r.payment_id, r.type, r.method, `<span class="mono">${esc(r.ticket_code)}</span>`, fmtMoney(r.amount), fmtMoney(r.vat_amount), `<span class="mono">${esc(r.fiscal_number)}</span>`, r.report_id ? `#${r.report_id}` : "Відкрита"]));
  if (tab === "reports") $("dbTableWrap").innerHTML = make(["#", "Час", "Термінал", "Прод/Пов", "Гот/Карт", "Очікувано", "Факт", "Розбіжність"], d.daily_reports.map((r) => [`#${r.report_id}`, `<span class="mono">${esc(r.created_at)}</span>`, esc(r.terminal_id), `${r.tickets_sold}/${r.tickets_refunded}`, `${r.cash_revenue.toFixed(0)}/${r.card_revenue.toFixed(0)}`, fmtMoney(r.expected_cash), fmtMoney(r.actual_cash), `${fmtMoney(r.cash_discrepancy)} ${esc(r.discrepancy_note || "")}`]));
}
function showModal(title, html, copyCode = "") {
  $("modalTitle").textContent = title; $("modalBody").innerHTML = html; state.copyCode = copyCode;
  $("modalCopyBtn").classList.toggle("hidden", !copyCode); $("modalOverlay").classList.remove("hidden");
}
function bindEvents() {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.onclick = () => {
      document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${btn.dataset.tab}`));
      $("topbarTitle").textContent = btn.dataset.title;
      if (btn.dataset.tab === "sales") { loadTrips(); loadShift(); }
      if (btn.dataset.tab === "refunds") loadActiveTickets();
      if (btn.dataset.tab === "reports") loadShift();
      if (btn.dataset.tab === "monitoring") loadMonitoring();
    };
  });
  document.querySelectorAll("[data-shift]").forEach((b) => { b.onclick = () => shiftClock(Number(b.dataset.shift)); });
  $("applyTimeBtn").onclick = () => $("customTimeInput").value ? setClock($("customTimeInput").value) : toast("Оберіть дату і час", "err");
  $("resetTimeBtn").onclick = () => setClock(null, true);
  $("tripFilterForm").onsubmit = (e) => { e.preventDefault(); loadTrips(); };
  $("resetFilterBtn").onclick = () => { $("filterRoute").value = "ALL"; $("filterDate").value = ""; $("filterCarriageType").value = "ALL"; loadTrips(); };
  $("refreshSeatsBtn").onclick = () => state.tripId && loadSeats(state.tripId, false);
  $("cancelLockBtn").onclick = async () => { try { await api(`/api/seats/${state.lockedSeat.seat_id}/unlock`, { method: "POST", body: JSON.stringify({ cashier_id: state.activeCashier.employee_id }) }); state.lockedSeat = null; toast("Бронь скасовано", "info"); await loadTrips(); await loadSeats(state.tripId, false); } catch (e) { toast(e.message, "err"); } };
  $("fillDemoBtn").onclick = () => { $("pName").value = "Гончаренко Сергій Віталійович"; $("pPassport").value = "КХ 541289"; $("pContact").value = "+380679876543"; };
  document.querySelectorAll('input[name="payMethod"]').forEach((r) => { r.onchange = () => { $("cashBox").classList.toggle("hidden", r.value !== "CASH"); $("cardBox").classList.toggle("hidden", r.value !== "CARD"); validateCash(); }; });
  $("cashInput").oninput = validateCash;
  $("sellForm").onsubmit = async (e) => {
    e.preventDefault();
    const method = document.querySelector('input[name="payMethod"]:checked').value;
    try {
      const r = await api("/api/tickets/sell", { method: "POST", body: JSON.stringify({ seat_id: state.lockedSeat.seat_id, cashier_id: state.activeCashier.employee_id, full_name: $("pName").value, passport_data: $("pPassport").value, contact: $("pContact").value, payment_method: method, cash_received: method === "CASH" ? Number($("cashInput").value) : null, card_mask: method === "CARD" ? $("cardInput").value : null }) });
      state.lockedSeat = null; $("sellForm").reset(); $("cardInput").value = "4242"; $("cashBox").classList.remove("hidden"); $("cardBox").classList.add("hidden");
      showModal("Фіскальний чек продажу РРО", `<div class="receipt"><div class="receipt-grid"><div><div class="r-row"><span>Квиток</span><strong class="mono">${esc(r.ticket_code)}</strong></div><div class="r-row"><span>Пасажир</span><strong>${esc(r.passenger.full_name)}</strong></div><div class="r-row"><span>Поїзд</span><strong>№${esc(r.trip.train_number)} ${esc(r.trip.route_name)}</strong></div><div class="r-row"><span>Місце</span><strong>Вагон ${r.seat.carriage_number}, №${r.seat.seat_number}</strong></div><div class="r-row"><span>ФН РРО</span><strong class="mono">${esc(r.payment.fiscal_number)}</strong></div><div class="r-row"><span>ПДВ 20%</span><strong class="mono">${fmtMoney(r.payment.vat_amount)}</strong></div></div><div class="qr-wrap">${qrSvg(r.ticket_code)}<div class="mono">${esc(r.ticket_code)}</div></div></div><div class="r-total"><span>СПЛАЧЕНО</span><span class="mono">${fmtMoney(r.payment.amount)}</span></div></div>`, r.ticket_code);
      toast(`Квиток ${r.ticket_code} оформлено`, "ok"); await loadTrips(); await loadSeats(state.tripId, false); await loadShift(); await loadActiveTickets();
    } catch (err) { toast(err.message, "err"); if (err.message.includes("Час блокування минув")) { state.lockedSeat = null; await loadTrips(); await loadSeats(state.tripId, false); } }
  };
  $("activeTicketsSelect").onchange = (e) => { if (e.target.value) $("refundInput").value = e.target.value; };
  $("refundSearchForm").onsubmit = async (e) => { e.preventDefault(); try { state.refundQuote = await api("/api/refunds/initiate", { method: "POST", body: JSON.stringify({ ticket_query: $("refundInput").value, cashier_id: state.activeCashier.employee_id }) }); renderRefund(state.refundQuote); toast(`Зафіксовано звернення о ${state.refundQuote.request_time}`, "info"); } catch (err) { state.refundQuote = null; $("refundCard").classList.add("hidden"); toast(err.message, "err"); } };
  $("fmCheck").onchange = (e) => $("fmPanel").classList.toggle("hidden", !e.target.checked);
  $("dutyAuthBtn").onclick = async () => { try { const res = await api(`/api/refunds/${state.refundQuote.quote_id}/force-majeure`, { method: "POST", body: JSON.stringify({ duty_shift_code: $("dutyCodeInput").value }) }); Object.assign(state.refundQuote, res); $("refPenPct").value = "0%"; $("refPenAmt").value = fmtMoney(0); $("refPayout").value = fmtMoney(res.payout_amount); $("fmStatus").className = "alert alert-ok"; $("fmStatus").textContent = `Авторизовано: ${res.authorized_by_name}`; toast("Пеню обнулено (0%)", "ok"); } catch (err) { $("fmStatus").className = "alert alert-danger"; $("fmStatus").textContent = err.message; toast(err.message, "err"); } };
  $("refMethod").onchange = (e) => $("refCardWrap").classList.toggle("hidden", e.target.value !== "CARD");
  $("confirmRefundBtn").onclick = async () => {
    if ($("fmCheck").checked && !state.refundQuote.is_force_majeure) { toast("Спочатку авторизуйте форс-мажор", "err"); return; }
    try {
      const r = await api(`/api/refunds/${state.refundQuote.quote_id}/confirm`, { method: "POST", body: JSON.stringify({ cashier_id: state.activeCashier.employee_id, refund_method: $("refMethod").value, card_mask: $("refMethod").value === "CARD" ? $("refCardInput").value : null }) });
      state.refundQuote = null; $("refundCard").classList.add("hidden"); $("refundInput").value = "";
      showModal("Фіскальний чек повернення РРО", `<div class="receipt"><div class="r-row"><span>Квиток</span><strong class="mono">${esc(r.ticket_code)}</strong></div><div class="r-row"><span>Час звернення</span><strong class="mono">${esc(r.request_time)}</strong></div><div class="r-row"><span>Звільнене місце</span><strong>Вагон ${r.carriage_number}, №${r.seat_number} → FREE</strong></div><div class="r-row"><span>Пеня (${r.penalty_percent}%)</span><strong class="mono">−${fmtMoney(r.penalty_amount)}</strong></div><div class="r-row"><span>ФН РРО</span><strong class="mono">${esc(r.payment.fiscal_number)}</strong></div><div class="r-total"><span>ДО ВИПЛАТИ</span><span class="mono">${fmtMoney(r.payout_amount)}</span></div></div>`);
      toast(`Квиток ${r.ticket_code} повернено, місце FREE`, "ok"); await loadActiveTickets(); await loadTrips(); await loadShift(); if (state.tripId) await loadSeats(state.tripId, false);
    } catch (err) { toast(err.message, "err"); }
  };
  $("refreshShiftBtn").onclick = loadShift;
  $("actualCashInput").oninput = updateDiscrepancy;
  $("fillExpectedBtn").onclick = () => { if (state.shift) { $("actualCashInput").value = state.shift.expected_cash.toFixed(2); updateDiscrepancy(); } };
  $("closeShiftForm").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const r = await api("/api/reports/close-shift", { method: "POST", body: JSON.stringify({ cashier_id: state.activeCashier.employee_id, actual_cash: Number($("actualCashInput").value), discrepancy_note: $("discNote").value }) });
      $("actualCashInput").value = ""; $("discNote").value = "";
      showModal(`Фіскальний Z-звіт #${r.report_id}`, `<div class="receipt"><div class="r-row"><span>Касир</span><strong>${esc(r.cashier_name)} (${esc(r.terminal_id)})</strong></div><div class="r-row"><span>ФН Z-звіту</span><strong class="mono">${esc(r.z_report_fiscal_number)}</strong></div><div class="r-row"><span>Продано / Повернено</span><strong>${r.tickets_sold} / ${r.tickets_refunded}</strong></div><div class="r-row"><span>Готівка / Картка</span><strong class="mono">${fmtMoney(r.cash_revenue)} / ${fmtMoney(r.card_revenue)}</strong></div><div class="r-row"><span>Очікувана готівка</span><strong class="mono">${fmtMoney(r.expected_cash)}</strong></div><div class="r-row"><span>Фактична готівка</span><strong class="mono">${fmtMoney(r.actual_cash)}</strong></div><div class="r-row"><span>Розбіжність</span><strong class="mono">${fmtMoney(r.cash_discrepancy)}</strong></div>${r.discrepancy_note ? `<div class="r-row"><span>Акт бухгалтеру</span><strong>${esc(r.discrepancy_note)}</strong></div>` : ""}</div>`);
      toast(`Z-звіт #${r.report_id} сформовано`, "ok"); await loadShift();
    } catch (err) { toast(err.message, "err"); }
  };
  $("refreshDbBtn").onclick = loadMonitoring;
  $("dbTabs").querySelectorAll("button").forEach((b) => { b.onclick = () => renderDbTable(b.dataset.db); });
  $("modalClose").onclick = $("modalOkBtn").onclick = () => $("modalOverlay").classList.add("hidden");
  $("modalPrintBtn").onclick = () => window.print();
  $("modalCopyBtn").onclick = async () => { try { await navigator.clipboard.writeText(state.copyCode); toast(`Скопійовано: ${state.copyCode}`, "ok"); } catch { toast(state.copyCode, "info"); } };
}
document.addEventListener("DOMContentLoaded", async () => { bindEvents(); await syncClock(); await loadEmployees(); await loadShift(); await loadTrips(); await loadActiveTickets(); setInterval(tickTimers, 1000); });
