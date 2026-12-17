import os
import sqlite3
import tempfile
import unittest
from datetime import datetime

import appointment_manager
import client_manager
import database
import service_manager
import transaction_manager

NOW = datetime(2026, 12, 1, 7, 0)        # booking moment: Tuesday, before office hours
DAY = "2026-12-02"                       # appointment date used by most tests

APPOINTMENT_KEYS = {
    "appointment_id", "appointment_reference", "client_id", "service_id",
    "appointment_date", "start_time", "end_time", "fee_centavos", "duration_min",
    "status", "legal_matter", "adverse_party", "conflict_check", "created_at",
    "client_name", "service_name",
}


class AppointmentTestCase(unittest.TestCase):
    """Every test uses its own temporary database, never data/schedryn.db."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)       # runs last, after the connection closes
        db_path = os.path.join(temporary.name, "test_schedryn.db")
        database.init_db(db_path)
        self.connection = database.connect(db_path)
        self.addCleanup(self.connection.close)
        database.seed_default_services(self.connection)

        self.ana = self.add_client("Ana Cruz")
        self.ben = self.add_client("Ben Reyes")
        self.carla = self.add_client("Carla Dizon")
        # Durations: Legal Consultation 60, Notarization of a Document 15,
        # Affidavit Preparation 30, Deed of Sale Preparation 90, Contract Drafting 120.
        self.services = {service["name"]: service["service_id"]
                         for service in service_manager.list_services(self.connection)}

    def add_client(self, name):
        return client_manager.add_client(
            self.connection, name, "Individual", "09171234567")["client_id"]

    def book(self, start="10:00", service="Legal Consultation", client=None, day=DAY,
             legal_matter="Land title concern", adverse="", acknowledged=False, now=NOW):
        return appointment_manager.create_appointment(
            self.connection, client or self.ana, self.services[service], legal_matter,
            adverse, day, start, acknowledged, now)

    def count(self):
        return self.connection.execute("SELECT COUNT(*) FROM appointments").fetchone()[0]

    def stored(self, appointment_id):
        return appointment_manager.get_appointment(self.connection, appointment_id)

    def assert_book_rejected(self, cases):
        """Each booking must raise ValueError, save nothing and close the transaction."""
        before = self.count()
        for label, details in cases.items():
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    self.book(**details)
                self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.count(), before)


# ---------------------------------------------------------------------------
# Booking, references and snapshots
# ---------------------------------------------------------------------------

class BookingTests(AppointmentTestCase):

    def test_booking_saves_a_pending_appointment(self):
        appointment = self.book(start="09:30", service="Deed of Sale Preparation",
                                legal_matter="  Sale of a lot in Antipolo  ")
        self.assertIs(type(appointment), dict)
        self.assertEqual(set(appointment), APPOINTMENT_KEYS)
        self.assertEqual(appointment["appointment_reference"], "APT-20261201-0001")
        self.assertEqual(appointment["client_name"], "Ana Cruz")
        self.assertEqual(appointment["service_name"], "Deed of Sale Preparation")
        self.assertEqual(appointment["appointment_date"], DAY)
        self.assertEqual((appointment["start_time"], appointment["end_time"]), ("09:30", "11:00"))
        self.assertEqual(appointment["fee_centavos"], 350000)
        self.assertEqual(appointment["duration_min"], 90)
        self.assertEqual(appointment["status"], "Pending")
        self.assertEqual(appointment["legal_matter"], "Sale of a lot in Antipolo")
        self.assertIsNone(appointment["adverse_party"])
        self.assertEqual(appointment["conflict_check"], "Clear")
        self.assertEqual(self.count(), 1)

    def test_reference_uses_booking_date_and_counts_per_day(self):
        first = self.book(start="08:00")
        second = self.book(start="09:00", day="2026-12-20")     # later appointment date
        next_day = self.book(start="10:00", now=datetime(2026, 12, 2, 7, 0))
        third = self.book(start="11:00")
        self.assertEqual(first["appointment_reference"], "APT-20261201-0001")
        self.assertEqual(second["appointment_reference"], "APT-20261201-0002")
        self.assertEqual(next_day["appointment_reference"], "APT-20261202-0001")
        self.assertEqual(third["appointment_reference"], "APT-20261201-0003")

    def test_cancelled_appointments_keep_their_reference_numbers(self):
        first = self.book(start="08:00")
        appointment_manager.cancel_appointment(self.connection, first["appointment_id"])
        self.assertEqual(self.book(start="08:00")["appointment_reference"], "APT-20261201-0002")

    def test_fee_and_duration_are_snapshots(self):
        appointment = self.book()
        service_id = self.services["Legal Consultation"]
        service_manager.update_service(self.connection, service_id, "Legal Consultation",
                                       "Consultation", "2,000", "90")
        service_manager.deactivate_service(self.connection, service_id)
        stored = self.stored(appointment["appointment_id"])
        self.assertEqual((stored["fee_centavos"], stored["duration_min"], stored["end_time"]),
                         (150000, 60, "11:00"))

    def test_client_and_service_must_exist_and_be_active(self):
        service_manager.deactivate_service(self.connection, self.services["Contract Review"])
        before = self.count()
        cases = {
            "missing client": lambda: appointment_manager.create_appointment(
                self.connection, 999, self.services["Legal Consultation"], "Advice", "",
                DAY, "10:00", False, NOW),
            "missing service": lambda: appointment_manager.create_appointment(
                self.connection, self.ana, 999, "Advice", "", DAY, "10:00", False, NOW),
            "inactive service": lambda: self.book(service="Contract Review"),
        }
        for label, attempt in cases.items():
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    attempt()
                self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.count(), before)

    def test_legal_matter_rules(self):
        self.assert_book_rejected({
            "empty": {"legal_matter": ""},
            "only spaces": {"legal_matter": "   "},
            "501 characters": {"legal_matter": "x" * 501},
        })
        self.assertEqual(len(self.book(legal_matter=" " + "x" * 500 + " ")["legal_matter"]), 500)

    def test_adverse_party_rules(self):
        self.assert_book_rejected({"201 characters": {"adverse": "x" * 201}})
        long_name = self.book(start="08:00", adverse="  " + "x" * 200 + "  ")
        self.assertEqual(len(long_name["adverse_party"]), 200)
        blank = self.book(start="09:00", adverse="    ")
        self.assertIsNone(blank["adverse_party"])
        row = self.connection.execute(
            "SELECT adverse_party IS NULL FROM appointments WHERE appointment_id = ?",
            (blank["appointment_id"],)).fetchone()
        self.assertEqual(row[0], 1)

    def test_start_time_formats(self):
        self.assertEqual(self.book(start=" 9:05 ")["start_time"], "09:05")
        self.assertEqual(self.book(start="13:07")["end_time"], "14:07")     # any minute
        self.assert_book_rejected({
            "empty": {"start": ""},
            "hour 25": {"start": "25:00"},
            "minute 60": {"start": "09:60"},
            "no colon": {"start": "0900"},
            "words": {"start": "9am"},
            "seconds": {"start": "09:00:00"},
            "non-ASCII digits": {"start": "٠٩:٠٠"},
        })

    def test_date_formats(self):
        self.assert_book_rejected({
            "empty": {"day": ""},
            "impossible date": {"day": "2026-02-30"},
            "wrong order": {"day": "02-12-2026"},
            "words": {"day": "tomorrow"},
        })

    def test_weekends_are_allowed(self):
        self.assertEqual(self.book(day="2026-12-06")["appointment_date"], "2026-12-06")  # Sunday

    def test_no_delete_function(self):
        self.assertFalse(hasattr(appointment_manager, "delete_appointment"))


# ---------------------------------------------------------------------------
# Office hours and past times
# ---------------------------------------------------------------------------

class OfficeHoursTests(AppointmentTestCase):

    def test_office_hours_are_defined_once_here(self):
        self.assertEqual((appointment_manager.OFFICE_OPENS, appointment_manager.OFFICE_CLOSES),
                         ("08:00", "17:00"))

    def test_boundaries_that_fit(self):
        cases = [("08:00", "Legal Consultation", "09:00"),
                 ("15:00", "Contract Drafting", "17:00"),        # 120 min ends at closing
                 ("16:00", "Legal Consultation", "17:00"),
                 ("16:45", "Notarization of a Document", "17:00")]
        for number, (start, service, end) in enumerate(cases, start=1):
            with self.subTest(start + " " + service):
                day = "2026-12-1" + str(number)                   # separate days
                self.assertEqual(self.book(start=start, service=service, day=day)["end_time"], end)

    def test_boundaries_that_do_not_fit(self):
        self.assert_book_rejected({
            "starts before opening": {"start": "07:59"},
            "120 minutes from 15:01": {"start": "15:01", "service": "Contract Drafting"},
            "60 minutes from 16:01": {"start": "16:01"},
            "15 minutes from 16:46": {"start": "16:46", "service": "Notarization of a Document"},
            "starts at closing": {"start": "17:00", "service": "Notarization of a Document"},
            "early morning": {"start": "00:30"},
        })

    def test_overnight_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            self.book(start="23:30")
        self.assertIn("Overnight", str(caught.exception))
        self.assertEqual(self.count(), 0)

    def test_past_dates_and_times_are_refused(self):
        now = datetime(2026, 12, 1, 10, 30)
        self.assert_book_rejected({
            "yesterday": {"day": "2026-11-30", "now": now},
            "earlier today": {"day": "2026-12-01", "start": "10:29", "now": now},
            "early morning today": {"day": "2026-12-01", "start": "08:00", "now": now},
        })
        self.assertEqual(self.book(day="2026-12-01", start="10:30", now=now)["start_time"], "10:30")
        self.assertEqual(self.book(day="2026-12-02", start="08:00", now=now)["start_time"], "08:00")


# ---------------------------------------------------------------------------
# Overlaps
# ---------------------------------------------------------------------------

class OverlapTests(AppointmentTestCase):

    def setUp(self):
        super().setUp()
        self.existing = self.book(start="10:00")                 # 10:00-11:00

    def test_overlapping_times_are_refused(self):
        self.assert_book_rejected({
            "same time": {"start": "10:00", "client": self.ben},
            "starts during": {"start": "10:30", "client": self.ben},
            "ends during": {"start": "09:30", "client": self.ben},
            "encloses": {"start": "09:00", "service": "Contract Drafting", "client": self.ben},
            "inside": {"start": "10:15", "service": "Notarization of a Document",
                       "client": self.ben},
        })

    def test_back_to_back_is_allowed(self):
        before = self.book(start="09:00", client=self.ben)       # ends 10:00
        after = self.book(start="11:00", client=self.carla)      # starts 11:00
        self.assertEqual((before["end_time"], after["start_time"]), ("10:00", "11:00"))

    def test_other_days_are_free(self):
        self.assertEqual(self.book(start="10:00", day="2026-12-03")["start_time"], "10:00")

    def test_confirmed_appointments_block(self):
        appointment_manager.confirm_appointment(self.connection, self.existing["appointment_id"])
        self.assert_book_rejected({"same time": {"start": "10:00", "client": self.ben}})

    def test_cancelled_appointments_free_the_slot(self):
        appointment_manager.cancel_appointment(self.connection, self.existing["appointment_id"])
        self.assertEqual(self.book(start="10:00", client=self.ben)["start_time"], "10:00")

    def test_completed_appointments_do_not_block(self):
        appointment_id = self.existing["appointment_id"]
        appointment_manager.confirm_appointment(self.connection, appointment_id)
        appointment_manager.complete_appointment(self.connection, appointment_id)
        self.assertEqual(self.book(start="10:30", client=self.ben)["start_time"], "10:30")


# ---------------------------------------------------------------------------
# Conflict of interest
# ---------------------------------------------------------------------------

class ConflictTests(AppointmentTestCase):

    def conflicts(self, client, adverse):
        return appointment_manager.find_conflicts(self.connection, client, adverse)

    def test_no_adverse_party_is_clear(self):
        self.assertEqual(self.conflicts(self.ana, ""), [])
        self.assertEqual(self.book(acknowledged=True)["conflict_check"], "Clear")

    def test_unknown_adverse_party_is_clear(self):
        self.assertEqual(self.conflicts(self.ana, "Dante Lopez"), [])
        self.assertEqual(self.book(adverse="Dante Lopez")["conflict_check"], "Clear")

    def test_adverse_party_who_is_a_client(self):
        found = self.conflicts(self.ana, "  ben   REYES ")
        self.assertEqual(len(found), 1)
        self.assertIn("is a client", found[0])

    def test_only_exact_names_match(self):
        for adverse in ["Ben", "Ben Reyes Jr.", "Benjamin Reyes"]:
            with self.subTest(adverse):
                self.assertEqual(self.conflicts(self.ana, adverse), [])

    def test_conflict_must_be_acknowledged(self):
        with self.assertRaises(ValueError) as caught:
            self.book(adverse="Ben Reyes")
        self.assertIn("conflict of interest", str(caught.exception))
        self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.count(), 0)

        appointment = self.book(adverse="Ben Reyes", acknowledged=True)
        self.assertEqual(appointment["conflict_check"], "Acknowledged")
        self.assertEqual(appointment["adverse_party"], "Ben Reyes")

    def test_client_who_was_an_adverse_party(self):
        earlier = self.book(start="08:00", client=self.ben, adverse="ana  cruz",
                            acknowledged=True)
        found = self.conflicts(self.ana, "")
        self.assertEqual(len(found), 1)
        self.assertIn(earlier["appointment_reference"], found[0])
        self.assertEqual(self.book(start="10:00", acknowledged=True)["conflict_check"],
                         "Acknowledged")

    def test_cancelled_appointments_still_count(self):
        earlier = self.book(start="08:00", client=self.ben, adverse="Dante Lopez")
        self.connection.execute("UPDATE appointments SET adverse_party = 'Ana Cruz', "
                                "status = 'Cancelled' WHERE appointment_id = ?",
                                (earlier["appointment_id"],))
        found = self.conflicts(self.ana, "")
        self.assertEqual(len(found), 1)
        self.assertIn("Cancelled", found[0])

    def test_both_kinds_of_conflict_are_listed(self):
        self.book(start="08:00", client=self.ben, adverse="Ana Cruz", acknowledged=True)
        self.assertEqual(len(self.conflicts(self.ana, "Carla Dizon")), 2)

    def test_client_cannot_be_their_own_adverse_party(self):
        with self.assertRaises(ValueError):
            self.conflicts(self.ana, " ANA cruz ")
        self.assert_book_rejected({
            "own name": {"adverse": "Ana Cruz"},
            "own name, acknowledged": {"adverse": "ana cruz", "acknowledged": True},
        })

    def test_missing_client_raises_value_error(self):
        with self.assertRaises(ValueError):
            self.conflicts(999, "Ben Reyes")


# ---------------------------------------------------------------------------
# Status changes
# ---------------------------------------------------------------------------

class StatusTests(AppointmentTestCase):

    def setUp(self):
        super().setUp()
        self.appointment_id = self.book()["appointment_id"]

    def change(self, action):
        function = getattr(appointment_manager, action + "_appointment")
        return function(self.connection, self.appointment_id)

    def assert_change_refused(self, action, expected_status):
        with self.assertRaises(ValueError):
            self.change(action)
        self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.stored(self.appointment_id)["status"], expected_status)

    def test_pending_confirmed_completed(self):
        self.assertEqual(self.change("confirm")["status"], "Confirmed")
        self.assertEqual(self.change("complete")["status"], "Completed")

    def test_pending_can_be_cancelled(self):
        self.assertEqual(self.change("cancel")["status"], "Cancelled")

    def test_confirmed_can_be_cancelled(self):
        self.change("confirm")
        self.assertEqual(self.change("cancel")["status"], "Cancelled")

    def test_forbidden_changes_from_pending_and_confirmed(self):
        self.assert_change_refused("complete", "Pending")        # must be Confirmed first
        self.change("confirm")
        self.assert_change_refused("confirm", "Confirmed")

    def test_completed_is_final(self):
        self.change("confirm")
        self.change("complete")
        for action in ["confirm", "complete", "cancel"]:
            with self.subTest(action):
                self.assert_change_refused(action, "Completed")

    def test_cancelled_is_final(self):
        self.change("cancel")
        for action in ["confirm", "complete", "cancel"]:
            with self.subTest(action):
                self.assert_change_refused(action, "Cancelled")

    def test_appointment_with_a_payment_cannot_be_cancelled(self):
        self.change("confirm")
        self.connection.execute(
            "INSERT INTO transactions (appointment_id, amount_centavos, receipt_number, "
            "payment_method, payment_date) VALUES (?, 50000, 'OR-0001', 'Cash', "
            "'2026-12-02 10:30:00')", (self.appointment_id,))
        self.assertEqual(
            appointment_manager.cancellation_block_reason(self.connection, self.appointment_id),
            "This appointment has a recorded payment and cannot be cancelled.")
        self.assert_change_refused("cancel", "Confirmed")

    def test_appointment_with_a_notarial_entry_cannot_be_cancelled(self):
        self.connection.execute(
            "INSERT INTO notarial_register (book_no, page_no, doc_no, series_year, "
            "entry_date, entry_time, notarial_act, document_title, principal_names, "
            "principal_addresses, personally_known, fee_centavos, place, appointment_id) "
            "VALUES ('1', 1, 1, 2026, '2026-12-01', '10:00', 'Jurat', 'Affidavit of Loss', "
            "'Ana Cruz', 'Quezon City', 1, 30000, 'Quezon City', ?)", (self.appointment_id,))
        self.assertEqual(
            appointment_manager.cancellation_block_reason(self.connection, self.appointment_id),
            "This appointment is linked to a notarial register entry and cannot be cancelled.")
        self.assert_change_refused("cancel", "Pending")

    def test_unlinked_unpaid_appointment_has_no_cancellation_block(self):
        self.assertIsNone(
            appointment_manager.cancellation_block_reason(self.connection, self.appointment_id))
        self.change("cancel")
        self.assertEqual(appointment_manager.get_appointment(
            self.connection, self.appointment_id)["status"], "Cancelled")

    def test_missing_appointment_raises_value_error(self):
        for action in ["confirm", "complete", "cancel"]:
            with self.subTest(action):
                function = getattr(appointment_manager, action + "_appointment")
                with self.assertRaises(ValueError):
                    function(self.connection, 999)
                self.assertFalse(self.connection.in_transaction)
        with self.assertRaises(ValueError):
            appointment_manager.get_appointment(self.connection, 999)


# ---------------------------------------------------------------------------
# Rescheduling
# ---------------------------------------------------------------------------

class RescheduleTests(AppointmentTestCase):

    def setUp(self):
        super().setUp()
        self.appointment = self.book(start="10:00")             # 10:00-11:00, 60 min
        self.appointment_id = self.appointment["appointment_id"]

    def reschedule(self, day=DAY, start="14:00", appointment_id=None, now=NOW):
        return appointment_manager.reschedule_appointment(
            self.connection, appointment_id or self.appointment_id, day, start, now)

    def assert_reschedule_refused(self, **details):
        before = self.stored(self.appointment_id)
        with self.assertRaises(ValueError):
            self.reschedule(**details)
        self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.stored(self.appointment_id), before)

    def test_new_date_and_time_keep_reference_status_and_fee(self):
        moved = self.reschedule(day="2026-12-04", start="13:15")
        self.assertEqual((moved["appointment_date"], moved["start_time"], moved["end_time"]),
                         ("2026-12-04", "13:15", "14:15"))
        for key in ["appointment_reference", "status", "fee_centavos", "duration_min",
                    "conflict_check", "legal_matter"]:
            self.assertEqual(moved[key], self.appointment[key])

    def test_confirmed_stays_confirmed(self):
        appointment_manager.confirm_appointment(self.connection, self.appointment_id)
        self.assertEqual(self.reschedule()["status"], "Confirmed")

    def test_end_time_uses_the_duration_snapshot(self):
        service_manager.update_service(self.connection, self.services["Legal Consultation"],
                                       "Legal Consultation", "Consultation", "1500", "120")
        self.assertEqual(self.reschedule(start="15:30")["end_time"], "16:30")

    def test_may_overlap_its_own_old_time(self):
        self.assertEqual(self.reschedule(start="10:30")["end_time"], "11:30")

    def test_occupied_slot_is_refused(self):
        self.book(start="14:00", client=self.ben)
        self.assert_reschedule_refused(start="14:30")

    def test_office_hours_and_past_times_apply(self):
        self.assert_reschedule_refused(start="16:30")                       # ends 17:30
        self.assert_reschedule_refused(start="07:00")
        self.assert_reschedule_refused(day="2026-11-30")
        self.assert_reschedule_refused(day="2026-12-01", start="09:00",
                                       now=datetime(2026, 12, 1, 9, 30))
        self.assert_reschedule_refused(start="2pm")

    def test_completed_and_cancelled_cannot_be_rescheduled(self):
        appointment_manager.confirm_appointment(self.connection, self.appointment_id)
        appointment_manager.complete_appointment(self.connection, self.appointment_id)
        self.assert_reschedule_refused()

        other = self.book(start="15:00", client=self.ben)["appointment_id"]
        appointment_manager.cancel_appointment(self.connection, other)
        with self.assertRaises(ValueError):
            self.reschedule(appointment_id=other)
        self.assertEqual(self.stored(other)["start_time"], "15:00")

    def test_missing_appointment_raises_value_error(self):
        with self.assertRaises(ValueError):
            self.reschedule(appointment_id=999)
        self.assertFalse(self.connection.in_transaction)


# ---------------------------------------------------------------------------
# Listing
# ---------------------------------------------------------------------------

class ListingTests(AppointmentTestCase):

    def setUp(self):
        super().setUp()
        self.carla_late = self.book(start="15:00", client=self.carla)                 # 0001
        self.ana_next_day = self.book(start="08:00", day="2026-12-03")                # 0002
        self.ben_early = self.book(start="08:00", client=self.ben)                    # 0003
        self.ana_noon = self.book(start="12:00")                                      # 0004

    def references(self, **filters):
        return [appointment["appointment_reference"] for appointment in
                appointment_manager.list_appointments(self.connection, **filters)]

    def test_everything_sorted_by_date_and_time(self):
        self.assertEqual(self.references(), ["APT-20261201-0003", "APT-20261201-0004",
                                             "APT-20261201-0001", "APT-20261201-0002"])
        listed = appointment_manager.list_appointments(self.connection)
        self.assertTrue(all(type(a) is dict and set(a) == APPOINTMENT_KEYS for a in listed))
        self.assertEqual(listed[0]["client_name"], "Ben Reyes")
        self.assertEqual(listed[0]["service_name"], "Legal Consultation")

    def test_search_by_partial_client_name(self):
        self.assertEqual(self.references(search_text="  CRUZ "),
                         ["APT-20261201-0004", "APT-20261201-0002"])
        self.assertEqual(self.references(search_text="dizon"), ["APT-20261201-0001"])

    def test_search_by_partial_reference(self):
        self.assertEqual(self.references(search_text="apt-20261201-0003"),
                         ["APT-20261201-0003"])
        self.assertEqual(self.references(search_text="0001"), ["APT-20261201-0001"])
        self.assertEqual(len(self.references(search_text="apt-2026")), 4)

    def test_search_with_no_match_and_wildcards(self):
        for text in ["zzz", "%", "_", "APT-2026%"]:
            with self.subTest(text):
                self.assertEqual(self.references(search_text=text), [])

    def test_filter_by_date(self):
        self.assertEqual(self.references(appointment_date="2026-12-03"), ["APT-20261201-0002"])
        self.assertEqual(self.references(appointment_date="2026-11-01"), [])   # past date is fine
        with self.assertRaises(ValueError):
            self.references(appointment_date="03/12/2026")

    def test_client_history(self):
        self.assertEqual(self.references(client_id=self.ana),
                         ["APT-20261201-0004", "APT-20261201-0002"])
        self.assertEqual(self.references(client_id=999), [])

    def test_filters_combine(self):
        self.assertEqual(self.references(client_id=self.ana, appointment_date=DAY),
                         ["APT-20261201-0004"])
        self.assertEqual(self.references(search_text="reyes", appointment_date="2026-12-03"), [])

    def test_cancelled_appointments_are_still_listed(self):
        appointment_manager.cancel_appointment(self.connection, self.ana_noon["appointment_id"])
        listed = appointment_manager.list_appointments(self.connection, client_id=self.ana)
        self.assertEqual([a["status"] for a in listed], ["Cancelled", "Pending"])


class DatabaseErrorTests(AppointmentTestCase):

    def test_database_errors_are_passed_on(self):
        self.connection.close()
        with self.assertRaises(sqlite3.Error):
            appointment_manager.list_appointments(self.connection)
        with self.assertRaises(sqlite3.Error):
            self.book()


class CheckAndBookingTimeTests(AppointmentTestCase):
    """check_booking, check_reschedule and check_status_change make the same
    checks as saving, without saving; created_at is when it was booked."""

    def test_the_booking_time_is_recorded_apart_from_the_appointment_date(self):
        appointment = self.book(day="2026-12-04", start="10:00")
        self.assertEqual(appointment["created_at"], "2026-12-01 07:00:00")
        self.assertEqual(appointment["appointment_date"], "2026-12-04")

    def test_the_booking_time_never_changes(self):
        appointment_id = self.book()["appointment_id"]
        appointment_manager.reschedule_appointment(self.connection, appointment_id,
                                                   "2026-12-04", "13:00", NOW)
        appointment_manager.confirm_appointment(self.connection, appointment_id)
        appointment_manager.cancel_appointment(self.connection, appointment_id)
        self.assertEqual(self.stored(appointment_id)["created_at"], "2026-12-01 07:00:00")

    def test_check_booking_returns_what_would_be_booked(self):
        booking = appointment_manager.check_booking(
            self.connection, self.ana, self.services["Legal Consultation"],
            "Land title concern", "", DAY, "10:00", NOW)
        self.assertEqual(
            {key: booking[key] for key in ("client_name", "service_name", "appointment_date",
                                           "start_time", "end_time", "fee_centavos",
                                           "duration_min", "adverse_party")},
            {"client_name": "Ana Cruz", "service_name": "Legal Consultation",
             "appointment_date": DAY, "start_time": "10:00", "end_time": "11:00",
             "fee_centavos": 150000, "duration_min": 60, "adverse_party": None})
        self.assertEqual(self.count(), 0)
        self.assertFalse(self.connection.in_transaction)

    def test_check_booking_refuses_what_booking_refuses(self):
        self.book(start="10:00")
        cases = {"taken slot": {"start": "10:30"},
                 "after office hours": {"start": "16:30"},
                 "in the past": {"day": "2026-11-30"},
                 "blank matter": {"legal_matter": " "}}
        for label, details in cases.items():
            with self.subTest(label):
                values = {"start": "10:00", "day": DAY,
                          "legal_matter": "Land title concern", **details}
                with self.assertRaises(ValueError) as checked:
                    appointment_manager.check_booking(
                        self.connection, self.ben, self.services["Legal Consultation"],
                        values["legal_matter"], "", values["day"], values["start"], NOW)
                with self.assertRaises(ValueError) as booked:
                    self.book(client=self.ben, **details)
                self.assertEqual(str(checked.exception), str(booked.exception))
        self.assertEqual(self.count(), 1)

    def test_check_reschedule_gives_the_new_times_without_saving(self):
        appointment_id = self.book(start="10:00")["appointment_id"]
        moved = appointment_manager.check_reschedule(self.connection, appointment_id,
                                                     "2026-12-04", "13:15", NOW)
        self.assertEqual((moved["appointment_date"], moved["start_time"]), (DAY, "10:00"))
        self.assertEqual((moved["new_date"], moved["new_start_time"], moved["new_end_time"]),
                         ("2026-12-04", "13:15", "14:15"))
        self.assertEqual(self.stored(appointment_id)["start_time"], "10:00")

    def test_check_reschedule_refuses_final_statuses_and_taken_slots(self):
        taken = self.book(start="14:00", client=self.ben)["appointment_id"]
        appointment_id = self.book(start="10:00")["appointment_id"]
        with self.assertRaises(ValueError):
            appointment_manager.check_reschedule(self.connection, appointment_id,
                                                 DAY, "14:30", NOW)
        appointment_manager.cancel_appointment(self.connection, taken)
        appointment_manager.check_reschedule(self.connection, appointment_id,
                                             DAY, "14:30", NOW)    # freed by cancelling
        appointment_manager.cancel_appointment(self.connection, appointment_id)
        with self.assertRaises(ValueError):
            appointment_manager.check_reschedule(self.connection, appointment_id,
                                                 DAY, "15:00", NOW)

    def test_check_status_change_allows_only_the_existing_transitions(self):
        appointment_id = self.book()["appointment_id"]
        check = appointment_manager.check_status_change
        allowed = {"Pending": {"Confirmed", "Cancelled"},
                   "Confirmed": {"Completed", "Cancelled"},
                   "Completed": set(), "Cancelled": set()}
        steps = [("Pending", None),
                 ("Confirmed", appointment_manager.confirm_appointment),
                 ("Completed", appointment_manager.complete_appointment)]
        for status, action in steps:
            if action is not None:
                action(self.connection, appointment_id)
            for new_status in ("Confirmed", "Completed", "Cancelled"):
                with self.subTest(status=status, new_status=new_status):
                    if new_status in allowed[status]:
                        self.assertEqual(check(self.connection, appointment_id,
                                               new_status)["status"], status)
                    else:
                        with self.assertRaises(ValueError):
                            check(self.connection, appointment_id, new_status)
                    self.assertEqual(self.stored(appointment_id)["status"], status)
        with self.assertRaises(ValueError):
            check(self.connection, appointment_id, "Rescheduled")     # not a status action

    def test_check_status_change_refuses_cancelling_a_paid_appointment(self):
        appointment_id = self.book()["appointment_id"]
        transaction_manager.record_payment(self.connection, appointment_id, "100", "Cash",
                                           now=NOW)
        with self.assertRaises(ValueError):
            appointment_manager.check_status_change(self.connection, appointment_id,
                                                    "Cancelled")
        self.assertEqual(self.stored(appointment_id)["status"], "Pending")

    def test_confirming_records_no_payment(self):
        appointment_id = self.book()["appointment_id"]
        appointment_manager.confirm_appointment(self.connection, appointment_id)
        self.assertEqual(self.connection.execute(
            "SELECT COUNT(*) FROM transactions").fetchone()[0], 0)

if __name__ == "__main__":
    unittest.main()
