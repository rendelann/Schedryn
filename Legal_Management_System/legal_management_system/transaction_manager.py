"""
transaction_manager.py - Legal fee payments, balances and payment status.

Every function takes an open database connection (from database.connect())
as its first argument and returns plain dictionaries.

A payment dictionary has the columns of the transactions table plus the
appointment's reference and client name:
    transaction_id, appointment_id, amount_centavos, receipt_number,
    payment_method, payment_date, notes, appointment_reference, client_name
A blank note is None. receipt_number is the OR (official receipt) number.

Invalid input, an OR number already used, a missing or cancelled appointment,
an amount above the remaining balance or a missing payment raises ValueError
with a message for the user. Other database problems (sqlite3.Error) are
passed on unchanged.

Rules (Schedryn.md sections 1.4 and 1.7, plus the approved decisions):
- The amount is owed against the appointment's own copied fee
  (fee_centavos), so later changes to the service price never change it.
- total paid = sum of the appointment's payments; balance = fee - total paid.
- Payment status is calculated, never stored: Unpaid (nothing paid),
  Partially Paid (less than the fee), Paid (equal to the fee).
- A payment must be above zero and not more than the balance.
- The OR number is used once across all payments (letter case ignored).
- Pending, Confirmed and Completed appointments can be paid; Cancelled cannot.
- The payment date and time come from 'now'; there is no backdating.
- Payments cannot be edited, deleted, voided or refunded here.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime

import appointment_manager
import database
import validators

OR_NUMBER_MAX_LENGTH = 30
NOTES_MAX_LENGTH = 500

# ASCII letters, digits, hyphen and slash only, e.g. OR-0001 or 2026/0001.
_OR_NUMBER_PATTERN = re.compile(r"[A-Za-z0-9/-]+")
_DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

_SELECT_PAYMENTS = (
    "SELECT t.transaction_id, t.appointment_id, t.amount_centavos, t.receipt_number, "
    "t.payment_method, t.payment_date, t.notes, "
    "a.appointment_reference, c.name AS client_name "
    "FROM transactions AS t "
    "JOIN appointments AS a ON a.appointment_id = t.appointment_id "
    "JOIN clients AS c ON c.client_id = a.client_id")


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def get_payment(connection: sqlite3.Connection, transaction_id: int) -> dict:
    """Return one payment. Raises ValueError if there is no such payment."""
    row = connection.execute(_SELECT_PAYMENTS + " WHERE t.transaction_id = ?",
                             (transaction_id,)).fetchone()
    if row is None:
        raise ValueError("No payment found with ID " + str(transaction_id) + ".")
    return dict(row)


def list_payments(connection: sqlite3.Connection, appointment_id: int | None = None,
                  search_text: str = "", payment_date: str = "") -> list[dict]:
    """
    Return payments sorted by payment date and time (then by ID).
    - appointment_id: only that appointment's payments
    - search_text: part of the OR number, client name or appointment
      reference (case ignored)
    - payment_date: only payments made on that date (YYYY-MM-DD)
    """
    conditions = []
    parameters: list = []
    if appointment_id is not None:
        conditions.append("t.appointment_id = ?")
        parameters.append(appointment_id)
    payment_date = payment_date.strip()
    if payment_date != "":
        conditions.append("substr(t.payment_date, 1, 10) = ?")
        parameters.append(_check_date_filter(payment_date))

    sql = _SELECT_PAYMENTS
    if conditions:
        sql = sql + " WHERE " + " AND ".join(conditions)
    sql = sql + " ORDER BY t.payment_date, t.transaction_id"
    payments = [dict(row) for row in connection.execute(sql, parameters)]

    # Matched in Python so that letter case is ignored for every alphabet
    # (SQL LIKE only does so for English letters) and % and _ are ordinary.
    search_text = search_text.strip().casefold()
    if search_text == "":
        return payments
    return [payment for payment in payments
            if search_text in payment["receipt_number"].casefold()
            or search_text in payment["client_name"].casefold()
            or search_text in payment["appointment_reference"].casefold()]


def get_payment_summary(connection: sqlite3.Connection, appointment_id: int) -> dict:
    """
    Return what the payment screen shows for one appointment:
        appointment_id, appointment_reference, client_name, service_name,
        appointment_status, fee_centavos, total_paid_centavos,
        balance_centavos, payment_status, payment_count
    Raises ValueError if there is no such appointment.
    """
    appointment = appointment_manager.get_appointment(connection, appointment_id)
    total_paid, payment_count = _paid_so_far(connection, appointment_id)
    return _summary(appointment, total_paid, payment_count)


def get_payment_summaries(connection: sqlite3.Connection,
                          appointments: list[dict]) -> dict[int, dict]:
    """
    Return the payment summary of many appointments at once, by
    appointment_id, each exactly as get_payment_summary() gives it.

    'appointments' are appointment records as list_appointments() or
    get_appointment() return them. The payments of all of them are added up
    in one query, so a long appointment list does not need one query per
    appointment.
    """
    if not appointments:
        return {}
    paid = {row[0]: (row[1], row[2]) for row in connection.execute(
        "SELECT appointment_id, sum(amount_centavos), count(*) FROM transactions "
        "GROUP BY appointment_id")}
    summaries = {}
    for appointment in appointments:
        total_paid, payment_count = paid.get(appointment["appointment_id"], (0, 0))
        summaries[appointment["appointment_id"]] = _summary(appointment, total_paid,
                                                            payment_count)
    return summaries


def _summary(appointment: dict, total_paid: int, payment_count: int) -> dict:
    """The payment summary of one appointment, given what has been paid."""
    fee = appointment["fee_centavos"]
    return {
        "appointment_id": appointment["appointment_id"],
        "appointment_reference": appointment["appointment_reference"],
        "client_name": appointment["client_name"],
        "service_name": appointment["service_name"],
        "appointment_status": appointment["status"],
        "fee_centavos": fee,
        "total_paid_centavos": total_paid,
        "balance_centavos": fee - total_paid,
        "payment_status": _payment_status(total_paid, fee),
        "payment_count": payment_count,
    }


# ---------------------------------------------------------------------------
# Recording a payment
# ---------------------------------------------------------------------------

def record_payment(connection: sqlite3.Connection, appointment_id: int,
                   amount_text: str, payment_method: str, receipt_number: str,
                   notes: str = "", now: datetime | None = None) -> dict:
    """
    Check and save one payment for an appointment. Returns the saved payment;
    call get_payment_summary() for the new total, balance and status.
    'now' is the current date and time (for tests); it becomes payment_date.
    """
    if now is None:
        now = datetime.now()

    # --- check everything that does not need the database -------------------
    amount_centavos = validators.validate_money_centavos(amount_text, "Amount")
    receipt_number = _check_or_number(receipt_number)
    # The approved methods are enforced by the database itself (see
    # database.py); _insert turns a refusal into a ValueError.
    payment_method = payment_method.strip()
    if payment_method == "":
        raise ValueError("Payment method is required.")
    notes = _check_notes(notes)
    payment_date = now.strftime("%Y-%m-%d %H:%M:%S")

    # --- recheck and save inside one locked write ---------------------------
    # BEGIN IMMEDIATE (in write_transaction) takes the write lock before any of
    # these checks, so another payment or a cancellation cannot change the
    # balance, the OR numbers or the appointment status before this one is saved.
    with database.write_transaction(connection):
        appointment = appointment_manager.get_appointment(connection, appointment_id)
        used = connection.execute(
            "SELECT receipt_number FROM transactions "
            "WHERE receipt_number = ? COLLATE NOCASE LIMIT 1",
            (receipt_number,)).fetchone()
        if used is not None:
            raise ValueError("OR number " + receipt_number + " has already been used"
                             + ("" if used[0] == receipt_number else " (as " + used[0] + ")")
                             + ".")
        if appointment["status"] == "Cancelled":
            raise ValueError("Appointment " + appointment["appointment_reference"]
                             + " is cancelled and cannot receive payments.")
        total_paid, _ = _paid_so_far(connection, appointment_id)
        balance = appointment["fee_centavos"] - total_paid
        if balance <= 0:
            raise ValueError("Appointment " + appointment["appointment_reference"]
                             + " is already fully paid.")
        if amount_centavos > balance:
            raise ValueError("The amount " + _pesos(amount_centavos) + " is more than the "
                             "remaining balance of " + _pesos(balance) + ".")
        cursor = _insert(connection, (appointment_id, amount_centavos, receipt_number,
                                      payment_method, payment_date, notes))
    return get_payment(connection, cursor.lastrowid)


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _paid_so_far(connection: sqlite3.Connection, appointment_id: int) -> tuple[int, int]:
    """Return (total paid in centavos, number of payments) for an appointment."""
    row = connection.execute(
        "SELECT coalesce(sum(amount_centavos), 0), count(*) FROM transactions "
        "WHERE appointment_id = ?", (appointment_id,)).fetchone()
    return row[0], row[1]


def _payment_status(total_paid: int, fee: int) -> str:
    if total_paid == 0:
        return "Unpaid"
    if total_paid < fee:
        return "Partially Paid"
    return "Paid"


def _insert(connection: sqlite3.Connection, values: tuple) -> sqlite3.Cursor:
    """Insert a payment; report a payment method the database refuses as ValueError."""
    try:
        return connection.execute(
            "INSERT INTO transactions (appointment_id, amount_centavos, receipt_number, "
            "payment_method, payment_date, notes) VALUES (?, ?, ?, ?, ?, ?)", values)
    except sqlite3.IntegrityError as error:
        if str(error).startswith("CHECK constraint failed: payment_method"):
            raise ValueError("Please choose a payment method from the approved list.") from error
        raise


def _check_or_number(receipt_number: str) -> str:
    """Required, trimmed, at most 30 ASCII letters, digits, hyphens or slashes."""
    receipt_number = receipt_number.strip()
    if receipt_number == "":
        raise ValueError("OR number is required.")
    if len(receipt_number) > OR_NUMBER_MAX_LENGTH:
        raise ValueError("OR number must be " + str(OR_NUMBER_MAX_LENGTH)
                         + " characters or fewer.")
    if _OR_NUMBER_PATTERN.fullmatch(receipt_number) is None:
        raise ValueError("OR number may contain only English letters, digits, "
                         "hyphens (-) and slashes (/), with no spaces.")
    return receipt_number


def _check_notes(notes: str) -> str | None:
    """Optional, trimmed, at most 500 characters; blank gives None."""
    notes = notes.strip()
    if len(notes) > NOTES_MAX_LENGTH:
        raise ValueError("Notes must be " + str(NOTES_MAX_LENGTH) + " characters or fewer.")
    return notes or None


def _check_date_filter(date_text: str) -> str:
    """A real date written YYYY-MM-DD with English digits."""
    try:
        if _DATE_PATTERN.fullmatch(date_text) is None:
            raise ValueError
        return datetime.strptime(date_text, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise ValueError("Payment date must be a real date in the format YYYY-MM-DD "
                         "(example: 2026-12-02).") from None


def _pesos(centavos: int) -> str:
    """150050 -> '₱1,500.50' (for messages)."""
    return "₱" + format(centavos // 100, ",") + "." + str(centavos % 100).zfill(2)
