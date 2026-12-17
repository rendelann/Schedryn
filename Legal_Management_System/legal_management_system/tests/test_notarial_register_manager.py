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

# The acts a new entry may record (the drop-down list), written out on purpose.
ACTS = ["Acknowledgment", "Jurat"]
# Acts earlier versions offered: no longer accepted for a new entry, but
# entries already saved with them are kept exactly as they are.
RETIRED_ACTS = ["Oath / Affirmation", "Signature Witnessing", "Copy Certification", "Other"]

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
        # Book No. is limited by the Roman numeral rule instead (see NumberTests).
        limits = {"document_title": 200, "principal_names": 500,
                  "principal_addresses": 500, "competent_evidence": 300,
                  "witnesses": 300, "place": 200, "remarks": 500}
        for field, limit in limits.items():
            with self.subTest(field):
                entry = self.add_numbered(**{field: "x" * limit})
                self.assertEqual(len(entry[field]), limit)
        self.assert_rejected({field: {field: "x" * (limit + 1)}
                              for field, limit in limits.items()})


class ActTests(NotarialTestCase):

    def test_acknowledgment_and_jurat_are_accepted(self):
        self.assertEqual(list(database.NOTARIAL_ACT_CHOICES), ACTS)
        for act in ACTS:
            with self.subTest(act):
                self.assertEqual(self.add_numbered(notarial_act=act)["notarial_act"], act)
        self.assertEqual(self.count(), 2)

    def test_retired_acts_are_refused_for_new_entries(self):
        # Refused even with remarks given (which 'Other' used to need).
        cases = {act: {"notarial_act": act, "remarks": "Certificate of residency"}
                 for act in RETIRED_ACTS}
        self.assert_rejected(cases)
        with self.assertRaises(ValueError) as caught:
            self.add(notarial_act="Oath / Affirmation")
        self.assertEqual(str(caught.exception), "Please choose a notarial act from the "
                                                "approved list (Acknowledgment or Jurat).")

    def test_unapproved_acts_are_rejected(self):
        self.assert_rejected({
            "lower case": {"notarial_act": "jurat"},
            "partial name": {"notarial_act": "Oath"},
            "not on the list": {"notarial_act": "Affidavit"},
            "lower-case other": {"notarial_act": "other", "remarks": "Something"},
        })


class HistoricalEntryTests(NotarialTestCase):
    """Entries saved by an earlier version with an act no longer offered stay
    exactly as they were, and can still be read."""

    def save_as_earlier_version(self, act, doc_no):
        """Insert a row the way an earlier version saved it (straight into the
        table, so the manager's present-day act check is not involved)."""
        with database.write_transaction(self.connection):
            return self.connection.execute(
                "INSERT INTO notarial_register (book_no, page_no, doc_no, series_year, "
                "entry_date, entry_time, notarial_act, document_title, principal_names, "
                "principal_addresses, personally_known, competent_evidence, witnesses, "
                "fee_centavos, fee_basis, place, appointment_id, remarks) "
                "VALUES ('IX', 2, ?, 2025, '2025-06-10', '09:15', ?, 'Old document', "
                "'Lito Santos', 'Davao City', 1, NULL, NULL, 25000, 'Regular', "
                "'Mati City', NULL, ?)",
                (doc_no, act, "Certificate of residency" if act == "Other" else None)
            ).lastrowid

    def all_rows(self):
        return [tuple(row) for row in self.connection.execute(
            "SELECT * FROM notarial_register ORDER BY entry_id")]

    def test_older_entries_stay_intact_and_readable(self):
        ids = {act: self.save_as_earlier_version(act, number)
               for number, act in enumerate(RETIRED_ACTS, start=1)}
        before = self.all_rows()

        # Start the program again (init_db on the same file), then save new entries.
        db_path = self.connection.execute("PRAGMA database_list").fetchone()["file"]
        database.init_db(db_path)
        self.assertEqual(database.get_schema_version(self.connection), database.SCHEMA_VERSION)
        for act in ACTS:
            self.add_numbered(notarial_act=act)
        with self.assertRaises(ValueError):
            self.add_numbered(notarial_act="Copy Certification")

        self.assertEqual(self.all_rows()[:len(before)], before)          # unchanged
        self.assertEqual(self.count(), len(RETIRED_ACTS) + len(ACTS))
        for act, entry_id in ids.items():
            with self.subTest(act):
                entry = register.get_entry(self.connection, entry_id)
                self.assertEqual(entry["notarial_act"], act)
                self.assertEqual(entry["entry_date"], "2025-06-10")
        listed = [e["notarial_act"] for e in register.list_entries(self.connection)]
        for act in RETIRED_ACTS + ACTS:
            self.assertIn(act, listed)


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

    def test_valid_roman_numeral_books_are_accepted(self):
        for book in ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XII",
                     "XIV", "XL", "XC", "CD", "CM", "MMXXVI", "MMMCMXCIX",
                     "MMMDCCCLXXXVIII"]:                 # the longest: 15 letters
            with self.subTest(book):
                self.assertEqual(self.add_numbered(book_no=book)["book_no"], book)

    def test_arabic_numerals_are_refused(self):
        for book in ["1", "2", "3", "12", "Book 3", "X1", "\u0661"]:
            with self.subTest(book):
                with self.assertRaises(ValueError) as caught:
                    self.add_numbered(book_no=book)
                self.assertEqual(str(caught.exception),
                                 "Book No. must be written in Roman numerals, not digits "
                                 "(for example I, II, III instead of 1, 2, 3).")
        self.assertEqual(self.count(), 0)

    def test_invalid_roman_numerals_are_refused(self):
        # The whole numeral is checked, not only its letters.
        for book in ["IIII", "IC", "IL", "VX", "VV", "XXXX", "LL", "DD", "MMMM", "IIV",
                     "XM", "IM", "VL", "ABC", "I I", "IX.", "\u216b"]:
            with self.subTest(book):
                with self.assertRaises(ValueError) as caught:
                    self.add_numbered(book_no=book)
                self.assertEqual(str(caught.exception),
                                 "Book No. \"" + book + "\" is not a valid Roman numeral. "
                                 "Please use a Roman numeral in capital letters, for "
                                 "example I, II, III, IV or IX.")
        self.assertEqual(self.count(), 0)

    def test_small_letters_are_refused(self):
        for book, capitals in [("iv", "IV"), ("xii", "XII"), ("Xii", "XII")]:
            with self.subTest(book):
                with self.assertRaises(ValueError) as caught:
                    self.add_numbered(book_no=book)
                self.assertEqual(str(caught.exception),
                                 "Book No. must be written in capital letters (for example "
                                 + capitals + ", not " + book + ").")
        self.assertEqual(self.count(), 0)

    def test_blank_book_is_refused(self):
        for book in ["", "   "]:
            with self.subTest(repr(book)):
                with self.assertRaises(ValueError) as caught:
                    self.add_numbered(book_no=book)
                self.assertEqual(str(caught.exception),
                                 "Book No. is required. Use Roman numerals (e.g., I, II, III).")
        self.assertEqual(self.count(), 0)

    def test_check_book_no_on_its_own(self):
        self.assertEqual(register.check_book_no("  XIV "), "XIV")
        with self.assertRaises(ValueError):
            register.check_book_no("14")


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
        self.assertEqual(suggest(self.connection, "  XII ", "2026"), 6)    # spaces ignored
        self.assertEqual(suggest(self.connection, "XIII", "2026"), 1)      # another Book
        self.assertEqual(suggest(self.connection, "XII", "2025"), 1)       # another Series

    def test_suggestion_input_is_checked(self):
        for book_no, series in [("", "2026"), ("x" * 21, "2026"), ("XII", "abc"), ("XII", ""),
                                ("12", "2026"), ("xii", "2026"), ("IIII", "2026")]:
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


