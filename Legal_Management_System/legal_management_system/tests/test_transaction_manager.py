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

NOW = datetime(2026, 12, 2, 10, 30, 0)        # payments are recorded at this moment
BOOKING_TIME = datetime(2026, 12, 1, 7, 0)    # appointments are booked at this moment
METHODS = ["Cash", "Check", "Bank Transfer", "E-Wallet"]

PAYMENT_KEYS = {
    "transaction_id", "appointment_id", "amount_centavos", "receipt_number",
    "payment_method", "payment_date", "notes", "appointment_reference", "client_name",
}
SUMMARY_KEYS = {
    "appointment_id", "appointment_reference", "client_name", "service_name",
    "appointment_status", "fee_centavos", "total_paid_centavos", "balance_centavos",
    "payment_status", "payment_count",
}


class PaymentTestCase(unittest.TestCase):
    """Every test uses its own temporary database, never data/schedryn.db."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)       # runs last, after connections close
        self.db_path = os.path.join(temporary.name, "test_schedryn.db")
        database.init_db(self.db_path)
        self.connection = database.connect(self.db_path)
        self.addCleanup(self.connection.close)
        database.seed_default_services(self.connection)

        self.ana = client_manager.add_client(
            self.connection, "Ana Cruz", "Individual", "09171234567")["client_id"]
        self.ben = client_manager.add_client(
            self.connection, "Ben Reyes", "Individual", "09181234567")["client_id"]
        self.services = {s["name"]: s["service_id"]
                         for s in service_manager.list_services(self.connection)}
        # Legal Consultation: fee PHP 1,500.00 (150000 centavos), 60 minutes.
        self.appointment_id = self.book("09:00")
        self.next_or = 0

    def book(self, start, client=None, service="Legal Consultation"):
        return appointment_manager.create_appointment(
            self.connection, client or self.ana, self.services[service],
            "Land title concern", "", "2026-12-02", start, False,
            BOOKING_TIME)["appointment_id"]

    def pay(self, amount="500", method="Cash", receipt=None, notes="",
            appointment_id=None, now=NOW, connection=None):
        if receipt is None:
            self.next_or = self.next_or + 1
            receipt = "OR-" + str(self.next_or).zfill(4)
        return transaction_manager.record_payment(
            connection or self.connection, appointment_id or self.appointment_id,
            amount, method, receipt, notes, now)

    def summary(self, appointment_id=None):
        return transaction_manager.get_payment_summary(
            self.connection, appointment_id or self.appointment_id)

    def count(self):
        return self.connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]

    def assert_refused(self, cases, appointment_id=None):
        """Each payment must raise ValueError, save nothing, leave no open
        transaction and leave the appointment's summary unchanged."""
        before_count = self.count()
        before_summary = self.summary(appointment_id)
        for label, details in cases.items():
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    self.pay(appointment_id=appointment_id, **details)
                self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.count(), before_count)
        self.assertEqual(self.summary(appointment_id), before_summary)


# ---------------------------------------------------------------------------
# Recording payments, balances and status
# ---------------------------------------------------------------------------

