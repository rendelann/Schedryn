import os
import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import client_manager
import database
import services

EXPECTED_TABLES = {
    "clients", "services", "appointments", "transactions", "accounts",
    "notarial_register",
}

# The approved lists, written out here on purpose (not read from database.py),
# so the tests check the schema against the approved values.
SERVICE_CATEGORIES = ["Consultation", "Notarial Service", "Document Preparation",
                      "Document Review", "Legal Representation"]
CLIENT_TYPES = ["Individual", "Business / Organization"]
# Every act the register table accepts: entries saved by earlier versions may
# hold any of them, so the table keeps accepting all six.
NOTARIAL_ACTS = ["Acknowledgment", "Jurat", "Oath / Affirmation",
                 "Signature Witnessing", "Copy Certification", "Other"]
# The acts a new entry may record (the drop-down list).
NOTARIAL_ACT_CHOICES = ["Acknowledgment", "Jurat"]
PAYMENT_METHODS = ["Cash", "Check", "Bank Transfer", "E-Wallet"]
APPOINTMENT_STATUSES = ["Pending", "Confirmed", "Completed", "Cancelled"]
NOTARIAL_FEE_BASES = ["Regular", "Retainer"]

# name -> (category, duration in minutes), as approved.
SERVICE_ASSIGNMENTS = {
    "Legal Consultation": ("Consultation", 60),
    "Notarization of a Document": ("Notarial Service", 15),
    "Affidavit Preparation": ("Document Preparation", 30),
    "Special Power of Attorney": ("Document Preparation", 30),
    "Contract Review": ("Document Review", 60),
    "Contract Drafting": ("Document Preparation", 120),
    "Deed of Sale Preparation": ("Document Preparation", 90),
    "Court Appearance": ("Legal Representation", 120),
}


# ---------------------------------------------------------------------------
# Sample rows (made-up data). Tests may run SQL directly to check the schema.
# ---------------------------------------------------------------------------

def insert(connection, table, values):
    """Insert one row from a dictionary and return its new id."""
    columns = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    cursor = connection.execute(
        "INSERT INTO " + table + " (" + columns + ") VALUES (" + marks + ")",
        tuple(values.values()))
    return cursor.lastrowid


def client_row(**changes):
    row = {"name": "Ana Cruz", "client_type": "Individual", "contact": "09171234567",
           "email": "ana@example.com", "address": "Quezon City"}
    row.update(changes)
    return row


def service_row(**changes):
    row = {"name": "Legal Consultation", "category": "Consultation",
           "price_centavos": 150000, "duration_min": 60, "status": "Active"}
    row.update(changes)
    return row


def appointment_row(client_id, service_id, **changes):
    row = {"appointment_reference": "APT-20261201-0001", "client_id": client_id,
           "service_id": service_id, "appointment_date": "2026-12-01",
           "start_time": "09:00", "end_time": "10:00", "fee_centavos": 150000,
           "duration_min": 60, "status": "Pending",
           "legal_matter": "Land title concern", "adverse_party": None,
           "conflict_check": "Clear"}
    row.update(changes)
    return row


def transaction_row(appointment_id, **changes):
    row = {"appointment_id": appointment_id, "amount_centavos": 50000,
           "receipt_number": "OR-0001", "payment_method": "Cash",
           "payment_date": "2026-12-01 10:30:00", "notes": None}
    row.update(changes)
    return row


def account_row(**changes):
    row = {"username": "atty.nat", "password_hash": "ab12", "salt": "cd34"}
    row.update(changes)
    return row


def notarial_row(**changes):
    row = {"book_no": "1", "page_no": 1, "doc_no": 1, "series_year": 2026,
           "entry_date": "2026-11-24", "entry_time": "10:00",
           "notarial_act": "Acknowledgment", "document_title": "Deed of Sale",
           "principal_names": "Ana Cruz", "principal_addresses": "Quezon City",
           "personally_known": 0, "competent_evidence": "Passport P1234567A",
           "witnesses": None, "fee_centavos": 30000, "place": "Quezon City",
           "appointment_id": None, "remarks": None}
    row.update(changes)
    return row


