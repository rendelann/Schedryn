import os
import sqlite3
import tempfile
import tkinter as tk
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import appointment_manager
import client_manager
import database
import gui
import main
import notarial_register_manager
import service_manager
import transaction_manager

NOW = datetime(2026, 12, 2, 8, 0)             # the app's "now": Wednesday, 2 December 2026
BOOKING_TIME = datetime(2026, 12, 1, 7, 0)    # appointments are booked at this moment


def display_available():
    """True if Tk can open a window here (not on a machine without a screen)."""
    try:
        root = tk.Tk()
    except tk.TclError:
        return False
    root.destroy()
    return True


DISPLAY = display_available()
NEEDS_DISPLAY = unittest.skipUnless(DISPLAY, "needs a display to open Tk windows")


def destroy_quietly(root):
    try:
        root.destroy()
    except tk.TclError:
        pass                                     # already closed by the test


class TemporaryDatabaseTestCase(unittest.TestCase):
    """Every test uses its own temporary database, never data/schedryn.db."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)       # runs last, after connections close
        self.folder = temporary.name
        self.db_path = os.path.join(temporary.name, "test_schedryn.db")

    def service_names(self):
        with database.open_connection(self.db_path) as connection:
            return sorted(s["name"] for s in service_manager.list_services(connection))


# ---------------------------------------------------------------------------
# Start-up (main.py)
# ---------------------------------------------------------------------------

class OpenDatabaseTests(TemporaryDatabaseTestCase):

    def test_creates_the_schema_and_adds_the_starting_services(self):
        connection = main.open_database(self.db_path)
        self.addCleanup(connection.close)
        self.assertEqual(database.get_schema_version(connection), database.SCHEMA_VERSION)
        self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        self.assertEqual(self.service_names(),
                         sorted(name for name, _, _, _ in database.DEFAULT_SERVICES))

    def test_starting_twice_adds_no_services_and_keeps_changes(self):
        connection = main.open_database(self.db_path)
        consultation = [s for s in service_manager.list_services(connection)
                        if s["name"] == "Legal Consultation"][0]
        service_manager.deactivate_service(connection, consultation["service_id"])
        connection.close()

        connection = main.open_database(self.db_path)
        self.addCleanup(connection.close)
        services = service_manager.list_services(connection)
        self.assertEqual(len(services), len(database.DEFAULT_SERVICES))
        self.assertEqual(service_manager.get_service(
            connection, consultation["service_id"])["status"], "Inactive")

    def test_database_that_cannot_be_opened_raises(self):
        # A folder cannot be opened as a database file.
        with self.assertRaises(sqlite3.Error):
            main.open_database(self.folder)

    def test_newer_database_is_refused(self):
        with database.open_connection(self.db_path) as connection:
            connection.execute("PRAGMA user_version = 99")
        with self.assertRaises(sqlite3.DatabaseError):
            main.open_database(self.db_path)


@NEEDS_DISPLAY
class MainTests(TemporaryDatabaseTestCase):

    def run_main(self, fake_run):
        with mock.patch.object(gui.SchedrynApp, "run", fake_run):
            return main.main(self.db_path)

    def test_opens_the_window_and_closes_the_connection_on_exit(self):
        apps = []

        def fake_run(app):                       # the user opens Schedryn, then exits
            apps.append(app)
            self.assertEqual(app.active_page, "dashboard")
            with mock.patch.object(gui.messagebox, "askyesno", return_value=True):
                app.exit_button.invoke()

        self.assertEqual(self.run_main(fake_run), 0)
        self.assertEqual(len(apps), 1)
        with self.assertRaises(sqlite3.ProgrammingError):     # closed
            apps[0].connection.execute("SELECT 1")
        self.assertEqual(len(self.service_names()), len(database.DEFAULT_SERVICES))

    def test_connection_is_closed_even_if_the_window_fails(self):
        apps = []

        def fake_run(app):
            apps.append(app)
            raise RuntimeError("window failed")

        with self.assertRaises(RuntimeError):
            self.run_main(fake_run)
        with self.assertRaises(sqlite3.ProgrammingError):
            apps[0].connection.execute("SELECT 1")

    def test_database_error_shows_a_message_and_stops(self):
        with mock.patch.object(main.messagebox, "showerror") as showerror, \
                mock.patch.object(gui, "SchedrynApp") as app_class:
            self.assertEqual(main.main(self.folder), 1)    # a folder is not a database
        app_class.assert_not_called()
        showerror.assert_called_once()
        self.assertEqual(showerror.call_args.args[0], "Database error")
        self.assertIn("could not open its database", showerror.call_args.args[1])


# ---------------------------------------------------------------------------
# The window (gui.py)
# ---------------------------------------------------------------------------

@NEEDS_DISPLAY
class AppTestCase(TemporaryDatabaseTestCase):

    def setUp(self):
        super().setUp()
        self.connection = main.open_database(self.db_path)
        self.addCleanup(self.connection.close)
        self.root = tk.Tk()
        self.root.withdraw()                     # tests never show the window
        self.addCleanup(destroy_quietly, self.root)
        self.app = gui.SchedrynApp(self.root, self.connection, clock=lambda: NOW)

    def card(self, key):
        return self.app.pages["dashboard"].card_values[key].cget("text")


class WindowTests(AppTestCase):

    def test_window_settings(self):
        self.assertEqual(self.root.title(), "Schedryn")
        self.assertEqual(self.root.minsize(), (gui.MIN_WIDTH, gui.MIN_HEIGHT))
        self.assertEqual(int(self.app.sidebar.cget("width")), gui.SIDEBAR_WIDTH)
        self.assertEqual(self.app.sidebar.cget("background"), gui.NAVY)
        self.assertEqual(self.app.date_label.cget("text"), "Wednesday, 2 December 2026")
        self.assertEqual(self.app.status_label.cget("text"), "Ready.")
        self.assertEqual(self.app.style.theme_use(), "clam")

    def test_design_colours(self):
        self.assertEqual((gui.NAVY, gui.GOLD, gui.ACCENT, gui.BACKGROUND),
                         ("#14213D", "#C9A227", "#1F4E9C", "#F3F4F8"))
        self.assertEqual(set(gui.STATUS_COLOURS), set(database.APPOINTMENT_STATUSES))

    def test_every_page_is_built_once(self):
        pages = dict(self.app.pages)
        self.assertEqual(list(pages), ["dashboard", "appointments", "transactions"])
        children = len(self.app.page_container.winfo_children())
        for name in ["appointments", "transactions", "dashboard", "appointments"]:
            self.app.show_page(name)
        self.assertEqual(self.app.pages, pages)              # same page objects
        self.assertEqual(len(self.app.page_container.winfo_children()), children)

    def test_gui_runs_no_sql(self):
        source = Path(gui.__file__).read_text(encoding="utf-8")
        self.assertNotIn("execute", source)
        self.assertNotIn("sqlite3.connect", source)


class NavigationTests(AppTestCase):

    def assert_active(self, name, title):
        self.assertEqual(self.app.active_page, name)
        self.assertEqual(self.app.title_label.cget("text"), title)
        for page_name, button in self.app.nav_buttons.items():
            with self.subTest(page_name):
                marker = self.app.nav_markers[page_name].cget("background")
                if page_name == name:
                    self.assertEqual(button.cget("background"), gui.NAVY_LIGHT)
                    self.assertEqual(marker, gui.GOLD)
                else:
                    self.assertEqual(button.cget("background"), gui.NAVY)
                    self.assertEqual(marker, gui.NAVY)

    def test_starts_on_the_dashboard(self):
        self.assert_active("dashboard", "Dashboard")

    def test_sidebar_buttons_switch_pages(self):
        for name, title in [("appointments", "Appointment Management"),
                            ("transactions", "Transaction Management"),
                            ("dashboard", "Dashboard")]:
            with self.subTest(name):
                self.app.nav_buttons[name].invoke()
                self.assert_active(name, title)
        self.assertEqual([b.cget("text") for b in self.app.nav_buttons.values()],
                         ["Dashboard", "Appointment Management", "Transaction Management"])

    def test_opening_a_page_refreshes_it(self):
        page = self.app.pages["transactions"]
        with mock.patch.object(page, "refresh") as refresh:
            self.app.show_page("transactions")
            self.app.show_page("dashboard")
            self.app.show_page("transactions")
        self.assertEqual(refresh.call_count, 2)

    def test_hover_shade(self):
        # Tk sends no mouse events to a hidden window, so the test checks the
        # bindings exist and calls what they call.
        for button in self.app.nav_buttons.values():
            self.assertIn("<Enter>", button.bind())
            self.assertIn("<Leave>", button.bind())
        button = self.app.nav_buttons["appointments"]
        self.app.hover_page("appointments")
        self.assertEqual(button.cget("background"), gui.NAVY_HOVER)
        self.app.hover_page("transactions")                  # moved to the next item
        self.assertEqual(button.cget("background"), gui.NAVY)
        self.app.hover_page(None)
        self.assertEqual(self.app.nav_buttons["transactions"].cget("background"), gui.NAVY)
        self.app.hover_page("dashboard")                     # the open page keeps its shade
        self.assertEqual(self.app.nav_buttons["dashboard"].cget("background"),
                         gui.NAVY_LIGHT)

    def test_header_date_follows_the_clock(self):
        self.app.clock = lambda: datetime(2027, 1, 1, 9, 0)
        self.app.show_page("appointments")
        self.assertEqual(self.app.date_label.cget("text"), "Friday, 1 January 2027")


class DashboardTests(AppTestCase):

    def setUp(self):
        super().setUp()
        self.client = client_manager.add_client(
            self.connection, "Ana Cruz", "Individual", "09171234567")["client_id"]
        self.services = {s["name"]: s["service_id"]
                         for s in service_manager.list_services(self.connection)}

    def book(self, day, start, service="Legal Consultation"):
        return appointment_manager.create_appointment(
            self.connection, self.client, self.services[service], "Land title concern",
            "", day, start, False, BOOKING_TIME)["appointment_id"]

    def table_rows(self):
        table = self.app.pages["dashboard"].table
        return [(table.item(row, "values"), table.item(row, "tags"))
                for row in table.get_children()]

    def test_empty_dashboard(self):
        self.assertEqual((self.card("today"), self.card("pending"), self.card("confirmed")),
                         ("0", "0", "0"))
        self.assertEqual(self.table_rows(), [])
        self.assertEqual(self.app.pages["dashboard"].empty_note.winfo_manager(), "place")

    def test_counts_and_todays_schedule(self):
        late = self.book("2026-12-02", "14:00", "Contract Drafting")    # today, Pending
        early = self.book("2026-12-02", "09:00")                       # today, Confirmed
        cancelled = self.book("2026-12-02", "11:00")                   # today, Cancelled
        tomorrow = self.book("2026-12-03", "09:00")                    # Pending
        done = self.book("2026-12-03", "10:00")                        # Completed
        appointment_manager.confirm_appointment(self.connection, early)
        appointment_manager.cancel_appointment(self.connection, cancelled)
        appointment_manager.confirm_appointment(self.connection, done)
        appointment_manager.complete_appointment(self.connection, done)
        self.assertNotIn(tomorrow, [late, early])

        self.app.show_page("dashboard")
        # Today: 2 (the cancelled one is left out); Pending: today 14:00 and
        # tomorrow; Confirmed: today 09:00 only.
        self.assertEqual((self.card("today"), self.card("pending"), self.card("confirmed")),
                         ("2", "2", "1"))
        rows = self.table_rows()
        self.assertEqual([values for values, _ in rows], [
            ("09:00 – 10:00", "APT-20261201-0002", "Ana Cruz", "Legal Consultation",
             "Land title concern", "Confirmed"),
            ("14:00 – 16:00", "APT-20261201-0001", "Ana Cruz", "Contract Drafting",
             "Land title concern", "Pending"),
        ])
        self.assertEqual([tags for _, tags in rows],
                         [("even", "Confirmed"), ("odd", "Pending")])
        self.assertEqual(self.app.pages["dashboard"].empty_note.winfo_manager(), "")

    def test_counts_update_when_the_dashboard_is_opened_again(self):
        self.book("2026-12-02", "09:00")
        self.assertEqual(self.card("today"), "0")            # not reopened yet
        self.app.nav_buttons["appointments"].invoke()
        self.app.nav_buttons["dashboard"].invoke()
        self.assertEqual((self.card("today"), self.card("pending")), ("1", "1"))

    def test_database_error_while_loading_is_shown(self):
        self.book("2026-12-02", "09:00")
        self.app.show_page("dashboard")
        self.connection.close()
        with mock.patch.object(gui.messagebox, "showerror") as showerror:
            self.app.show_page("dashboard")
        showerror.assert_called_once()
        self.assertEqual(showerror.call_args.args[0], gui.DATABASE_ERROR_TITLE)
        self.assertEqual(self.card("today"), "1")            # last figures are kept


class ActionTests(AppTestCase):

    def test_success_returns_the_result_and_updates_the_status_bar(self):
        result = self.app.run_action(lambda a, b: a + b, 2, 3, success_message="Added.")
        self.assertEqual(result, 5)
        self.assertEqual(self.app.status_label.cget("text"), "Added.")

    def test_rule_broken_shows_a_warning(self):
        def broken():
            raise ValueError("Amount must be greater than zero.")

        with mock.patch.object(gui.messagebox, "showwarning") as showwarning:
            self.assertIsNone(self.app.run_action(broken, success_message="Saved."))
        showwarning.assert_called_once()
        self.assertEqual(showwarning.call_args.args[:2],
                         ("Please check your input", "Amount must be greater than zero."))
        self.assertEqual(self.app.status_label.cget("text"), "Ready.")

    def test_database_problem_shows_an_error(self):
        def broken():
            raise sqlite3.OperationalError("database is locked")

        with mock.patch.object(gui.messagebox, "showerror") as showerror:
            self.assertIsNone(self.app.run_action(broken))
        self.assertEqual(showerror.call_args.args[0], "Database error")
        self.assertIn("database is locked", showerror.call_args.args[1])

    def test_programming_mistakes_are_not_hidden(self):
        def broken():
            raise KeyError("client_name")

        with self.assertRaises(KeyError):
            self.app.run_action(broken)

    def test_unexpected_error_in_a_callback_is_logged_and_shown(self):
        def broken():
            raise RuntimeError("boom")

        with mock.patch.object(gui.file_handler, "log_error") as log_error, \
                mock.patch.object(gui.messagebox, "showerror") as showerror, \
                mock.patch.object(gui.traceback, "print_exception"):
            self.root.after(0, broken)
            self.root.update()
        self.assertEqual(str(log_error.call_args.args[0]), "boom")
        self.assertEqual(showerror.call_args.args[0], "Unexpected error")
        self.assertIn("error_log.txt", showerror.call_args.args[1])

    def test_error_log_problem_still_shows_the_message(self):
        with mock.patch.object(gui.file_handler, "log_error", side_effect=OSError), \
                mock.patch.object(gui.messagebox, "showerror") as showerror, \
                mock.patch.object(gui.traceback, "print_exception"):
            self.app.report_unexpected_error(RuntimeError, RuntimeError("boom"), None)
        self.assertIn("could not be written", showerror.call_args.args[1])


class BrandingTests(AppTestCase):

    def spelled(self, canvas, tag):
        """The text drawn with this tag, letters read from left to right."""
        items = sorted(canvas.find_withtag(tag), key=lambda item: canvas.coords(item)[0])
        return "".join(canvas.itemcget(item, "text") for item in items)

    def colours(self, canvas, tag):
        found = set()
        for item in canvas.find_withtag(tag):
            for option in ("fill", "outline"):
                try:
                    found.add(canvas.itemcget(item, option).upper())
                except tk.TclError:
                    pass                                     # lines have no outline
        return found

    def test_sidebar_shows_the_compact_logo(self):
        logo = self.app.logo
        self.assertIs(logo.master, self.app.sidebar)
        self.assertEqual(self.spelled(logo, "wordmark"), "SCHEDRYN")
        self.assertEqual(self.spelled(logo, "tagline"), "LAW OFFICE")
        # fits inside the sidebar's 20-pixel margins
        self.assertLessEqual(float(logo.cget("width")), gui.SIDEBAR_WIDTH - 40)

    def test_symbol_is_a_navy_calendar_with_gold_details(self):
        logo = self.app.logo
        self.assertGreaterEqual(len(logo.find_withtag("mark")), 12)   # vector shapes
        self.assertTrue({gui.NAVY, gui.GOLD} <= self.colours(logo, "mark"))
        kinds = {logo.type(item) for item in logo.find_withtag("mark")}
        self.assertEqual(kinds, {"polygon", "line", "oval", "arc"})

    def test_wordmark_uses_a_serif_font(self):
        logo = self.app.logo
        font = logo.itemcget(logo.find_withtag("wordmark")[0], "font")
        self.assertTrue(any(name in font for name in gui.SERIF_FAMILIES + ("Times",)), font)
        self.assertEqual(self.colours(logo, "wordmark"), {gui.WHITE})
        self.assertEqual(self.colours(logo, "tagline"), {gui.GOLD})

    def test_full_logo_has_the_full_tagline(self):
        full = gui.make_logo(self.root, self.app.fonts, background=gui.WHITE, compact=False)
        self.assertEqual(self.spelled(full, "wordmark"), "SCHEDRYN")
        self.assertEqual(self.spelled(full, "tagline"),
                         "LAW OFFICE · APPOINTMENTS & LEGAL FEES")
        self.assertEqual(self.colours(full, "wordmark"), {gui.NAVY})   # navy on white
        self.assertGreater(float(full.cget("width")), float(self.app.logo.cget("width")))


class ManagementTabTestCase(AppTestCase):

    def setUp(self):
        super().setUp()
        self.page = self.app.pages["appointments"]
        self.services = {s["name"]: s["service_id"]
                         for s in service_manager.list_services(self.connection)}

    def open_tab(self, tab):
        self.app.show_page("appointments")
        self.page.open_tab(tab)
        self.root.update()          # let the tab-change event finish, as before a real click

    def column(self, table, key):
        return [table.set(row, key) for row in table.get_children()]

    def fill(self, tab, **values):
        for key, value in values.items():
            tab.form.variables[key].set(value)

    def assert_refused(self, button, cases, count, tab):
        """Each set of values must show a warning and save nothing; the form
        keeps what was typed."""
        before = count()
        for label, values in cases.items():
            with self.subTest(label):
                self.fill(tab, **values)
                with mock.patch.object(gui.messagebox, "showwarning") as showwarning:
                    button.invoke()
                showwarning.assert_called_once()
                self.assertEqual(showwarning.call_args.args[0], gui.WARNING_TITLE)
                for key, value in values.items():
                    self.assertEqual(tab.form.variables[key].get(), value)
        self.assertEqual(count(), before)


class AppointmentManagementTabsTests(ManagementTabTestCase):

    def test_tabs(self):
        notebook = self.page.notebook
        self.assertEqual([notebook.tab(index, "text") for index in range(notebook.index("end"))],
                         ["Appointments", "Clients", "Legal Services", "Notarial Register"])
        self.assertIs(notebook.nametowidget(notebook.select()), self.page.appointments)

    def test_opening_the_page_refreshes_the_open_tab(self):
        self.open_tab(self.page.services)
        with mock.patch.object(self.page.services, "refresh") as refresh, \
                mock.patch.object(self.page.clients, "refresh") as clients_refresh:
            self.app.show_page("appointments")
        refresh.assert_called_once()
        clients_refresh.assert_not_called()


class ClientsTabTests(ManagementTabTestCase):

    def setUp(self):
        super().setUp()
        self.tab = self.page.clients
        self.ana = client_manager.add_client(self.connection, "Ana Cruz", "Individual",
                                             "09171234567", "ana@example.com",
                                             "Quezon City")["client_id"]
        self.ben = client_manager.add_client(self.connection, "Ben Reyes", "Individual",
                                             "09181234567")["client_id"]
        self.open_tab(self.tab)

    def names(self):
        return self.column(self.tab.table, "name")

    def client_count(self):
        return len(client_manager.list_clients(self.connection))

    def book(self, client_id, day, start):
        return appointment_manager.create_appointment(
            self.connection, client_id, self.services["Legal Consultation"],
            "Land title concern", "", day, start, False, BOOKING_TIME)

    def test_list_loads_from_the_database(self):
        self.assertEqual(self.names(), ["Ana Cruz", "Ben Reyes"])
        table = self.tab.table
        self.assertEqual([table.set(str(self.ana), key) for key in ("type", "contact", "email")],
                         ["Individual", "09171234567", "ana@example.com"])
        self.assertEqual(table.set(str(self.ben), "email"), "")

    def test_client_type_list_comes_from_the_database_module(self):
        field = self.tab.form.fields["client_type"]
        self.assertEqual(tuple(field.cget("values")), database.CLIENT_TYPES)
        self.assertEqual(str(field.cget("state")), "readonly")

    def test_search_by_name(self):
        self.tab.search_variable.set("  REY ")
        self.tab.search()
        self.assertEqual(self.names(), ["Ben Reyes"])
        self.tab.search_variable.set("zzz")
        self.tab.search()
        self.assertEqual(self.names(), [])
        self.assertEqual(self.tab.table_note.cget("text"), "No client name matches your search.")
        self.tab.show_all()
        self.assertEqual(self.names(), ["Ana Cruz", "Ben Reyes"])
        self.assertEqual(self.tab.table_note.winfo_manager(), "")

    def test_add_client(self):
        self.fill(self.tab, name="  Carla Diaz ", client_type="Business / Organization",
                  contact="0917 555 1234", email="", address="")
        self.tab.add_button.invoke()
        saved = [c for c in client_manager.list_clients(self.connection)
                 if c["name"] == "Carla Diaz"]
        self.assertEqual(len(saved), 1)
        self.assertEqual((saved[0]["client_type"], saved[0]["contact"], saved[0]["email"]),
                         ("Business / Organization", "09175551234", None))
        self.assertEqual(self.names(), ["Ana Cruz", "Ben Reyes", "Carla Diaz"])
        # the form now shows the saved client, as the manager cleaned it
        self.assertEqual(self.tab.selected_id, saved[0]["client_id"])
        self.assertEqual(self.tab.form.variables["contact"].get(), "09175551234")
        self.assertEqual(self.tab.form.title_label.cget("text"), "Edit Client")
        self.assertEqual(self.app.status_label.cget("text"), "Client Carla Diaz added.")
        self.assertEqual(self.tab.table.selection(), (str(saved[0]["client_id"]),))

    def test_new_client_is_listed_even_during_a_search(self):
        self.tab.search_variable.set("ana")
        self.tab.search()
        self.fill(self.tab, name="Carla Diaz", client_type="Individual", contact="09175551234")
        self.tab.add_button.invoke()
        self.assertIn("Carla Diaz", self.names())

    def test_selecting_a_row_loads_the_client_for_editing(self):
        self.tab.table.selection_set(str(self.ana))
        self.root.update()                                   # deliver the selection event
        self.assertEqual(self.tab.selected_id, self.ana)
        self.assertEqual(self.tab.form.get(), {
            "name": "Ana Cruz", "client_type": "Individual", "contact": "09171234567",
            "email": "ana@example.com", "address": "Quezon City"})

    def test_update_client(self):
        self.tab.select_client(self.ben)
        self.fill(self.tab, contact="(02) 8123 4567", email="ben@example.com",
                  address="Makati City")
        self.tab.save_button.invoke()
        saved = client_manager.get_client(self.connection, self.ben)
        self.assertEqual((saved["contact"], saved["email"], saved["address"]),
                         ("0281234567", "ben@example.com", "Makati City"))
        self.assertEqual(self.tab.table.set(str(self.ben), "contact"), "0281234567")
        self.assertEqual(self.tab.form.variables["contact"].get(), "0281234567")
        self.assertEqual(self.app.status_label.cget("text"), "Client Ben Reyes updated.")
        self.assertEqual(self.client_count(), 2)

    def test_invalid_new_client_shows_a_warning_and_saves_nothing(self):
        good = {"name": "Carla Diaz", "client_type": "Individual", "contact": "09175551234",
                "email": "", "address": ""}
        self.assert_refused(self.tab.add_button, {
            "blank name": {**good, "name": "   "},
            "no client type": {**good, "client_type": ""},
            "bad contact": {**good, "contact": "12345"},
            "bad e-mail": {**good, "email": "carla@"},
            "address too long": {**good, "address": "x" * 501},
        }, self.client_count, self.tab)

    def test_invalid_change_keeps_the_client_unchanged(self):
        self.tab.select_client(self.ana)
        before = client_manager.get_client(self.connection, self.ana)
        self.assert_refused(self.tab.save_button, {
            "blank name": {"name": ""},
            "bad contact": {"name": "Ana Cruz", "contact": "0917"},
        }, self.client_count, self.tab)
        self.assertEqual(client_manager.get_client(self.connection, self.ana), before)

    def test_save_needs_a_selected_client_and_clear_starts_again(self):
        self.assertTrue(self.tab.save_button.instate(["disabled"]))
        self.tab.select_client(self.ana)
        self.assertFalse(self.tab.save_button.instate(["disabled"]))
        self.tab.clear_button.invoke()
        self.assertTrue(self.tab.save_button.instate(["disabled"]))
        self.assertIsNone(self.tab.selected_id)
        self.assertEqual(set(self.tab.form.get().values()), {""})
        self.assertEqual(self.tab.form.title_label.cget("text"), "New Client")
        self.assertEqual(self.tab.table.selection(), ())

    def test_appointment_history_of_the_selected_client(self):
        first = self.book(self.ana, "2026-12-02", "09:00")
        second = self.book(self.ana, "2026-12-03", "10:00")
        other = self.book(self.ben, "2026-12-02", "13:00")
        appointment_manager.confirm_appointment(self.connection, first["appointment_id"])
        history = self.tab.history_table

        self.assertEqual(history.get_children(), ())
        self.assertEqual(self.tab.history_note.cget("text"),
                         "Select a client to see their appointments.")

        self.tab.select_client(self.ana)
        self.assertEqual(self.column(history, "reference"),
                         [first["appointment_reference"], second["appointment_reference"]])
        self.assertEqual(self.column(history, "status"), ["Confirmed", "Pending"])
        self.assertEqual(self.column(history, "time"), ["09:00 – 10:00", "10:00 – 11:00"])
        self.assertEqual(self.tab.history_title.cget("text"),
                         "Appointment History — Ana Cruz")
        self.assertEqual(self.tab.history_note.winfo_manager(), "")

        self.tab.select_client(self.ben)
        self.assertEqual(self.column(history, "reference"), [other["appointment_reference"]])

    def test_history_of_a_client_without_appointments(self):
        self.tab.select_client(self.ben)
        self.assertEqual(self.tab.history_table.get_children(), ())
        self.assertEqual(self.tab.history_note.cget("text"),
                         "No appointments for this client yet.")

    def test_database_problem_while_saving_is_shown(self):
        self.fill(self.tab, name="Carla Diaz", client_type="Individual", contact="09175551234")
        self.connection.close()
        with mock.patch.object(gui.messagebox, "showerror") as showerror:
            self.tab.add_button.invoke()
        showerror.assert_called_once()
        self.assertEqual(showerror.call_args.args[0], gui.DATABASE_ERROR_TITLE)


class ServicesTabTests(ManagementTabTestCase):

    def setUp(self):
        super().setUp()
        self.tab = self.page.services
        self.open_tab(self.tab)

    def row(self, service_id):
        return {key: self.tab.table.set(str(service_id), key)
                for key in ("name", "category", "fee", "duration", "status")}

    def service_count(self):
        return len(service_manager.list_services(self.connection))

    def test_list_includes_active_and_inactive_services(self):
        court = self.services["Court Appearance"]
        service_manager.deactivate_service(self.connection, court)
        self.tab.refresh()
        self.assertEqual(len(self.tab.table.get_children()), len(database.DEFAULT_SERVICES))
        self.assertEqual(self.row(court), {"name": "Court Appearance",
                                           "category": "Legal Representation",
                                           "fee": "₱8,000.00", "duration": "120 min",
                                           "status": "Inactive"})
        self.assertIn("Inactive", self.tab.table.item(str(court), "tags"))
        self.assertEqual(self.row(self.services["Legal Consultation"])["status"], "Active")

    def test_category_list_comes_from_the_database_module(self):
        field = self.tab.form.fields["category"]
        self.assertEqual(tuple(field.cget("values")), database.SERVICE_CATEGORIES)
        self.assertEqual(str(field.cget("state")), "readonly")

    def test_add_service(self):
        self.fill(self.tab, name="Annulment Consultation", category="Consultation",
                  fee="2,500.50", duration=" 45 ")
        self.tab.add_button.invoke()
        saved = [s for s in service_manager.list_services(self.connection)
                 if s["name"] == "Annulment Consultation"][0]
        self.assertEqual((saved["category"], saved["price_centavos"], saved["duration_min"],
                          saved["status"]), ("Consultation", 250050, 45, "Active"))
        self.assertEqual(self.row(saved["service_id"])["fee"], "₱2,500.50")
        self.assertEqual(self.tab.selected_id, saved["service_id"])
        self.assertEqual(self.tab.form.variables["duration"].get(), "45")
        self.assertEqual(self.app.status_label.cget("text"),
                         "Legal service Annulment Consultation added.")

    def test_selecting_a_row_loads_the_service_for_editing(self):
        consultation = self.services["Legal Consultation"]
        self.tab.table.selection_set(str(consultation))
        self.root.update()
        self.assertEqual(self.tab.form.get(), {"name": "Legal Consultation",
                                               "category": "Consultation",
                                               "fee": "1,500.00", "duration": "60"})

    def test_update_service(self):
        consultation = self.services["Legal Consultation"]
        self.tab.select_service(consultation)
        self.fill(self.tab, fee="1800", duration="90")
        self.tab.save_button.invoke()
        saved = service_manager.get_service(self.connection, consultation)
        self.assertEqual((saved["price_centavos"], saved["duration_min"]), (180000, 90))
        self.assertEqual((self.row(consultation)["fee"], self.row(consultation)["duration"]),
                         ("₱1,800.00", "90 min"))
        self.assertEqual(self.tab.form.variables["fee"].get(), "1,800.00")
        self.assertEqual(self.service_count(), len(database.DEFAULT_SERVICES))

    def test_deactivate_and_activate_refresh_the_table(self):
        drafting = self.services["Contract Drafting"]
        self.tab.select_service(drafting)
        self.assertFalse(self.tab.deactivate_button.instate(["disabled"]))
        self.assertTrue(self.tab.activate_button.instate(["disabled"]))

        self.tab.deactivate_button.invoke()
        self.assertEqual(service_manager.get_service(self.connection, drafting)["status"],
                         "Inactive")
        self.assertEqual(self.row(drafting)["status"], "Inactive")
        self.assertTrue(self.tab.deactivate_button.instate(["disabled"]))
        self.assertFalse(self.tab.activate_button.instate(["disabled"]))
        self.assertEqual(self.app.status_label.cget("text"),
                         "Legal service Contract Drafting is now inactive.")

        self.tab.activate_button.invoke()
        self.assertEqual(service_manager.get_service(self.connection, drafting)["status"],
                         "Active")
        self.assertEqual(self.row(drafting)["status"], "Active")

    def test_buttons_wait_for_a_selected_service(self):
        for button in (self.tab.save_button, self.tab.activate_button,
                       self.tab.deactivate_button):
            self.assertTrue(button.instate(["disabled"]))
        self.tab.select_service(self.services["Contract Review"])
        self.tab.clear_button.invoke()
        self.assertIsNone(self.tab.selected_id)
        self.assertEqual(set(self.tab.form.get().values()), {""})
        self.assertTrue(self.tab.save_button.instate(["disabled"]))

    def test_invalid_new_service_shows_a_warning_and_saves_nothing(self):
        good = {"name": "Annulment Consultation", "category": "Consultation",
                "fee": "2500", "duration": "60"}
        self.assert_refused(self.tab.add_button, {
            "blank name": {**good, "name": " "},
            "name already used": {**good, "name": "legal consultation"},
            "no category": {**good, "category": ""},
            "fee not a number": {**good, "fee": "abc"},
            "zero fee": {**good, "fee": "0"},
            "three decimals": {**good, "fee": "1.005"},
            "zero duration": {**good, "duration": "0"},
            "fractional duration": {**good, "duration": "1.5"},
        }, self.service_count, self.tab)

    def test_invalid_change_keeps_the_service_unchanged(self):
        review = self.services["Contract Review"]
        self.tab.select_service(review)
        before = service_manager.get_service(self.connection, review)
        self.assert_refused(self.tab.save_button, {
            "negative fee": {"fee": "-5"},
            "taken name": {"fee": "3000", "name": "Court Appearance"},
        }, self.service_count, self.tab)
        self.assertEqual(service_manager.get_service(self.connection, review), before)


class AppointmentsTabTests(ManagementTabTestCase):
    """The app's clock is NOW (2 December 2026, 08:00): bookings made through the
    form get references APT-20261202-NNNN; those made in setUp (booked at
    BOOKING_TIME) get APT-20261201-NNNN."""

    def setUp(self):
        super().setUp()
        self.tab = self.page.appointments
        self.ana = client_manager.add_client(self.connection, "Ana Cruz", "Individual",
                                             "09171234567")["client_id"]
        self.ben = client_manager.add_client(self.connection, "Ben Reyes", "Individual",
                                             "09181234567")["client_id"]
        self.open_tab(self.tab)

    # --- helpers -------------------------------------------------------------

    def label_of(self, client_id):
        return next(label for label, cid in self.tab.client_choices.items()
                    if cid == client_id)

    def booking(self, **changes):
        values = {"client": self.label_of(self.ana), "service": "Legal Consultation",
                  "legal_matter": "Land title concern", "adverse_party": "",
                  "date": "2026-12-03", "start_time": "09:00"}
        values.update(changes)
        return values

    def book_existing(self, client_id, day, start, adverse_party="", acknowledged=False):
        """Book through the manager (as if done earlier) and show it in the tab."""
        appointment = appointment_manager.create_appointment(
            self.connection, client_id, self.services["Legal Consultation"],
            "Land title concern", adverse_party, day, start, acknowledged, BOOKING_TIME)
        self.tab.refresh()
        return appointment

    def appointment_count(self):
        return len(appointment_manager.list_appointments(self.connection))

    def references(self):
        return self.column(self.tab.table, "reference")

    def detail(self, key):
        return self.tab.details_values[key].cget("text")

    def enabled(self):
        return {name: not getattr(self.tab, name + "_button").instate(["disabled"])
                for name in ("confirm", "complete", "reschedule", "cancel")}

    def book_with_form(self, ask=None, **changes):
        """Fill the form and press Book Appointment; returns the patched dialogs."""
        self.fill(self.tab, **self.booking(**changes))
        with mock.patch.object(gui.messagebox, "showinfo") as showinfo, \
                mock.patch.object(gui.messagebox, "askyesno", return_value=ask) as askyesno, \
                mock.patch.object(gui.messagebox, "showwarning") as showwarning:
            self.tab.book_button.invoke()
        return showinfo, askyesno, showwarning

    # --- the booking form ------------------------------------------------------

    def test_form_lists_clients_and_only_active_services(self):
        service_manager.deactivate_service(self.connection, self.services["Court Appearance"])
        self.tab.refresh()
        self.assertEqual(list(self.tab.form.fields["client"].cget("values")),
                         ["Ana Cruz · 09171234567", "Ben Reyes · 09181234567"])
        active = [s["name"] for s in service_manager.list_services(self.connection,
                                                                  active_only=True)]
        self.assertEqual(list(self.tab.form.fields["service"].cget("values")), active)
        self.assertNotIn("Court Appearance", active)
        self.assertEqual(len(active), len(database.DEFAULT_SERVICES) - 1)

    def test_clients_with_the_same_name_and_contact_can_be_told_apart(self):
        twin = client_manager.add_client(self.connection, "Ana Cruz", "Individual",
                                         "09171234567")["client_id"]
        self.tab.refresh()
        self.assertEqual(set(self.tab.client_choices),
                         {"Ana Cruz · 09171234567 · #" + str(self.ana),
                          "Ana Cruz · 09171234567 · #" + str(twin),
                          "Ben Reyes · 09181234567"})

    def test_lists_are_reloaded_and_the_choice_is_kept(self):
        self.fill(self.tab, client=self.label_of(self.ben), service="Contract Review")
        client_manager.update_client(self.connection, self.ben, "Benjamin Reyes",
                                     "Individual", "09181234567")
        carla = client_manager.add_client(self.connection, "Carla Diaz", "Individual",
                                          "09175551234")["client_id"]
        self.app.show_page("dashboard")
        self.app.show_page("appointments")
        self.assertEqual(self.tab.form.variables["client"].get(),
                         "Benjamin Reyes · 09181234567")
        self.assertEqual(self.tab.form.variables["service"].get(), "Contract Review")
        self.assertIn(carla, self.tab.client_choices.values())

    def test_choosing_a_service_shows_its_fee_and_duration(self):
        self.assertEqual(self.tab.form.hints["service"].cget("text"),
                         "Choose a service to see its fee and duration")
        field = self.tab.form.fields["service"]
        field.set("Contract Drafting")
        field.event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertEqual(self.tab.form.hints["service"].cget("text"),
                         "Fee ₱5,000.00 · 120 minutes")

    def test_office_hours_hint_comes_from_the_manager(self):
        self.assertIn(appointment_manager.OFFICE_OPENS + "–" + appointment_manager.OFFICE_CLOSES,
                      self.tab.form.hints["start_time"].cget("text"))

    # --- booking -------------------------------------------------------------

    def test_book_appointment(self):
        showinfo, askyesno, showwarning = self.book_with_form(
            legal_matter="  Land title concern ", start_time="9:30")
        showwarning.assert_not_called()
        askyesno.assert_not_called()                          # no conflict to ask about
        saved = appointment_manager.list_appointments(self.connection)
        self.assertEqual(len(saved), 1)
        appointment = saved[0]
        self.assertEqual(
            (appointment["appointment_reference"], appointment["client_id"],
             appointment["appointment_date"], appointment["start_time"],
             appointment["end_time"], appointment["legal_matter"], appointment["status"],
             appointment["conflict_check"], appointment["fee_centavos"]),
            ("APT-20261202-0001", self.ana, "2026-12-03", "09:30", "10:30",
             "Land title concern", "Pending", "Clear", 150000))

        # the generated reference is shown three ways
        showinfo.assert_called_once()
        self.assertEqual(showinfo.call_args.args[0], "Appointment booked")
        self.assertIn("APT-20261202-0001", showinfo.call_args.args[1])
        self.assertEqual(self.app.status_label.cget("text"),
                         "Appointment APT-20261202-0001 booked.")
        self.assertEqual(self.tab.details_title.cget("text"), "APT-20261202-0001")
        self.assertEqual(self.references(), ["APT-20261202-0001"])
        self.assertEqual(self.tab.table.selection(), (str(appointment["appointment_id"]),))
        self.assertEqual(set(self.tab.form.get().values()), {""})   # ready for the next one

    def test_new_appointment_is_listed_even_during_a_search(self):
        self.tab.search_variable.set("zzz")
        self.tab.search()
        self.book_with_form()
        self.assertEqual(self.references(), ["APT-20261202-0001"])
        self.assertEqual(self.tab.search_variable.get(), "")

    def test_client_and_service_must_be_chosen(self):
        for missing, message in [("client", "Please choose a client."),
                                 ("service", "Please choose a legal service.")]:
            with self.subTest(missing):
                _, _, showwarning = self.book_with_form(**{missing: ""})
                showwarning.assert_called_once()
                self.assertEqual(showwarning.call_args.args[:2], (gui.WARNING_TITLE, message))
        self.assertEqual(self.appointment_count(), 0)

    def test_invalid_booking_shows_the_managers_message_and_saves_nothing(self):
        self.assert_refused(self.tab.book_button, {
            "blank legal matter": self.booking(legal_matter="  "),
            "past date": self.booking(date="2026-12-01"),
            "impossible date": self.booking(date="2026-02-30"),
            "wrong date format": self.booking(date="03/12/2026"),
            "before office hours": self.booking(start_time="07:30"),
            "ends after office hours": self.booking(start_time="16:30"),
            "not a time": self.booking(start_time="9am"),
            "adverse party is the client": self.booking(adverse_party="ana cruz"),
            "adverse party too long": self.booking(adverse_party="x" * 201),
        }, self.appointment_count, self.tab)

    def test_time_slot_already_taken(self):
        self.book_existing(self.ben, "2026-12-03", "09:00")
        self.assert_refused(self.tab.book_button, {
            "overlapping": self.booking(start_time="09:30"),
        }, self.appointment_count, self.tab)
        self.book_with_form(start_time="10:00")                 # back-to-back is fine
        self.assertEqual(self.appointment_count(), 2)

    # --- conflicts of interest ---------------------------------------------------

    def test_conflict_is_shown_and_acknowledged(self):
        pedro = client_manager.add_client(self.connection, "Pedro Santos", "Individual",
                                          "09170000000")["client_id"]
        self.tab.refresh()
        showinfo, askyesno, _ = self.book_with_form(ask=True, adverse_party="pedro  SANTOS")
        askyesno.assert_called_once()
        title, message = askyesno.call_args.args[:2]
        self.assertEqual(title, "Possible conflict of interest")
        self.assertIn("is a client (client ID " + str(pedro) + ")", message)
        saved = appointment_manager.list_appointments(self.connection)
        self.assertEqual([a["conflict_check"] for a in saved], ["Acknowledged"])
        self.assertEqual(self.detail("conflict"), "Acknowledged")
        showinfo.assert_called_once()

    def test_conflict_names_the_earlier_appointment(self):
        earlier = self.book_existing(self.ben, "2026-12-03", "13:00", adverse_party="Ana Cruz",
                                     acknowledged=True)
        _, askyesno, _ = self.book_with_form(ask=True)
        message = askyesno.call_args.args[1]
        self.assertIn("\"Ana Cruz\" was the adverse party in appointment "
                      + earlier["appointment_reference"] + " (Pending)", message)

    def test_declining_a_conflict_saves_nothing(self):
        self.book_existing(self.ben, "2026-12-03", "13:00", adverse_party="Ana Cruz",
                           acknowledged=True)
        showinfo, askyesno, showwarning = self.book_with_form(ask=False,
                                                              legal_matter="Boundary case")
        askyesno.assert_called_once()
        showinfo.assert_not_called()
        showwarning.assert_not_called()
        self.assertEqual(self.appointment_count(), 1)          # only the earlier one
        self.assertEqual(self.tab.form.variables["legal_matter"].get(), "Boundary case")
        self.assertIn("Nothing was saved", self.app.status_label.cget("text"))

    def test_the_manager_still_checks_conflicts_when_saving(self):
        # A conflict appears between the screen's check and the save (for
        # example someone else adds a client): the manager refuses to save.
        client_manager.add_client(self.connection, "Pedro Santos", "Individual",
                                  "09170000000")
        real_find_conflicts = appointment_manager.find_conflicts
        calls = []

        def first_call_sees_nothing(*args):
            calls.append(args)
            return [] if len(calls) == 1 else real_find_conflicts(*args)

        with mock.patch.object(appointment_manager, "find_conflicts", first_call_sees_nothing):
            _, askyesno, showwarning = self.book_with_form(adverse_party="Pedro Santos")
        askyesno.assert_not_called()
        showwarning.assert_called_once()
        self.assertIn("conflict of interest", showwarning.call_args.args[1])
        self.assertEqual(self.appointment_count(), 0)

    # --- table, search and details -------------------------------------------

    def test_table_lists_appointments_with_fee_and_payment(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        second = self.book_existing(self.ben, "2026-12-02", "13:00")
        self.assertEqual(self.references(), [second["appointment_reference"],
                                             first["appointment_reference"]])  # by date
        row = {key: self.tab.table.set(str(first["appointment_id"]), key)
               for key, _, _ in self.tab.COLUMNS}
        self.assertEqual(row, {"reference": first["appointment_reference"],
                               "date": "2026-12-03", "time": "09:00 – 10:00",
                               "client": "Ana Cruz", "service": "Legal Consultation",
                               "matter": "Land title concern", "status": "Pending",
                               "fee": "₱1,500.00", "payment": "Unpaid"})
        self.assertIn("Pending", self.tab.table.item(str(first["appointment_id"]), "tags"))

    def test_selecting_a_row_shows_its_details(self):
        appointment = self.book_existing(self.ana, "2026-12-03", "09:00",
                                         adverse_party="Pedro Santos")
        self.assertEqual(self.tab.details_title.cget("text"), gui.AppointmentsTab.NO_SELECTION_TITLE)
        self.tab.table.selection_set(str(appointment["appointment_id"]))
        self.root.update()
        self.assertEqual(self.tab.details_title.cget("text"),
                         appointment["appointment_reference"])
        self.assertEqual(self.tab.details_status.cget("text"), "Pending")
        self.assertEqual({key: self.detail(key) for key in
                          ("client", "service", "when", "matter", "adverse", "conflict")},
                         {"client": "Ana Cruz", "service": "Legal Consultation",
                          "when": "2026-12-03, 09:00 – 10:00",
                          "matter": "Land title concern", "adverse": "Pedro Santos",
                          "conflict": "Clear"})
        self.assertEqual((self.tab.new_date_variable.get(), self.tab.new_time_variable.get()),
                         ("2026-12-03", "09:00"))

    def test_payment_summary_in_the_details(self):
        appointment = self.book_existing(self.ana, "2026-12-03", "09:00")
        appointment_id = appointment["appointment_id"]
        self.tab.select_appointment(appointment_id)
        self.assertEqual([self.detail(key) for key in ("fee", "paid", "balance", "payment")],
                         ["₱1,500.00", "₱0.00", "₱1,500.00", "Unpaid"])

        transaction_manager.record_payment(self.connection, appointment_id, "500", "Cash",
                                           "OR-0001", now=NOW)
        self.tab.refresh()
        self.assertEqual([self.detail(key) for key in ("fee", "paid", "balance", "payment")],
                         ["₱1,500.00", "₱500.00", "₱1,000.00", "Partially Paid"])
        self.assertEqual(self.tab.table.set(str(appointment_id), "payment"), "Partially Paid")

    def test_search_by_client_or_reference_and_filter_by_date(self):
        ana = self.book_existing(self.ana, "2026-12-03", "09:00")["appointment_reference"]
        ben = self.book_existing(self.ben, "2026-12-02", "13:00")["appointment_reference"]
        later = self.book_existing(self.ben, "2026-12-04", "09:00")["appointment_reference"]
        for search, day, expected in [("  REYES ", "", [ben, later]),
                                      (ana[-6:].lower(), "", [ana]),
                                      ("", "2026-12-02", [ben]),
                                      ("reyes", "2026-12-04", [later]),
                                      ("ana", "2026-12-04", [])]:
            with self.subTest(search=search, day=day):
                self.tab.search_variable.set(search)
                self.tab.date_filter_variable.set(day)
                self.tab.search()
                self.assertEqual(self.references(), expected)
        self.assertEqual(self.tab.table_note.cget("text"), "No appointments match your search.")
        self.tab.show_all()
        self.assertEqual(self.references(), [ben, ana, later])
        self.assertEqual((self.tab.search_variable.get(), self.tab.date_filter_variable.get()),
                         ("", ""))

    def test_invalid_date_filter_shows_a_warning(self):
        self.book_existing(self.ana, "2026-12-03", "09:00")
        self.tab.date_filter_variable.set("2026-02-30")
        with mock.patch.object(gui.messagebox, "showwarning") as showwarning:
            self.tab.search()
        showwarning.assert_called_once()
        self.assertEqual(len(self.references()), 1)          # the table is left as it was

    # --- status actions ------------------------------------------------------

    def test_buttons_follow_the_status(self):
        self.assertEqual(set(self.enabled().values()), {False})      # nothing selected
        appointment = self.book_existing(self.ana, "2026-12-03", "09:00")
        appointment_id = appointment["appointment_id"]
        self.tab.select_appointment(appointment_id)
        self.assertEqual(self.enabled(), {"confirm": True, "complete": False,
                                          "reschedule": True, "cancel": True})
        appointment_manager.confirm_appointment(self.connection, appointment_id)
        self.tab.refresh()
        self.assertEqual(self.enabled(), {"confirm": False, "complete": True,
                                          "reschedule": True, "cancel": True})
        appointment_manager.complete_appointment(self.connection, appointment_id)
        self.tab.refresh()
        self.assertEqual(set(self.enabled().values()), {False})

        cancelled = self.book_existing(self.ben, "2026-12-03", "13:00")["appointment_id"]
        appointment_manager.cancel_appointment(self.connection, cancelled)
        self.tab.refresh()
        self.tab.select_appointment(cancelled)
        self.assertEqual(set(self.enabled().values()), {False})

    def test_confirm(self):
        appointment_id = self.book_existing(self.ana, "2026-12-03", "09:00")["appointment_id"]
        self.tab.select_appointment(appointment_id)
        self.app.show_page("appointments")
        with mock.patch.object(gui.messagebox, "askyesno", return_value=False) as askyesno:
            self.tab.confirm_button.invoke()                   # "Record a payment now?" No
        self.assertEqual(askyesno.call_args.args[0], "Record a payment?")
        self.assertEqual(self.app.active_page, "appointments")  # stays here
        self.assertEqual(appointment_manager.get_appointment(
            self.connection, appointment_id)["status"], "Confirmed")
        self.assertEqual(self.tab.details_status.cget("text"), "Confirmed")
        self.assertEqual(self.tab.table.set(str(appointment_id), "status"), "Confirmed")
        self.assertEqual(self.app.status_label.cget("text"),
                         "Appointment APT-20261201-0001 confirmed.")
        # no payment is recorded automatically
        self.assertEqual(transaction_manager.list_payments(self.connection), [])
        self.assertEqual(self.detail("payment"), "Unpaid")

    def test_complete_asks_first(self):
        appointment_id = self.book_existing(self.ana, "2026-12-03", "09:00")["appointment_id"]
        appointment_manager.confirm_appointment(self.connection, appointment_id)
        self.tab.select_appointment(appointment_id)
        for answer, expected in [(False, "Confirmed"), (True, "Completed")]:
            with self.subTest(answer=answer):
                with mock.patch.object(gui.messagebox, "askyesno",
                                       return_value=answer) as askyesno:
                    self.tab.complete_button.invoke()
                askyesno.assert_called_once()
                self.assertEqual(appointment_manager.get_appointment(
                    self.connection, appointment_id)["status"], expected)
        self.assertEqual(self.tab.details_status.cget("text"), "Completed")

    def test_completing_a_pending_appointment_is_refused_by_the_manager(self):
        appointment_id = self.book_existing(self.ana, "2026-12-03", "09:00")["appointment_id"]
        self.tab.select_appointment(appointment_id)
        with mock.patch.object(gui.messagebox, "askyesno", return_value=True), \
                mock.patch.object(gui.messagebox, "showwarning") as showwarning:
            self.tab.complete()                       # the button itself is greyed out
        showwarning.assert_called_once()
        self.assertEqual(appointment_manager.get_appointment(
            self.connection, appointment_id)["status"], "Pending")

    def test_reschedule(self):
        appointment = self.book_existing(self.ana, "2026-12-03", "09:00")
        appointment_id = appointment["appointment_id"]
        appointment_manager.confirm_appointment(self.connection, appointment_id)
        self.tab.select_appointment(appointment_id)
        self.tab.new_date_variable.set("2026-12-04")
        self.tab.new_time_variable.set("14:00")
        self.tab.reschedule_button.invoke()
        moved = appointment_manager.get_appointment(self.connection, appointment_id)
        self.assertEqual((moved["appointment_date"], moved["start_time"], moved["end_time"]),
                         ("2026-12-04", "14:00", "15:00"))
        self.assertEqual((moved["appointment_reference"], moved["status"],
                          moved["fee_centavos"], moved["duration_min"]),
                         (appointment["appointment_reference"], "Confirmed", 150000, 60))
        self.assertEqual(self.detail("when"), "2026-12-04, 14:00 – 15:00")
        self.assertEqual(self.tab.table.set(str(appointment_id), "date"), "2026-12-04")
        self.assertEqual(self.app.status_label.cget("text"),
                         "Appointment " + appointment["appointment_reference"]
                         + " moved to 2026-12-04, 14:00 – 15:00.")

    def test_invalid_reschedule_changes_nothing(self):
        mine = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.book_existing(self.ben, "2026-12-03", "13:00")
        self.tab.select_appointment(mine["appointment_id"])
        for day, start in [("2026-12-03", "12:30"), ("2026-12-03", "16:30"),
                           ("2026-12-01", "09:00"), ("2026-13-01", "09:00"),
                           ("2026-12-03", "")]:
            with self.subTest(day=day, start=start):
                self.tab.new_date_variable.set(day)
                self.tab.new_time_variable.set(start)
                with mock.patch.object(gui.messagebox, "showwarning") as showwarning:
                    self.tab.reschedule_button.invoke()
                showwarning.assert_called_once()
                self.assertEqual(appointment_manager.get_appointment(
                    self.connection, mine["appointment_id"]), mine)

    def test_cancel_asks_first(self):
        appointment_id = self.book_existing(self.ana, "2026-12-03", "09:00")["appointment_id"]
        self.tab.select_appointment(appointment_id)
        with mock.patch.object(gui.messagebox, "askyesno", return_value=False) as askyesno:
            self.tab.cancel_button.invoke()
        self.assertIn("APT-20261201-0001", askyesno.call_args.args[1])
        self.assertEqual(appointment_manager.get_appointment(
            self.connection, appointment_id)["status"], "Pending")

        with mock.patch.object(gui.messagebox, "askyesno", return_value=True):
            self.tab.cancel_button.invoke()
        self.assertEqual(appointment_manager.get_appointment(
            self.connection, appointment_id)["status"], "Cancelled")
        self.assertEqual(self.tab.table.set(str(appointment_id), "status"), "Cancelled")
        self.assertEqual(set(self.enabled().values()), {False})
        self.assertEqual(self.app.status_label.cget("text"),
                         "Appointment APT-20261201-0001 cancelled.")

    def test_paid_appointment_cannot_be_cancelled(self):
        appointment_id = self.book_existing(self.ana, "2026-12-03", "09:00")["appointment_id"]
        transaction_manager.record_payment(self.connection, appointment_id, "500", "Cash",
                                           "OR-0001", now=NOW)
        self.tab.select_appointment(appointment_id)
        self.assertFalse(self.enabled()["cancel"])               # greyed out as a hint
        with mock.patch.object(gui.messagebox, "askyesno", return_value=True), \
                mock.patch.object(gui.messagebox, "showwarning") as showwarning:
            self.tab.cancel()                                    # the manager refuses anyway
        self.assertIn("recorded payment", showwarning.call_args.args[1])
        self.assertEqual(appointment_manager.get_appointment(
            self.connection, appointment_id)["status"], "Pending")

    # --- database problems ---------------------------------------------------

    def test_database_problem_while_booking_is_shown(self):
        self.fill(self.tab, **self.booking())
        self.connection.close()
        with mock.patch.object(gui.messagebox, "showerror") as showerror:
            self.tab.book_button.invoke()
        showerror.assert_called_once()
        self.assertEqual(showerror.call_args.args[0], gui.DATABASE_ERROR_TITLE)

    def test_database_problem_while_loading_is_shown_once(self):
        self.connection.close()
        with mock.patch.object(gui.messagebox, "showerror") as showerror:
            self.tab.refresh()
        showerror.assert_called_once()


def descendants(widget):
    """Every widget inside widget (children, grandchildren, ...)."""
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


class NotarialRegisterTabTests(ManagementTabTestCase):
    """The app's clock is NOW (2 December 2026, 08:00), so entries may be
    dated up to then and must fall within their Series year."""

    def setUp(self):
        super().setUp()
        self.tab = self.page.notarial
        self.open_tab(self.tab)

    # --- helpers -------------------------------------------------------------

    def entry(self, **changes):
        """Form values for a valid entry (the identity box is set separately)."""
        values = {"book_no": "XII", "series": "2026", "page_no": "3", "doc_no": "1",
                  "entry_date": "2026-12-01", "entry_time": "14:30",
                  "notarial_act": "Acknowledgment", "document_title": "Deed of Sale",
                  "principal_names": "Ana Cruz", "principal_addresses": "12 Mabini St., Manila",
                  "competent_evidence": "Passport P1234567", "witnesses": "",
                  "fee": "500", "place": "Makati City",
                  "appointment": gui.NotarialRegisterTab.NO_LINK, "remarks": ""}
        values.update(changes)
        return values

    def add_existing(self, book_no="XII", series="2026", doc_no="1", day="2026-12-01",
                     title="Deed of Sale", principals="Ana Cruz", appointment_id=None):
        """An entry saved earlier (through the manager)."""
        return notarial_register_manager.create_entry(
            self.connection, book_no=book_no, series_year_text=series, page_no_text="1",
            doc_no_text=doc_no, entry_date_text=day, entry_time_text="09:00",
            notarial_act="Jurat", document_title=title, principal_names=principals,
            principal_addresses="Manila", personally_known=True, fee_text="300",
            place="Makati City", appointment_id=appointment_id, now=NOW)

    def entry_count(self):
        return len(notarial_register_manager.list_entries(self.connection))

    def save(self, ask=True, known=False, **changes):
        """Fill the form and press Save Entry; returns the patched dialogs."""
        self.fill(self.tab, **self.entry(**changes))
        self.tab.personally_known_variable.set(known)
        with mock.patch.object(gui.messagebox, "showinfo") as showinfo, \
                mock.patch.object(gui.messagebox, "askyesno", return_value=ask) as askyesno, \
                mock.patch.object(gui.messagebox, "showwarning") as showwarning:
            self.tab.save_button.invoke()
        return showinfo, askyesno, showwarning

    def assert_refused(self, cases, known=False):
        """Each entry must show a warning after the confirmation and save
        nothing; the form keeps what was typed."""
        before = self.entry_count()
        for label, values in cases.items():
            with self.subTest(label):
                _, _, showwarning = self.save(known=known, **values)
                showwarning.assert_called_once()
                self.assertEqual(showwarning.call_args.args[0], gui.WARNING_TITLE)
                self.assertEqual(self.tab.form.get(), self.entry(**values))
                self.assertEqual(self.tab.personally_known_variable.get(), known)
        self.assertEqual(self.entry_count(), before)

    def label(self, key):
        return self.tab.form.labels[key].cget("text")

    def hint(self, key):
        return self.tab.form.hints[key].cget("text")

    def doc_numbers(self):
        return [self.tab.table.set(row, "doc_no") + "/" + self.tab.table.set(row, "book_no")
                + "/" + self.tab.table.set(row, "series")
                for row in self.tab.table.get_children()]

    def suggest(self, book_no, series):
        self.tab.form.variables["book_no"].set(book_no)
        self.tab.form.variables["series"].set(series)
        with mock.patch.object(gui.messagebox, "showwarning") as showwarning:
            self.tab.next_doc_button.invoke()
        return showwarning

    # --- display -------------------------------------------------------------

    def test_tab_shows_the_form_table_and_details(self):
        notebook = self.page.notebook
        self.assertIs(notebook.nametowidget(notebook.select()), self.tab)
        self.assertEqual(self.app.title_label.cget("text"), "Appointment Management")
        self.assertEqual([self.tab.table.heading(key, "text") for key, _, _ in self.tab.COLUMNS],
                         ["Date", "Time", "Doc. No.", "Book No.", "Series", "Notarial Act",
                          "Document Title", "Principal Names", "Fee", "Appointment"])
        self.assertEqual(self.tab.table_note.cget("text"),
                         "No register entries yet. Record one with the form.")
        self.assertEqual(self.tab.details_text(), gui.NotarialRegisterTab.NO_SELECTION_TEXT)
        orients = sorted(str(child.cget("orient"))
                         for child in self.tab.table.master.winfo_children()
                         if isinstance(child, gui.ttk.Scrollbar))
        self.assertEqual(orients, ["horizontal", "vertical"])
        # the long form scrolls; Save Entry and Clear stay in view below it
        self.assertIs(self.tab.form.body.master.master, self.tab.form.canvas)
        for button in (self.tab.save_button, self.tab.clear_button):
            self.assertTrue(str(button).startswith(str(self.tab.form.footer) + "."))

    def test_there_are_no_edit_or_delete_controls(self):
        buttons = sorted(str(w.cget("text")) for w in descendants(self.tab)
                         if isinstance(w, (gui.ttk.Button, tk.Button)))
        self.assertEqual(buttons, ["Clear", "Next Doc. No.", "Save Entry", "Search",
                                   "Show All"])
        self.assertFalse([name for name in vars(gui.NotarialRegisterTab)    # its own methods
                          if any(word in name.lower()
                                 for word in ("edit", "delete", "update", "remove"))])
        self.assertEqual(str(self.tab.details.cget("state")), "disabled")

    def test_form_fields_and_drop_down_lists(self):
        self.assertEqual(set(self.tab.form.fields), {
            "book_no", "series", "page_no", "doc_no", "entry_date", "entry_time",
            "notarial_act", "document_title", "principal_names", "principal_addresses",
            "personally_known", "competent_evidence", "witnesses", "fee", "place",
            "appointment", "remarks"})
        act = self.tab.form.fields["notarial_act"]
        self.assertEqual(list(act.cget("values")), list(database.NOTARIAL_ACTS))
        self.assertEqual(str(act.cget("state")), "readonly")
        link = self.tab.form.fields["appointment"]
        self.assertEqual(list(link.cget("values")), ["None"])
        self.assertEqual(str(link.cget("state")), "readonly")
        self.assertEqual(self.tab.form.variables["appointment"].get(), "None")
        self.assertFalse(self.tab.personally_known_variable.get())
        for key in ("book_no", "series", "page_no", "doc_no", "entry_date", "entry_time",
                    "notarial_act", "document_title", "principal_names",
                    "principal_addresses", "fee", "place"):
            with self.subTest(key):
                self.assertTrue(self.label(key).endswith(" *"))
        for key in ("witnesses", "appointment", "remarks"):
            self.assertFalse(self.label(key).endswith("*"))

    # --- Doc. No. suggestions ------------------------------------------------

    def test_next_doc_no_for_the_chosen_book_and_series(self):
        self.add_existing("XII", "2026", "1")
        self.add_existing("XII", "2026", "2")
        self.add_existing("XIII", "2026", "5")
        self.add_existing("XII", "2025", "9", day="2025-06-01")
        for book_no, series, expected in [("XII", "2026", "3"), (" xii ", "2026", "3"),
                                          ("XIII", "2026", "6"), ("XIV", "2026", "1"),
                                          ("XII", "2025", "10"), ("XII", "2024", "1")]:
            with self.subTest(book_no=book_no, series=series):
                self.suggest(book_no, series).assert_not_called()
                self.assertEqual(self.tab.form.variables["doc_no"].get(), expected)
        self.assertIn("Nothing has been saved", self.app.status_label.cget("text"))
        self.assertEqual(self.entry_count(), 4)                # a suggestion saves nothing

    def test_next_doc_no_needs_a_book_and_series(self):
        self.tab.form.variables["doc_no"].set("4")
        for book_no, series in [("", "2026"), ("XII", ""), ("XII", "26")]:
            with self.subTest(book_no=book_no, series=series):
                showwarning = self.suggest(book_no, series)
                showwarning.assert_called_once()
                self.assertEqual(self.tab.form.variables["doc_no"].get(), "4")

    def test_another_doc_no_can_be_typed_after_a_suggestion(self):
        self.add_existing("XII", "2026", "1")
        self.suggest("XII", "2026")
        self.assertEqual(self.tab.form.variables["doc_no"].get(), "2")
        self.save(doc_no="7")
        self.assertEqual(sorted(e["doc_no"] for e in
                                notarial_register_manager.list_entries(self.connection)),
                         [1, 7])

    # --- saving --------------------------------------------------------------

    def test_save_entry(self):
        showinfo, askyesno, showwarning = self.save(witnesses="Ben Reyes",
                                                    remarks="Two copies")
        showwarning.assert_not_called()

        # the permanent-entry warning comes first
        askyesno.assert_called_once()
        title, message = askyesno.call_args.args[:2]
        self.assertEqual(title, "Save notarial register entry")
        self.assertIn("Notarial register entries are permanent. Once saved, they cannot "
                      "be edited or deleted. Do you want to continue?", message)
        self.assertIn("Doc. No. 1, Page No. 3, Book No. XII, Series 2026", message)
        self.assertEqual(askyesno.call_args.kwargs.get("icon"), "warning")

        saved = notarial_register_manager.list_entries(self.connection)
        self.assertEqual(len(saved), 1)
        entry = saved[0]
        self.assertEqual(
            {key: entry[key] for key in (
                "book_no", "series_year", "page_no", "doc_no", "entry_date", "entry_time",
                "notarial_act", "document_title", "principal_names",
                "principal_addresses", "personally_known", "competent_evidence",
                "witnesses", "fee_centavos", "place", "appointment_id", "remarks")},
            {"book_no": "XII", "series_year": 2026, "page_no": 3, "doc_no": 1,
             "entry_date": "2026-12-01", "entry_time": "14:30",
             "notarial_act": "Acknowledgment", "document_title": "Deed of Sale",
             "principal_names": "Ana Cruz", "principal_addresses": "12 Mabini St., Manila",
             "personally_known": False, "competent_evidence": "Passport P1234567",
             "witnesses": "Ben Reyes", "fee_centavos": 50000, "place": "Makati City",
             "appointment_id": None, "remarks": "Two copies"})

        # the saved details are shown, listed and selected
        showinfo.assert_called_once()
        self.assertEqual(showinfo.call_args.args[0], "Register entry saved")
        self.assertIn("Doc. No. 1, Page No. 3, Book No. XII, Series of 2026",
                      showinfo.call_args.args[1])
        self.assertEqual(self.app.status_label.cget("text"),
                         "Notarial register entry saved: Doc. No. 1, Page No. 3, "
                         "Book No. XII, Series of 2026.")
        row = str(entry["entry_id"])
        self.assertEqual({key: self.tab.table.set(row, key) for key, _, _ in self.tab.COLUMNS},
                         {"date": "2026-12-01", "time": "14:30", "doc_no": "1",
                          "book_no": "XII", "series": "2026", "act": "Acknowledgment",
                          "title": "Deed of Sale", "principals": "Ana Cruz",
                          "fee": "₱500.00", "appointment": ""})
        self.assertEqual(self.tab.table.selection(), (row,))
        self.assertIn("Doc. No. 1 · Page No. 3 · Book No. XII · Series of 2026",
                      self.tab.details_text())

        # the form is cleared for the next entry; the Book and Series stay
        cleared = {key: "" for key in self.entry()}
        cleared.update(book_no="XII", series="2026", appointment="None")
        self.assertEqual(self.tab.form.get(), cleared)
        self.assertFalse(self.tab.personally_known_variable.get())

        # ... so the next number is one click away
        self.tab.next_doc_button.invoke()
        self.assertEqual(self.tab.form.variables["doc_no"].get(), "2")

    def test_declining_the_permanent_warning_saves_nothing(self):
        showinfo, askyesno, showwarning = self.save(ask=False, known=True,
                                                    competent_evidence="")
        askyesno.assert_called_once()
        showinfo.assert_not_called()
        showwarning.assert_not_called()
        self.assertEqual(self.entry_count(), 0)
        self.assertEqual(self.tab.form.get(), self.entry(competent_evidence=""))
        self.assertTrue(self.tab.personally_known_variable.get())
        self.assertIn("Nothing was saved", self.app.status_label.cget("text"))

    def test_clear_button_empties_the_form(self):
        self.fill(self.tab, **self.entry())
        self.tab.personally_known_variable.set(True)
        self.tab.clear_button.invoke()
        expected = {key: "" for key in self.entry()}
        expected["appointment"] = "None"
        self.assertEqual(self.tab.form.get(), expected)
        self.assertFalse(self.tab.personally_known_variable.get())

    def test_other_act_requires_remarks(self):
        self.assertEqual((self.label("remarks"), self.hint("remarks")), ("Remarks", "Optional"))
        act = self.tab.form.fields["notarial_act"]
        act.set("Other")
        act.event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertEqual(self.label("remarks"), "Remarks *")
        self.assertEqual(self.hint("remarks"), "Required for 'Other': name the act")

        self.assert_refused({"no remarks": self.entry(notarial_act="Other")})
        self.save(notarial_act="Other", remarks="Certification of a true copy of a will")
        self.assertEqual(notarial_register_manager.list_entries(self.connection)[0]["remarks"],
                         "Certification of a true copy of a will")
        self.tab.form.variables["notarial_act"].set("Jurat")
        self.assertEqual(self.label("remarks"), "Remarks")

    def test_identity_personally_known_or_evidence(self):
        self.assertEqual(self.label("competent_evidence"), "Evidence of identity *")
        self.assertEqual(self.hint("competent_evidence"),
                         "Required if not personally known")
        self.assert_refused({"neither": self.entry(competent_evidence="  ")})

        self.tab.form.fields["personally_known"].invoke()            # tick the box
        self.assertTrue(self.tab.personally_known_variable.get())
        self.assertEqual(self.label("competent_evidence"), "Evidence of identity")
        self.assertEqual(self.hint("competent_evidence"),
                         "Optional when personally known")

        self.save(known=True, competent_evidence="", doc_no="1")       # known only
        self.save(known=True, doc_no="2")                               # known and ID
        self.save(known=False, doc_no="3")                              # ID only
        saved = notarial_register_manager.list_entries(self.connection)
        self.assertEqual([(e["personally_known"], e["competent_evidence"]) for e in saved],
                         [(True, None), (True, "Passport P1234567"),
                          (False, "Passport P1234567")])

    # --- linking an appointment ----------------------------------------------

    def book_appointment(self, start="09:00", name="Ana Cruz"):
        client = client_manager.add_client(self.connection, name, "Individual",
                                           "09171234567")["client_id"]
        return appointment_manager.create_appointment(
            self.connection, client, self.services["Legal Consultation"], "Deed of sale",
            "", "2026-12-03", start, False, BOOKING_TIME)

    def link_label(self, appointment):
        return next(label for label, appointment_id in self.tab.appointment_choices.items()
                    if appointment_id == appointment["appointment_id"])

    def test_link_an_appointment(self):
        appointment = self.book_appointment()
        cancelled = self.book_appointment("13:00", "Ben Reyes")
        appointment_manager.cancel_appointment(self.connection, cancelled["appointment_id"])
        self.tab.refresh()
        self.assertEqual(list(self.tab.appointment_choices.values()),
                         [None, appointment["appointment_id"]])   # cancelled one left out
        label = self.link_label(appointment)
        self.assertEqual(label, appointment["appointment_reference"]
                         + " · Ana Cruz · 2026-12-03 · Legal Consultation")

        self.save(appointment=label)
        entry = notarial_register_manager.list_entries(self.connection)[0]
        self.assertEqual(entry["appointment_id"], appointment["appointment_id"])
        self.assertEqual(self.tab.table.set(str(entry["entry_id"]), "appointment"),
                         appointment["appointment_reference"])
        self.assertIn("Appointment\t" + appointment["appointment_reference"],
                      self.tab.details_text())

    def test_an_appointment_cancelled_meanwhile_cannot_be_linked(self):
        appointment = self.book_appointment()
        self.tab.refresh()
        label = self.link_label(appointment)
        appointment_manager.cancel_appointment(self.connection, appointment["appointment_id"])
        self.assert_refused({"cancelled": self.entry(appointment=label)})
        _, _, showwarning = self.save(appointment=label)
        self.assertEqual(showwarning.call_args.args[1],
                         "Appointment " + appointment["appointment_reference"]
                         + " is cancelled and cannot be linked to a notarial entry.")
        self.tab.refresh()                                   # then it is no longer offered
        self.assertNotIn(appointment["appointment_id"], self.tab.appointment_choices.values())
        self.assertEqual(self.tab.form.variables["appointment"].get(), "None")

    # --- refusals ------------------------------------------------------------

    def test_duplicate_doc_no_is_refused(self):
        self.add_existing("XII", "2026", "1")
        self.assert_refused({"same book": self.entry(doc_no="1"),
                             "same book, other capitals": self.entry(book_no="xii",
                                                                     doc_no="1")})
        _, _, showwarning = self.save(book_no="xii", doc_no="1")
        self.assertEqual(showwarning.call_args.args[1],
                         "Doc. No. 1 is already used in Book XII, Series 2026.")
        self.save(book_no="XIII", doc_no="1")                # another Book is fine
        self.assertEqual(self.entry_count(), 2)

    def test_invalid_fields_are_refused_by_the_manager(self):
        self.assert_refused({
            "no book": self.entry(book_no=" "),
            "series not a year": self.entry(series="26"),
            "series not a number": self.entry(series="20x6"),
            "page zero": self.entry(page_no="0"),
            "doc not a number": self.entry(doc_no="one"),
            "impossible date": self.entry(entry_date="2026-02-30"),
            "date in the future": self.entry(entry_date="2026-12-03"),
            "date outside the series": self.entry(entry_date="2025-12-01"),
            "not a time": self.entry(entry_time="25:00"),
            "later than now today": self.entry(entry_date="2026-12-02",
                                               entry_time="08:30"),
            "no act": self.entry(notarial_act=""),
            "no title": self.entry(document_title=""),
            "no principals": self.entry(principal_names=""),
            "no addresses": self.entry(principal_addresses=""),
            "fee zero": self.entry(fee="0"),
            "fee not money": self.entry(fee="five hundred"),
            "no place": self.entry(place=""),
            "title too long": self.entry(document_title="x" * 201),
            "remarks too long": self.entry(remarks="x" * 501),
        })

    # --- the register table --------------------------------------------------

    def test_table_lists_entries_and_filters_them(self):
        first = self.add_existing("XII", "2026", "1", day="2026-01-05",
                                  title="Deed of Sale", principals="Ana Cruz")
        older = self.add_existing("XII", "2025", "1", day="2025-06-01",
                                  title="Affidavit of Loss", principals="Ben Reyes")
        self.add_existing("XIII", "2026", "1", day="2026-03-01",
                          title="Special Power of Attorney", principals="Carla Diaz")
        self.tab.refresh()
        self.assertEqual(self.doc_numbers(), ["1/XII/2025", "1/XII/2026", "1/XIII/2026"])
        self.assertEqual(self.tab.table.set(str(first["entry_id"]), "fee"), "₱300.00")
        self.assertEqual(self.tab.table.set(str(older["entry_id"]), "principals"), "Ben Reyes")

        for search, book_no, series, expected in [
                (" BEN ", "", "", ["1/XII/2025"]),
                ("power of", "", "", ["1/XIII/2026"]),
                ("", "xii", "", ["1/XII/2025", "1/XII/2026"]),
                ("", "", "2026", ["1/XII/2026", "1/XIII/2026"]),
                ("", "XII", "2026", ["1/XII/2026"]),
                ("carla", "XII", "", [])]:
            with self.subTest(search=search, book_no=book_no, series=series):
                self.tab.search_variable.set(search)
                self.tab.book_filter_variable.set(book_no)
                self.tab.series_filter_variable.set(series)
                self.tab.search()
                self.assertEqual(self.doc_numbers(), expected)
        self.assertEqual(self.tab.table_note.cget("text"),
                         "No register entries match your search.")
        self.tab.show_all()
        self.assertEqual(len(self.doc_numbers()), 3)
        self.assertEqual((self.tab.search_variable.get(), self.tab.book_filter_variable.get(),
                          self.tab.series_filter_variable.get()), ("", "", ""))

    def test_invalid_series_filter_shows_a_warning(self):
        self.add_existing()
        self.tab.refresh()
        self.tab.series_filter_variable.set("20x6")
        with mock.patch.object(gui.messagebox, "showwarning") as showwarning:
            self.tab.search()
        showwarning.assert_called_once()
        self.assertEqual(len(self.doc_numbers()), 1)            # left as it was

    def test_selecting_an_entry_shows_its_complete_details_read_only(self):
        entry = self.add_existing("XII", "2026", "4", title="Affidavit of Loss",
                                  principals="Ben Reyes")
        self.tab.refresh()
        self.tab.table.selection_set(str(entry["entry_id"]))
        self.root.update()
        text = self.tab.details_text()
        for line in ("Doc. No. 4 · Page No. 1 · Book No. XII · Series of 2026",
                     "Permanent entry: it cannot be edited or deleted.",
                     "Date and time\t2026-12-01, 09:00", "Notarial act\tJurat",
                     "Document title\tAffidavit of Loss", "Principal names\tBen Reyes",
                     "Principal addresses\tManila", "Personally known\tYes",
                     "Evidence of identity\tNone", "Witnesses\tNone",
                     "Notarial fee\t₱300.00", "Place\tMakati City", "Appointment\tNone",
                     "Remarks\tNone"):
            self.assertIn(line, text)
        self.tab.details.insert("end", "typed by the user")    # ignored: read only
        self.assertEqual(self.tab.details_text(), text)
        self.assertEqual(self.tab.form.get(), {key: "" for key in self.entry()}
                         | {"appointment": "None"})          # nothing loaded for editing

    # --- database problems ---------------------------------------------------

    def test_database_problem_while_saving_is_shown(self):
        self.fill(self.tab, **self.entry())
        self.connection.close()
        with mock.patch.object(gui.messagebox, "askyesno", return_value=True), \
                mock.patch.object(gui.messagebox, "showinfo") as showinfo, \
                mock.patch.object(gui.messagebox, "showerror") as showerror:
            self.tab.save_button.invoke()
        showerror.assert_called_once()
        self.assertEqual(showerror.call_args.args[0], gui.DATABASE_ERROR_TITLE)
        showinfo.assert_not_called()
        self.assertEqual(self.tab.form.get(), self.entry())

    def test_database_problem_while_suggesting_or_loading_is_shown_once(self):
        self.connection.close()
        for action in (self.tab.next_doc_button.invoke, self.tab.refresh):
            with self.subTest(action):
                self.fill(self.tab, book_no="XII", series="2026")
                with mock.patch.object(gui.messagebox, "showerror") as showerror:
                    action()
                showerror.assert_called_once()


class TransactionPageTests(AppTestCase):
    """Two appointments booked at BOOKING_TIME: FIRST (Ana, Legal Consultation,
    fee ₱1,500.00) and SECOND (Ben, Contract Drafting, fee ₱5,000.00).
    Payments made through the page are dated NOW (the app's clock)."""

    FIRST_LABEL = "APT-20261201-0001 · Ana Cruz · 2026-12-03 · Legal Consultation"
    SECOND_LABEL = "APT-20261201-0002 · Ben Reyes · 2026-12-04 · Contract Drafting"

    def setUp(self):
        super().setUp()
        self.page = self.app.pages["transactions"]
        self.services = {s["name"]: s["service_id"]
                         for s in service_manager.list_services(self.connection)}
        self.ana = client_manager.add_client(self.connection, "Ana Cruz", "Individual",
                                             "09171234567")["client_id"]
        self.ben = client_manager.add_client(self.connection, "Ben Reyes", "Individual",
                                             "09181234567")["client_id"]
        self.first = self.book(self.ana, "Legal Consultation", "2026-12-03", "09:00")
        self.second = self.book(self.ben, "Contract Drafting", "2026-12-04", "10:00")
        self.app.show_page("transactions")

    # --- helpers -------------------------------------------------------------

    def book(self, client_id, service, day, start):
        return appointment_manager.create_appointment(
            self.connection, client_id, self.services[service], "Land title concern", "",
            day, start, False, BOOKING_TIME)["appointment_id"]

    def pay_directly(self, appointment_id, amount, receipt, now=NOW):
        """A payment recorded earlier (through the manager)."""
        return transaction_manager.record_payment(self.connection, appointment_id, amount,
                                                  "Cash", receipt, now=now)

    def choose(self, label):
        """Pick an appointment in the drop-down list, as the user does."""
        field = self.page.summary_form.fields["appointment"]
        field.set(label)
        field.event_generate("<<ComboboxSelected>>")
        self.root.update()

    def value(self, key):
        return self.page.summary_form.values[key].cget("text")

    def summary(self):
        return {key: self.value(key) for key, _ in self.page.SUMMARY}

    def fill(self, **values):
        for key, value in values.items():
            self.page.form.variables[key].set(value)

    def payment(self, **changes):
        values = {"amount": "500", "method": "Cash", "receipt": "OR-0001", "notes": ""}
        values.update(changes)
        return values

    def pay(self, ask=True, **changes):
        """Fill the form and press Record Payment; returns the patched dialogs."""
        self.fill(**self.payment(**changes))
        with mock.patch.object(gui.messagebox, "showinfo") as showinfo, \
                mock.patch.object(gui.messagebox, "askyesno", return_value=ask) as askyesno, \
                mock.patch.object(gui.messagebox, "showwarning") as showwarning:
            self.page.record_button.invoke()
        return showinfo, askyesno, showwarning

    def payments(self):
        return transaction_manager.list_payments(self.connection)

    def receipts(self):
        return [self.page.table.set(row, "receipt") for row in self.page.table.get_children()]

    def record_enabled(self):
        return not self.page.record_button.instate(["disabled"])

    def assert_refused(self, cases, asked):
        """Each payment must show a warning and save nothing; the form keeps
        what was typed. asked: whether the final confirmation came first."""
        for label, values in cases.items():
            with self.subTest(label):
                _, askyesno, showwarning = self.pay(**values)
                showwarning.assert_called_once()
                self.assertEqual(showwarning.call_args.args[0], gui.WARNING_TITLE)
                self.assertEqual(askyesno.called, asked)
                self.assertEqual(self.page.form.get(), self.payment(**values))
        self.assertEqual(self.payments(), [])

    # --- choosing an appointment ---------------------------------------------

    def test_appointment_list_leaves_out_cancelled_appointments(self):
        field = self.page.summary_form.fields["appointment"]
        self.assertEqual(list(field.cget("values")), [self.FIRST_LABEL, self.SECOND_LABEL])
        # the open list is wider than the box, so the long choices can be read
        self.assertEqual(str(field.cget("style")), "Wide.TCombobox")
        self.assertEqual([int(n) for n in str(self.app.style.lookup(
            "Wide.TCombobox", "postoffset")).split()], [0, 0, 240, 0])
        appointment_manager.confirm_appointment(self.connection, self.first)
        appointment_manager.complete_appointment(self.connection, self.first)
        appointment_manager.cancel_appointment(self.connection, self.second)
        third = self.book(self.ben, "Legal Consultation", "2026-12-04", "08:00")
        self.page.refresh()
        self.assertEqual(list(self.page.appointment_choices.values()), [self.first, third])

    def test_an_appointment_cancelled_meanwhile_is_dropped(self):
        self.choose(self.SECOND_LABEL)
        appointment_manager.cancel_appointment(self.connection, self.second)
        self.page.refresh()
        self.assertIsNone(self.page.selected_id)
        self.assertEqual(self.page.summary_form.variables["appointment"].get(), "")
        self.assertFalse(self.record_enabled())

    def test_nothing_chosen_yet(self):
        self.assertEqual(set(self.summary().values()), {"—"})
        self.assertEqual(self.page.summary_note.cget("text"), self.page.NO_APPOINTMENT_NOTE)
        self.assertEqual(self.page.summary_note.winfo_manager(), "grid")
        self.assertFalse(self.record_enabled())
        with mock.patch.object(gui.messagebox, "showwarning") as showwarning:
            self.page.record_payment()
        self.assertEqual(showwarning.call_args.args[1], "Please choose an appointment.")

    def test_choosing_an_appointment_shows_its_payment_summary(self):
        self.choose(self.FIRST_LABEL)
        self.assertEqual(self.page.selected_id, self.first)
        self.assertEqual(self.summary(), {
            "reference": "APT-20261201-0001", "client": "Ana Cruz",
            "service": "Legal Consultation", "status": "Pending",
            "fee": "₱1,500.00", "paid": "₱0.00", "balance": "₱1,500.00",
            "payment": "Unpaid"})
        self.assertEqual(self.page.summary_form.values["payment"].cget("foreground"),
                         gui.PAYMENT_STATUS_COLOURS["Unpaid"])
        self.assertEqual(self.page.summary_note.cget("text"), "")
        self.assertEqual(self.page.summary_note.winfo_manager(), "")   # takes no room
        self.assertTrue(self.record_enabled())

        self.choose(self.SECOND_LABEL)
        self.assertEqual((self.value("reference"), self.value("fee")),
                         ("APT-20261201-0002", "₱5,000.00"))

    def test_amounts_are_shown_in_pesos_with_two_decimals(self):
        self.pay_directly(self.second, "1,234.5", "OR-0001")
        self.page.select_appointment(self.second)
        self.assertEqual([self.value(key) for key in ("fee", "paid", "balance", "payment")],
                         ["₱5,000.00", "₱1,234.50", "₱3,765.50", "Partially Paid"])
        self.page.refresh()
        self.assertEqual(self.page.table.set(self.page.table.get_children()[0], "amount"),
                         "₱1,234.50")
        self.assertEqual((gui.format_pesos(5), gui.format_pesos(123456789)),
                         ("₱0.05", "₱1,234,567.89"))

    def test_payment_methods_come_from_the_approved_list(self):
        field = self.page.form.fields["method"]
        self.assertEqual(list(field.cget("values")), list(database.PAYMENT_METHODS))
        self.assertEqual(list(field.cget("values")),
                         ["Cash", "Check", "Bank Transfer", "E-Wallet"])
        self.assertEqual(str(field.cget("state")), "readonly")

    # --- recording a payment -------------------------------------------------

    def test_record_payment(self):
        self.choose(self.FIRST_LABEL)
        showinfo, askyesno, showwarning = self.pay(amount="500", method="Bank Transfer",
                                                   receipt=" OR-0001 ", notes="Down payment")
        showwarning.assert_not_called()

        # the final confirmation names the appointment and the exact amount
        askyesno.assert_called_once()
        title, message = askyesno.call_args.args[:2]
        self.assertEqual(title, "Record payment")
        for text in ("APT-20261201-0001 · Ana Cruz", "Amount: ₱500.00",
                     "Method: Bank Transfer", "OR number: OR-0001",
                     "Balance before this payment: ₱1,500.00"):
            self.assertIn(text, message)

        saved = self.payments()
        self.assertEqual(len(saved), 1)
        self.assertEqual(
            {key: saved[0][key] for key in ("appointment_id", "amount_centavos",
                                            "payment_method", "receipt_number",
                                            "payment_date", "notes")},
            {"appointment_id": self.first, "amount_centavos": 50000,
             "payment_method": "Bank Transfer", "receipt_number": "OR-0001",
             "payment_date": "2026-12-02 08:00:00", "notes": "Down payment"})

        # the summary and history are refreshed
        self.assertEqual([self.value(key) for key in ("paid", "balance", "payment")],
                         ["₱500.00", "₱1,000.00", "Partially Paid"])
        row = str(saved[0]["transaction_id"])
        self.assertEqual({key: self.page.table.set(row, key) for key, _, _ in self.page.COLUMNS},
                         {"paid_at": "2026-12-02 08:00", "receipt": "OR-0001",
                          "reference": "APT-20261201-0001", "client": "Ana Cruz",
                          "method": "Bank Transfer", "amount": "₱500.00",
                          "notes": "Down payment"})
        self.assertEqual(self.page.table.selection(), (row,))

        # the details are shown; the form is ready for the next payment
        showinfo.assert_called_once()
        self.assertEqual(showinfo.call_args.args[0], "Payment recorded")
        for text in ("APT-20261201-0001", "Amount: ₱500.00", "OR number: OR-0001",
                     "Date: 2026-12-02 08:00", "Balance: ₱1,000.00",
                     "Payment status: Partially Paid"):
            self.assertIn(text, showinfo.call_args.args[1])
        self.assertEqual(self.app.status_label.cget("text"),
                         "Payment OR-0001 of ₱500.00 recorded for APT-20261201-0001.")
        self.assertEqual(self.page.form.get(), {"amount": "", "method": "Bank Transfer",
                                                "receipt": "", "notes": ""})
        self.assertEqual(self.page.selected_id, self.first)

    def test_declining_the_confirmation_saves_nothing(self):
        self.choose(self.FIRST_LABEL)
        showinfo, askyesno, showwarning = self.pay(ask=False)
        askyesno.assert_called_once()
        showinfo.assert_not_called()
        showwarning.assert_not_called()
        self.assertEqual(self.payments(), [])
        self.assertEqual(self.page.form.get(), self.payment())
        self.assertEqual(self.value("balance"), "₱1,500.00")
        self.assertEqual(self.app.status_label.cget("text"),
                         "Payment not recorded. Nothing was saved.")

    def test_invalid_amount_is_refused_before_asking(self):
        self.choose(self.FIRST_LABEL)
        self.assert_refused({
            "blank": self.payment(amount=""),
            "zero": self.payment(amount="0"),
            "negative": self.payment(amount="-500"),
            "not a number": self.payment(amount="five hundred"),
            "three decimals": self.payment(amount="500.125"),
        }, asked=False)

    def test_overpayment_is_refused(self):
        self.choose(self.FIRST_LABEL)
        self.assert_refused({"above the balance": self.payment(amount="1,500.01")},
                            asked=True)
        _, _, showwarning = self.pay(amount="2000")
        self.assertIn("more than the remaining balance of ₱1,500.00",
                      showwarning.call_args.args[1])

    def test_duplicate_or_number_is_refused(self):
        self.pay_directly(self.second, "100", "OR-0001")
        self.choose(self.FIRST_LABEL)
        _, _, showwarning = self.pay(receipt="or-0001")
        self.assertIn("OR number or-0001 has already been used (as OR-0001)",
                      showwarning.call_args.args[1])
        self.assertEqual(len(self.payments()), 1)
        self.assertEqual(self.page.form.variables["receipt"].get(), "or-0001")

    def test_other_manager_refusals(self):
        self.choose(self.FIRST_LABEL)
        self.assert_refused({
            "no method": self.payment(method=""),
            "no OR number": self.payment(receipt="  "),
            "OR number with a space": self.payment(receipt="OR 0001"),
            "notes too long": self.payment(notes="x" * 501),
        }, asked=True)

    def test_cancelled_appointment_cannot_be_paid(self):
        self.choose(self.FIRST_LABEL)
        # cancelled elsewhere while this page still shows it
        appointment_manager.cancel_appointment(self.connection, self.first)
        _, _, showwarning = self.pay()
        self.assertEqual(showwarning.call_args.args[1],
                         "Appointment APT-20261201-0001 is cancelled and cannot receive "
                         "payments.")
        self.assertEqual(self.payments(), [])

    def test_fully_paid_appointment(self):
        self.pay_directly(self.first, "1000", "OR-0001")
        self.choose(self.FIRST_LABEL)
        self.assertTrue(self.record_enabled())
        self.pay(amount="500", receipt="OR-0002")          # pays the rest
        self.assertEqual([self.value(key) for key in ("paid", "balance", "payment")],
                         ["₱1,500.00", "₱0.00", "Paid"])
        self.assertEqual(self.page.summary_note.cget("text"), self.page.FULLY_PAID_NOTE)
        self.assertFalse(self.record_enabled())             # greyed out as a hint

        self.fill(**self.payment(amount="1", receipt="OR-0003"))
        with mock.patch.object(gui.messagebox, "askyesno", return_value=True), \
                mock.patch.object(gui.messagebox, "showwarning") as showwarning:
            self.page.record_payment()                      # the manager refuses anyway
        self.assertEqual(showwarning.call_args.args[1],
                         "Appointment APT-20261201-0001 is already fully paid.")
        self.assertEqual(len(self.payments()), 2)

    def test_other_screens_show_the_new_payment(self):
        self.choose(self.FIRST_LABEL)
        self.pay()
        self.app.show_page("appointments")
        appointments = self.app.pages["appointments"].appointments
        self.assertEqual(appointments.table.set(str(self.first), "payment"), "Partially Paid")

    # --- payment history -----------------------------------------------------

    def test_history_lists_payments_and_filters_them(self):
        self.assertEqual(self.page.table_note.cget("text"), "No payments recorded yet.")
        self.pay_directly(self.first, "500", "OR-0001", now=datetime(2026, 12, 1, 9, 0))
        self.pay_directly(self.second, "1000", "OR-0002", now=datetime(2026, 12, 2, 10, 0))
        self.pay_directly(self.first, "200", "OR-0003", now=datetime(2026, 12, 2, 11, 30))
        self.page.refresh()
        self.assertEqual(self.receipts(), ["OR-0001", "OR-0002", "OR-0003"])
        self.assertEqual(self.page.table.set(self.page.table.get_children()[0], "paid_at"),
                         "2026-12-01 09:00")

        self.choose(self.FIRST_LABEL)
        for search, day, only_chosen, expected in [
                (" BEN ", "", False, ["OR-0002"]),
                ("or-0003", "", False, ["OR-0003"]),
                ("APT-20261201-0002", "", False, ["OR-0002"]),
                ("", "2026-12-02", False, ["OR-0002", "OR-0003"]),
                ("", "", True, ["OR-0001", "OR-0003"]),
                ("", "2026-12-02", True, ["OR-0003"]),
                ("ben", "", True, [])]:
            with self.subTest(search=search, day=day, only_chosen=only_chosen):
                self.page.search_variable.set(search)
                self.page.date_filter_variable.set(day)
                self.page.only_selected_variable.set(only_chosen)
                self.page.search()
                self.assertEqual(self.receipts(), expected)
        self.assertEqual(self.page.table_note.cget("text"), "No payments match your search.")

        self.page.show_all()
        self.assertEqual(self.receipts(), ["OR-0001", "OR-0002", "OR-0003"])
        self.assertEqual((self.page.search_variable.get(), self.page.date_filter_variable.get(),
                          self.page.only_selected_variable.get()), ("", "", False))

    def test_history_follows_the_chosen_appointment(self):
        self.pay_directly(self.first, "500", "OR-0001")
        self.pay_directly(self.second, "1000", "OR-0002")
        self.page.only_selected_variable.set(True)
        self.page.search()
        self.assertEqual(self.receipts(), [])
        self.assertEqual(self.page.table_note.cget("text"),
                         "Choose an appointment on the left to see its payments.")
        self.choose(self.FIRST_LABEL)
        self.assertEqual(self.receipts(), ["OR-0001"])
        self.choose(self.SECOND_LABEL)
        self.assertEqual(self.receipts(), ["OR-0002"])

    def test_invalid_payment_date_filter_shows_a_warning(self):
        self.pay_directly(self.first, "500", "OR-0001")
        self.page.refresh()
        self.page.date_filter_variable.set("2026-12-32")
        with mock.patch.object(gui.messagebox, "showwarning") as showwarning:
            self.page.search()
        showwarning.assert_called_once()
        self.assertIn("Payment date", showwarning.call_args.args[1])
        self.assertEqual(self.receipts(), ["OR-0001"])        # left as it was

    def test_search_runs_with_enter_and_the_table_scrolls_both_ways(self):
        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        filters = {str(self.page.search_variable), str(self.page.date_filter_variable)}
        entries = [w for w in descendants(self.page) if isinstance(w, gui.ttk.Entry)
                   and str(w.cget("textvariable")) in filters]
        self.assertEqual(len(entries), 2)
        for entry in entries:
            self.assertIn("<Key-Return>", entry.bind())
        orients = sorted(str(child.cget("orient"))
                         for child in self.page.table.master.winfo_children()
                         if isinstance(child, gui.ttk.Scrollbar))
        self.assertEqual(orients, ["horizontal", "vertical"])

    # --- confirm, then pay ---------------------------------------------------

    def open_appointments(self, appointment_id):
        page = self.app.pages["appointments"]
        self.app.show_page("appointments")
        page.open_tab(page.appointments)
        self.root.update()
        page.appointments.select_appointment(appointment_id)
        return page.appointments

    def test_confirm_then_pay(self):
        tab = self.open_appointments(self.first)
        # Tk holds a focus request until a hidden window is shown, so the test
        # checks that the Amount box asks for the focus.
        amount = self.page.form.fields["amount"]
        with mock.patch.object(gui.messagebox, "askyesno", return_value=True) as askyesno, \
                mock.patch.object(amount, "focus_set") as focus_set:
            tab.confirm_button.invoke()
        focus_set.assert_called_once()
        title, message = askyesno.call_args.args[:2]
        self.assertEqual(title, "Record a payment?")
        self.assertIn("Balance: ₱1,500.00 (Unpaid)", message)

        self.assertEqual(self.app.active_page, "transactions")
        self.assertEqual(self.app.title_label.cget("text"), "Transaction Management")
        self.assertEqual(self.page.selected_id, self.first)
        self.assertEqual(self.page.summary_form.variables["appointment"].get(),
                         self.FIRST_LABEL)
        self.assertEqual((self.value("status"), self.value("balance")),
                         ("Confirmed", "₱1,500.00"))
        self.assertTrue(self.record_enabled())
        self.assertEqual(self.payments(), [])               # nothing is paid by confirming

        self.pay()                                          # only now is a payment saved
        self.assertEqual(len(self.payments()), 1)

    def test_confirm_without_paying_now(self):
        tab = self.open_appointments(self.first)
        with mock.patch.object(gui.messagebox, "askyesno", return_value=False):
            tab.confirm_button.invoke()
        self.assertEqual(self.app.active_page, "appointments")
        self.assertEqual(appointment_manager.get_appointment(
            self.connection, self.first)["status"], "Confirmed")
        self.assertEqual(self.payments(), [])

    def test_confirming_a_fully_paid_appointment_does_not_offer_a_payment(self):
        self.pay_directly(self.first, "1500", "OR-0001")
        tab = self.open_appointments(self.first)
        with mock.patch.object(gui.messagebox, "askyesno") as askyesno, \
                mock.patch.object(gui.messagebox, "showinfo") as showinfo:
            tab.confirm_button.invoke()
        askyesno.assert_not_called()
        self.assertEqual(showinfo.call_args.args[0], "Appointment confirmed")
        self.assertIn("already fully paid", showinfo.call_args.args[1])
        self.assertEqual(self.app.active_page, "appointments")
        self.assertEqual(len(self.payments()), 1)

    def test_a_refused_confirmation_asks_nothing_more(self):
        tab = self.open_appointments(self.first)
        appointment_manager.cancel_appointment(self.connection, self.first)
        with mock.patch.object(gui.messagebox, "askyesno") as askyesno, \
                mock.patch.object(gui.messagebox, "showwarning") as showwarning:
            tab.confirm()
        showwarning.assert_called_once()
        askyesno.assert_not_called()
        self.assertEqual(self.app.active_page, "appointments")

    # --- database problems ---------------------------------------------------

    def test_database_problem_while_recording_is_shown(self):
        self.choose(self.FIRST_LABEL)
        self.fill(**self.payment())
        self.connection.close()
        with mock.patch.object(gui.messagebox, "askyesno", return_value=True), \
                mock.patch.object(gui.messagebox, "showinfo") as showinfo, \
                mock.patch.object(gui.messagebox, "showerror") as showerror:
            self.page.record_button.invoke()
        showerror.assert_called_once()
        self.assertEqual(showerror.call_args.args[0], gui.DATABASE_ERROR_TITLE)
        showinfo.assert_not_called()
        self.assertEqual(self.page.form.get(), self.payment())

    def test_database_problem_while_loading_is_shown_once(self):
        self.choose(self.FIRST_LABEL)
        self.connection.close()
        with mock.patch.object(gui.messagebox, "showerror") as showerror:
            self.page.refresh()
        showerror.assert_called_once()


class ExitTests(AppTestCase):

    def window_is_open(self):
        try:
            return bool(self.root.winfo_exists())
        except tk.TclError:
            return False

    def test_answering_no_keeps_the_window_open(self):
        with mock.patch.object(gui.messagebox, "askyesno", return_value=False) as ask:
            self.app.exit_button.invoke()
        ask.assert_called_once()
        self.assertTrue(self.window_is_open())

    def test_exit_button_closes_the_window(self):
        with mock.patch.object(gui.messagebox, "askyesno", return_value=True):
            self.app.exit_button.invoke()
        self.assertFalse(self.window_is_open())

    def test_window_close_button_asks_too(self):
        close_command = self.root.protocol("WM_DELETE_WINDOW")
        with mock.patch.object(gui.messagebox, "askyesno", return_value=True) as ask:
            self.root.tk.call(close_command)
        ask.assert_called_once()
        self.assertFalse(self.window_is_open())


if __name__ == "__main__":
    unittest.main()