class RecordPaymentTests(PaymentTestCase):

    def test_partial_payment_is_saved(self):
        payment = self.pay(amount="500", method="E-Wallet", receipt="OR-0500",
                           notes="  GCash ref 7788  ")
        self.assertIs(type(payment), dict)
        self.assertEqual(set(payment), PAYMENT_KEYS)
        self.assertEqual(payment["appointment_id"], self.appointment_id)
        self.assertEqual(payment["amount_centavos"], 50000)
        self.assertEqual(payment["receipt_number"], "OR-0500")
        self.assertEqual(payment["payment_method"], "E-Wallet")
        self.assertEqual(payment["payment_date"], "2026-12-02 10:30:00")
        self.assertEqual(payment["notes"], "GCash ref 7788")
        self.assertEqual(payment["appointment_reference"], "APT-20261201-0001")
        self.assertEqual(payment["client_name"], "Ana Cruz")

    def test_status_goes_unpaid_partially_paid_paid(self):
        steps = [(None, "Unpaid", 0, 150000, 0),
                 ("500", "Partially Paid", 50000, 100000, 1),
                 ("750.50", "Partially Paid", 125050, 24950, 2),
                 ("249.50", "Paid", 150000, 0, 3)]
        for amount, status, paid, balance, count in steps:
            with self.subTest(amount):
                if amount is not None:
                    self.pay(amount=amount)
                summary = self.summary()
                self.assertEqual((summary["payment_status"], summary["total_paid_centavos"],
                                  summary["balance_centavos"], summary["payment_count"]),
                                 (status, paid, balance, count))

    def test_single_full_payment(self):
        self.pay(amount="1,500.00")
        self.assertEqual(self.summary()["payment_status"], "Paid")

    def test_exact_balance_accepted_and_one_centavo_more_refused(self):
        self.pay(amount="1,499.99")
        self.assertEqual(self.summary()["balance_centavos"], 1)
        self.assert_refused({"one centavo over": {"amount": "0.02"}})
        self.pay(amount="0.01")
        self.assertEqual(self.summary()["payment_status"], "Paid")

    def test_overpayment_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            self.pay(amount="1,500.01")
        self.assertIn("more than the remaining balance", str(caught.exception))
        self.assertEqual(self.count(), 0)

    def test_fully_paid_appointment_refuses_more(self):
        self.pay(amount="1500")
        with self.assertRaises(ValueError) as caught:
            self.pay(amount="0.01")
        self.assertIn("already fully paid", str(caught.exception))
        self.assertEqual(self.summary()["payment_count"], 1)

    def test_invalid_amounts_are_refused(self):
        bad = ["", "   ", "0", "0.00", "-5", "12.345", "1,50", "abc", "1e3", "NaN",
               "₱300", "PHP 300", "٣٠٠"]
        self.assert_refused({repr(text): {"amount": text} for text in bad})

    def test_payment_date_comes_from_now(self):
        payment = self.pay(now=datetime(2026, 12, 3, 8, 5, 9, 654321))
        self.assertEqual(payment["payment_date"], "2026-12-03 08:05:09")

    def test_notes(self):
        self.assertIsNone(self.pay(amount="1", notes="")["notes"])
        self.assertIsNone(self.pay(amount="1", notes="    ")["notes"])
        self.assertEqual(len(self.pay(amount="1", notes=" " + "n" * 500 + " ")["notes"]), 500)
        self.assertEqual(self.connection.execute(
            "SELECT COUNT(*) FROM transactions WHERE notes IS NULL").fetchone()[0], 2)
        self.assert_refused({"501 characters": {"amount": "1", "notes": "n" * 501}})

    def test_no_correction_or_reversal_functions(self):
        public = [name for name in dir(transaction_manager) if not name.startswith("_")]
        for word in ["update", "edit", "delete", "remove", "void", "cancel", "refund", "reverse"]:
            self.assertEqual([name for name in public if word in name.lower()], [], word)


# ---------------------------------------------------------------------------
# OR numbers and payment methods
# ---------------------------------------------------------------------------

class OrNumberTests(PaymentTestCase):

    def test_valid_or_numbers(self):
        for receipt in ["OR-0001", "12345", "2026/0001", "abc-12/X", "A" * 30]:
            with self.subTest(receipt):
                self.assertEqual(self.pay(amount="1", receipt=receipt)["receipt_number"], receipt)
        self.assertEqual(self.pay(amount="1", receipt="  OR-7  ")["receipt_number"], "OR-7")

    def test_invalid_or_numbers(self):
        bad = {"empty": "", "only spaces": "   ", "31 characters": "A" * 31,
               "space inside": "OR 0001", "underscore": "OR_0001", "hash": "OR#1",
               "dot": "OR.1", "non-English letter": "ÖR-1",
               "Arabic-Indic digits": "١٢٣", "percent": "OR%1"}
        self.assert_refused({label: {"receipt": text} for label, text in bad.items()})

    def test_duplicate_or_numbers_are_refused(self):
        other_appointment = self.book("11:00", client=self.ben)
        self.pay(receipt="OR-0001")
        self.assert_refused({"same appointment": {"receipt": "OR-0001"},
                             "different letter case": {"receipt": "or-0001"},
                             "padded": {"receipt": "  OR-0001 "}})
        self.assert_refused({"another appointment": {"receipt": "Or-0001"}},
                            appointment_id=other_appointment)
        with self.assertRaises(ValueError) as caught:
            self.pay(receipt="or-0001")
        self.assertIn("already been used", str(caught.exception))

    def test_submitted_letter_case_is_kept(self):
        self.assertEqual(self.pay(receipt="or-AbC/9")["receipt_number"], "or-AbC/9")


