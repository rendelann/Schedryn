"""
database.py - Data access layer for Schedryn (SQLite).

Responsibilities (see Schedryn.md, sections 2.1, 2.2 and 2.4):
- open connections with foreign keys switched ON,
- create the six tables, their indexes and the notarial-register triggers,
- run every write inside one locked transaction (BEGIN IMMEDIATE),
- record the schema version in PRAGMA user_version.

This module imports nothing from the rest of the project, only the Python
standard library. The managers call it. The GUI may read its lists of allowed
values (for drop-down lists) but never runs SQL.

Money is always stored as whole centavos (INTEGER): PHP 1,500.50 -> 150050.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Union

DbPath = Union[str, os.PathLike[str]]

# Use the folder where this file is saved, so the database is found no matter
# which folder the terminal is in.
BASE_FOLDER = Path(__file__).resolve().parent
DATA_FOLDER = BASE_FOLDER / "data"
DEFAULT_DB_PATH = DATA_FOLDER / "schedryn.db"

# Raise this number (and add an upgrade step to _UPGRADES) whenever the schema
# changes after release.
# 1: the first released schema.
# 2: notarial_register.fee_basis (Regular or Retainer).
# 3: created_at on clients, services and appointments (when each was saved).
SCHEMA_VERSION = 3

# How a moment is stored (local time of this computer): payment_date and
# every created_at use it, for example '2026-12-18 14:05:09'.
TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"

# Seconds to wait for another connection to release its lock before failing.
BUSY_TIMEOUT_SECONDS = 5.0

MEMORY_DATABASE = ":memory:"


# ---------------------------------------------------------------------------
# Allowed values
# ---------------------------------------------------------------------------
# The ONE list of each set of approved values. The CHECK rules below are built
# from these tuples, and the GUI uses them for its drop-down lists, so the two
# can never disagree. The order is the order shown to the user.

CLIENT_TYPES: tuple[str, ...] = ("Individual", "Business / Organization")

SERVICE_CATEGORIES: tuple[str, ...] = (
    "Consultation", "Notarial Service", "Document Preparation", "Document Review",
    "Legal Representation",
)

PAYMENT_METHODS: tuple[str, ...] = ("Cash", "Check", "Bank Transfer", "E-Wallet")

# Every act a notarial_register entry can hold. Its CHECK rule is built from
# this list, and earlier versions of Schedryn offered all six, so the list is
# kept whole: entries are permanent, and a database made by an earlier
# version keeps its rule. 'Other' must stay on this list: the table also
# requires remarks for it (see the CHECK rule there).
NOTARIAL_ACTS: tuple[str, ...] = (
    "Acknowledgment", "Jurat", "Oath / Affirmation", "Signature Witnessing",
    "Copy Certification", "Other",
)

# The acts a NEW entry may record (the Notarial act drop-down list), in the
# order shown. notarial_register_manager refuses any other act; entries saved
# earlier with another act on NOTARIAL_ACTS are kept and shown as saved.
NOTARIAL_ACT_CHOICES: tuple[str, ...] = ("Acknowledgment", "Jurat")

APPOINTMENT_STATUSES: tuple[str, ...] = ("Pending", "Confirmed", "Completed", "Cancelled")

# How a notarial fee is charged: Regular (paid for this notarial act) or
# Retainer (charged to the client's retainer agreement). The fee amount is
# recorded either way and must still be above zero.
NOTARIAL_FEE_BASES: tuple[str, ...] = ("Regular", "Retainer")


def _sql_in_list(values: tuple[str, ...]) -> str:
    """('Cash', "Bank Transfer") -> "'Cash', 'Bank Transfer'" for a CHECK ... IN (...)."""
    return ", ".join("'" + value.replace("'", "''") + "'" for value in values)


# The notarial_register.fee_basis column, written once so that a new database
# (CREATE TABLE) and an upgraded one (ALTER TABLE, schema 2) get the same rule.
# NULL is allowed only for entries saved before schema 2, when the basis was
# not asked for: entries are permanent, so they cannot be filled in later.
# notarial_register_manager requires a basis for every new entry.
_FEE_BASIS_COLUMN = (
    f"fee_basis TEXT CHECK (fee_basis IN ({_sql_in_list(NOTARIAL_FEE_BASES)}))")

# The created_at column of clients, services and appointments: when the
# record was first saved, in TIMESTAMP_FORMAT. Written once by the managers
# and never changed by an edit, a reschedule or a status change. NULL only
# for records saved before schema 3, when it was not recorded (the time is
# not known, so it is never made up). Written once, so that a new database
# (CREATE TABLE) and an upgraded one (ALTER TABLE, schema 3) get the same rule.
_CREATED_AT_COLUMN = (
    "created_at TEXT CHECK (created_at IS NULL "
    "OR strftime('%Y-%m-%d %H:%M:%S', created_at) IS created_at)")
_TABLES_WITH_CREATED_AT: tuple[str, ...] = ("clients", "services", "appointments")


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------
# Notes on the CHECK rules:
# - "typeof(x) = 'integer'" keeps money, durations and numbers whole. Without
#   it SQLite would quietly store 1500.5 or the text 'abc' in an INTEGER column.
# - Date and time checks use "IS" rather than "=" because a CHECK that
#   evaluates to NULL counts as passed; "IS" is always true or false.
#   date('2026-02-30') gives '2026-03-02', so impossible dates are rejected too.
# - Lists of allowed values come from the tuples above. Each such CHECK starts
#   with its column name ("client_type IN ..."), because the managers recognise
#   a refused value by the start of SQLite's message, for example
#   "CHECK constraint failed: client_type".

_CREATE_TABLES: tuple[str, ...] = (
    f"""
    CREATE TABLE IF NOT EXISTS clients (
        client_id   INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT NOT NULL CHECK (length(trim(name)) > 0),
        client_type TEXT NOT NULL
                    CHECK (client_type IN ({_sql_in_list(CLIENT_TYPES)})),
        contact     TEXT NOT NULL CHECK (length(trim(contact)) > 0),
        email       TEXT,
        address     TEXT,
        {_CREATED_AT_COLUMN}
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS services (
        service_id     INTEGER PRIMARY KEY AUTOINCREMENT,
        name           TEXT NOT NULL COLLATE NOCASE UNIQUE
                       CHECK (length(trim(name)) > 0),
        category       TEXT NOT NULL
                       CHECK (category IN ({_sql_in_list(SERVICE_CATEGORIES)})),
        price_centavos INTEGER NOT NULL
                       CHECK (typeof(price_centavos) = 'integer' AND price_centavos > 0),
        duration_min   INTEGER NOT NULL
                       CHECK (typeof(duration_min) = 'integer' AND duration_min > 0),
        status         TEXT NOT NULL DEFAULT 'Active'
                       CHECK (status IN ('Active', 'Inactive')),
        {_CREATED_AT_COLUMN}
    )
    """,
    # fee_centavos and duration_min are SNAPSHOTS copied from the service when
    # the appointment is booked, so changing a service never changes the past.
    f"""
    CREATE TABLE IF NOT EXISTS appointments (
        appointment_id        INTEGER PRIMARY KEY AUTOINCREMENT,
        appointment_reference TEXT NOT NULL UNIQUE
            CHECK (appointment_reference GLOB
                   'APT-[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9]'),
        client_id        INTEGER NOT NULL
                         REFERENCES clients (client_id) ON DELETE RESTRICT,
        service_id       INTEGER NOT NULL
                         REFERENCES services (service_id) ON DELETE RESTRICT,
        appointment_date TEXT NOT NULL
                         CHECK (date(appointment_date) IS appointment_date),
        start_time       TEXT NOT NULL
                         CHECK (strftime('%H:%M', start_time) IS start_time),
        end_time         TEXT NOT NULL
                         CHECK (strftime('%H:%M', end_time) IS end_time),
        fee_centavos     INTEGER NOT NULL
                         CHECK (typeof(fee_centavos) = 'integer' AND fee_centavos > 0),
        duration_min     INTEGER NOT NULL
                         CHECK (typeof(duration_min) = 'integer' AND duration_min > 0),
        status           TEXT NOT NULL DEFAULT 'Pending'
                         CHECK (status IN ({_sql_in_list(APPOINTMENT_STATUSES)})),
        legal_matter     TEXT NOT NULL CHECK (length(trim(legal_matter)) > 0),
        adverse_party    TEXT,
        conflict_check   TEXT NOT NULL
                         CHECK (conflict_check IN ('Clear', 'Acknowledged')),
        -- When the appointment was booked (not when it takes place).
        {_CREATED_AT_COLUMN},
        -- End time = start time + duration, on the same day (no overnight).
        CHECK (end_time IS strftime('%H:%M', start_time,
                                    '+' || duration_min || ' minutes')),
        CHECK (end_time > start_time)
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS transactions (
        transaction_id  INTEGER PRIMARY KEY AUTOINCREMENT,
        appointment_id  INTEGER NOT NULL
                        REFERENCES appointments (appointment_id) ON DELETE RESTRICT,
        amount_centavos INTEGER NOT NULL
                        CHECK (typeof(amount_centavos) = 'integer' AND amount_centavos > 0),
        receipt_number  TEXT NOT NULL UNIQUE
                        CHECK (length(receipt_number) > 0
                               AND receipt_number = trim(receipt_number)),
        payment_method  TEXT NOT NULL
                        CHECK (payment_method IN ({_sql_in_list(PAYMENT_METHODS)})),
        payment_date    TEXT NOT NULL
                        CHECK (strftime('%Y-%m-%d %H:%M:%S', payment_date) IS payment_date),
        notes           TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS accounts (
        account_id    INTEGER PRIMARY KEY AUTOINCREMENT,
        username      TEXT NOT NULL COLLATE NOCASE UNIQUE
                      CHECK (length(username) BETWEEN 3 AND 30
                             AND username = trim(username)),
        password_hash TEXT NOT NULL CHECK (length(password_hash) > 0),
        salt          TEXT NOT NULL CHECK (length(salt) > 0)
    )
    """,
    # Entries are permanent: see the triggers below.
    f"""
    CREATE TABLE IF NOT EXISTS notarial_register (
        entry_id            INTEGER PRIMARY KEY AUTOINCREMENT,
        -- TEXT so a Book can be numbered "12" or "XII". Case-insensitive and
        -- without surrounding spaces, so "XII", "xii" and " XII" count as one
        -- Book in the UNIQUE (book_no, series_year, doc_no) rule below.
        book_no             TEXT NOT NULL COLLATE NOCASE
                            CHECK (length(book_no) > 0 AND book_no = trim(book_no)),
        page_no             INTEGER NOT NULL
                            CHECK (typeof(page_no) = 'integer' AND page_no > 0),
        doc_no              INTEGER NOT NULL
                            CHECK (typeof(doc_no) = 'integer' AND doc_no > 0),
        series_year         INTEGER NOT NULL
                            CHECK (typeof(series_year) = 'integer'
                                   AND series_year BETWEEN 1900 AND 9999),
        entry_date          TEXT NOT NULL CHECK (date(entry_date) IS entry_date),
        entry_time          TEXT NOT NULL
                            CHECK (strftime('%H:%M', entry_time) IS entry_time),
        notarial_act        TEXT NOT NULL
                            CHECK (notarial_act IN ({_sql_in_list(NOTARIAL_ACTS)})),
        document_title      TEXT NOT NULL CHECK (length(trim(document_title)) > 0),
        principal_names     TEXT NOT NULL CHECK (length(trim(principal_names)) > 0),
        principal_addresses TEXT NOT NULL CHECK (length(trim(principal_addresses)) > 0),
        personally_known    INTEGER NOT NULL DEFAULT 0
                            CHECK (personally_known IN (0, 1)),
        competent_evidence  TEXT,
        witnesses           TEXT,
        fee_centavos        INTEGER NOT NULL
                            CHECK (typeof(fee_centavos) = 'integer' AND fee_centavos > 0),
        {_FEE_BASIS_COLUMN},
        place               TEXT NOT NULL CHECK (length(trim(place)) > 0),
        appointment_id      INTEGER
                            REFERENCES appointments (appointment_id) ON DELETE RESTRICT,
        remarks             TEXT,
        UNIQUE (book_no, series_year, doc_no),
        -- The entry date must fall inside its Series year.
        CHECK (CAST(strftime('%Y', entry_date) AS INTEGER) = series_year),
        -- Identity: personally known OR competent evidence of identity given.
        CHECK (personally_known = 1
               OR length(trim(coalesce(competent_evidence, ''))) > 0),
        -- For an 'Other' act, the specific act is written in remarks. Entries
        -- can never be edited, so it must be given when the entry is saved.
        CHECK (notarial_act <> 'Other'
               OR length(trim(coalesce(remarks, ''))) > 0)
    )
    """,
)

_CREATE_INDEXES: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS idx_appointments_client "
    "ON appointments (client_id)",
    "CREATE INDEX IF NOT EXISTS idx_appointments_service "
    "ON appointments (service_id)",
    "CREATE INDEX IF NOT EXISTS idx_appointments_schedule "
    "ON appointments (appointment_date, start_time)",
    "CREATE INDEX IF NOT EXISTS idx_transactions_appointment "
    "ON transactions (appointment_id)",
    "CREATE INDEX IF NOT EXISTS idx_notarial_appointment "
    "ON notarial_register (appointment_id)",
)

_CREATE_TRIGGERS: tuple[str, ...] = (
    """
    CREATE TRIGGER IF NOT EXISTS stop_notarial_update
    BEFORE UPDATE ON notarial_register
    BEGIN
        SELECT RAISE(ABORT, 'Notarial register entries are permanent and cannot be changed.');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS stop_notarial_delete
    BEFORE DELETE ON notarial_register
    BEGIN
        SELECT RAISE(ABORT, 'Notarial register entries are permanent and cannot be deleted.');
    END
    """,
)

SCHEMA_STATEMENTS: tuple[str, ...] = _CREATE_TABLES + _CREATE_INDEXES + _CREATE_TRIGGERS

# Upgrade steps for databases made by an earlier version of Schedryn:
# _UPGRADES[n] turns a schema n - 1 database into schema n. Steps only ADD to
# the schema, so every record already saved is kept exactly as it is.
# (ALTER TABLE does not fire the notarial-register triggers: no entry changes.)
_UPGRADES: dict[int, tuple[str, ...]] = {
    2: ("ALTER TABLE notarial_register ADD COLUMN " + _FEE_BASIS_COLUMN,),
    3: tuple("ALTER TABLE " + table + " ADD COLUMN " + _CREATED_AT_COLUMN
             for table in _TABLES_WITH_CREATED_AT),
}

# The office's starting list of legal services:
# (name, category, price in centavos, duration in minutes).
# Names and fees are the ones in services.py (PHP 1,500.00 -> 150000); a test
# checks that the two lists stay the same. Not added automatically: call
# seed_default_services() when the application is connected to the database
# (it adds them to a new database only).
DEFAULT_SERVICES: tuple[tuple[str, str, int, int], ...] = (
    ("Legal Consultation", "Consultation", 150000, 60),
    ("Notarization of a Document", "Notarial Service", 30000, 15),
    ("Affidavit Preparation", "Document Preparation", 100000, 30),
    ("Special Power of Attorney", "Document Preparation", 150000, 30),
    ("Contract Review", "Document Review", 300000, 60),
    ("Contract Drafting", "Document Preparation", 500000, 120),
    ("Deed of Sale Preparation", "Document Preparation", 350000, 90),
    ("Court Appearance", "Legal Representation", 800000, 120),
)


# ---------------------------------------------------------------------------
# Connections
# ---------------------------------------------------------------------------

def timestamp(now: datetime | None = None) -> str:
    """The moment 'now' (default: this computer's local time) as it is stored,
    in TIMESTAMP_FORMAT."""
    return (datetime.now() if now is None else now).strftime(TIMESTAMP_FORMAT)


def connect(db_path: DbPath | None = None) -> sqlite3.Connection:
    """
    Open a connection to the database (data/schedryn.db by default) with
    foreign keys switched ON. The caller must close it; open_connection()
    does that automatically.

    The connection does not start transactions on its own: writes must go
    through write_transaction().
    """
    if db_path is None:
        db_path = DEFAULT_DB_PATH
    if os.fspath(db_path) != MEMORY_DATABASE:
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(
        db_path, timeout=BUSY_TIMEOUT_SECONDS, isolation_level=None)
    try:
        connection.row_factory = sqlite3.Row
        # Foreign keys are OFF by default in SQLite and the setting belongs to
        # each connection, so it is switched on every time.
        connection.execute("PRAGMA foreign_keys = ON")
        if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise sqlite3.DatabaseError("Foreign keys could not be switched on.")
    except BaseException:
        connection.close()
        raise
    return connection


@contextmanager
def open_connection(db_path: DbPath | None = None) -> Iterator[sqlite3.Connection]:
    """Open a connection for a 'with' block and always close it afterwards."""
    connection = connect(db_path)
    try:
        yield connection
    finally:
        connection.close()


@contextmanager
def write_transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """
    Run a group of writes as one locked transaction:

        with write_transaction(connection):
            ...checks and INSERT/UPDATE statements...

    BEGIN IMMEDIATE takes the write lock at once, so a check (for example
    "is this time slot free?") and the save that depends on it cannot be
    interleaved with another writer. Everything is committed together at the
    end of the block; if anything raises, everything is rolled back and the
    error is passed on.
    """
    # Outside the try: if BEGIN fails there is nothing of ours to roll back.
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
        connection.execute("COMMIT")
    except BaseException:
        # SQLite may already have rolled back by itself after some errors.
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise


# ---------------------------------------------------------------------------
# Schema creation and versioning
# ---------------------------------------------------------------------------

def get_schema_version(connection: sqlite3.Connection) -> int:
    """Return the schema version stored in the database (0 = not created yet)."""
    return int(connection.execute("PRAGMA user_version").fetchone()[0])


def init_db(db_path: DbPath | None = None) -> None:
    """
    Prepare the database: create the tables, indexes and triggers if they do
    not exist yet, or upgrade a database made by an earlier version of
    Schedryn (keeping all its records), and record the schema version. Safe to
    call on every start. Creating or upgrading happens in one transaction:
    if any step fails, the database is left exactly as it was.

    Raises sqlite3.DatabaseError if the file was made by a newer version of
    Schedryn, and sqlite3.Error if the database cannot be opened or written.
    """
    with open_connection(db_path) as connection:
        with write_transaction(connection):
            # Read the version inside the lock so two starts cannot race.
            version = get_schema_version(connection)
            if version > SCHEMA_VERSION:
                raise sqlite3.DatabaseError(
                    "The database was created by a newer version of Schedryn "
                    "(schema " + str(version) + "; this program supports "
                    + str(SCHEMA_VERSION) + ").")
            if version == 0:                     # a new database
                for statement in SCHEMA_STATEMENTS:
                    connection.execute(statement)
            else:                                # an earlier schema: upgrade step by step
                for step in range(version + 1, SCHEMA_VERSION + 1):
                    for statement in _UPGRADES[step]:
                        connection.execute(statement)
            if version < SCHEMA_VERSION:
                # PRAGMA values cannot be bound as parameters; SCHEMA_VERSION
                # is an int constant defined above.
                connection.execute("PRAGMA user_version = " + str(int(SCHEMA_VERSION)))


def seed_default_services(connection: sqlite3.Connection,
                          now: datetime | None = None) -> int:
    """
    Give a NEW database the starting services in DEFAULT_SERVICES, all in one
    transaction. Returns how many services were added. Their created_at is
    'now' (default: the current local time).

    Services are never deleted, so a services table with no rows at all means
    the database is new. Once it has any service, nothing is added again: a
    default service the lawyer renamed (or changed in any other way) never
    comes back under its old name when Schedryn starts. The check is made
    inside the write lock, so two starts at the same moment cannot both add.
    """
    with write_transaction(connection):
        if connection.execute("SELECT 1 FROM services LIMIT 1").fetchone() is not None:
            return 0                     # an existing database: keep the lawyer's list
        created_at = timestamp(now)
        connection.executemany(
            "INSERT INTO services (name, category, price_centavos, duration_min, "
            "created_at) VALUES (?, ?, ?, ?, ?)",
            [service + (created_at,) for service in DEFAULT_SERVICES])
    return len(DEFAULT_SERVICES)