class CheckEntryTests(NotarialTestCase):
    """check_entry: the same checks as create_entry, without saving."""

    def test_returns_the_entry_as_it_would_be_saved(self):
        entry = register.check_entry(self.connection, **self.details(book_no=" XII "))
        self.assertEqual((entry["book_no"], entry["series_year"], entry["page_no"],
                          entry["doc_no"], entry["entry_date"], entry["entry_time"],
                          entry["fee_centavos"]),
                         ("XII", 2026, 3, 41, "2026-12-02", "10:00", 30000))
        self.assertIsNone(entry["appointment_reference"])
        self.assertEqual(self.count(), 0)
        self.assertFalse(self.connection.in_transaction)

    def test_refuses_what_saving_refuses(self):
        self.add(doc_no_text="41")
        cases = {"used Doc. No.": {},
                 "Arabic Book No.": {"book_no": "12", "doc_no_text": "42"},
                 "invalid numeral": {"book_no": "IC", "doc_no_text": "42"},
                 "page not whole": {"page_no_text": "2.5", "doc_no_text": "42"},
                 "retired act": {"notarial_act": "Copy Certification", "doc_no_text": "42"}}
        for label, changes in cases.items():
            with self.subTest(label):
                with self.assertRaises(ValueError) as checked:
                    register.check_entry(self.connection, **self.details(**changes))
                with self.assertRaises(ValueError) as saved:
                    self.add(**changes)
                self.assertEqual(str(checked.exception), str(saved.exception))
        self.assertEqual(self.count(), 1)

    def test_an_older_lower_case_book_still_counts_for_numbering(self):
        with database.write_transaction(self.connection):
            self.connection.execute(
                "INSERT INTO notarial_register (book_no, page_no, doc_no, series_year, "
                "entry_date, entry_time, notarial_act, document_title, principal_names, "
                "principal_addresses, personally_known, fee_centavos, fee_basis, place) "
                "VALUES ('xii', 1, 7, 2026, '2026-06-10', '09:15', 'Jurat', 'Old', "
                "'Lito Santos', 'Davao City', 1, 25000, 'Regular', 'Mati City')")
        self.assertEqual(register.suggest_next_doc_no(self.connection, "XII", "2026"), 8)
        with self.assertRaises(ValueError) as caught:
            self.add(book_no="XII", doc_no_text="7")
        self.assertIn("already used", str(caught.exception))

if __name__ == "__main__":
    unittest.main()