class MethodTests(PaymentTestCase):

    def test_all_approved_methods(self):
        for method in METHODS:
            with self.subTest(method):
                self.assertEqual(self.pay(amount="1", method=method)["payment_method"], method)

    def test_other_methods_are_refused(self):
        self.assert_refused({repr(method): {"method": method} for method in
                             ["", "  ", "GCash", "cash", "Credit Card", "Bank transfer"]})
        self.assertEqual(self.pay(method="  Cash  ")["payment_method"], "Cash")


# ---------------------------------------------------------------------------
# Appointment eligibility and the fee snapshot
# ---------------------------------------------------------------------------

class EligibilityTests(PaymentTestCase):

    def test_pending_confirmed_and_completed_can_be_paid(self):
        confirmed = self.book("10:00")
        completed = self.book("11:00")
        appointment_manager.confirm_appointment(self.connection, confirmed)
        appointment_manager.confirm_appointment(self.connection, completed)
        appointment_manager.complete_appointment(self.connection, completed)
        for appointment_id in [self.appointment_id, confirmed, completed]:
            with self.subTest(appointment_id):
                payment = self.pay(appointment_id=appointment_id)
                self.assertEqual(payment["appointment_id"], appointment_id)

    def test_missing_appointment_is_refused(self):
        with self.assertRaises(ValueError):
            self.pay(appointment_id=999)
        self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.count(), 0)

    def test_cancelled_appointment_is_refused(self):
        appointment_manager.cancel_appointment(self.connection, self.appointment_id)
        with self.assertRaises(ValueError) as caught:
            self.pay()
        self.assertIn("cancelled", str(caught.exception))
        self.assertEqual(self.count(), 0)
        summary = self.summary()
        self.assertEqual((summary["appointment_status"], summary["payment_status"]),
                         ("Cancelled", "Unpaid"))

    def test_paid_appointment_can_no_longer_be_cancelled(self):
        self.pay()
        with self.assertRaises(ValueError):
            appointment_manager.cancel_appointment(self.connection, self.appointment_id)
        self.assertEqual(self.summary()["appointment_status"], "Pending")

    def test_balance_uses_the_copied_fee(self):
        service_manager.update_service(self.connection, self.services["Legal Consultation"],
                                       "Legal Consultation", "Consultation", "2,500", "60")
        self.assertEqual(self.summary()["fee_centavos"], 150000)
        self.assert_refused({"new price": {"amount": "2,500"}})
        self.pay(amount="1,500")
        self.assertEqual(self.summary()["payment_status"], "Paid")


# ---------------------------------------------------------------------------
# Summary, retrieval and history
# ---------------------------------------------------------------------------

class SummaryAndRetrievalTests(PaymentTestCase):

    def test_summary_shape(self):
        summary = self.summary()
        self.assertIs(type(summary), dict)
        self.assertEqual(summary, {
            "appointment_id": self.appointment_id,
            "appointment_reference": "APT-20261201-0001", "client_name": "Ana Cruz",
            "service_name": "Legal Consultation", "appointment_status": "Pending",
            "fee_centavos": 150000, "total_paid_centavos": 0, "balance_centavos": 150000,
            "payment_status": "Unpaid", "payment_count": 0})
        self.assertEqual(set(summary), SUMMARY_KEYS)

    def test_summary_of_missing_appointment(self):
        with self.assertRaises(ValueError):
            transaction_manager.get_payment_summary(self.connection, 999)

    def test_get_payment(self):
        saved = self.pay()
        self.assertEqual(transaction_manager.get_payment(
            self.connection, saved["transaction_id"]), saved)
        with self.assertRaises(ValueError):
            transaction_manager.get_payment(self.connection, 999)


