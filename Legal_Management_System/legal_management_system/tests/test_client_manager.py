import os
import sqlite3
import tempfile
import unittest
from datetime import datetime

import client_manager
import database

CLIENT_KEYS = {"client_id", "name", "client_type", "contact", "email", "address",
               "created_at"}
# When the test clients are added (the clock passed to add_client).
ADDED_AT = datetime(2026, 12, 1, 9, 30, 15)
ADDED_AT_TEXT = "2026-12-01 09:30:15"


class ClientManagerTestCase(unittest.TestCase):
    """Every test uses its own temporary database, never data/schedryn.db."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)       # runs last, after the connection closes
        db_path = os.path.join(temporary.name, "test_schedryn.db")
        database.init_db(db_path)
        self.connection = database.connect(db_path)
        self.addCleanup(self.connection.close)

    def add(self, name="Ana Cruz", client_type="Individual", contact="09171234567",
            email="", address=""):
        return client_manager.add_client(
            self.connection, name, client_type, contact, email, address, now=ADDED_AT)

    def count(self):
        return self.connection.execute("SELECT COUNT(*) FROM clients").fetchone()[0]

    def assert_add_rejected(self, cases):
        """Each set of details must raise ValueError and save nothing."""
        before = self.count()
        for label, details in cases.items():
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    self.add(**details)
                self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.count(), before)


class AddClientTests(ClientManagerTestCase):

    def test_individual_client_is_saved(self):
        client = self.add(name="  Ana Cruz  ", contact=" 0917-123-4567 ",
                          email="  Ana@Example.com ", address="  12 Mabini St., Quezon City  ")
        self.assertIs(type(client), dict)
        self.assertEqual(set(client), CLIENT_KEYS)
        self.assertEqual(client["name"], "Ana Cruz")
        self.assertEqual(client["client_type"], "Individual")
        self.assertEqual(client["contact"], "09171234567")
        self.assertEqual(client["email"], "ana@example.com")
        self.assertEqual(client["address"], "12 Mabini St., Quezon City")
        self.assertEqual(self.count(), 1)

    def test_business_client_is_saved(self):
        client = self.add(name="ABC Holdings, Inc. (Cebu) & Co.",
                          client_type=" Business / Organization ", contact="(032) 234-5678")
        self.assertEqual(client["name"], "ABC Holdings, Inc. (Cebu) & Co.")
        self.assertEqual(client["client_type"], "Business / Organization")
        self.assertEqual(client["contact"], "0322345678")

    def test_blank_email_and_address_are_stored_as_null(self):
        client = self.add(email="   ", address="   ")
        self.assertIsNone(client["email"])
        self.assertIsNone(client["address"])
        row = self.connection.execute(
            "SELECT email IS NULL, address IS NULL FROM clients").fetchone()
        self.assertEqual(tuple(row), (1, 1))

    def test_email_and_address_may_be_left_out(self):
        client = client_manager.add_client(
            self.connection, "Ana Cruz", "Individual", "09171234567")
        self.assertIsNone(client["email"])
        self.assertIsNone(client["address"])

    def test_duplicate_names_and_contacts_are_allowed(self):
        first = self.add()
        second = self.add()
        self.assertNotEqual(first["client_id"], second["client_id"])
        self.assertEqual(self.count(), 2)


class NameTests(ClientManagerTestCase):

    def test_valid_names(self):
        names = ["Jose Ma. Dela Peña", "Ma. Teresa D'Souza", "Liza D’Souza",
                 "7-Eleven Phils.", "M&M Law Corp.", "Reyes / Santos Partners",
                 "ABC Holdings, Inc. (Cebu)", "Unit 3 Tenants Association", "Ng"]
        for name in names:
            with self.subTest(name):
                self.assertEqual(self.add(name=name)["name"], name)

    def test_length_limit_counts_after_trimming(self):
        self.assertEqual(len(self.add(name="  " + "x" * 100 + "  ")["name"]), 100)
        self.assert_add_rejected({"101 characters": {"name": "x" * 101}})

    def test_invalid_names_are_rejected(self):
        self.assert_add_rejected({
            "empty": {"name": ""},
            "only spaces": {"name": "    "},
            "no letters": {"name": "12345"},
            "only punctuation": {"name": "..."},
            "at sign": {"name": "ana@cruz"},
            "semicolon": {"name": "Ana; Cruz"},
            "exclamation mark": {"name": "Yahoo!"},
            "tab": {"name": "Ana\tCruz"},
            "new line": {"name": "Ana\nCruz"},
            "non-ASCII digits": {"name": "Ana ٣"},
        })


class ClientTypeTests(ClientManagerTestCase):

    def test_both_approved_types_are_accepted(self):
        for client_type in ["Individual", "Business / Organization"]:
            with self.subTest(client_type):
                self.assertEqual(self.add(client_type=client_type)["client_type"], client_type)

    def test_unapproved_types_are_rejected(self):
        self.assert_add_rejected({
            "empty": {"client_type": ""},
            "only spaces": {"client_type": "  "},
            "lower case": {"client_type": "individual"},
            "no spaces around slash": {"client_type": "Business/Organization"},
            "not on the list": {"client_type": "Corporation"},
        })


class ContactTests(ClientManagerTestCase):

    def test_mobile_numbers_are_normalized(self):
        cases = {"09171234567": "09171234567", "0917 123 4567": "09171234567",
                 "0917-123-4567": "09171234567", "+639171234567": "09171234567",
                 "+63 917 123 4567": "09171234567"}
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(self.add(contact=text)["contact"], expected)

    def test_metro_manila_landlines_are_normalized(self):
        cases = {"0281234567": "0281234567", "02 8123 4567": "0281234567",
                 "(02) 8123-4567": "0281234567", "+63 2 8123 4567": "0281234567",
                 "+63 (2) 7123-4567": "0271234567"}
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(self.add(contact=text)["contact"], expected)

    def test_provincial_landlines_are_normalized(self):
        cases = {"0322345678": "0322345678", "(032) 234-5678": "0322345678",
                 "082 234 5678": "0822345678", "+63 32 234 5678": "0322345678",
                 "(044) 791-2345": "0447912345"}
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(self.add(contact=text)["contact"], expected)

    def test_invalid_contact_numbers_are_rejected(self):
        bad = {
            "empty": "",
            "only spaces": "   ",
            "too short": "12345",
            "old 7-digit Manila number": "(02) 123-4567",
            "Manila number too long": "02 8123 45678",
            "provincial number too short": "(032) 234-567",
            "provincial number too long": "(032) 234-56789",
            "area code starting with 1": "(012) 234-5678",
            "toll-free style": "1800 123 4567",
            "mobile not starting 09": "08171234567",
            "mobile too long": "091712345678",
            "letters": "0917abc4567",
            "+63 with extra 0": "+63 02 8123 4567",
            "63 without plus": "63 2 8123 4567",
            "other separators": "02.8123.4567",
            "non-ASCII digits in mobile": "09١٧١٢٣٤٥٦٧",
            "non-ASCII digits in landline": "02٨١٢٣٤٥٦٧",
        }
        self.assert_add_rejected({label: {"contact": text} for label, text in bad.items()})


class EmailAndAddressTests(ClientManagerTestCase):

    def test_invalid_emails_are_rejected(self):
        bad = ["ana", "ana@", "@example.com", "ana@example", "an a@example.com"]
        self.assert_add_rejected({repr(text): {"email": text} for text in bad})

    def test_address_length_limit(self):
        self.assertEqual(len(self.add(address=" " + "a" * 500 + " ")["address"]), 500)
        self.assert_add_rejected({"501 characters": {"address": "a" * 501}})


class ListAndGetTests(ClientManagerTestCase):

    def setUp(self):
        super().setUp()
        for name in ["ben Reyes", "Ana Cruz", "Jose Peña", "7-Eleven Phils.", "Carla Dizon"]:
            self.add(name=name)

    def names(self, search_text=""):
        return [client["name"] for client in
                client_manager.list_clients(self.connection, search_text)]

    def test_blank_search_lists_everyone_sorted_by_name(self):
        expected = ["7-Eleven Phils.", "Ana Cruz", "ben Reyes", "Carla Dizon", "Jose Peña"]
        self.assertEqual(self.names(), expected)
        self.assertEqual(self.names("   "), expected)
        self.assertTrue(all(type(c) is dict and set(c) == CLIENT_KEYS
                            for c in client_manager.list_clients(self.connection)))

    def test_search_is_partial_and_ignores_letter_case(self):
        self.assertEqual(self.names("cruz"), ["Ana Cruz"])
        self.assertEqual(self.names("  REY "), ["ben Reyes"])
        self.assertEqual(self.names("A"), ["Ana Cruz", "Carla Dizon", "Jose Peña"])
        self.assertEqual(self.names("PEÑA"), ["Jose Peña"])

    def test_search_matches_names_only(self):
        self.assertEqual(self.names("0917"), [])             # contact number
        self.assertEqual(self.names("Individual"), [])       # client type

    def test_percent_and_underscore_are_ordinary_characters(self):
        # As SQL LIKE wildcards these would match every client (or "Ana Cruz"
        # for "A_a"); as ordinary characters they match no name.
        for text in ["%", "_", "A%z", "A_a", "%a%"]:
            with self.subTest(text):
                self.assertEqual(self.names(text), [])

    def test_no_match_returns_empty_list(self):
        self.assertEqual(self.names("zzz"), [])

    def test_get_client(self):
        client_id = client_manager.list_clients(self.connection, "Ana")[0]["client_id"]
        client = client_manager.get_client(self.connection, client_id)
        self.assertIs(type(client), dict)
        self.assertEqual(client, {"client_id": client_id, "name": "Ana Cruz",
                                  "client_type": "Individual", "contact": "09171234567",
                                  "email": None, "address": None,
                                  "created_at": ADDED_AT_TEXT})

    def test_missing_client_raises_value_error(self):
        with self.assertRaises(ValueError):
            client_manager.get_client(self.connection, 999)


class UpdateClientTests(ClientManagerTestCase):

    def setUp(self):
        super().setUp()
        self.client = self.add(email="ana@example.com", address="Quezon City")
        self.client_id = self.client["client_id"]

    def update(self, client_id=None, name="Ana Cruz", client_type="Individual",
               contact="09171234567", email="ana@example.com", address="Quezon City"):
        return client_manager.update_client(
            self.connection, client_id or self.client_id, name, client_type,
            contact, email, address)

    def test_all_details_are_replaced(self):
        updated = self.update(name="Cruz Law Office", client_type="Business / Organization",
                              contact="+63 2 8123 4567", email="Office@Cruz.ph",
                              address="Makati City")
        self.assertEqual(updated, {
            "client_id": self.client_id, "name": "Cruz Law Office",
            "client_type": "Business / Organization", "contact": "0281234567",
            "email": "office@cruz.ph", "address": "Makati City",
            "created_at": ADDED_AT_TEXT})                 # kept from when it was added
        self.assertEqual(client_manager.get_client(self.connection, self.client_id), updated)

    def test_clearing_email_and_address_stores_null(self):
        updated = self.update(email="  ", address="")
        self.assertIsNone(updated["email"])
        self.assertIsNone(updated["address"])

    def test_invalid_details_leave_the_client_unchanged(self):
        cases = {
            "blank name": {"name": " "},
            "bad name": {"name": "Ana@Cruz"},
            "bad type": {"client_type": "Corporation"},
            "bad contact": {"contact": "12345"},
            "bad email": {"email": "ana@"},
            "long address": {"address": "a" * 501},
        }
        for label, details in cases.items():
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    self.update(**details)
                self.assertFalse(self.connection.in_transaction)
        self.assertEqual(client_manager.get_client(self.connection, self.client_id),
                         self.client)

    def test_missing_client_raises_value_error(self):
        with self.assertRaises(ValueError):
            self.update(client_id=999)
        self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.count(), 1)

    def test_clients_cannot_be_deleted_through_the_manager(self):
        self.assertFalse(hasattr(client_manager, "delete_client"))


class ForeignKeyTests(ClientManagerTestCase):
    """Appointments refer to clients by ID; a client in use is protected."""

    def setUp(self):
        super().setUp()
        self.client_id = self.add()["client_id"]
        service_id = self.connection.execute(
            "INSERT INTO services (name, category, price_centavos, duration_min) "
            "VALUES ('Legal Consultation', 'Consultation', 150000, 60)").lastrowid
        self.connection.execute(
            "INSERT INTO appointments (appointment_reference, client_id, service_id, "
            "appointment_date, start_time, end_time, fee_centavos, duration_min, "
            "legal_matter, conflict_check) VALUES ('APT-20261201-0001', ?, ?, "
            "'2026-12-01', '09:00', '10:00', 150000, 60, 'Land title', 'Clear')",
            (self.client_id, service_id))

    def test_client_with_appointments_cannot_be_deleted(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute("DELETE FROM clients WHERE client_id = ?",
                                    (self.client_id,))
        self.assertEqual(self.count(), 1)

    def test_updated_client_keeps_its_appointments(self):
        client_manager.update_client(self.connection, self.client_id, "Ana Cruz-Reyes",
                                     "Individual", "09171234567")
        row = self.connection.execute(
            "SELECT clients.name FROM appointments "
            "JOIN clients ON clients.client_id = appointments.client_id").fetchone()
        self.assertEqual(row["name"], "Ana Cruz-Reyes")


class DatabaseErrorTests(ClientManagerTestCase):

    def test_database_errors_are_passed_on(self):
        self.connection.close()
        with self.assertRaises(sqlite3.Error):
            client_manager.list_clients(self.connection)
        with self.assertRaises(sqlite3.Error):
            self.add()


class CheckClientTests(ClientManagerTestCase):
    """check_client: the same checks as add_client, without saving."""

    def test_returns_the_details_as_they_would_be_saved(self):
        self.assertEqual(
            client_manager.check_client("  Ana Cruz ", "Individual", "0917 123 4567",
                                        "", " Quezon City "),
            {"name": "Ana Cruz", "client_type": "Individual", "contact": "09171234567",
             "email": None, "address": "Quezon City"})
        self.assertEqual(self.count(), 0)

    def test_refuses_what_add_client_refuses(self):
        cases = {"blank name": ("", "Individual", "09171234567"),
                 "unknown type": ("Ana Cruz", "Partnership", "09171234567"),
                 "bad contact": ("Ana Cruz", "Individual", "12345")}
        for label, details in cases.items():
            with self.subTest(label):
                with self.assertRaises(ValueError) as checked:
                    client_manager.check_client(*details)
                with self.assertRaises(ValueError) as added:
                    self.add(*details)
                self.assertEqual(str(checked.exception), str(added.exception))
        self.assertEqual(self.count(), 0)

    def test_the_time_added_is_the_clock_by_default(self):
        before = datetime.now().replace(microsecond=0)
        client = client_manager.add_client(self.connection, "Ana Cruz", "Individual",
                                           "09171234567")
        after = datetime.now()
        added = datetime.strptime(client["created_at"], database.TIMESTAMP_FORMAT)
        self.assertTrue(before <= added <= after)

if __name__ == "__main__":
    unittest.main()
