import os
import sqlite3
import tempfile
import unittest
from datetime import datetime

import database
import service_manager

SERVICE_KEYS = {"service_id", "name", "category", "price_centavos", "duration_min", "status",
                "created_at"}
# When the test services are added (the clock passed to add_service).
ADDED_AT = datetime(2026, 12, 1, 9, 30, 15)
ADDED_AT_TEXT = "2026-12-01 09:30:15"


class ServiceManagerTestCase(unittest.TestCase):
    """Every test uses its own temporary database, never data/schedryn.db."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)       # runs last, after the connection closes
        db_path = os.path.join(temporary.name, "test_schedryn.db")
        database.init_db(db_path)
        self.connection = database.connect(db_path)
        self.addCleanup(self.connection.close)

    def add(self, name="Legal Consultation", category="Consultation",
            fee_text="1,500.00", duration_text="60"):
        return service_manager.add_service(
            self.connection, name, category, fee_text, duration_text, now=ADDED_AT)

    def count(self):
        return self.connection.execute("SELECT COUNT(*) FROM services").fetchone()[0]

    def assert_add_rejected(self, cases):
        """Each set of details must raise ValueError and save nothing."""
        for label, details in cases.items():
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    self.add(**details)
                self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.count(), 0)


class ListAndGetTests(ServiceManagerTestCase):

    def test_empty_database_has_no_services(self):
        self.assertEqual(service_manager.list_services(self.connection), [])

    def test_list_is_sorted_by_name_ignoring_case(self):
        self.add(name="contract Review", category="Document Review")
        self.add(name="Affidavit Preparation", category="Document Preparation")
        self.add(name="Court Appearance", category="Legal Representation")
        names = [service["name"] for service in service_manager.list_services(self.connection)]
        self.assertEqual(names, ["Affidavit Preparation", "contract Review", "Court Appearance"])

    def test_active_only_leaves_out_inactive_services(self):
        first = self.add(name="Legal Consultation")
        self.add(name="Contract Review", category="Document Review")
        service_manager.deactivate_service(self.connection, first["service_id"])
        all_names = [s["name"] for s in service_manager.list_services(self.connection)]
        active_names = [s["name"] for s in service_manager.list_services(
            self.connection, active_only=True)]
        self.assertEqual(all_names, ["Contract Review", "Legal Consultation"])
        self.assertEqual(active_names, ["Contract Review"])

    def test_lists_the_seeded_default_services(self):
        database.seed_default_services(self.connection)
        services = service_manager.list_services(self.connection)
        self.assertEqual(len(services), 8)
        self.assertTrue(all(type(service) is dict for service in services))
        self.assertTrue(all(set(service) == SERVICE_KEYS for service in services))

    def test_get_service_returns_a_plain_dictionary(self):
        added = self.add()
        service = service_manager.get_service(self.connection, added["service_id"])
        self.assertIs(type(service), dict)
        self.assertEqual(service, {
            "service_id": added["service_id"], "name": "Legal Consultation",
            "category": "Consultation", "price_centavos": 150000,
            "duration_min": 60, "status": "Active", "created_at": ADDED_AT_TEXT})

    def test_missing_service_raises_value_error(self):
        with self.assertRaises(ValueError):
            service_manager.get_service(self.connection, 999)


class AddServiceTests(ServiceManagerTestCase):

    def test_new_service_is_saved_as_active(self):
        service = self.add(name="  Contract Drafting  ", category=" Document Preparation ",
                           fee_text=" 5,000 ", duration_text=" 120 ")
        self.assertEqual(service["name"], "Contract Drafting")
        self.assertEqual(service["category"], "Document Preparation")
        self.assertEqual(service["price_centavos"], 500000)
        self.assertEqual(service["duration_min"], 120)
        self.assertEqual(service["status"], "Active")
        self.assertEqual(self.count(), 1)

    def test_every_approved_category_is_accepted(self):
        categories = ["Consultation", "Notarial Service", "Document Preparation",
                      "Document Review", "Legal Representation"]
        for number, category in enumerate(categories, start=1):
            self.add(name="Service " + str(number), category=category)
        saved = [s["category"] for s in service_manager.list_services(self.connection)]
        self.assertEqual(saved, categories)

    def test_fee_is_converted_exactly_to_centavos(self):
        cases = {"1500": 150000, "1,500": 150000, "1500.5": 150050,
                 "1,500.50": 150050, "0.01": 1, "0.5": 50, "0.10": 10,
                 "01500": 150000, "1,234,567.89": 123456789,
                 # With floats, 0.29 * 100 is 28.999999999999996 and 1.15 * 100
                 # is 114.99999999999999; the text is converted digit by digit.
                 "0.29": 29, "1.15": 115}
        for number, (fee_text, expected) in enumerate(cases.items(), start=1):
            with self.subTest(fee_text):
                service = self.add(name="Service " + str(number), fee_text=fee_text)
                self.assertEqual(service["price_centavos"], expected)
        kinds = {row[0] for row in self.connection.execute(
            "SELECT typeof(price_centavos) FROM services")}
        self.assertEqual(kinds, {"integer"})

    def test_large_fee_has_no_ceiling(self):
        service = self.add(fee_text="10,000,000.00")
        self.assertEqual(service["price_centavos"], 1000000000)

    def test_invalid_fees_are_rejected(self):
        bad = ["", "   ", "0", "0.00", "-100", "abc", "12.345", "1,50", "15,00",
               "1500.", ".50", "1e3", "NaN", "Infinity", "١٥٠٠",
               "₱1500", "PHP 1500", "1 500", "9" * 20]
        self.assert_add_rejected({repr(text): {"fee_text": text} for text in bad})

    def test_invalid_durations_are_rejected(self):
        bad = ["", "  ", "0", "00", "-30", "30.5", "abc", "1e2", "٦٠",
               "60 minutes", "9" * 20]
        self.assert_add_rejected({repr(text): {"duration_text": text} for text in bad})

    def test_name_rules(self):
        self.assert_add_rejected({
            "empty": {"name": ""},
            "only spaces": {"name": "    "},
            "101 characters": {"name": "x" * 101},
        })
        service = self.add(name="  " + "x" * 100 + "  ")      # 100 after trimming
        self.assertEqual(len(service["name"]), 100)

    def test_unapproved_categories_are_rejected(self):
        self.assert_add_rejected({
            "empty": {"category": ""},
            "only spaces": {"category": "   "},
            "lower case": {"category": "consultation"},
            "not on the list": {"category": "Litigation"},
        })

    def test_duplicate_names_are_rejected(self):
        self.add(name="Legal Consultation")
        for name in ["Legal Consultation", "legal consultation", "  LEGAL CONSULTATION "]:
            with self.subTest(name):
                with self.assertRaises(ValueError) as caught:
                    self.add(name=name)
                self.assertIn("already exists", str(caught.exception))
        self.assertEqual(self.count(), 1)


class UpdateServiceTests(ServiceManagerTestCase):

    def setUp(self):
        super().setUp()
        self.service = self.add()
        self.service_id = self.service["service_id"]

    def update(self, name="Legal Consultation", category="Consultation",
               fee_text="1,500.00", duration_text="60", service_id=None):
        return service_manager.update_service(
            self.connection, service_id or self.service_id, name, category,
            fee_text, duration_text)

    def test_all_four_details_are_replaced(self):
        updated = self.update(name="Extended Consultation", category="Legal Representation",
                              fee_text="2,250.75", duration_text="90")
        self.assertEqual(updated, {
            "service_id": self.service_id, "name": "Extended Consultation",
            "category": "Legal Representation", "price_centavos": 225075,
            "duration_min": 90, "status": "Active",
            "created_at": ADDED_AT_TEXT})                 # kept from when it was added
        self.assertEqual(service_manager.get_service(self.connection, self.service_id), updated)

    def test_update_keeps_inactive_status(self):
        service_manager.deactivate_service(self.connection, self.service_id)
        updated = self.update(fee_text="1800")
        self.assertEqual(updated["status"], "Inactive")

    def test_service_may_keep_or_recase_its_own_name(self):
        self.assertEqual(self.update(fee_text="1600")["price_centavos"], 160000)
        self.assertEqual(self.update(name="LEGAL CONSULTATION")["name"], "LEGAL CONSULTATION")

    def test_name_of_another_service_is_rejected(self):
        self.add(name="Contract Review", category="Document Review")
        with self.assertRaises(ValueError) as caught:
            self.update(name="contract review")
        self.assertIn("already exists", str(caught.exception))
        self.assertEqual(service_manager.get_service(self.connection, self.service_id),
                         self.service)
        self.assertFalse(self.connection.in_transaction)

    def test_invalid_details_leave_the_service_unchanged(self):
        cases = {
            "blank name": {"name": " "},
            "long name": {"name": "x" * 101},
            "bad category": {"category": "Litigation"},
            "zero fee": {"fee_text": "0"},
            "bad fee": {"fee_text": "12.345"},
            "zero duration": {"duration_text": "0"},
            "decimal duration": {"duration_text": "45.5"},
        }
        for label, details in cases.items():
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    self.update(**details)
                self.assertFalse(self.connection.in_transaction)
        self.assertEqual(service_manager.get_service(self.connection, self.service_id),
                         self.service)

    def test_missing_service_raises_value_error(self):
        with self.assertRaises(ValueError):
            self.update(service_id=999)
        self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.count(), 1)


class StatusTests(ServiceManagerTestCase):

    def setUp(self):
        super().setUp()
        self.service_id = self.add()["service_id"]

    def test_deactivate_then_activate(self):
        service = service_manager.deactivate_service(self.connection, self.service_id)
        self.assertEqual(service["status"], "Inactive")
        service = service_manager.activate_service(self.connection, self.service_id)
        self.assertEqual(service["status"], "Active")
        self.assertEqual(service_manager.get_service(self.connection, self.service_id)["status"],
                         "Active")

    def test_activating_an_active_service_is_rejected(self):
        with self.assertRaises(ValueError) as caught:
            service_manager.activate_service(self.connection, self.service_id)
        self.assertIn("already active", str(caught.exception))
        self.assertFalse(self.connection.in_transaction)

    def test_deactivating_an_inactive_service_is_rejected(self):
        service_manager.deactivate_service(self.connection, self.service_id)
        with self.assertRaises(ValueError) as caught:
            service_manager.deactivate_service(self.connection, self.service_id)
        self.assertIn("already inactive", str(caught.exception))
        self.assertEqual(service_manager.get_service(self.connection, self.service_id)["status"],
                         "Inactive")

    def test_missing_service_raises_value_error(self):
        for change in [service_manager.activate_service, service_manager.deactivate_service]:
            with self.subTest(change.__name__):
                with self.assertRaises(ValueError):
                    change(self.connection, 999)
                self.assertFalse(self.connection.in_transaction)

    def test_services_cannot_be_deleted_through_the_manager(self):
        self.assertFalse(hasattr(service_manager, "delete_service"))


class DatabaseErrorTests(ServiceManagerTestCase):

    def test_database_errors_are_passed_on(self):
        self.connection.close()
        with self.assertRaises(sqlite3.Error):
            service_manager.list_services(self.connection)
        with self.assertRaises(sqlite3.Error):
            self.add()


class CheckServiceTests(ServiceManagerTestCase):
    """check_service and check_status_change: the same checks, without saving."""

    def test_returns_the_details_as_they_would_be_saved(self):
        self.assertEqual(
            service_manager.check_service(self.connection, " Court Appearance ",
                                          "Legal Representation", "5,000.50", "120"),
            {"name": "Court Appearance", "category": "Legal Representation",
             "price_centavos": 500050, "duration_min": 120})
        self.assertEqual(self.count(), 0)

    def test_refuses_what_saving_refuses(self):
        self.add()
        cases = {"taken name": ("Legal Consultation", "Consultation", "100", "30"),
                 "negative fee": ("Advice", "Consultation", "-5", "30"),
                 "zero minutes": ("Advice", "Consultation", "100", "0"),
                 "minutes not whole": ("Advice", "Consultation", "100", "45.5"),
                 "unknown category": ("Advice", "Gardening", "100", "30")}
        for label, details in cases.items():
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    service_manager.check_service(self.connection, *details)
        self.assertEqual(self.count(), 1)

    def test_a_service_may_keep_its_own_name_when_edited(self):
        service = self.add()
        checked = service_manager.check_service(self.connection, "Legal Consultation",
                                                "Consultation", "1800", "75",
                                                service["service_id"])
        self.assertEqual(checked["duration_min"], 75)
        with self.assertRaises(ValueError):
            service_manager.check_service(self.connection, "Advice", "Consultation",
                                          "1800", "75", 999)          # no such service

    def test_status_change_is_checked_without_saving(self):
        service_id = self.add()["service_id"]
        self.assertEqual(service_manager.check_status_change(self.connection, service_id,
                                                             activate=False)["status"],
                         "Active")
        with self.assertRaises(ValueError):
            service_manager.check_status_change(self.connection, service_id, activate=True)
        self.assertEqual(service_manager.get_service(self.connection, service_id)["status"],
                         "Active")
        self.assertFalse(self.connection.in_transaction)

    def test_status_changes_keep_the_time_added(self):
        service_id = self.add()["service_id"]
        service_manager.deactivate_service(self.connection, service_id)
        service = service_manager.activate_service(self.connection, service_id)
        self.assertEqual(service["created_at"], ADDED_AT_TEXT)

    def test_default_services_get_the_time_they_were_added(self):
        moment = datetime(2026, 12, 18, 8, 0, 5)
        database.seed_default_services(self.connection, now=moment)
        times = {s["created_at"] for s in service_manager.list_services(self.connection)}
        self.assertEqual(times, {"2026-12-18 08:00:05"})

if __name__ == "__main__":
    unittest.main()