class ManySummariesTests(PaymentTestCase):
    """get_payment_summaries() must give exactly what get_payment_summary()
    gives for each appointment."""

    def setUp(self):
        super().setUp()
        self.partly = self.appointment_id                          # 500 of 1,500 paid
        self.pay("500")
        self.paid = self.book("11:00", client=self.ben)            # paid in two parts
        self.pay("1000", appointment_id=self.paid)
        self.pay("500", appointment_id=self.paid)
        self.unpaid = self.book("13:00")
        self.cancelled = self.book("15:00", client=self.ben)
        appointment_manager.cancel_appointment(self.connection, self.cancelled)

    def test_same_as_one_at_a_time(self):
        appointments = appointment_manager.list_appointments(self.connection)
        summaries = transaction_manager.get_payment_summaries(self.connection, appointments)
        self.assertEqual(set(summaries),
                         {self.partly, self.paid, self.unpaid, self.cancelled})
        for appointment_id, summary in summaries.items():
            with self.subTest(appointment_id=appointment_id):
                self.assertEqual(summary, self.summary(appointment_id))
                self.assertEqual(set(summary), SUMMARY_KEYS)
        self.assertEqual([summaries[i]["payment_status"]
                          for i in (self.partly, self.paid, self.unpaid, self.cancelled)],
                         ["Partially Paid", "Paid", "Unpaid", "Unpaid"])
        self.assertEqual(summaries[self.paid]["payment_count"], 2)
        self.assertEqual(summaries[self.partly]["balance_centavos"], 100000)
        self.assertEqual(summaries[self.cancelled]["appointment_status"], "Cancelled")

    def test_only_the_appointments_given(self):
        one = [appointment_manager.get_appointment(self.connection, self.paid)]
        summaries = transaction_manager.get_payment_summaries(self.connection, one)
        self.assertEqual(summaries, {self.paid: self.summary(self.paid)})

    def test_no_appointments(self):
        self.assertEqual(transaction_manager.get_payment_summaries(self.connection, []), {})

    def test_uses_the_copied_fee_not_the_current_price(self):
        service_manager.update_service(self.connection, self.services["Legal Consultation"],
                                       "Legal Consultation", "Consultation", "2000", "60")
        appointments = appointment_manager.list_appointments(self.connection)
        summaries = transaction_manager.get_payment_summaries(self.connection, appointments)
        self.assertEqual(summaries[self.partly]["fee_centavos"], 150000)
        self.assertEqual(summaries[self.partly], self.summary(self.partly))

    def test_reads_without_writing(self):
        appointments = appointment_manager.list_appointments(self.connection)
        before = self.count()
        transaction_manager.get_payment_summaries(self.connection, appointments)
        self.assertEqual(self.count(), before)
        self.assertFalse(self.connection.in_transaction)


class HistoryTests(PaymentTestCase):

    def setUp(self):
        super().setUp()
        self.ben_appointment = self.book("11:00", client=self.ben)       # APT-20261201-0002
        # Recorded out of date order on purpose; two share the same moment.
        self.pay(amount="100", receipt="OR-0003", now=datetime(2026, 12, 3, 9, 0))
        self.pay(amount="200", receipt="OR-0001", now=datetime(2026, 12, 2, 9, 0))
        self.pay(amount="300", receipt="2026/0002", appointment_id=self.ben_appointment,
                 now=datetime(2026, 12, 2, 9, 0))
        self.pay(amount="400", receipt="OR-0004", appointment_id=self.ben_appointment,
                 now=datetime(2026, 12, 2, 16, 45))

    def receipts(self, **filters):
        return [payment["receipt_number"] for payment in
                transaction_manager.list_payments(self.connection, **filters)]

    def test_history_sorted_by_date_then_id(self):
        self.assertEqual(self.receipts(), ["OR-0001", "2026/0002", "OR-0004", "OR-0003"])
        listed = transaction_manager.list_payments(self.connection)
        self.assertTrue(all(type(p) is dict and set(p) == PAYMENT_KEYS for p in listed))

    def test_filter_by_appointment(self):
        self.assertEqual(self.receipts(appointment_id=self.ben_appointment),
                         ["2026/0002", "OR-0004"])
        self.assertEqual(self.receipts(appointment_id=999), [])

    def test_search_or_number_client_and_reference(self):
        self.assertEqual(self.receipts(search_text="or-000"), ["OR-0001", "OR-0004", "OR-0003"])
        self.assertEqual(self.receipts(search_text="/00"), ["2026/0002"])
        self.assertEqual(self.receipts(search_text="  REYES "), ["2026/0002", "OR-0004"])
        self.assertEqual(self.receipts(search_text="apt-20261201-0001"),
                         ["OR-0001", "OR-0003"])
        self.assertEqual(self.receipts(search_text="zzz"), [])

    def test_percent_and_underscore_are_ordinary_characters(self):
        for text in ["%", "_", "OR%", "OR_0001", "%0%"]:
            with self.subTest(text):
                self.assertEqual(self.receipts(search_text=text), [])

    def test_filter_by_payment_date(self):
        self.assertEqual(self.receipts(payment_date="2026-12-02"),
                         ["OR-0001", "2026/0002", "OR-0004"])
        self.assertEqual(self.receipts(payment_date=" 2026-12-03 "), ["OR-0003"])
        self.assertEqual(self.receipts(payment_date="2026-11-30"), [])
        for text in ["2026-12-2", "12/02/2026", "2026-02-30", "today",
                     "٢٠٢٦-12-02"]:
            with self.subTest(text):
                with self.assertRaises(ValueError):
                    self.receipts(payment_date=text)

    def test_filters_combine(self):
        self.assertEqual(self.receipts(appointment_id=self.ben_appointment,
                                       payment_date="2026-12-02", search_text="or"),
                         ["OR-0004"])


