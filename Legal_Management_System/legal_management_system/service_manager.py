"""
service_manager.py - Legal services: list, add, update, activate, deactivate.

Every function takes an open database connection (from database.connect())
as its first argument and returns plain dictionaries with the column names of
the services table:
    service_id, name, category, price_centavos, duration_min, status, created_at
created_at is when the service was added (database.TIMESTAMP_FORMAT, local
time); updates and status changes never change it. Services added before
Schedryn recorded it (schema 1 and 2) have None.

check_service() and check_status_change() check a change without saving
anything, so the screen can ask the lawyer to confirm it first; the saving
functions check everything again inside their locked write.

Invalid input, a duplicate name or a missing service raises ValueError with a
message for the user. Database problems (sqlite3.Error) are passed on.

Services are never deleted; deactivate a service instead. Changing a service
never changes past appointments, which keep their own fee and duration.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime

import database
import validators

NAME_MAX_LENGTH = 100

_CATEGORY_MESSAGE = "Please choose a category from the approved list."

_SERVICE_COLUMNS = ("service_id, name, category, price_centavos, duration_min, status, "
                    "created_at")


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def list_services(connection: sqlite3.Connection,
                  active_only: bool = False) -> list[dict]:
    """Return all services (or only the active ones), sorted by name."""
    sql = "SELECT " + _SERVICE_COLUMNS + " FROM services"
    if active_only:
        sql = sql + " WHERE status = 'Active'"
    sql = sql + " ORDER BY name COLLATE NOCASE, service_id"
    return [dict(row) for row in connection.execute(sql)]


def get_service(connection: sqlite3.Connection, service_id: int) -> dict:
    """Return one service. Raises ValueError if there is no such service."""
    row = connection.execute(
        "SELECT " + _SERVICE_COLUMNS + " FROM services WHERE service_id = ?",
        (service_id,)).fetchone()
    if row is None:
        raise ValueError("No service found with ID " + str(service_id) + ".")
    return dict(row)


# ---------------------------------------------------------------------------
# Checking and saving
# ---------------------------------------------------------------------------

def check_service(connection: sqlite3.Connection, name: str, category: str,
                  fee_text: str, duration_text: str,
                  service_id: int | None = None) -> dict:
    """
    Check typed service details without saving (service_id: the service being
    edited, or None for a new one). Returns them cleaned as they would be
    saved: name, category, price_centavos, duration_min. Raises ValueError
    like add_service() and update_service().
    """
    name, category, price_centavos, duration_min = _check_details(
        name, category, fee_text, duration_text)
    if service_id is not None:
        get_service(connection, service_id)            # must exist
    _check_name_is_free(connection, name, service_id)
    return {"name": name, "category": category, "price_centavos": price_centavos,
            "duration_min": duration_min}


def check_status_change(connection: sqlite3.Connection, service_id: int,
                        activate: bool) -> dict:
    """Check that a service can be activated (or deactivated) without saving.
    Returns the service as it is now; raises ValueError if it is already so."""
    service = get_service(connection, service_id)
    _check_new_status(service, "Active" if activate else "Inactive")
    return service


def add_service(connection: sqlite3.Connection, name: str, category: str,
                fee_text: str, duration_text: str,
                now: datetime | None = None) -> dict:
    """Check the details and save a new, Active service. Returns it.
    'now' (default: the current local time) becomes created_at."""
    name, category, price_centavos, duration_min = _check_details(
        name, category, fee_text, duration_text)
    with database.write_transaction(connection):
        _check_name_is_free(connection, name)
        cursor = _run_save(
            connection,
            "INSERT INTO services (name, category, price_centavos, duration_min, status, "
            "created_at) VALUES (?, ?, ?, ?, 'Active', ?)",
            (name, category, price_centavos, duration_min, database.timestamp(now)))
    return get_service(connection, cursor.lastrowid)


def update_service(connection: sqlite3.Connection, service_id: int, name: str,
                   category: str, fee_text: str, duration_text: str) -> dict:
    """Replace a service's name, category, fee and duration (created_at and
    the status are kept). Returns it."""
    name, category, price_centavos, duration_min = _check_details(
        name, category, fee_text, duration_text)
    with database.write_transaction(connection):
        get_service(connection, service_id)            # must exist
        _check_name_is_free(connection, name, service_id)
        _run_save(
            connection,
            "UPDATE services SET name = ?, category = ?, price_centavos = ?, "
            "duration_min = ? WHERE service_id = ?",
            (name, category, price_centavos, duration_min, service_id))
    return get_service(connection, service_id)


def activate_service(connection: sqlite3.Connection, service_id: int) -> dict:
    """Make a service available for booking again. Returns it."""
    return _change_status(connection, service_id, "Active")


def deactivate_service(connection: sqlite3.Connection, service_id: int) -> dict:
    """Stop a service from being booked; its history is kept. Returns it."""
    return _change_status(connection, service_id, "Inactive")


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _change_status(connection: sqlite3.Connection, service_id: int,
                   new_status: str) -> dict:
    with database.write_transaction(connection):
        _check_new_status(get_service(connection, service_id), new_status)
        connection.execute("UPDATE services SET status = ? WHERE service_id = ?",
                           (new_status, service_id))
    return get_service(connection, service_id)


def _check_new_status(service: dict, new_status: str) -> None:
    if service["status"] == new_status:
        raise ValueError("This service is already " + new_status.lower() + ".")


def _check_details(name: str, category: str, fee_text: str,
                   duration_text: str) -> tuple[str, str, int, int]:
    """Check the typed details; return (name, category, centavos, minutes)."""
    name = name.strip()
    if name == "":
        raise ValueError("Service name is required.")
    if len(name) > NAME_MAX_LENGTH:
        raise ValueError("Service name must be " + str(NAME_MAX_LENGTH)
                         + " characters or fewer.")

    # The database also enforces the approved categories (see database.py);
    # checking here lets check_service() refuse one before anything is saved.
    category = category.strip()
    if category == "":
        raise ValueError("Category is required.")
    if category not in database.SERVICE_CATEGORIES:
        raise ValueError(_CATEGORY_MESSAGE)

    return (name, category, validators.validate_money_centavos(fee_text, "Fee"),
            _duration_to_minutes(duration_text))


def _duration_to_minutes(duration_text: str) -> int:
    """A positive whole number of minutes, e.g. '90' -> 90."""
    text = duration_text.strip()
    if text == "":
        raise ValueError("Duration is required.")
    if not re.fullmatch(r"[0-9]+", text):
        raise ValueError("Duration must be a whole number of minutes (example: 60).")
    minutes = int(text)
    if minutes <= 0:
        raise ValueError("Duration must be greater than zero.")
    if minutes > validators.LARGEST_STORABLE_NUMBER:
        raise ValueError("Duration is too large to be saved.")
    return minutes


def _check_name_is_free(connection: sqlite3.Connection, name: str,
                        service_id: int | None = None) -> None:
    """Raise ValueError if another service already uses this name (any letter case)."""
    # The name column is COLLATE NOCASE, so '=' ignores letter case.
    row = connection.execute(
        "SELECT name FROM services WHERE name = ? AND service_id IS NOT ?",
        (name, service_id)).fetchone()
    if row is not None:
        raise ValueError("A service named \"" + row["name"] + "\" already exists.")


def _run_save(connection: sqlite3.Connection, sql: str,
              parameters: tuple) -> sqlite3.Cursor:
    """Run an INSERT/UPDATE; report a category the database refuses as ValueError."""
    try:
        return connection.execute(sql, parameters)
    except sqlite3.IntegrityError as error:
        if str(error).startswith("CHECK constraint failed: category"):
            raise ValueError(_CATEGORY_MESSAGE) from error
        raise
