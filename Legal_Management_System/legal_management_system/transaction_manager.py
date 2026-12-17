"""
transaction_manager.py - Legal fee payments, balances and payment status.

Every function takes an open database connection (from database.connect())
as its first argument and returns plain dictionaries.

A payment dictionary has the columns of the transactions table plus the
appointment's reference and client name:
    transaction_id, appointment_id, amount_centavos, receipt_number,
    payment_method, payment_date, notes, appointment_reference, client_name
A blank note is None. receipt_number is the OR (official receipt) number.

Invalid input, a missing or cancelled appointment, an amount above the
remaining balance or a missing payment raises ValueError with a message for
the user. Other database problems (sqlite3.Error) are passed on unchanged.

Rules (Schedryn.md sections 1.4 and 1.7, plus the approved decisions):
- The amount is owed against the appointment's own copied fee
  (fee_centavos), so later changes to the service price never change it.
- total paid = sum of the appointment's payments; balance = fee - total paid.
- Payment status is calculated, never stored: Unpaid (nothing paid),
  Partially Paid (less than the fee), Paid (equal to the fee).
- A payment must be above zero and not more than the balance.
- The OR number is generated automatically, never typed: OR-0001, OR-0002, ...
  It is one more than the highest OR-<digits> number already saved (letter
  case ignored) and is chosen inside the same locked write that saves the
  payment, so two payments can never receive the same number; the UNIQUE rule
  on receipt_number guards it in the database as well. OR numbers typed by
  hand before automatic numbering are kept as they are and never reused.
- The number shown to the lawyer before saving is the number saved: the
  screen passes the number it showed as confirmed_or_number, and if another
  payment took that number in the meantime, nothing is saved and
  OrNumberChanged (a ValueError) gives the number the payment would get now,
  so the screen can ask again.
- Pending, Confirmed and Completed appointments can be paid; Cancelled cannot.
- The payment date and time come from 'now' (the computer's local time when
  the payment is saved, database.TIMESTAMP_FORMAT); there is no backdating.
- check_payment() makes every check of record_payment() except the OR number
  without saving, so the screen can refuse a payment before asking the lawyer
  to confirm it; record_payment() checks everything again inside its lock.
- Payments cannot be edited, deleted, voided or refunded here.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime

import appointment_manager
import database
import validators

NOTES_MAX_LENGTH = 500

_METHOD_MESSAGE = "Please choose a payment method from the approved list."

# Generated OR numbers: the prefix, then the number with at least this many
# digits (OR-0001 ... OR-9999, then OR-10000 and so on).
OR_NUMBER_PREFIX = "OR-"
OR_NUMBER_MIN_DIGITS = 4

_DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class OrNumberChanged(ValueError):
    """
    The OR number the lawyer confirmed was taken by another payment saved in
    the meantime. Nothing was saved. 'confirmed' is the number that was shown;
    'next_number' is the number this payment would receive now.
    """

    def __init__(self, confirmed: str, next_number: str) -> None:
        super().__init__("OR number " + confirmed + " was just used by another payment, "
                         "so this payment would now receive " + next_number + ". "
                         "Nothing was saved. Please confirm the payment again.")
        self.confirmed = confirmed
        self.next_number = next_number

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

def next_or_number(connection: sqlite3.Connection) -> str:
    """
    The OR number the next payment will receive (reading only). The screen
    shows it before the lawyer confirms; record_payment() works it out again
    inside its locked write, so the saved number is always unused, and with
    confirmed_or_number it saves only if the two are the same.
    """
    row = connection.execute(
        "SELECT max(CAST(substr(receipt_number, ?) AS INTEGER)) FROM transactions "
        "WHERE upper(substr(receipt_number, 1, ?)) = ? "
        "AND length(receipt_number) > ? "
        "AND substr(receipt_number, ?) NOT GLOB '*[^0-9]*'",
        (len(OR_NUMBER_PREFIX) + 1, len(OR_NUMBER_PREFIX), OR_NUMBER_PREFIX.upper(),
         len(OR_NUMBER_PREFIX), len(OR_NUMBER_PREFIX) + 1)).fetchone()
    number = (row[0] or 0) + 1
    receipt_number = _or_number_text(number)
    # Never hand out a number already saved in another letter case or with
    # other leading zeros (for example a hand-typed "or-0007").
    while _or_number_used(connection, receipt_number):
        number = number + 1
        receipt_number = _or_number_text(number)
    return receipt_number


def check_payment(connection: sqlite3.Connection, appointment_id: int,
                  amount_text: str, payment_method: str, notes: str = "") -> dict:
    """
    Check a payment without saving it. Returns amount_centavos and
    balance_centavos (the balance before this payment). Raises ValueError
    like record_payment(): a blank or invalid amount or method, notes too
    long, a missing or cancelled appointment, nothing left to pay, or an
    amount above the remaining balance.
    """
    amount_centavos, _, _ = _check_input(amount_text, payment_method, notes)
    balance = _check_can_pay(connection, appointment_id, amount_centavos)
    return {"amount_centavos": amount_centavos, "balance_centavos": balance}


def record_payment(connection: sqlite3.Connection, appointment_id: int,
                   amount_text: str, payment_method: str, notes: str = "",
                   now: datetime | None = None, *,
                   confirmed_or_number: str | None = None) -> dict:
    """
    Check and save one payment for an appointment and give it the next OR
    number. Returns the saved payment (its receipt_number is the OR number);
    call get_payment_summary() for the new total, balance and status.
    'now' is the current date and time (for tests); it becomes payment_date.

    confirmed_or_number is the OR number the lawyer was shown (from
    next_or_number()) when confirming. It does not choose the number: the
    number is always generated here. If the generated number is a different
    one (another payment was saved in between), OrNumberChanged is raised and
    nothing is saved, so the lawyer never sees one number and gets another.
    """
    if now is None:
        now = datetime.now()

    # --- check everything that does not need the database -------------------
    amount_centavos, payment_method, notes = _check_input(amount_text, payment_method,
                                                          notes)
    payment_date = database.timestamp(now)

    # --- recheck and save inside one locked write ---------------------------
    # BEGIN IMMEDIATE (in write_transaction) takes the write lock before any of
    # these checks, so another payment or a cancellation cannot change the
    # balance, the OR numbers or the appointment status before this one is saved.
    with database.write_transaction(connection):
        _check_can_pay(connection, appointment_id, amount_centavos)
        # Chosen last, inside the lock: no other payment can take this number
        # before this one is committed.
        receipt_number = next_or_number(connection)
        if confirmed_or_number is not None and receipt_number != confirmed_or_number:
            raise OrNumberChanged(confirmed_or_number, receipt_number)   # rolled back
        cursor = _insert(connection, (appointment_id, amount_centavos, receipt_number,
                                      payment_method, payment_date, notes))
    return get_payment(connection, cursor.lastrowid)


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _check_input(amount_text: str, payment_method: str,
                 notes: str) -> tuple[int, str, str | None]:
    """Check what was typed; return (amount in centavos, method, notes)."""
    amount_centavos = validators.validate_money_centavos(amount_text, "Payment amount")
    # The database also enforces the approved methods (see database.py);
    # checking here lets check_payment() refuse one before anything is saved.
    payment_method = payment_method.strip()
    if payment_method == "":
        raise ValueError("Payment method is required. Please choose how the client paid.")
    if payment_method not in database.PAYMENT_METHODS:
        raise ValueError(_METHOD_MESSAGE)
    return amount_centavos, payment_method, _check_notes(notes)


def _check_can_pay(connection: sqlite3.Connection, appointment_id: int,
                   amount_centavos: int) -> int:
    """The appointment can receive this amount; returns its balance before it."""
    appointment = appointment_manager.get_appointment(connection, appointment_id)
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
    return balance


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
            raise ValueError(_METHOD_MESSAGE) from error
        raise


def _or_number_text(number: int) -> str:
    """7 -> 'OR-0007'."""
    return OR_NUMBER_PREFIX + str(number).zfill(OR_NUMBER_MIN_DIGITS)


def _or_number_used(connection: sqlite3.Connection, receipt_number: str) -> bool:
    """True if any saved payment has this OR number (letter case ignored)."""
    return connection.execute(
        "SELECT 1 FROM transactions WHERE receipt_number = ? COLLATE NOCASE LIMIT 1",
        (receipt_number,)).fetchone() is not None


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