class DatabaseTestCase(unittest.TestCase):
    """Every test uses its own temporary database, never data/schedryn.db."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)       # runs last, after connections close
        self.db_path = os.path.join(temporary.name, "test_schedryn.db")
        database.init_db(self.db_path)
        self.connection = self.open()

    def open(self):
        connection = database.connect(self.db_path)
        self.addCleanup(connection.close)
        return connection

    def count(self, table, connection=None):
        connection = connection or self.connection
        return connection.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]

    def add_client_and_service(self):
        client_id = insert(self.connection, "clients", client_row())
        service_id = insert(self.connection, "services", service_row())
        return client_id, service_id

    def add_appointment(self, **changes):
        client_id, service_id = self.add_client_and_service()
        return insert(self.connection, "appointments",
                      appointment_row(client_id, service_id, **changes))

    def assert_rejected(self, table, rows):
        """Each row must be refused by the database and nothing saved."""
        before = self.count(table)
        for label, row in rows.items():
            with self.subTest(label):
                with self.assertRaises(sqlite3.IntegrityError):
                    insert(self.connection, table, row)
        self.assertEqual(self.count(table), before)


# ---------------------------------------------------------------------------
# 1, 2, 7, 8 - initialization, versioning, reopening
# ---------------------------------------------------------------------------

class InitializationTests(DatabaseTestCase):

    def test_creates_all_six_tables(self):
        names = {row["name"] for row in self.connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}
        self.assertEqual(names, EXPECTED_TABLES)

    def test_creates_notarial_triggers(self):
        names = {row["name"] for row in self.connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger'")}
        self.assertEqual(names, {"stop_notarial_update", "stop_notarial_delete"})

    def test_schema_version_is_set(self):
        self.assertEqual(database.get_schema_version(self.connection),
                         database.SCHEMA_VERSION)
        self.assertEqual(database.SCHEMA_VERSION, 3)

    def test_init_twice_is_safe_and_keeps_data(self):
        self.add_client_and_service()
        database.init_db(self.db_path)
        database.init_db(self.db_path)
        self.assertEqual(self.count("clients"), 1)
        self.assertEqual(self.count("services"), 1)
        self.assertEqual(database.get_schema_version(self.connection),
                         database.SCHEMA_VERSION)

    def test_newer_schema_version_is_refused(self):
        self.connection.execute("PRAGMA user_version = 99")
        with self.assertRaises(sqlite3.DatabaseError):
            database.init_db(self.db_path)
        self.assertEqual(database.get_schema_version(self.connection), 99)

    def test_close_and_reopen_keeps_data(self):
        client_id, service_id = self.add_client_and_service()
        self.connection.close()

        reopened = self.open()
        self.assertEqual(self.count("clients", reopened), 1)
        self.assertEqual(reopened.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        insert(reopened, "appointments", appointment_row(client_id, service_id))
        self.assertEqual(self.count("appointments", reopened), 1)

    def test_open_connection_closes_afterwards(self):
        with database.open_connection(self.db_path) as connection:
            self.assertEqual(self.count("clients", connection), 0)
        with self.assertRaises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")

    def test_connect_creates_missing_folder(self):
        nested = os.path.join(os.path.dirname(self.db_path), "a", "b", "new.db")
        database.init_db(nested)
        self.assertTrue(os.path.exists(nested))

    def test_default_path_is_beside_the_program(self):
        # Only checks the setting; the real database file is never opened.
        expected = Path(database.__file__).resolve().parent / "data" / "schedryn.db"
        self.assertEqual(database.DEFAULT_DB_PATH, expected)


# ---------------------------------------------------------------------------
# 3 - foreign keys
# ---------------------------------------------------------------------------

class ForeignKeyTests(DatabaseTestCase):

    def test_foreign_keys_are_on_for_every_connection(self):
        self.assertEqual(self.connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        self.assertEqual(self.open().execute("PRAGMA foreign_keys").fetchone()[0], 1)

    def test_missing_references_are_rejected(self):
        client_id, service_id = self.add_client_and_service()
        self.assert_rejected("appointments", {
            "missing client": appointment_row(999, service_id),
            "missing service": appointment_row(client_id, 999),
        })
        self.assert_rejected("transactions", {"missing appointment": transaction_row(999)})
        self.assert_rejected("notarial_register", {
            "missing appointment": notarial_row(appointment_id=999)})

    def test_notarial_entry_may_have_no_appointment(self):
        insert(self.connection, "notarial_register", notarial_row(appointment_id=None))
        self.assertEqual(self.count("notarial_register"), 1)

    def test_records_in_use_cannot_be_deleted(self):
        appointment_id = self.add_appointment()
        insert(self.connection, "transactions", transaction_row(appointment_id))
        for table, key in [("clients", "client_id"), ("services", "service_id"),
                           ("appointments", "appointment_id")]:
            with self.subTest(table):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.connection.execute("DELETE FROM " + table + " WHERE " + key + " = 1")
        self.assertEqual(self.count("clients"), 1)
        self.assertEqual(self.count("appointments"), 1)

    def test_unused_client_can_be_deleted(self):
        insert(self.connection, "clients", client_row())
        self.connection.execute("DELETE FROM clients WHERE client_id = 1")
        self.assertEqual(self.count("clients"), 0)


# ---------------------------------------------------------------------------
# 4 - CHECK and UNIQUE constraints
# ---------------------------------------------------------------------------

class CheckConstraintTests(DatabaseTestCase):

    def test_services(self):
        self.assert_rejected("services", {
            "zero price": service_row(price_centavos=0),
            "negative price": service_row(price_centavos=-100),
            "decimal price": service_row(price_centavos=1500.5),
            "text price": service_row(price_centavos="abc"),
            "zero duration": service_row(duration_min=0),
            "decimal duration": service_row(duration_min=30.5),
            "unknown status": service_row(status="Deleted"),
            "blank name": service_row(name="   "),
            "blank category": service_row(category=""),
        })

    def test_money_is_stored_as_whole_centavos(self):
        insert(self.connection, "services", service_row(price_centavos=150050))
        row = self.connection.execute(
            "SELECT price_centavos, typeof(price_centavos) AS kind FROM services").fetchone()
        self.assertEqual(row["price_centavos"], 150050)       # PHP 1,500.50
        self.assertEqual(row["kind"], "integer")

    def test_clients(self):
        self.assert_rejected("clients", {
            "blank name": client_row(name=" "),
            "blank type": client_row(client_type=""),
            "blank contact": client_row(contact=""),
        })

    def test_appointments(self):
        client_id, service_id = self.add_client_and_service()

        def row(**changes):
            return appointment_row(client_id, service_id, **changes)

        self.assert_rejected("appointments", {
            "unknown status": row(status="Booked"),
            "unknown conflict check": row(conflict_check="Maybe"),
            "bad reference": row(appointment_reference="APT-0001"),
            "impossible date": row(appointment_date="2026-02-30"),
            "wrong date format": row(appointment_date="01-12-2026"),
            "bad start time": row(start_time="25:00", end_time="26:00"),
            "end not start plus duration": row(end_time="10:30"),
            "overnight": row(start_time="23:30", end_time="00:30"),
            "zero fee": row(fee_centavos=0),
            "decimal fee": row(fee_centavos=1500.5),
            "zero duration": row(duration_min=0, end_time="09:00"),
            "blank legal matter": row(legal_matter="  "),
        })

    def test_valid_appointment_statuses_and_duration(self):
        client_id, service_id = self.add_client_and_service()
        statuses = ["Pending", "Confirmed", "Completed", "Cancelled"]
        for number, status in enumerate(statuses, start=1):
            insert(self.connection, "appointments", appointment_row(
                client_id, service_id, status=status,
                appointment_reference="APT-20261201-000" + str(number),
                start_time="13:15", end_time="14:45", duration_min=90,
                conflict_check="Acknowledged", adverse_party="Ben Reyes"))
        self.assertEqual(self.count("appointments"), 4)

    def test_fee_and_duration_are_snapshots(self):
        appointment_id = self.add_appointment()
        self.connection.execute(
            "UPDATE services SET price_centavos = 200000, duration_min = 90")
        row = self.connection.execute(
            "SELECT fee_centavos, duration_min FROM appointments "
            "WHERE appointment_id = ?", (appointment_id,)).fetchone()
        self.assertEqual((row["fee_centavos"], row["duration_min"]), (150000, 60))

    def test_transactions(self):
        appointment_id = self.add_appointment()
        self.assert_rejected("transactions", {
            "zero amount": transaction_row(appointment_id, amount_centavos=0),
            "negative amount": transaction_row(appointment_id, amount_centavos=-1),
            "decimal amount": transaction_row(appointment_id, amount_centavos=500.25),
            "unknown method": transaction_row(appointment_id, payment_method="GCash"),
            "blank OR number": transaction_row(appointment_id, receipt_number=""),
            "bad payment date": transaction_row(appointment_id, payment_date="2026-12-01"),
        })
        for method in ["Cash", "Check", "Bank Transfer", "E-Wallet"]:
            insert(self.connection, "transactions", transaction_row(
                appointment_id, payment_method=method, receipt_number="OR-" + method))
        self.assertEqual(self.count("transactions"), 4)

    def test_accounts(self):
        self.assert_rejected("accounts", {
            "username too short": account_row(username="ab"),
            "username too long": account_row(username="x" * 31),
            "blank password hash": account_row(password_hash=""),
            "blank salt": account_row(salt=""),
        })

    def test_notarial_register(self):
        self.assert_rejected("notarial_register", {
            "no identity evidence": notarial_row(personally_known=0, competent_evidence=None),
            "blank identity evidence": notarial_row(personally_known=0, competent_evidence=" "),
            "date outside series": notarial_row(entry_date="2025-12-31"),
            "zero doc no": notarial_row(doc_no=0),
            "blank book no": notarial_row(book_no=""),
            "book no with spaces": notarial_row(book_no=" II "),
            "zero page no": notarial_row(page_no=0),
            "text page no": notarial_row(page_no="two"),
            "text doc no": notarial_row(doc_no="ten"),
            "zero fee": notarial_row(fee_centavos=0),
            "bad time": notarial_row(entry_time="9am"),
            "blank title": notarial_row(document_title=""),
        })
        insert(self.connection, "notarial_register",
               notarial_row(personally_known=1, competent_evidence=None))
        self.assertEqual(self.count("notarial_register"), 1)


class UniqueConstraintTests(DatabaseTestCase):

    def assert_duplicate_rejected(self, table, first, duplicate):
        insert(self.connection, table, first)
        with self.assertRaises(sqlite3.IntegrityError):
            insert(self.connection, table, duplicate)
        self.assertEqual(self.count(table), 1)

    def test_service_names(self):
        self.assert_duplicate_rejected(
            "services", service_row(), service_row(name="legal consultation"))

    def test_usernames(self):
        self.assert_duplicate_rejected(
            "accounts", account_row(), account_row(username="ATTY.NAT"))

    def test_appointment_references(self):
        client_id, service_id = self.add_client_and_service()
        self.assert_duplicate_rejected(
            "appointments",
            appointment_row(client_id, service_id),
            appointment_row(client_id, service_id, start_time="11:00", end_time="12:00"))

    def test_or_numbers(self):
        appointment_id = self.add_appointment()
        self.assert_duplicate_rejected(
            "transactions", transaction_row(appointment_id),
            transaction_row(appointment_id, amount_centavos=100))

    def test_doc_no_per_book_and_series(self):
        self.assert_duplicate_rejected(
            "notarial_register", notarial_row(), notarial_row(page_no=2))
        # The same Doc. No. is fine in another Book or another Series.
        insert(self.connection, "notarial_register", notarial_row(book_no="II"))
        insert(self.connection, "notarial_register",
               notarial_row(series_year=2025, entry_date="2025-06-01"))
        self.assertEqual(self.count("notarial_register"), 3)

    def test_book_no_ignores_letter_case(self):
        self.assert_duplicate_rejected(
            "notarial_register", notarial_row(book_no="XII"), notarial_row(book_no="xii"))


class BookNumberTests(DatabaseTestCase):

    def test_numeric_and_roman_book_numbers_are_kept_as_text(self):
        for number, book in enumerate(["12", "XII", "Book 3"], start=1):
            insert(self.connection, "notarial_register",
                   notarial_row(book_no=book, doc_no=number))
        rows = self.connection.execute(
            "SELECT book_no, typeof(book_no) AS kind FROM notarial_register "
            "ORDER BY entry_id").fetchall()
        self.assertEqual([row["book_no"] for row in rows], ["12", "XII", "Book 3"])
        self.assertEqual({row["kind"] for row in rows}, {"text"})

    def test_page_and_doc_numbers_stay_whole_numbers(self):
        insert(self.connection, "notarial_register", notarial_row(page_no=25, doc_no=123))
        row = self.connection.execute(
            "SELECT typeof(page_no) AS page_kind, typeof(doc_no) AS doc_kind "
            "FROM notarial_register").fetchone()
        self.assertEqual((row["page_kind"], row["doc_kind"]), ("integer", "integer"))

    def test_book_no_column_is_text(self):
        columns = {row["name"]: row["type"] for row in self.connection.execute(
            "PRAGMA table_info(notarial_register)")}
        self.assertEqual(columns["book_no"], "TEXT")
        self.assertEqual(columns["page_no"], "INTEGER")
        self.assertEqual(columns["doc_no"], "INTEGER")
        self.assertEqual(columns["fee_basis"], "TEXT")
        self.assertEqual(database.SCHEMA_VERSION, 3)


# ---------------------------------------------------------------------------
# Approved allowed-value lists
# ---------------------------------------------------------------------------

class AllowedValueTests(DatabaseTestCase):

    def test_every_service_category_is_accepted(self):
        for number, category in enumerate(SERVICE_CATEGORIES, start=1):
            insert(self.connection, "services",
                   service_row(name="Service " + str(number), category=category))
        saved = [row["category"] for row in self.connection.execute(
            "SELECT category FROM services ORDER BY service_id")]
        self.assertEqual(saved, SERVICE_CATEGORIES)

    def test_other_service_categories_are_rejected(self):
        self.assert_rejected("services", {
            "lower case": service_row(category="consultation"),
            "partial name": service_row(category="Notarial"),
            "not on the list": service_row(category="Litigation"),
            "extra space": service_row(category="Document Review "),
            "blank": service_row(category=""),
        })

    def test_every_client_type_is_accepted(self):
        for client_type in CLIENT_TYPES:
            insert(self.connection, "clients", client_row(client_type=client_type))
        saved = [row["client_type"] for row in self.connection.execute(
            "SELECT client_type FROM clients ORDER BY client_id")]
        self.assertEqual(saved, CLIENT_TYPES)

    def test_other_client_types_are_rejected(self):
        self.assert_rejected("clients", {
            "lower case": client_row(client_type="individual"),
            "partial name": client_row(client_type="Business"),
            "no spaces around slash": client_row(client_type="Business/Organization"),
            "not on the list": client_row(client_type="Corporation"),
            "blank": client_row(client_type=""),
        })

    def test_every_notarial_act_is_accepted(self):
        for number, act in enumerate(NOTARIAL_ACTS, start=1):
            insert(self.connection, "notarial_register",
                   notarial_row(notarial_act=act, doc_no=number,
                                remarks="Certificate of residency" if act == "Other" else None))
        saved = [row["notarial_act"] for row in self.connection.execute(
            "SELECT notarial_act FROM notarial_register ORDER BY entry_id")]
        self.assertEqual(saved, NOTARIAL_ACTS)

    def test_other_notarial_acts_are_rejected(self):
        self.assert_rejected("notarial_register", {
            "lower case": notarial_row(notarial_act="jurat"),
            "partial name": notarial_row(notarial_act="Oath"),
            "not on the list": notarial_row(notarial_act="Affidavit"),
            "blank": notarial_row(notarial_act=""),
        })

    def test_other_act_needs_remarks(self):
        self.assert_rejected("notarial_register", {
            "no remarks": notarial_row(notarial_act="Other", remarks=None),
            "blank remarks": notarial_row(notarial_act="Other", remarks="   "),
        })
        insert(self.connection, "notarial_register",
               notarial_row(notarial_act="Other", remarks="Certificate of residency"))
        self.assertEqual(self.count("notarial_register"), 1)

    def test_remarks_stay_optional_for_listed_acts(self):
        insert(self.connection, "notarial_register",
               notarial_row(notarial_act="Jurat", remarks=None))
        self.assertEqual(self.count("notarial_register"), 1)


# ---------------------------------------------------------------------------
# The shared lists in database.py (one source for the CHECK rules and the
# GUI's drop-down lists)
# ---------------------------------------------------------------------------

class SharedListTests(DatabaseTestCase):

    def shared_lists(self):
        """
        (database.py list, table, column, row maker) for every shared list.
        row(value, number) gives a valid row using that value; the number keeps
        names, references, OR numbers and Doc. Nos. different.
        """
        client_id, service_id = self.add_client_and_service()
        appointment_id = insert(self.connection, "appointments",
                                appointment_row(client_id, service_id))
        return [
            (database.CLIENT_TYPES, "clients", "client_type",
             lambda value, number: client_row(client_type=value)),
            (database.SERVICE_CATEGORIES, "services", "category",
             lambda value, number: service_row(name="Service " + str(number),
                                               category=value)),
            (database.APPOINTMENT_STATUSES, "appointments", "status",
             lambda value, number: appointment_row(
                 client_id, service_id, status=value,
                 appointment_reference="APT-20261202-" + str(number).zfill(4))),
            (database.PAYMENT_METHODS, "transactions", "payment_method",
             lambda value, number: transaction_row(
                 appointment_id, payment_method=value,
                 receipt_number="OR-" + str(number))),
            (database.NOTARIAL_ACTS, "notarial_register", "notarial_act",
             lambda value, number: notarial_row(
                 notarial_act=value, doc_no=number,
                 remarks="Certificate of residency")),
            (database.NOTARIAL_FEE_BASES, "notarial_register", "fee_basis",
             lambda value, number: notarial_row(fee_basis=value, doc_no=500 + number)),
        ]

    def test_lists_hold_exactly_the_approved_values(self):
        expected = {
            "CLIENT_TYPES": CLIENT_TYPES,
            "SERVICE_CATEGORIES": SERVICE_CATEGORIES,
            "PAYMENT_METHODS": PAYMENT_METHODS,
            "NOTARIAL_ACTS": NOTARIAL_ACTS,
            "NOTARIAL_ACT_CHOICES": NOTARIAL_ACT_CHOICES,
            "APPOINTMENT_STATUSES": APPOINTMENT_STATUSES,
            "NOTARIAL_FEE_BASES": NOTARIAL_FEE_BASES,
        }
        for name, values in expected.items():
            with self.subTest(name):
                shared = getattr(database, name)
                self.assertIs(type(shared), tuple)      # cannot be changed by accident
                self.assertEqual(shared, tuple(values))  # same values, same order

    def test_notarial_act_choices_are_accepted_by_the_table(self):
        # Every act a new entry may record is one the table's rule accepts.
        self.assertTrue(set(database.NOTARIAL_ACT_CHOICES) <= set(database.NOTARIAL_ACTS))

    def test_list_values_are_clean(self):
        for values, table, column, row in self.shared_lists():
            with self.subTest(column):
                for value in values:
                    self.assertIs(type(value), str)
                    self.assertNotEqual(value.strip(), "")
                    self.assertEqual(value, value.strip())
                self.assertEqual(len({value.casefold() for value in values}), len(values))

    def test_database_accepts_every_listed_value(self):
        for values, table, column, row in self.shared_lists():
            with self.subTest(column):
                saved = []
                for number, value in enumerate(values, start=1):
                    row_id = insert(self.connection, table, row(value, number))
                    saved.append(self.connection.execute(
                        "SELECT " + column + " FROM " + table + " WHERE rowid = ?",
                        (row_id,)).fetchone()[0])
                self.assertEqual(saved, list(values))

    def test_database_refuses_other_values_naming_the_column(self):
        # The managers turn a refused value into a ValueError by checking that
        # the message starts with "CHECK constraint failed: <column>".
        number = 100
        for values, table, column, row in self.shared_lists():
            before = self.count(table)
            for value in values:
                for wrong in [value.lower(), value.upper(), " " + value, value + "s"]:
                    if wrong in values:
                        continue
                    number = number + 1
                    with self.subTest(column=column, wrong=wrong):
                        with self.assertRaises(sqlite3.IntegrityError) as caught:
                            insert(self.connection, table, row(wrong, number))
                        self.assertTrue(str(caught.exception).startswith(
                            "CHECK constraint failed: " + column + " IN"),
                            str(caught.exception))
            self.assertEqual(self.count(table), before)


# ---------------------------------------------------------------------------
# The eight starting services
# ---------------------------------------------------------------------------

class DefaultServiceTests(DatabaseTestCase):

    def saved_services(self):
        return {row["name"]: row for row in self.connection.execute(
            "SELECT name, category, price_centavos, duration_min, status, "
            "typeof(price_centavos) AS price_kind FROM services")}

    def test_categories_and_durations_are_as_approved(self):
        assigned = {name: (category, duration)
                    for name, category, price, duration in database.DEFAULT_SERVICES}
        self.assertEqual(assigned, SERVICE_ASSIGNMENTS)

    def test_same_services_and_fees_as_services_py(self):
        # services.py keeps fees in pesos; the database keeps whole centavos.
        expected = [(name, round(fee * 100)) for code, name, fee in services.LEGAL_SERVICES]
        actual = [(name, price) for name, category, price, duration
                  in database.DEFAULT_SERVICES]
        self.assertEqual(actual, expected)

    def test_init_db_does_not_add_services(self):
        self.assertEqual(self.count("services"), 0)

    def test_seeding_adds_all_eight_services(self):
        self.assertEqual(database.seed_default_services(self.connection), 8)
        saved = self.saved_services()
        self.assertEqual(set(saved), set(SERVICE_ASSIGNMENTS))
        for name, (category, duration) in SERVICE_ASSIGNMENTS.items():
            with self.subTest(name):
                self.assertEqual(saved[name]["category"], category)
                self.assertEqual(saved[name]["duration_min"], duration)
                self.assertEqual(saved[name]["status"], "Active")
                self.assertEqual(saved[name]["price_kind"], "integer")
        self.assertEqual(saved["Legal Consultation"]["price_centavos"], 150000)

    def test_seeding_twice_adds_nothing_more(self):
        database.seed_default_services(self.connection)
        self.assertEqual(database.seed_default_services(self.connection), 0)
        self.assertEqual(self.count("services"), 8)

    def test_seeding_keeps_existing_service_unchanged(self):
        # A database that already has a service is not new: nothing is added
        # (Stage 6B.1 - before, the seven missing default names were added).
        insert(self.connection, "services", service_row(
            name="legal consultation", price_centavos=200000, duration_min=45,
            status="Inactive"))
        self.assertEqual(database.seed_default_services(self.connection), 0)
        row = self.connection.execute(
            "SELECT name, price_centavos, duration_min, status FROM services "
            "WHERE name = 'Legal Consultation'").fetchone()
        self.assertEqual(tuple(row), ("legal consultation", 200000, 45, "Inactive"))
        self.assertEqual(self.count("services"), 1)
        self.assertFalse(self.connection.in_transaction)


class DefaultServicesOnRestartTests(DatabaseTestCase):
    """Stage 6B.1: the starting services are added to a new database only.
    Each 'restart' prepares the database and seeds it again, as main.py does
    on every start."""

    def restart(self):
        database.init_db(self.db_path)
        with database.open_connection(self.db_path) as connection:
            return database.seed_default_services(connection)

    def services(self):
        return {row["service_id"]: tuple(row[1:]) for row in self.connection.execute(
            "SELECT service_id, name, category, price_centavos, duration_min, status "
            "FROM services ORDER BY service_id")}

    def default_id(self, name):
        return self.connection.execute(
            "SELECT service_id FROM services WHERE name = ?", (name,)).fetchone()[0]

    def test_first_start_adds_the_eight_services(self):
        self.assertEqual(self.restart(), 8)
        self.assertEqual({name for _, (name, *rest) in self.services().items()},
                         set(SERVICE_ASSIGNMENTS))

    def test_repeated_starts_add_nothing(self):
        self.restart()
        before = self.services()
        for _ in range(3):
            self.assertEqual(self.restart(), 0)
        self.assertEqual(self.services(), before)

    def test_renamed_default_service_does_not_come_back(self):
        self.restart()
        service_id = self.default_id("Legal Consultation")
        self.connection.execute("UPDATE services SET name = 'Initial Consultation' "
                                "WHERE service_id = ?", (service_id,))
        self.assertEqual(self.restart(), 0)
        names = [name for name, *rest in self.services().values()]
        self.assertNotIn("Legal Consultation", names)
        self.assertIn("Initial Consultation", names)
        self.assertEqual(len(names), 8)

    def test_modified_default_values_are_kept(self):
        self.restart()
        service_id = self.default_id("Contract Review")
        self.connection.execute(
            "UPDATE services SET category = 'Consultation', price_centavos = 425050, "
            "duration_min = 45, status = 'Inactive' WHERE service_id = ?", (service_id,))
        self.restart()
        self.assertEqual(self.services()[service_id],
                         ("Contract Review", "Consultation", 425050, 45, "Inactive"))

    def test_customised_list_is_unchanged_after_restart(self):
        # Renamed, changed, deactivated and a new service of the lawyer's own.
        self.restart()
        self.connection.execute("UPDATE services SET name = 'Notarial Act', "
                                "price_centavos = 50000 WHERE service_id = ?",
                                (self.default_id("Notarization of a Document"),))
        self.connection.execute("UPDATE services SET status = 'Inactive' "
                                "WHERE service_id = ?",
                                (self.default_id("Court Appearance"),))
        insert(self.connection, "services", service_row(
            name="Annulment Consultation", price_centavos=250000, duration_min=90))
        before = self.services()
        self.assertEqual(self.restart(), 0)
        self.assertEqual(self.services(), before)
        self.assertEqual(len(before), 9)

    def test_database_whose_services_were_never_added_gets_them(self):
        # init_db ran but seeding never did (e.g. a start that failed midway).
        database.init_db(self.db_path)
        self.assertEqual(self.count("services"), 0)
        self.assertEqual(self.restart(), 8)

    def test_a_failed_seed_saves_nothing(self):
        with mock.patch.object(database, "DEFAULT_SERVICES",
                               database.DEFAULT_SERVICES + (database.DEFAULT_SERVICES[0],)):
            with self.assertRaises(sqlite3.IntegrityError):      # duplicate name
                database.seed_default_services(self.connection)
        self.assertEqual(self.count("services"), 0)
        self.assertFalse(self.connection.in_transaction)


# ---------------------------------------------------------------------------
# 5 - permanent notarial register
# ---------------------------------------------------------------------------

class NotarialRegisterTests(DatabaseTestCase):

    def setUp(self):
        super().setUp()
        self.entry_id = insert(self.connection, "notarial_register", notarial_row())

    def test_fee_basis_may_be_missing_only_for_older_entries(self):
        # NULL is how an entry saved before schema 2 reads; the manager
        # requires a basis for every new entry.
        self.assertIsNone(self.connection.execute(
            "SELECT fee_basis FROM notarial_register").fetchone()[0])

    def test_entries_cannot_be_updated(self):
        with self.assertRaises(sqlite3.IntegrityError) as caught:
            self.connection.execute(
                "UPDATE notarial_register SET remarks = 'changed' WHERE entry_id = ?",
                (self.entry_id,))
        self.assertIn("permanent", str(caught.exception))
        remarks = self.connection.execute(
            "SELECT remarks FROM notarial_register").fetchone()["remarks"]
        self.assertIsNone(remarks)

    def test_entries_cannot_be_deleted(self):
        with self.assertRaises(sqlite3.IntegrityError) as caught:
            self.connection.execute("DELETE FROM notarial_register")
        self.assertIn("permanent", str(caught.exception))
        self.assertEqual(self.count("notarial_register"), 1)


# ---------------------------------------------------------------------------
# Upgrading a schema 1 database (made before the fee basis was recorded)
# ---------------------------------------------------------------------------

def schema_2_statements():
    """The schema exactly as version 2 created it: the same statements
    without the created_at columns (added by schema 3)."""
    column = database._CREATED_AT_COLUMN
    booked = ("        -- When the appointment was booked (not when it takes place).\n"
              "        " + column + ",\n")
    statements = []
    for statement in database.SCHEMA_STATEMENTS:
        for table in ("clients", "services"):
            if "CREATE TABLE IF NOT EXISTS " + table + " (" in statement:
                assert ",\n        " + column + "\n" in statement
                statement = statement.replace(",\n        " + column + "\n", "\n")
        if "CREATE TABLE IF NOT EXISTS appointments (" in statement:
            assert booked in statement
            statement = statement.replace(booked, "")
        assert "created_at" not in statement
        statements.append(statement)
    return statements


def schema_1_statements():
    """The schema exactly as version 1 created it: the schema 2 statements
    without the fee_basis column (added by schema 2)."""
    column = "        " + database._FEE_BASIS_COLUMN + ",\n"
    statements = []
    for statement in schema_2_statements():
        if "CREATE TABLE IF NOT EXISTS notarial_register" in statement:
            assert column in statement
            statement = statement.replace(column, "")
        statements.append(statement)
    return statements


class UpgradeTests(unittest.TestCase):
    """A database made by schema 1 (with records in it) is upgraded on start,
    keeping every record; never data/schedryn.db."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.db_path = os.path.join(temporary.name, "schema_1.db")
        with database.open_connection(self.db_path) as connection:
            with database.write_transaction(connection):
                for statement in schema_1_statements():
                    connection.execute(statement)
                connection.execute("PRAGMA user_version = 1")
                client_id = insert(connection, "clients", client_row())
                service_id = insert(connection, "services", service_row())
                appointment_id = insert(connection, "appointments",
                                        appointment_row(client_id, service_id))
                insert(connection, "transactions", transaction_row(appointment_id))
                row = notarial_row()
                insert(connection, "notarial_register", row)
        self.old_entry = row

    def open(self):
        connection = database.connect(self.db_path)
        self.addCleanup(connection.close)
        return connection

    def columns(self, connection):
        return [r["name"] for r in connection.execute("PRAGMA table_info(notarial_register)")]

    def test_the_old_database_has_no_fee_basis(self):
        with database.open_connection(self.db_path) as connection:
            self.assertNotIn("fee_basis", self.columns(connection))
            self.assertEqual(database.get_schema_version(connection), 1)

    def test_upgrade_adds_the_column_and_keeps_every_record(self):
        database.init_db(self.db_path)
        connection = self.open()
        self.assertEqual(database.get_schema_version(connection), database.SCHEMA_VERSION)
        self.assertIn("fee_basis", self.columns(connection))
        for table in ("clients", "services", "appointments", "transactions",
                      "notarial_register"):
            with self.subTest(table):
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM " + table).fetchone()[0], 1)
        entry = dict(connection.execute("SELECT * FROM notarial_register").fetchone())
        self.assertIsNone(entry.pop("fee_basis"))            # not asked for back then
        entry.pop("entry_id")
        self.assertEqual(entry, self.old_entry)

    def test_upgraded_column_has_the_same_rule_as_a_new_database(self):
        database.init_db(self.db_path)
        connection = self.open()
        with database.write_transaction(connection):
            insert(connection, "notarial_register", notarial_row(doc_no=2, fee_basis="Retainer"))
        with self.assertRaises(sqlite3.IntegrityError) as caught:
            insert(connection, "notarial_register", notarial_row(doc_no=3, fee_basis="Free"))
        self.assertTrue(str(caught.exception).startswith("CHECK constraint failed: fee_basis IN"))

    def test_entries_stay_permanent_after_the_upgrade(self):
        database.init_db(self.db_path)
        connection = self.open()
        names = {r["name"] for r in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger'")}
        self.assertEqual(names, {"stop_notarial_update", "stop_notarial_delete"})
        with self.assertRaises(sqlite3.IntegrityError):
            connection.execute("UPDATE notarial_register SET fee_basis = 'Regular'")
        with self.assertRaises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM notarial_register")

    def test_upgrading_again_changes_nothing(self):
        database.init_db(self.db_path)
        database.init_db(self.db_path)
        connection = self.open()
        self.assertEqual(self.columns(connection).count("fee_basis"), 1)
        self.assertEqual(connection.execute(
            "SELECT COUNT(*) FROM notarial_register").fetchone()[0], 1)

    def test_upgraded_database_passes_the_integrity_checks(self):
        database.init_db(self.db_path)
        connection = self.open()
        self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_the_upgrade_step_runs_only_once(self):
        database.init_db(self.db_path)
        # Had the step run again, this broken statement would fail the start.
        with mock.patch.dict(database._UPGRADES,
                             {2: database._UPGRADES[2] + ("THIS IS NOT SQL",)}):
            database.init_db(self.db_path)
        connection = self.open()
        self.assertEqual(database.get_schema_version(connection), database.SCHEMA_VERSION)

    def test_a_failed_upgrade_keeps_every_record_and_can_be_retried(self):
        with mock.patch.dict(database._UPGRADES,
                             {2: database._UPGRADES[2] + ("THIS IS NOT SQL",)}):
            with self.assertRaises(sqlite3.Error):
                database.init_db(self.db_path)
        with database.open_connection(self.db_path) as connection:
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            entry = dict(connection.execute("SELECT * FROM notarial_register").fetchone())
            entry.pop("entry_id")
            self.assertEqual(entry, self.old_entry)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM transactions").fetchone()[0], 1)
        database.init_db(self.db_path)                      # the next start upgrades it
        connection = self.open()
        self.assertEqual(database.get_schema_version(connection), database.SCHEMA_VERSION)
        self.assertIn("fee_basis", self.columns(connection))

    def test_a_failed_upgrade_leaves_the_database_as_it_was(self):
        with mock.patch.dict(database._UPGRADES,
                             {2: database._UPGRADES[2] + ("THIS IS NOT SQL",)}):
            with self.assertRaises(sqlite3.Error):
                database.init_db(self.db_path)
        with database.open_connection(self.db_path) as connection:
            self.assertEqual(database.get_schema_version(connection), 1)
            self.assertNotIn("fee_basis", self.columns(connection))

    def test_schema_1_gets_every_later_column(self):
        database.init_db(self.db_path)
        connection = self.open()
        for table in ("clients", "services", "appointments"):
            with self.subTest(table):
                self.assertIsNone(connection.execute(
                    "SELECT created_at FROM " + table).fetchone()[0])   # not known


class CreatedAtUpgradeTests(unittest.TestCase):
    """Schema 2 -> 3: created_at is added to clients, services and
    appointments, every record is kept and old records have no made-up time.
    Temporary databases only, never data/schedryn.db."""

    TABLES = ("clients", "services", "appointments")

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.db_path = os.path.join(temporary.name, "schema_2.db")
        with database.open_connection(self.db_path) as connection:
            with database.write_transaction(connection):
                for statement in schema_2_statements():
                    connection.execute(statement)
                connection.execute("PRAGMA user_version = 2")
                client_id = insert(connection, "clients", client_row())
                service_id = insert(connection, "services", service_row())
                appointment_id = insert(connection, "appointments",
                                        appointment_row(client_id, service_id))
                insert(connection, "transactions", transaction_row(appointment_id))
                insert(connection, "notarial_register", notarial_row(fee_basis="Retainer"))
        self.before = self.rows()

    def rows(self):
        with database.open_connection(self.db_path) as connection:
            return {table: [dict(row) for row in connection.execute(
                "SELECT * FROM " + table + " ORDER BY rowid")]
                for table in self.TABLES + ("transactions", "notarial_register")}

    def columns(self, table):
        with database.open_connection(self.db_path) as connection:
            return [row["name"] for row in connection.execute("PRAGMA table_info(" + table + ")")]

    def version(self):
        with database.open_connection(self.db_path) as connection:
            return database.get_schema_version(connection)

    def test_the_old_database_has_no_created_at(self):
        self.assertEqual(self.version(), 2)
        for table in self.TABLES:
            self.assertNotIn("created_at", self.columns(table))

    def test_upgrade_adds_created_at_and_keeps_every_record(self):
        database.init_db(self.db_path)
        self.assertEqual(self.version(), 3)
        after = self.rows()
        for table in self.TABLES:
            with self.subTest(table):
                self.assertEqual(self.columns(table)[-1], "created_at")
                self.assertEqual(len(after[table]), 1)
                row = after[table][0]
                self.assertIsNone(row.pop("created_at"))        # never made up
                self.assertEqual(row, self.before[table][0])
        for table in ("transactions", "notarial_register"):  # untouched tables
            self.assertEqual(after[table], self.before[table])

    def test_upgraded_column_has_the_same_rule_as_a_new_database(self):
        database.init_db(self.db_path)
        with database.open_connection(self.db_path) as connection:
            with database.write_transaction(connection):
                insert(connection, "clients", client_row(created_at="2026-12-18 09:05:00"))
            for bad in ("2026-12-18", "2026-12-18 9:05:00", "18/12/2026 09:05:00",
                        "2026-02-30 09:05:00", "yesterday"):
                with self.subTest(bad):
                    with self.assertRaises(sqlite3.IntegrityError):
                        insert(connection, "clients", client_row(created_at=bad))

    def test_upgraded_database_passes_the_integrity_checks(self):
        database.init_db(self.db_path)
        with database.open_connection(self.db_path) as connection:
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_the_upgrade_step_runs_only_once(self):
        database.init_db(self.db_path)
        with mock.patch.dict(database._UPGRADES,
                             {3: database._UPGRADES[3] + ("THIS IS NOT SQL",)}):
            database.init_db(self.db_path)                  # would fail if run again
        self.assertEqual(self.version(), 3)

    def test_a_failed_upgrade_changes_nothing_and_can_be_retried(self):
        with mock.patch.dict(database._UPGRADES,
                             {3: database._UPGRADES[3] + ("THIS IS NOT SQL",)}):
            with self.assertRaises(sqlite3.Error):
                database.init_db(self.db_path)
        self.assertEqual(self.version(), 2)
        for table in self.TABLES:                           # no column half-added
            self.assertNotIn("created_at", self.columns(table))
        self.assertEqual(self.rows(), self.before)
        database.init_db(self.db_path)                      # the next start upgrades it
        self.assertEqual(self.version(), 3)

    def test_records_saved_after_the_upgrade_get_their_time(self):
        database.init_db(self.db_path)
        with database.open_connection(self.db_path) as connection:
            client = client_manager.add_client(
                connection, "Ben Reyes", "Individual", "09181234567",
                now=datetime(2026, 12, 18, 14, 5, 9))
        self.assertEqual(client["created_at"], "2026-12-18 14:05:09")


# ---------------------------------------------------------------------------
# 6 - write transactions
# ---------------------------------------------------------------------------

class WriteTransactionTests(DatabaseTestCase):

    def test_successful_block_is_committed(self):
        with database.write_transaction(self.connection):
            insert(self.connection, "clients", client_row())
            insert(self.connection, "services", service_row())
        self.assertFalse(self.connection.in_transaction)
        other = self.open()
        self.assertEqual(self.count("clients", other), 1)
        self.assertEqual(self.count("services", other), 1)

    def test_database_error_rolls_back_every_write(self):
        with self.assertRaises(sqlite3.IntegrityError):
            with database.write_transaction(self.connection):
                insert(self.connection, "clients", client_row())
                insert(self.connection, "services", service_row())
                insert(self.connection, "services", service_row())   # duplicate name
        self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.count("clients"), 0)
        self.assertEqual(self.count("services"), 0)

    def test_rule_error_rolls_back_every_write(self):
        with self.assertRaises(ValueError):
            with database.write_transaction(self.connection):
                insert(self.connection, "clients", client_row())
                raise ValueError("Time slot already taken.")
        self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.count("clients"), 0)

    def test_write_lock_is_taken_immediately(self):
        # A second writer must be refused as soon as the block starts,
        # before the first writer has written anything (BEGIN IMMEDIATE).
        other = sqlite3.connect(self.db_path, timeout=0, isolation_level=None)
        self.addCleanup(other.close)
        with database.write_transaction(self.connection):
            with self.assertRaises(sqlite3.OperationalError):
                other.execute("BEGIN IMMEDIATE")
        other.execute("BEGIN IMMEDIATE")      # free again after commit
        other.execute("ROLLBACK")


if __name__ == "__main__":
    unittest.main()
