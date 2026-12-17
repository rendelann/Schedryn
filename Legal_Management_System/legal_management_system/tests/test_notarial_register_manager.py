import os
import sqlite3
import tempfile
import unittest
from datetime import datetime

import appointment_manager
import client_manager
import database
import notarial_register_manager as register
import service_manager

NOW = datetime(2026, 12, 2, 15, 0)          # entries are recorded at this moment
BOOKING_TIME = datetime(2026, 12, 1, 7, 0)  # appointments are booked at this moment

ACTS = ["Acknowledgment", "Jurat", "Oath / Affirmation", "Signature Witnessing",
        "Copy Certification", "Other"]

ENTRY_KEYS = {
    "entry_id", "book_no", "page_no", "doc_no", "series_year", "entry_date",
    "entry_time", "notarial_act", "document_title", "principal_names",
    "principal_addresses", "personally_known", "competent_evidence", "witnesses",
    "fee_centavos", "fee_basis", "place", "appointment_id", "remarks",
    "appointment_reference",
}


class NotarialTestCase(unittest.TestCase):
    """Every test uses its own temporary database, never data/schedryn.db."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)       # runs last, after the connection closes
        db_path = os.path.join(temporary.name, "test_schedryn.db")
        database.init_db(db_path)
        self.connection = database.connect(db_path)
        self.addCleanup(self.connection.close)
        self.next_doc = 100                      # unique Doc. No. for helper entries

    def details(self, **changes):
        """A valid set of create_entry arguments, with some of them changed."""
        values = dict(
            book_no="XII", series_year_text="2026", page_no_text="3", doc_no_text="41",
            entry_date_text="2026-12-02", entry_time_text="10:00", notarial_act="Jurat",
            document_title="Affidavit of Loss", principal_names="Ana Cruz",
            principal_addresses="12 Mabini St., Quezon City", personally_known=False,
            competent_evidence="Passport P1234567A", witnesses="", fee_text="300",
            place="Quezon City", appointment_id=None, remarks="", now=NOW)
        values.update(changes)
        return values

    def add(self, **changes):
        return register.create_entry(self.connection, **self.details(**changes))

    def add_numbered(self, **changes):
        """Add an entry with a fresh Doc. No., so several can be saved in one test."""
        self.next_doc = self.next_doc + 1
        changes.setdefault("doc_no_text", str(self.next_doc))
        return self.add(**changes)

    def count(self):
        return self.connection.execute("SELECT COUNT(*) FROM notarial_register").fetchone()[0]

    def assert_rejected(self, cases):
        """Each entry must raise ValueError, save nothing and close the transaction."""
        before = self.count()
        for label, changes in cases.items():
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    self.add(**changes)
                self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.count(), before)


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------

class CreateEntryTests(NotarialTestCase):

    def test_full_entry_is_saved(self):
        entry = self.add(witnesses="  Ben Reyes; Carla Dizon  ", remarks="  First copy  ",
                         fee_text="1,500.50", entry_time_text="9:05")
        self.assertIs(type(entry), dict)
        self.assertEqual(set(entry), ENTRY_KEYS)
        self.assertEqual(entry["book_no"], "XII")
        self.assertEqual((entry["series_year"], entry["page_no"], entry["doc_no"]), (2026, 3, 41))
        self.assertEqual((entry["entry_date"], entry["entry_time"]), ("2026-12-02", "09:05"))
        self.assertEqual(entry["notarial_act"], "Jurat")
        self.assertIs(entry["personally_known"], False)
        self.assertEqual(entry["competent_evidence"], "Passport P1234567A")
        self.assertEqual(entry["witnesses"], "Ben Reyes; Carla Dizon")
        self.assertEqual(entry["fee_centavos"], 150050)
        self.assertEqual(entry["fee_basis"], "Regular")
        self.assertEqual(entry["remarks"], "First copy")
        self.assertIsNone(entry["appointment_id"])
        self.assertIsNone(entry["appointment_reference"])
        self.assertEqual(self.count(), 1)

    def test_text_is_trimmed_and_blank_optional_values_are_none(self):
        entry = self.add(book_no="  XII  ", document_title="  Deed of Sale  ",
                         principal_names="  Ana Cruz  ", principal_addresses="  Quezon City ",
                         place="  Makati City  ", personally_known=True,
                         competent_evidence="   ", witnesses="  ", remarks="   ")
        self.assertEqual((entry["book_no"], entry["document_title"], entry["principal_names"],
                          entry["principal_addresses"], entry["place"]),
                         ("XII", "Deed of Sale", "Ana Cruz", "Quezon City", "Makati City"))
        self.assertIsNone(entry["competent_evidence"])
        self.assertIsNone(entry["witnesses"])
        self.assertIsNone(entry["remarks"])
        row = self.connection.execute(
            "SELECT competent_evidence IS NULL, witnesses IS NULL, remarks IS NULL "
            "FROM notarial_register").fetchone()
        self.assertEqual(tuple(row), (1, 1, 1))

    def test_create_entry_needs_named_arguments(self):
        with self.assertRaises(TypeError):
            register.create_entry(self.connection, "XII", "2026")
        self.assertEqual(self.count(), 0)

    def test_required_fields(self):
        self.assert_rejected({field: {field: "   "} for field in [
            "book_no", "series_year_text", "page_no_text", "doc_no_text",
            "entry_date_text", "entry_time_text", "notarial_act", "document_title",
            "principal_names", "principal_addresses", "fee_text", "place"]})

    def test_text_length_limits(self):
        limits = {"book_no": 20, "document_title": 200, "principal_names": 500,
                  "principal_addresses": 500, "competent_evidence": 300,
                  "witnesses": 300, "place": 200, "remarks": 500}
        for field, limit in limits.items():
            with self.subTest(field):
                entry = self.add_numbered(**{field: "x" * limit})
                self.assertEqual(len(entry[field]), limit)
        self.assert_rejected({field: {field: "x" * (limit + 1)}
                              for field, limit in limits.items()})


class ActTests(NotarialTestCase):

    def test_all_six_acts_are_accepted(self):
        for act in ACTS:
            with self.subTest(act):
                remarks = "Certificate of residency" if act == "Other" else ""
                self.assertEqual(self.add_numbered(notarial_act=act, remarks=remarks)
                                 ["notarial_act"], act)
        self.assertEqual(self.count(), 6)

    def test_other_needs_remarks(self):
        self.assert_rejected({
            "no remarks": {"notarial_act": "Other", "remarks": ""},
            "blank remarks": {"notarial_act": "Other", "remarks": "    "},
        })
        entry = self.add(notarial_act="Other", remarks="Certificate of residency")
        self.assertEqual(entry["remarks"], "Certificate of residency")

    def test_unapproved_acts_are_rejected(self):
        self.assert_rejected({
            "lower case": {"notarial_act": "jurat"},
            "partial name": {"notarial_act": "Oath"},
            "not on the list": {"notarial_act": "Affidavit"},
            "lower-case other": {"notarial_act": "other", "remarks": "Something"},
        })


class NumberTests(NotarialTestCase):

    def test_invalid_page_doc_and_series_numbers(self):
        bad = {"zero": "0", "negative": "-1", "decimal": "1.5", "letters": "abc",
               "Arabic-Indic digits": "١٢", "spaces inside": "1 2", "too large": "9" * 20}
        cases = {}
        for field in ["page_no_text", "doc_no_text", "series_year_text"]:
            for label, text in bad.items():
                cases[field + " " + label] = {field: text}
        cases["series before 1900"] = {"series_year_text": "1899",
                                       "entry_date_text": "1899-06-01"}
        cases["series after 9999"] = {"series_year_text": "10000"}
        self.assert_rejected(cases)

    def test_book_numbers_can_be_numeric_or_roman(self):
        for book in ["12", "XII", "Book 3"]:
            with self.subTest(book):
                self.assertEqual(self.add_numbered(book_no=book)["book_no"], book)


class DateAndTimeTests(NotarialTestCase):

    def test_today_and_past_dates_are_accepted(self):
        self.assertEqual(self.add_numbered(entry_date_text="2026-12-02")["entry_date"], "2026-12-02")
        self.assertEqual(self.add_numbered(entry_date_text="2026-01-15")["entry_date"], "2026-01-15")
        self.assertEqual(self.add_numbered(series_year_text="2019",
                                           entry_date_text="2019-03-04")["series_year"], 2019)

    def test_invalid_and_future_dates_are_rejected(self):
        self.assert_rejected({
            "tomorrow": {"entry_date_text": "2026-12-03"},
            "next year": {"entry_date_text": "2027-01-01", "series_year_text": "2027"},
            "outside the series year": {"entry_date_text": "2025-12-31"},
            "impossible date": {"entry_date_text": "2026-02-30"},
            "wrong order": {"entry_date_text": "02-12-2026"},
            "single-digit month": {"entry_date_text": "2026-1-05"},
            "Arabic-Indic digits": {"entry_date_text": "٢٠٢٦-01-05"},
        })

    def test_entry_time_formats(self):
        self.assertEqual(self.add_numbered(entry_time_text="9:05")["entry_time"], "09:05")
        self.assertEqual(self.add_numbered(entry_time_text="15:00")["entry_time"], "15:00")
        self.assert_rejected({
            "hour 24": {"entry_time_text": "24:00"},
            "no colon": {"entry_time_text": "0900"},
            "words": {"entry_time_text": "9am"},
            "seconds": {"entry_time_text": "09:00:00"},
        })

    def test_time_later_than_now_today_is_rejected(self):
        self.assert_rejected({
            "one minute late": {"entry_time_text": "15:01"},
            "evening": {"entry_time_text": "21:00"},
        })
        # A late time is fine on an earlier date.
        self.assertEqual(self.add(entry_date_text="2026-12-01",
                                  entry_time_text="23:59")["entry_time"], "23:59")


class IdentityAndFeeTests(NotarialTestCase):

    def test_identity_evidence_rules(self):
        self.assert_rejected({
            "not known, no evidence": {"personally_known": False, "competent_evidence": ""},
            "not known, blank evidence": {"personally_known": False, "competent_evidence": "  "},
            "text instead of True/False": {"personally_known": "yes"},
            "number instead of True/False": {"personally_known": 1},
        })
        known = self.add_numbered(personally_known=True, competent_evidence="")
        self.assertIs(known["personally_known"], True)
        self.assertIsNone(known["competent_evidence"])
        both = self.add_numbered(personally_known=True, competent_evidence="Driver's licence N01")
        self.assertEqual(both["competent_evidence"], "Driver's licence N01")

    def test_fee_is_converted_to_centavos(self):
        cases = {"300": 30000, "1,500.50": 150050, "0.5": 50, "0.29": 29}
        for fee_text, expected in cases.items():
            with self.subTest(fee_text):
                self.assertEqual(self.add_numbered(fee_text=fee_text)["fee_centavos"], expected)

    def test_invalid_fees_are_rejected(self):
        self.assert_rejected({repr(text): {"fee_text": text} for text in
                              ["0", "0.00", "-5", "abc", "12.345", "1,50", "₱300"]})

    def test_fee_basis_regular_or_retainer(self):
        for basis in ("Regular", "Retainer", "  Retainer  "):
            with self.subTest(basis):
                entry = self.add_numbered(fee_basis=basis, fee_text="500")
                self.assertEqual(entry["fee_basis"], basis.strip())
                self.assertEqual(entry["fee_centavos"], 50000)

    def test_a_retainer_entry_still_needs_a_fee(self):
        self.assert_rejected({repr(text): {"fee_basis": "Retainer", "fee_text": text}
                              for text in ["", "0", "-1"]})

    def test_fee_basis_is_required_and_must_be_listed(self):
        with self.assertRaises(ValueError) as caught:
            self.add(fee_basis="  ")
        self.assertEqual(str(caught.exception),
                         "Fee basis is required. Please choose Regular or Retainer.")
        with self.assertRaises(ValueError) as caught:
            self.add(fee_basis="retainer")
        self.assertIn("Please choose a fee basis from the list", str(caught.exception))
        self.assert_rejected({repr(text): {"fee_basis": text}
                              for text in ["", "Free", "Pro bono", "RETAINER"]})


# ---------------------------------------------------------------------------
# Doc. No. uniqueness and suggestions
# ---------------------------------------------------------------------------

class DocNumberTests(NotarialTestCase):

    def test_doc_no_is_unique_per_book_and_series(self):
        self.add(book_no="XII", doc_no_text="5")
        with self.assertRaises(ValueError) as caught:
            self.add(book_no="XII", doc_no_text="5", page_no_text="9")
        self.assertIn("already used", str(caught.exception))
        self.assert_rejected({"other letter case": {"book_no": "xii", "doc_no_text": "5"}})

    def test_same_doc_no_in_another_book_or_series(self):
        self.add(book_no="XII", doc_no_text="5")
        self.add(book_no="XIII", doc_no_text="5")
        self.add(book_no="XII", doc_no_text="5", series_year_text="2025",
                 entry_date_text="2025-06-01")
        self.assertEqual(self.count(), 3)

    def test_any_unused_number_is_accepted(self):
        self.add(doc_no_text="7")
        self.add(doc_no_text="3")                # out of order and with gaps
        self.assertEqual(self.count(), 2)

    def test_suggestions(self):
        suggest = register.suggest_next_doc_no
        self.assertEqual(suggest(self.connection, "XII", "2026"), 1)
        for number in ["1", "2", "5"]:
            self.add(book_no="XII", doc_no_text=number)
        self.assertEqual(suggest(self.connection, "XII", "2026"), 6)
        self.assertEqual(suggest(self.connection, "  xii ", "2026"), 6)    # case ignored
        self.assertEqual(suggest(self.connection, "XIII", "2026"), 1)      # another Book
        self.assertEqual(suggest(self.connection, "XII", "2025"), 1)       # another Series

    def test_suggestion_input_is_checked(self):
        for book_no, series in [("", "2026"), ("x" * 21, "2026"), ("XII", "abc"), ("XII", "")]:
            with self.subTest(book_no=book_no, series=series):
                with self.assertRaises(ValueError):
                    register.suggest_next_doc_no(self.connection, book_no, series)


# ---------------------------------------------------------------------------
# Linked appointments
# ---------------------------------------------------------------------------

class AppointmentLinkTests(NotarialTestCase):

    def setUp(self):
        super().setUp()
        database.seed_default_services(self.connection)
        client_id = client_manager.add_client(
            self.connection, "Ana Cruz", "Individual", "09171234567")["client_id"]
        service_id = [s["service_id"] for s in service_manager.list_services(self.connection)
                      if s["name"] == "Notarization of a Document"][0]
        self.appointment_ids = []
        for start in ["08:00", "09:00", "10:00", "11:00"]:
            appointment = appointment_manager.create_appointment(
                self.connection, client_id, service_id, "Notarize affidavit", "",
                "2026-12-02", start, False, BOOKING_TIME)
            self.appointment_ids.append(appointment["appointment_id"])

    def test_pending_confirmed_and_completed_can_be_linked(self):
        pending, confirmed, completed, _ = self.appointment_ids
        appointment_manager.confirm_appointment(self.connection, confirmed)
        appointment_manager.confirm_appointment(self.connection, completed)
        appointment_manager.complete_appointment(self.connection, completed)
        for appointment_id in [pending, confirmed, completed]:
            with self.subTest(appointment_id):
                entry = self.add_numbered(appointment_id=appointment_id)
                reference = appointment_manager.get_appointment(
                    self.connection, appointment_id)["appointment_reference"]
                self.assertEqual(entry["appointment_id"], appointment_id)
                self.assertEqual(entry["appointment_reference"], reference)

    def test_missing_or_cancelled_appointment_is_rejected(self):
        cancelled = self.appointment_ids[3]
        appointment_manager.cancel_appointment(self.connection, cancelled)
        self.assert_rejected({
            "missing appointment": {"appointment_id": 999},
            "cancelled appointment": {"appointment_id": cancelled},
        })

    def test_linked_appointment_can_no_longer_be_cancelled(self):
        appointment_id = self.appointment_ids[0]
        self.add(appointment_id=appointment_id)
        with self.assertRaises(ValueError):
            appointment_manager.cancel_appointment(self.connection, appointment_id)
        self.assertEqual(appointment_manager.get_appointment(
            self.connection, appointment_id)["status"], "Pending")


# ---------------------------------------------------------------------------
# Permanence
# ---------------------------------------------------------------------------

class PermanenceTests(NotarialTestCase):

    def setUp(self):
        super().setUp()
        self.entry = self.add()

    def test_manager_offers_no_way_to_change_or_delete(self):
        public = [name for name in dir(register) if not name.startswith("_")]
        for word in ["update", "edit", "delete", "remove"]:
            self.assertEqual([name for name in public if word in name.lower()], [], word)

    def test_database_refuses_changes_and_deletion(self):
        entry_id = self.entry["entry_id"]
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute("UPDATE notarial_register SET fee_centavos = 1 "
                                    "WHERE entry_id = ?", (entry_id,))
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute("DELETE FROM notarial_register WHERE entry_id = ?",
                                    (entry_id,))
        self.assertEqual(register.get_entry(self.connection, entry_id), self.entry)


# ---------------------------------------------------------------------------
# Retrieval and listing
# ---------------------------------------------------------------------------

class GetAndListTests(NotarialTestCase):

    def setUp(self):
        super().setUp()
        # Added out of date order on purpose.
        self.add(book_no="XII", doc_no_text="3", entry_date_text="2026-12-01",
                 entry_time_text="14:00", principal_names="Ben Reyes",
                 document_title="Special Power of Attorney")
        self.add(book_no="XII", doc_no_text="1", entry_date_text="2026-11-20",
                 entry_time_text="09:00", principal_names="Ana Cruz",
                 document_title="Deed of Sale")
        self.add(book_no="XIII", doc_no_text="1", entry_date_text="2026-12-01",
                 entry_time_text="08:30", principal_names="Jose Peña",
                 document_title="Affidavit of Loss")
        self.add(book_no="XII", doc_no_text="9", series_year_text="2025",
                 entry_date_text="2025-12-30", entry_time_text="10:00",
                 principal_names="Carla Dizon", document_title="Lease Contract (100%_share)")

    def titles(self, **filters):
        return [entry["document_title"] for entry in
                register.list_entries(self.connection, **filters)]

    def test_list_sorted_by_entry_date_and_time(self):
        self.assertEqual(self.titles(), ["Lease Contract (100%_share)", "Deed of Sale",
                                         "Affidavit of Loss", "Special Power of Attorney"])
        entries = register.list_entries(self.connection)
        self.assertTrue(all(type(e) is dict and set(e) == ENTRY_KEYS for e in entries))
        self.assertTrue(all(type(e["personally_known"]) is bool for e in entries))

    def test_search_principal_names_or_title_ignoring_capitals(self):
        self.assertEqual(self.titles(search_text="  CRUZ "), ["Deed of Sale"])
        self.assertEqual(self.titles(search_text="PEÑA"), ["Affidavit of Loss"])
        self.assertEqual(self.titles(search_text="attorney"), ["Special Power of Attorney"])
        self.assertEqual(self.titles(search_text="zzz"), [])
        self.assertEqual(self.titles(search_text="Quezon"), [])      # address is not searched

    def test_percent_and_underscore_are_ordinary_characters(self):
        self.assertEqual(self.titles(search_text="100%_"), ["Lease Contract (100%_share)"])
        self.assertEqual(self.titles(search_text="A%S"), [])

    def test_book_and_series_filters(self):
        self.assertEqual(self.titles(book_no="xii", series_year_text="2026"),
                         ["Deed of Sale", "Special Power of Attorney"])
        self.assertEqual(self.titles(book_no="XIII"), ["Affidavit of Loss"])
        self.assertEqual(self.titles(series_year_text=" 2025 "), ["Lease Contract (100%_share)"])
        self.assertEqual(self.titles(book_no="XII", search_text="reyes"),
                         ["Special Power of Attorney"])
        with self.assertRaises(ValueError):
            self.titles(series_year_text="twenty")

    def test_get_entry(self):
        listed = register.list_entries(self.connection, search_text="Cruz")[0]
        self.assertEqual(register.get_entry(self.connection, listed["entry_id"]), listed)
        with self.assertRaises(ValueError):
            register.get_entry(self.connection, 999)


class DatabaseErrorTests(NotarialTestCase):

    def test_database_errors_are_passed_on(self):
        self.connection.close()
        with self.assertRaises(sqlite3.Error):
            register.list_entries(self.connection)
        with self.assertRaises(sqlite3.Error):
            self.add()


if __name__ == "__main__":
    unittest.main()
