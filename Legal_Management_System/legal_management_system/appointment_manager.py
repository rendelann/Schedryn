"""
appointment_manager.py - Booking, conflict of interest, rescheduling, status.

Every function takes an open database connection (from database.connect())
as its first argument. Appointments are returned as plain dictionaries with
the column names of the appointments table plus the joined client_name and
service_name.

Invalid input, a missing record, an unacknowledged conflict of interest or a
forbidden status change raises ValueError with a message for the user.
Database problems (sqlite3.Error) are passed on unchanged.

Rules (Schedryn.md sections 1.3 and 1.7, plus the approved decisions):
- Office hours: an appointment starts at or after OFFICE_OPENS and ends at or
  before OFFICE_CLOSES, on the same day. Any minute may be used; there are no
  weekend or holiday rules. Past dates, and past start times today, are refused.
- End time = start time + the service duration. The service's fee and
  duration are copied into the appointment, so later changes to the service
  never change it.
- Pending and Confirmed appointments block their time slot in the single
  office calendar; back-to-back is allowed; Cancelled and Completed do not block.
- Reference: APT-<booking date YYYYMMDD>-NNNN, numbered from 0001 each day.
- Status: Pending -> Confirmed -> Completed; Pending or Confirmed -> Cancelled.
  Completed and Cancelled are final. An appointment with a recorded payment or
  a notarial register entry cannot be cancelled.
- Appointments are never deleted.
- created_at is when the appointment was booked (database.TIMESTAMP_FORMAT,
  local time), kept apart from appointment_date/start_time (when it takes
  place). Rescheduling and status changes never change it. Appointments
  booked before Schedryn recorded it (schema 1 and 2) have None.

check_booking(), check_reschedule() and check_status_change() check a change
without saving anything, so the screen can ask the lawyer to confirm it
first; the saving functions check everything again inside their locked write.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime

import client_manager
import database
import service_manager
import validators

# The one place where office hours are defined (24-hour HH:MM).
OFFICE_OPENS = "08:00"
OFFICE_CLOSES = "17:00"

LEGAL_MATTER_MAX_LENGTH = 500
ADVERSE_PARTY_MAX_LENGTH = 200

# Common legal matters offered by the booking form's drop-down list, with
# OTHER_LEGAL_MATTER last: choosing it lets the lawyer type any other matter.
# Only a convenience for the screen: legal_matter stays free text (the same
# length rule applies), so typed matters and earlier appointments are kept
# exactly as written. Change this list to suit the office.
OTHER_LEGAL_MATTER = "Others"
LEGAL_MATTER_CHOICES: tuple[str, ...] = (
    "Annulment / Family Law Matter",
    "Collection of Sum of Money",
    "Contract Drafting or Review",
    "Criminal Complaint",
    "Estate Settlement / Inheritance",
    "Labor / Employment Concern",
    "Land Title / Property Concern",
    "Lease or Rental Concern",
    "Preparation of Affidavit",
    "Sale of Property (Deed of Sale)",
    "Special Power of Attorney",
)

# Statuses that keep a time slot taken and that can still be rescheduled.
_ACTIVE_STATUSES = ("Pending", "Confirmed")

# New status -> the statuses it may be reached from. Completed and Cancelled
# are final: nothing leads away from them.
_STATUS_CHANGES: dict[str, tuple[str, ...]] = {
    "Confirmed": ("Pending",),
    "Completed": ("Confirmed",),
    "Cancelled": _ACTIVE_STATUSES,
}

_MINUTES_PER_DAY = 24 * 60

# H:MM or HH:MM, 24-hour, ASCII digits only.
_TIME_PATTERN = re.compile(r"([01]?[0-9]|2[0-3]):([0-5][0-9])")

_SELECT_APPOINTMENTS = (
    "SELECT a.appointment_id, a.appointment_reference, a.client_id, a.service_id, "
    "a.appointment_date, a.start_time, a.end_time, a.fee_centavos, a.duration_min, "
    "a.status, a.legal_matter, a.adverse_party, a.conflict_check, a.created_at, "
    "c.name AS client_name, s.name AS service_name "
    "FROM appointments AS a "
    "JOIN clients AS c ON c.client_id = a.client_id "
    "JOIN services AS s ON s.service_id = a.service_id")


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def get_appointment(connection: sqlite3.Connection, appointment_id: int) -> dict:
    """Return one appointment. Raises ValueError if there is no such appointment."""
    row = connection.execute(
        _SELECT_APPOINTMENTS + " WHERE a.appointment_id = ?",
        (appointment_id,)).fetchone()
    if row is None:
        raise ValueError("No appointment found with ID " + str(appointment_id) + ".")
    return dict(row)


def list_appointments(connection: sqlite3.Connection, search_text: str = "",
                      appointment_date: str = "",
                      client_id: int | None = None) -> list[dict]:
    """
    Return appointments sorted by date and start time.
    - search_text: part of the client name or of the reference (case ignored)
    - appointment_date: only that date (YYYY-MM-DD); blank means every date
    - client_id: only that client's appointments (their history)
    """
    conditions = []
    parameters: list = []
    appointment_date = appointment_date.strip()
    if appointment_date != "":
        conditions.append("a.appointment_date = ?")
        parameters.append(_check_date_format(appointment_date))
    if client_id is not None:
        conditions.append("a.client_id = ?")
        parameters.append(client_id)

    sql = _SELECT_APPOINTMENTS
    if conditions:
        sql = sql + " WHERE " + " AND ".join(conditions)
    sql = sql + " ORDER BY a.appointment_date, a.start_time, a.appointment_id"
    appointments = [dict(row) for row in connection.execute(sql, parameters)]

    # Matched in Python so that letter case is ignored for every alphabet
    # (SQL LIKE only does so for English letters) and % and _ are ordinary.
    search_text = search_text.strip().casefold()
    if search_text == "":
        return appointments
    return [appointment for appointment in appointments
            if search_text in appointment["client_name"].casefold()
            or search_text in appointment["appointment_reference"].casefold()]


def find_conflicts(connection: sqlite3.Connection, client_id: int,
                   adverse_party: str) -> list[str]:
    """
    Return a plain-language line for each possible conflict of interest:
    - the adverse party has the same name as an existing client, or
    - this client was named as the adverse party in any earlier appointment
      (whatever its status, including Cancelled).
    Names match when they are equal after trimming and ignoring letter case
    and extra spaces. An empty list means the check is clear.
    Raises ValueError if the client does not exist or the adverse party is
    the client themself.
    """
    client = client_manager.get_client(connection, client_id)
    adverse_party = _check_adverse_party(adverse_party)
    client_key = _name_key(client["name"])
    conflicts = []

    if adverse_party is not None:
        adverse_key = _name_key(adverse_party)
        if adverse_key == client_key:
            raise ValueError("The adverse party cannot be the client themself.")
        for row in connection.execute(
                "SELECT client_id, name FROM clients ORDER BY client_id"):
            if _name_key(row["name"]) == adverse_key:
                conflicts.append("The adverse party \"" + adverse_party + "\" is a client "
                                 "(client ID " + str(row["client_id"]) + ").")

    for row in connection.execute(
            "SELECT appointment_reference, status, adverse_party FROM appointments "
            "WHERE adverse_party IS NOT NULL ORDER BY appointment_id"):
        if _name_key(row["adverse_party"]) == client_key:
            conflicts.append("\"" + client["name"] + "\" was the adverse party in "
                             "appointment " + row["appointment_reference"]
                             + " (" + row["status"] + ").")
    return conflicts


# ---------------------------------------------------------------------------
# Booking and rescheduling
# ---------------------------------------------------------------------------

def check_booking(connection: sqlite3.Connection, client_id: int, service_id: int,
                  legal_matter: str, adverse_party: str, date_text: str,
                  start_time_text: str, now: datetime | None = None) -> dict:
    """
    Check a booking without saving it. Returns what would be booked:
    client_name, service_name, legal_matter, adverse_party (None if blank),
    appointment_date, start_time, end_time, fee_centavos and duration_min.
    Raises ValueError like create_appointment(). The conflict-of-interest
    check is not made here: find_conflicts() gives it, so the lawyer can be
    asked about it.
    """
    if now is None:
        now = datetime.now()
    legal_matter = _check_legal_matter(legal_matter)
    adverse_party = _check_adverse_party(adverse_party)
    appointment_date, start = _check_date_and_time(date_text, start_time_text, now)
    return _check_booking(connection, client_id, service_id, legal_matter, adverse_party,
                          appointment_date, start, None)


def create_appointment(connection: sqlite3.Connection, client_id: int, service_id: int,
                       legal_matter: str, adverse_party: str, date_text: str,
                       start_time_text: str, conflict_acknowledged: bool = False,
                       now: datetime | None = None) -> dict:
    """
    Book a Pending appointment and return it.

    If find_conflicts() reports anything, the lawyer must have seen the
    warning and chosen to continue (conflict_acknowledged=True); the check is
    then saved as 'Acknowledged', otherwise as 'Clear'.
    'now' is the current date and time (for tests); it decides which dates and
    times are in the past, the booking date in the reference, and created_at.
    """
    if now is None:
        now = datetime.now()
    legal_matter = _check_legal_matter(legal_matter)
    adverse_party = _check_adverse_party(adverse_party)
    appointment_date, start = _check_date_and_time(date_text, start_time_text, now)

    with database.write_transaction(connection):
        # Everything below is checked inside the write lock, so the slot,
        # the reference number and the conflict check cannot change before saving.
        booking = _check_booking(connection, client_id, service_id, legal_matter,
                                 adverse_party, appointment_date, start,
                                 conflict_acknowledged)
        cursor = connection.execute(
            "INSERT INTO appointments (appointment_reference, client_id, service_id, "
            "appointment_date, start_time, end_time, fee_centavos, duration_min, "
            "status, legal_matter, adverse_party, conflict_check, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?, ?, ?, ?)",
            (_next_reference(connection, now), client_id, service_id,
             appointment_date, booking["start_time"], booking["end_time"],
             booking["fee_centavos"], booking["duration_min"], legal_matter,
             adverse_party, booking["conflict_check"], database.timestamp(now)))
    return get_appointment(connection, cursor.lastrowid)


def check_reschedule(connection: sqlite3.Connection, appointment_id: int,
                     date_text: str, start_time_text: str,
                     now: datetime | None = None) -> dict:
    """
    Check a new date and start time without saving. Returns the appointment
    as it is now, plus new_date, new_start_time and new_end_time. Raises
    ValueError like reschedule_appointment().
    """
    if now is None:
        now = datetime.now()
    appointment_date, start = _check_date_and_time(date_text, start_time_text, now)
    return _check_reschedule(connection, appointment_id, appointment_date, start)


def reschedule_appointment(connection: sqlite3.Connection, appointment_id: int,
                           date_text: str, start_time_text: str,
                           now: datetime | None = None) -> dict:
    """
    Move a Pending or Confirmed appointment to a new date and start time.
    The end time is recalculated from the appointment's own duration
    snapshot; the status, reference, fee and created_at are kept.
    """
    if now is None:
        now = datetime.now()
    appointment_date, start = _check_date_and_time(date_text, start_time_text, now)

    with database.write_transaction(connection):
        moved = _check_reschedule(connection, appointment_id, appointment_date, start)
        connection.execute(
            "UPDATE appointments SET appointment_date = ?, start_time = ?, end_time = ? "
            "WHERE appointment_id = ?",
            (moved["new_date"], moved["new_start_time"], moved["new_end_time"],
             appointment_id))
    return get_appointment(connection, appointment_id)


# ---------------------------------------------------------------------------
# Status changes
# ---------------------------------------------------------------------------

def check_status_change(connection: sqlite3.Connection, appointment_id: int,
                        new_status: str) -> dict:
    """
    Check that the appointment may be changed to new_status ('Confirmed',
    'Completed' or 'Cancelled') without saving. Returns the appointment as it
    is now; raises ValueError if the change is not allowed (for example a
    final status, or a cancellation stopped by a payment).
    """
    if new_status not in _STATUS_CHANGES:
        raise ValueError("An appointment cannot be changed to " + new_status + ".")
    appointment = get_appointment(connection, appointment_id)
    allowed_from = _STATUS_CHANGES[new_status]
    if appointment["status"] not in allowed_from:
        raise ValueError("Only " + " or ".join(allowed_from) + " appointments can be "
                         "changed to " + new_status + " (this one is "
                         + appointment["status"] + ").")
    if new_status == "Cancelled":
        _check_can_cancel(connection, appointment_id)
    return appointment


def confirm_appointment(connection: sqlite3.Connection, appointment_id: int) -> dict:
    """Pending -> Confirmed. Never records a payment."""
    return _change_status(connection, appointment_id, "Confirmed")


def complete_appointment(connection: sqlite3.Connection, appointment_id: int) -> dict:
    """Confirmed -> Completed."""
    return _change_status(connection, appointment_id, "Completed")


def cancel_appointment(connection: sqlite3.Connection, appointment_id: int) -> dict:
    """
    Pending or Confirmed -> Cancelled, which frees the time slot. Refused if
    the appointment has a recorded payment or a notarial register entry.
    """
    return _change_status(connection, appointment_id, "Cancelled")


def cancellation_block_reason(connection: sqlite3.Connection,
                              appointment_id: int) -> str | None:
    """
    Why the appointment can never be cancelled, or None if nothing stops it:
    a recorded payment, or a link from the permanent notarial register.
    The screens use it to grey out Cancel and say why; cancel_appointment()
    applies the same rule (and the status rule) again when saving.
    """
    if connection.execute("SELECT 1 FROM transactions WHERE appointment_id = ? LIMIT 1",
                          (appointment_id,)).fetchone() is not None:
        return "This appointment has a recorded payment and cannot be cancelled."
    if connection.execute("SELECT 1 FROM notarial_register WHERE appointment_id = ? LIMIT 1",
                          (appointment_id,)).fetchone() is not None:
        return ("This appointment is linked to a notarial register entry "
                "and cannot be cancelled.")
    return None


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _change_status(connection: sqlite3.Connection, appointment_id: int,
                   new_status: str) -> dict:
    with database.write_transaction(connection):
        check_status_change(connection, appointment_id, new_status)
        connection.execute("UPDATE appointments SET status = ? WHERE appointment_id = ?",
                           (new_status, appointment_id))
    return get_appointment(connection, appointment_id)


def _check_booking(connection: sqlite3.Connection, client_id: int, service_id: int,
                   legal_matter: str, adverse_party: str | None, appointment_date: str,
                   start: int, conflict_acknowledged: bool | None) -> dict:
    """The checks of a booking that need the database (see check_booking).
    conflict_acknowledged None: the conflict-of-interest check is left out."""
    client = client_manager.get_client(connection, client_id)          # must exist
    service = service_manager.get_service(connection, service_id)
    if service["status"] != "Active":
        raise ValueError("The service \"" + service["name"] + "\" is inactive "
                         "and cannot be booked.")

    conflict_check = None
    if conflict_acknowledged is not None:
        conflicts = find_conflicts(connection, client_id, adverse_party or "")
        if conflicts and not conflict_acknowledged:
            raise ValueError("Possible conflict of interest: " + " ".join(conflicts)
                             + " The lawyer must acknowledge it before booking.")
        conflict_check = "Acknowledged" if conflicts else "Clear"

    start_time, end_time = _schedule(start, service["duration_min"])
    _check_slot_is_free(connection, appointment_date, start_time, end_time)
    return {"client_name": client["name"], "service_name": service["name"],
            "legal_matter": legal_matter, "adverse_party": adverse_party,
            "appointment_date": appointment_date, "start_time": start_time,
            "end_time": end_time, "fee_centavos": service["price_centavos"],
            "duration_min": service["duration_min"], "conflict_check": conflict_check}


def _check_reschedule(connection: sqlite3.Connection, appointment_id: int,
                      appointment_date: str, start: int) -> dict:
    """The checks of a reschedule that need the database (see check_reschedule)."""
    appointment = get_appointment(connection, appointment_id)
    if appointment["status"] not in _ACTIVE_STATUSES:
        raise ValueError("Only Pending or Confirmed appointments can be rescheduled "
                         "(this one is " + appointment["status"] + ").")
    start_time, end_time = _schedule(start, appointment["duration_min"])
    _check_slot_is_free(connection, appointment_date, start_time, end_time,
                        appointment_id)
    return dict(appointment, new_date=appointment_date, new_start_time=start_time,
                new_end_time=end_time)


def _check_can_cancel(connection: sqlite3.Connection, appointment_id: int) -> None:
    reason = cancellation_block_reason(connection, appointment_id)
    if reason is not None:
        raise ValueError(reason)


def _check_legal_matter(legal_matter: str) -> str:
    legal_matter = legal_matter.strip()
    if legal_matter == "":
        raise ValueError("Legal matter is required.")
    if len(legal_matter) > LEGAL_MATTER_MAX_LENGTH:
        raise ValueError("Legal matter must be " + str(LEGAL_MATTER_MAX_LENGTH)
                         + " characters or fewer.")
    return legal_matter


def _check_adverse_party(adverse_party: str) -> str | None:
    """Optional: returns the trimmed name, or None when left blank."""
    adverse_party = adverse_party.strip()
    if len(adverse_party) > ADVERSE_PARTY_MAX_LENGTH:
        raise ValueError("Adverse party must be " + str(ADVERSE_PARTY_MAX_LENGTH)
                         + " characters or fewer.")
    return adverse_party or None


def _name_key(name: str) -> str:
    """Name for comparison: trimmed, single spaces, letter case ignored."""
    return " ".join(name.split()).casefold()


def _check_date_format(date_text: str) -> str:
    """A real date written YYYY-MM-DD (past dates allowed; used for listing)."""
    try:
        return datetime.strptime(date_text, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise ValueError("Date must be a real date in the format YYYY-MM-DD "
                         "(example: 2026-12-15).") from None


def _check_date_and_time(date_text: str, start_time_text: str,
                         now: datetime) -> tuple[str, int]:
    """Return (date 'YYYY-MM-DD', start in minutes after midnight); no past times."""
    appointment_date = validators.validate_date(date_text, now.date())   # not in the past
    start = _time_to_minutes(start_time_text)
    if appointment_date == now.strftime("%Y-%m-%d") and start < now.hour * 60 + now.minute:
        raise ValueError("The start time " + _minutes_to_time(start)
                         + " has already passed today.")
    return appointment_date, start


def _time_to_minutes(time_text: str) -> int:
    """'9:05' or '09:05' (24-hour) -> 545 minutes after midnight."""
    text = time_text.strip()
    if text == "":
        raise ValueError("Start time is required.")
    match = _TIME_PATTERN.fullmatch(text)
    if match is None:
        raise ValueError("Start time must use the 24-hour format HH:MM (example: 09:30).")
    return int(match.group(1)) * 60 + int(match.group(2))


def _minutes_to_time(minutes: int) -> str:
    return str(minutes // 60).zfill(2) + ":" + str(minutes % 60).zfill(2)


def _schedule(start: int, duration_min: int) -> tuple[str, str]:
    """Return (start_time, end_time) if the appointment fits the office day."""
    end = start + duration_min
    if end >= _MINUTES_PER_DAY:
        raise ValueError("Overnight appointments are not supported.")
    opens = _time_to_minutes(OFFICE_OPENS)
    closes = _time_to_minutes(OFFICE_CLOSES)
    if start < opens or end > closes:
        raise ValueError("Appointments must start at or after " + OFFICE_OPENS
                         + " and end by " + OFFICE_CLOSES + ". This "
                         + str(duration_min) + "-minute appointment would run from "
                         + _minutes_to_time(start) + " to " + _minutes_to_time(end) + ".")
    return _minutes_to_time(start), _minutes_to_time(end)


def _check_slot_is_free(connection: sqlite3.Connection, appointment_date: str,
                        start_time: str, end_time: str,
                        appointment_id: int | None = None) -> None:
    """Refuse a time that overlaps a Pending or Confirmed appointment (back-to-back is fine)."""
    row = connection.execute(
        "SELECT appointment_reference, start_time, end_time FROM appointments "
        "WHERE appointment_date = ? AND status IN ('Pending', 'Confirmed') "
        "AND start_time < ? AND end_time > ? AND appointment_id IS NOT ? "
        "ORDER BY start_time LIMIT 1",
        (appointment_date, end_time, start_time, appointment_id)).fetchone()
    if row is not None:
        raise ValueError("Time slot already taken: appointment " + row["appointment_reference"]
                         + " runs from " + row["start_time"] + " to " + row["end_time"]
                         + " on " + appointment_date + ".")


def _next_reference(connection: sqlite3.Connection, now: datetime) -> str:
    """APT-YYYYMMDD-NNNN for the booking date; call inside the write transaction."""
    prefix = "APT-" + now.strftime("%Y%m%d") + "-"
    row = connection.execute(
        "SELECT max(appointment_reference) FROM appointments "
        "WHERE substr(appointment_reference, 1, ?) = ?",
        (len(prefix), prefix)).fetchone()
    number = 1 if row[0] is None else int(row[0][len(prefix):]) + 1
    if number > 9999:
        raise ValueError("No more appointment references are available for "
                         + now.strftime("%Y-%m-%d") + ".")
    return prefix + str(number).zfill(4)
