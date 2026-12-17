"""
client_manager.py - Client records: list and search, view, add, update.

Every function takes an open database connection (from database.connect())
as its first argument and returns plain dictionaries with the column names of
the clients table:
    client_id, name, client_type, contact, email, address, created_at
A blank e-mail or address is stored as NULL and returned as None.
created_at is when the client was added (database.TIMESTAMP_FORMAT, local
time); an update never changes it. Clients added before Schedryn recorded it
(schema 1 and 2) have None.

check_client() checks typed details without saving anything, so the screen
can show the cleaned details in its confirmation before the lawyer saves;
add_client() and update_client() check them again when saving.

Invalid input or a missing client raises ValueError with a message for the
user. Database problems (sqlite3.Error) are passed on unchanged.

Clients are never deleted here; the database also refuses to delete a client
who has appointments. Two clients may share a name or a contact number.

Accepted contact numbers (spaces, dashes and parentheses are ignored):
- Mobile:    09XX XXX XXXX or +63 9XX XXX XXXX     -> saved as 09XXXXXXXXX
- Landline, Metro Manila: (02) 8XXX XXXX, i.e. 02 + 8 digits,
            or +63 2 XXXX XXXX                       -> saved as 02XXXXXXXX
- Landline, provincial: (0AA) XXX XXXX, i.e. 0 + 2-digit area code
            starting with 3 to 8 + 7 digits, or +63 AA XXX XXXX
                                                     -> saved as 0AAXXXXXXX
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime

import database
import validators

NAME_MAX_LENGTH = 100
ADDRESS_MAX_LENGTH = 500

# Allowed in names besides letters, digits and spaces, so that both people
# ("Ma. Teresa D'Souza") and businesses ("ABC Holdings, Inc. (Cebu) & Co.")
# can be written. ’ is the typographic apostrophe often pasted from documents.
NAME_PUNCTUATION = ".,-'’&()/"

# Landline digits after removing separators and turning +63 into 0.
_LANDLINE_PATTERN = re.compile(r"02[0-9]{8}|0[3-8][0-9]{8}")

_CLIENT_TYPE_MESSAGE = "Please choose a client type from the approved list."

_CLIENT_COLUMNS = "client_id, name, client_type, contact, email, address, created_at"


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def list_clients(connection: sqlite3.Connection, search_text: str = "") -> list[dict]:
    """
    Return clients sorted by name. With search text, return only clients
    whose name contains it (letter case ignored); blank text returns everyone.
    """
    rows = connection.execute(
        "SELECT " + _CLIENT_COLUMNS + " FROM clients "
        "ORDER BY name COLLATE NOCASE, client_id")
    clients = [dict(row) for row in rows]

    search_text = search_text.strip().casefold()
    if search_text == "":
        return clients
    # Matched in Python, not with SQL LIKE: LIKE ignores case only for English
    # letters (so "peña" would not find "PEÑA") and treats % and _ as wildcards.
    return [client for client in clients if search_text in client["name"].casefold()]


def get_client(connection: sqlite3.Connection, client_id: int) -> dict:
    """Return one client. Raises ValueError if there is no such client."""
    row = connection.execute(
        "SELECT " + _CLIENT_COLUMNS + " FROM clients WHERE client_id = ?",
        (client_id,)).fetchone()
    if row is None:
        raise ValueError("No client found with ID " + str(client_id) + ".")
    return dict(row)


# ---------------------------------------------------------------------------
# Checking and saving
# ---------------------------------------------------------------------------

def check_client(name: str, client_type: str, contact: str, email: str = "",
                 address: str = "") -> dict:
    """
    Check typed client details without saving. Returns them cleaned, exactly
    as they would be saved (name, client_type, contact, email, address; a
    blank e-mail or address is None). Raises ValueError like add_client().
    """
    keys = ("name", "client_type", "contact", "email", "address")
    return dict(zip(keys, _check_details(name, client_type, contact, email, address)))


def add_client(connection: sqlite3.Connection, name: str, client_type: str,
               contact: str, email: str = "", address: str = "",
               now: datetime | None = None) -> dict:
    """Check the details and save a new client. Returns it.
    'now' (default: the current local time) becomes created_at."""
    details = _check_details(name, client_type, contact, email, address)
    with database.write_transaction(connection):
        cursor = _run_save(
            connection,
            "INSERT INTO clients (name, client_type, contact, email, address, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            details + (database.timestamp(now),))
    return get_client(connection, cursor.lastrowid)


def update_client(connection: sqlite3.Connection, client_id: int, name: str,
                  client_type: str, contact: str, email: str = "",
                  address: str = "") -> dict:
    """Replace all of a client's details (created_at is kept). Returns the
    updated client."""
    details = _check_details(name, client_type, contact, email, address)
    with database.write_transaction(connection):
        get_client(connection, client_id)              # must exist
        _run_save(
            connection,
            "UPDATE clients SET name = ?, client_type = ?, contact = ?, "
            "email = ?, address = ? WHERE client_id = ?",
            details + (client_id,))
    return get_client(connection, client_id)


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _check_details(name: str, client_type: str, contact: str, email: str,
                   address: str) -> tuple[str, str, str, str | None, str | None]:
    """Check the typed details; return them cleaned, in column order."""
    name = _check_name(name)

    # The database also enforces the approved client types (see database.py);
    # checking here lets check_client() refuse one before anything is saved.
    client_type = client_type.strip()
    if client_type == "":
        raise ValueError("Client type is required.")
    if client_type not in database.CLIENT_TYPES:
        raise ValueError(_CLIENT_TYPE_MESSAGE)

    contact = _check_contact(contact)
    email = validators.validate_email(email) or None

    address = address.strip()
    if len(address) > ADDRESS_MAX_LENGTH:
        raise ValueError("Address must be " + str(ADDRESS_MAX_LENGTH)
                         + " characters or fewer.")

    return name, client_type, contact, email, address or None


def _check_name(name: str) -> str:
    """Required, at most 100 characters, letters/digits/spaces/name punctuation."""
    name = name.strip()
    if name == "":
        raise ValueError("Client name is required.")
    if len(name) > NAME_MAX_LENGTH:
        raise ValueError("Client name must be " + str(NAME_MAX_LENGTH)
                         + " characters or fewer.")
    for character in name:
        if not (character.isalpha() or character in "0123456789"
                or character == " " or character in NAME_PUNCTUATION):
            raise ValueError("Client name may contain only letters, numbers, spaces "
                             "and the characters " + " ".join(NAME_PUNCTUATION) + ".")
    if not any(character.isalpha() for character in name):
        raise ValueError("Client name must contain at least one letter.")
    return name


def _check_contact(contact: str) -> str:
    """A Philippine mobile or landline number, returned as digits starting with 0."""
    text = contact.strip()
    if text == "":
        raise ValueError("Contact number is required.")

    try:
        mobile = validators.validate_phone(text)
    except ValueError:
        mobile = None
    # validate_phone uses str.isdigit(), which also accepts non-ASCII digits.
    if mobile is not None and mobile.isascii():
        return mobile

    landline = _landline_digits(text)
    if landline is not None:
        return landline

    raise ValueError("Contact number must be a Philippine mobile number "
                     "(example: 0917 123 4567) or a landline with its area code "
                     "(example: 02 8123 4567 or 032 234 5678).")


def _landline_digits(text: str) -> str | None:
    """Return the landline as 0 + area code + number, or None if it is not one."""
    digits = re.sub(r"[ ()\-]", "", text)
    if digits.startswith("+63"):
        digits = "0" + digits[3:]
    if _LANDLINE_PATTERN.fullmatch(digits):
        return digits
    return None


def _run_save(connection: sqlite3.Connection, sql: str,
              parameters: tuple) -> sqlite3.Cursor:
    """Run an INSERT/UPDATE; report a client type the database refuses as ValueError."""
    try:
        return connection.execute(sql, parameters)
    except sqlite3.IntegrityError as error:
        if str(error).startswith("CHECK constraint failed: client_type"):
            raise ValueError(_CLIENT_TYPE_MESSAGE) from error
        raise