# ---------------------------------------------------------------------------
# Locked writes with two connections
# ---------------------------------------------------------------------------

class LockedWriteTests(PaymentTestCase):
    """
    A second connection with no busy wait (timeout=0) is refused at once while
    another write is in progress, so it can never check a stale balance or OR
    list. These tests do not depend on timing.
    """

    def second_connection(self):
        other = sqlite3.connect(self.db_path, timeout=0, isolation_level=None)
        other.row_factory = sqlite3.Row
        other.execute("PRAGMA foreign_keys = ON")
        self.addCleanup(other.close)
        return other

    def test_second_writer_waits_for_the_first(self):
        other = self.second_connection()
        with database.write_transaction(self.connection):
            # First writer has taken the lock and saved, but not yet committed.
            self.connection.execute(
                "INSERT INTO transactions (appointment_id, amount_centavos, receipt_number, "
                "payment_method, payment_date) VALUES (?, 100000, 'OR-0100', 'Cash', "
                "'2026-12-02 10:00:00')", (self.appointment_id,))
            with self.assertRaises(sqlite3.OperationalError):
                self.pay(amount="1000", receipt="OR-0200", connection=other)
            self.assertFalse(other.in_transaction)

        # After the commit, the second writer sees the first payment.
        with self.assertRaises(ValueError):
            self.pay(amount="1000", receipt="OR-0200", connection=other)   # balance is 500
        with self.assertRaises(ValueError):
            self.pay(amount="1", receipt="or-0100", connection=other)      # duplicate OR
        self.pay(amount="500", receipt="OR-0200", connection=other)
        self.assertEqual(self.summary()["payment_status"], "Paid")
        self.assertEqual(self.count(), 2)

    def test_cancellation_waits_for_a_payment(self):
        other = self.second_connection()
        with database.write_transaction(self.connection):
            self.connection.execute(
                "INSERT INTO transactions (appointment_id, amount_centavos, receipt_number, "
                "payment_method, payment_date) VALUES (?, 50000, 'OR-0100', 'Cash', "
                "'2026-12-02 10:00:00')", (self.appointment_id,))
            with self.assertRaises(sqlite3.OperationalError):
                appointment_manager.cancel_appointment(other, self.appointment_id)
        with self.assertRaises(ValueError):                 # now it has a payment
            appointment_manager.cancel_appointment(other, self.appointment_id)
        self.assertEqual(self.summary()["appointment_status"], "Pending")


class DatabaseErrorTests(PaymentTestCase):

    def test_database_errors_are_passed_on(self):
        self.connection.close()
        with self.assertRaises(sqlite3.Error):
            transaction_manager.list_payments(self.connection)
        with self.assertRaises(sqlite3.Error):
            self.pay()


if __name__ == "__main__":
    unittest.main()
