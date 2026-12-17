"""
Tests for the PyQt6 window (gui_qt.py) and the program start (main.py).

Every test uses its own temporary database and error log, never
data/schedryn.db. Qt runs on its "offscreen" platform, so no window appears
on the screen, and every dialog is replaced by a recording stand-in (a real
one would wait for a click). These tests drive the screens through the same
widgets and signals a user does, but they do not replace trying the program
with a real mouse and keyboard.
"""

import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"      # before Qt starts: never show windows

import importlib.util
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from PyQt6 import sip
from PyQt6.QtCore import QDate, QEvent, QPoint, QPointF, QRect, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPalette, QPixmap, QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (QApplication, QLabel, QLineEdit, QMessageBox, QPushButton,
                             QSpinBox)

import appointment_manager
import client_manager
import database
import gui_qt
import main
import notarial_register_manager
import service_manager
import transaction_manager

NOW = datetime(2026, 12, 2, 8, 0)             # the app's "now": Wednesday, 2 December 2026
BOOKING_TIME = datetime(2026, 12, 1, 7, 0)    # appointments are booked at this moment

APPLICATION = main.make_application()         # the one QApplication of the test run

# The real dialog functions, kept before the tests replace them with stand-ins.
REAL_DIALOGS = {name: getattr(gui_qt, name)
                for name in ("ask_yes_no", "show_info", "show_warning", "show_error")}

# Colours Windows uses in dark mode (dark backgrounds, light text).
DARK_MODE_COLOURS = {
    QPalette.ColorRole.Window: "#202020", QPalette.ColorRole.WindowText: "#FFFFFF",
    QPalette.ColorRole.Base: "#1E1E1E", QPalette.ColorRole.Text: "#FFFFFF",
    QPalette.ColorRole.Button: "#2D2D2D", QPalette.ColorRole.ButtonText: "#FFFFFF",
}


def dark_mode_palette():
    palette = QPalette()
    for role, colour in DARK_MODE_COLOURS.items():
        palette.setColor(role, QColor(colour))
    return palette


def contrast_ratio(first, second):
    """WCAG contrast ratio of two '#RRGGBB' colours (1 to 21; 4.5 is the
    minimum for normal text, 7 the enhanced level)."""
    def luminance(colour):
        def channel(value):
            value = value / 255
            return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
        colour = QColor(colour)
        return (0.2126 * channel(colour.red()) + 0.7152 * channel(colour.green())
                + 0.0722 * channel(colour.blue()))
    lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def process_events():
    APPLICATION.processEvents()


def dispose(window):
    """Close a test window without asking and free it."""
    if sip.isdeleted(window):
        return                                   # the test deleted it already
    window._exit_confirmed = True
    window.close()
    window.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


class QtTestCase(unittest.TestCase):
    """A temporary database and error log; recording dialogs; and a check
    that no button or timer raised an error the test did not expect."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)       # runs last, after connections close
        self.folder = temporary.name
        self.db_path = os.path.join(temporary.name, "test_schedryn.db")
        # Errors a test causes are logged here, never in the real data folder.
        self.error_log = os.path.join(temporary.name, "error_log.txt")
        self.patch(gui_qt.file_handler, "ERROR_LOG_FILE", self.error_log)
        # Dialogs: Yes is answered unless a test says otherwise.
        self.ask = self.patch(gui_qt, "ask_yes_no", return_value=True)
        self.info = self.patch(gui_qt, "show_info")
        self.warning = self.patch(gui_qt, "show_warning")
        self.error = self.patch(gui_qt, "show_error")
        # By default PyQt stops the whole program when a slot raises; collect instead.
        self.slot_errors = []
        self.patch(sys, "excepthook", lambda *error: self.slot_errors.append(error))
        self.addCleanup(self.assert_no_slot_errors)

    def patch(self, target, name, *args, **kwargs):
        patcher = mock.patch.object(target, name, *args, **kwargs)
        started = patcher.start()
        self.addCleanup(patcher.stop)
        return started

    def assert_no_slot_errors(self):
        self.assertEqual(self.slot_errors, [], "a button or timer raised an error")

    def service_names(self):
        with database.open_connection(self.db_path) as connection:
            return sorted(s["name"] for s in service_manager.list_services(connection))

    def error_log_text(self):
        with open(self.error_log, "r", encoding="utf-8") as log:
            return log.read()

    def succeeded(self, message):
        """The one success message shown: titled Success, exactly message (short:
        it never repeats the record's details)."""
        self.info.assert_called_once()
        self.assertEqual(self.info.call_args.args[1:], (gui_qt.SUCCESS_TITLE, message))

    def last_success(self):
        """The message of the latest success dialog (after several actions)."""
        parent, title, message = self.info.call_args.args
        self.assertEqual(title, gui_qt.SUCCESS_TITLE)
        return message

    def warned(self, text=None):
        """The one warning shown (its message); text must be part of it if given."""
        self.warning.assert_called_once()
        parent, title, message = self.warning.call_args.args
        self.assertEqual(title, gui_qt.WARNING_TITLE)
        if text is not None:
            self.assertIn(text, message)
        return message


# ---------------------------------------------------------------------------
# Start-up (main.py)
# ---------------------------------------------------------------------------

class OpenDatabaseTests(QtTestCase):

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
        with self.assertRaises(sqlite3.Error):           # a folder is not a database file
            main.open_database(self.folder)

    def test_newer_database_is_refused(self):
        with database.open_connection(self.db_path) as connection:
            connection.execute("PRAGMA user_version = 99")
        with self.assertRaises(sqlite3.DatabaseError):
            main.open_database(self.db_path)


class MainTests(QtTestCase):

    def setUp(self):
        super().setUp()
        self.patch(main.traceback, "print_exception")    # keep the test output quiet
        self.windows = []
        self.real_class = gui_qt.SchedrynApp

        def make_window(connection):
            window = self.real_class(connection, clock=lambda: NOW)
            self.windows.append(window)
            return window

        self.make_window = make_window

    def run_main(self, fake_run, db_path=None):
        """main.main() with run() replaced: fake_run() is what happens while
        the window is open."""
        with mock.patch.object(self.real_class, "run", lambda window: fake_run()), \
                mock.patch.object(gui_qt, "SchedrynApp", side_effect=self.make_window):
            return main.main(db_path or self.db_path)

    def startup_message(self):
        self.error.assert_called_once()
        parent, title, message = self.error.call_args.args
        return title, message

    def test_uses_one_qt_application(self):
        self.assertIs(main.make_application(), QApplication.instance())
        self.assertIs(main.make_application(), APPLICATION)

    def test_starts_and_closes_in_a_fresh_process(self):
        """In a new process (where this test run's application does not exist)
        main() must keep its own application alive while the window is built."""
        script = (
            "import sys\n"
            "import gui_qt, main\n"
            "gui_qt.ask_yes_no = lambda *args, **kwargs: True\n"
            "gui_qt.SchedrynApp.run = lambda window: window.exit_button.click()\n"
            "print('result', main.main(sys.argv[1]))\n")
        folder = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        environment = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=folder)
        completed = subprocess.run([sys.executable, "-c", script, self.db_path],
                                   capture_output=True, text=True, timeout=120,
                                   env=environment, cwd=self.folder)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("result 0", completed.stdout)
        self.assertEqual(len(self.service_names()), len(database.DEFAULT_SERVICES))

    def test_opens_the_window_and_closes_the_connection_on_exit(self):
        def fake_run():                                  # the user opens Schedryn, then exits
            window = self.windows[0]
            self.assertEqual(window.active_page, "dashboard")
            window.exit_button.click()
            self.assertFalse(window.day_timer.isActive())

        self.assertEqual(self.run_main(fake_run), 0)
        self.assertEqual(len(self.windows), 1)
        self.ask.assert_called_once()
        with self.assertRaises(sqlite3.ProgrammingError):     # closed
            self.windows[0].connection.execute("SELECT 1")
        self.assertEqual(len(self.service_names()), len(database.DEFAULT_SERVICES))

    def test_connection_is_closed_even_if_the_window_fails(self):
        def fake_run():
            raise RuntimeError("window failed")

        with self.assertRaises(RuntimeError):
            self.run_main(fake_run)
        with self.assertRaises(sqlite3.ProgrammingError):
            self.windows[0].connection.execute("SELECT 1")
        log = self.error_log_text()
        self.assertIn("RuntimeError: window failed  (while running the window)", log)
        self.assertIn("Traceback (most recent call last):", log)

    def test_application_that_cannot_start_is_logged_and_stops(self):
        with mock.patch.object(main, "make_application",
                               side_effect=RuntimeError("no display")), \
                mock.patch("sys.stderr"):
            self.assertEqual(main.main(self.db_path), 1)
        self.assertIn("RuntimeError: no display  (while opening the window)",
                      self.error_log_text())
        self.assertFalse(os.path.exists(self.db_path))     # nothing was opened

    def test_window_that_cannot_be_built_shows_a_message_and_closes_the_database(self):
        connections = []
        real_open = main.open_database

        def open_database(path):
            connections.append(real_open(path))
            return connections[-1]

        with mock.patch.object(main, "open_database", side_effect=open_database), \
                mock.patch.object(gui_qt, "SchedrynApp", side_effect=KeyError("page")):
            self.assertEqual(main.main(self.db_path), 1)
        title, message = self.startup_message()
        self.assertEqual(title, main.STARTUP_ERROR_TITLE)
        self.assertIn("could not build its window", message)
        self.assertIn("error_log.txt", message)
        with self.assertRaises(sqlite3.ProgrammingError):    # closed
            connections[0].execute("SELECT 1")
        self.assertIn("KeyError: 'page'  (while building the window)", self.error_log_text())
        self.assertEqual(len(self.service_names()), len(database.DEFAULT_SERVICES))

    def test_unexpected_fault_while_preparing_the_database_is_shown(self):
        with mock.patch.object(main.database, "seed_default_services",
                               side_effect=TypeError("bad value")), \
                mock.patch.object(gui_qt, "SchedrynApp") as window_class:
            self.assertEqual(main.main(self.db_path), 1)
        window_class.assert_not_called()
        title, message = self.startup_message()
        self.assertEqual(title, main.STARTUP_ERROR_TITLE)
        self.assertIn("could not prepare its database", message)
        self.assertIn("TypeError: bad value  (while preparing the database)",
                      self.error_log_text())

    def test_error_log_that_cannot_be_written_still_shows_the_message(self):
        with mock.patch.object(main.file_handler, "log_error", side_effect=OSError):
            self.assertEqual(main.main(self.folder), 1)
        self.assertIn("could not be written", self.startup_message()[1])

    def test_database_error_shows_a_message_and_stops(self):
        with mock.patch.object(gui_qt, "SchedrynApp") as window_class:
            self.assertEqual(main.main(self.folder), 1)    # a folder is not a database
        window_class.assert_not_called()
        title, message = self.startup_message()
        self.assertEqual(title, "Database error")
        self.assertIn("could not open its database", message)
        self.assertIn("error_log.txt", message)
        self.assertIn("(while opening the database)", self.error_log_text())

    def test_launcher_starts_main_with_the_project_python(self):
        root = Path(main.__file__).resolve().parents[2]
        launcher = root / "run_schedryn.bat"
        text = launcher.read_text(encoding="ascii")
        self.assertIn('set "PYTHON=%ROOT%.venv\\Scripts\\python.exe"', text)
        self.assertIn('set "APP=%ROOT%Legal_Management_System\\legal_management_system'
                      '\\main.py"', text)
        self.assertIn('"%PYTHON%" "%APP%"', text)
        self.assertTrue((root / "Legal_Management_System" / "legal_management_system"
                         / "main.py").samefile(main.__file__))
        self.assertTrue((root / "requirements.txt").is_file())
        self.assertNotIn("unittest", text)                # starts the program only
        self.assertIn(b"\r\n", launcher.read_bytes())     # Windows line endings

    def test_missing_pyqt6_explains_how_to_install_it(self):
        spec = importlib.util.spec_from_file_location("main_without_pyqt6", main.__file__)
        module = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, {"PyQt6": None, "PyQt6.QtWidgets": None}):
            with self.assertRaises(SystemExit) as caught:
                spec.loader.exec_module(module)
        message = str(caught.exception.code)
        self.assertIn("Schedryn needs PyQt6", message)
        self.assertIn("pip install -r requirements.txt", message)
        self.assertIn("run_schedryn.bat", message)

    def test_a_message_that_cannot_be_shown_is_printed(self):
        self.error.side_effect = RuntimeError("no dialogs")
        with mock.patch("sys.stderr") as stderr:
            self.assertEqual(main.main(self.folder), 1)
        printed = "".join(str(call.args[0]) for call in stderr.write.call_args_list)
        self.assertIn("could not open its database", printed)


class EventLoopTests(QtTestCase):
    """run() with the real Qt event loop (on the offscreen screen)."""

    def setUp(self):
        super().setUp()
        self.connection = main.open_database(self.db_path)
        self.addCleanup(self.connection.close)
        self.app = gui_qt.SchedrynApp(self.connection, clock=lambda: NOW)
        self.addCleanup(dispose, self.app)
        # If something goes wrong, never wait for ever.
        self.safety = QTimer()
        self.safety.setSingleShot(True)
        self.safety.timeout.connect(APPLICATION.quit)
        self.safety.start(10000)
        self.addCleanup(self.safety.stop)

    def test_run_shows_the_window_and_returns_when_it_is_closed(self):
        seen = []

        def exit_now():
            seen.append(self.app.isVisible())
            self.app.exit_button.click()

        QTimer.singleShot(50, exit_now)
        self.app.run()
        self.assertEqual(seen, [True])
        self.assertTrue(self.safety.isActive())          # closed by Exit, not by the safety
        self.assertFalse(self.app.isVisible())
        self.assertFalse(self.app.day_timer.isActive())

    def test_unexpected_error_in_a_timer_is_logged_and_shown_and_the_window_carries_on(self):
        self.patch(gui_qt.traceback, "print_exception")   # keep the test output quiet

        def fault():
            raise RuntimeError("button fault")

        QTimer.singleShot(20, fault)
        QTimer.singleShot(80, self.app.exit_button.click)
        self.app.run()
        self.error.assert_called_once()
        parent, title, message = self.error.call_args.args
        self.assertEqual(title, "Unexpected error")
        self.assertIn("error_log.txt", message)
        log = self.error_log_text()
        self.assertIn("RuntimeError: button fault  (while an unexpected error in a button or "
                      "timer)", log)
        self.assertIn("Traceback (most recent call last):", log)
        self.assertIsNot(sys.excepthook, self.app.report_unexpected_error)   # put back


# ---------------------------------------------------------------------------
# The window
# ---------------------------------------------------------------------------

class AppTestCase(QtTestCase):

    def setUp(self):
        super().setUp()
        self.now = NOW
        self.connection = main.open_database(self.db_path)
        self.addCleanup(self.connection.close)
        self.app = gui_qt.SchedrynApp(self.connection, clock=lambda: self.now)
        self.addCleanup(dispose, self.app)

    def card(self, key):
        return self.app.pages["dashboard"].card_values[key].text()


class WindowTests(AppTestCase):

    def test_window_settings(self):
        self.assertEqual(self.app.windowTitle(), "Schedryn")
        width, height = self.app.window_sizes()
        self.assertEqual((self.app.minimumWidth(), self.app.minimumHeight()),
                         (width[1], height[1]))
        self.assertEqual(self.app.sidebar.width(), gui_qt.SIDEBAR_WIDTH)
        self.assertIn(gui_qt.NAVY, self.app.styleSheet())
        self.assertEqual(self.app.date_label.text(), "Wednesday, 2 December 2026")
        self.assertEqual(self.app.status_label.text(), "Ready.")

    def test_design_colours_and_font(self):
        self.assertEqual((gui_qt.NAVY, gui_qt.NAVY_LIGHT, gui_qt.GOLD, gui_qt.ACCENT,
                          gui_qt.BACKGROUND),
                         ("#14213D", "#22335C", "#C9A227", "#1F4E9C", "#F3F4F8"))
        self.assertEqual(set(gui_qt.STATUS_COLOURS), set(database.APPOINTMENT_STATUSES))
        self.assertIn('font-family: "' + gui_qt.font_family() + '"', self.app.styleSheet())

    def test_every_page_is_built_once(self):
        pages = dict(self.app.pages)
        self.assertEqual(list(pages), ["dashboard", "appointments", "transactions"])
        for name in ["appointments", "transactions", "dashboard", "appointments"]:
            self.app.show_page(name)
        self.assertEqual(self.app.pages, pages)              # same page objects
        self.assertEqual(self.app.page_container.count(), 3)

    def test_gui_runs_no_sql_and_uses_no_tkinter(self):
        for module in (gui_qt, main):
            source = Path(module.__file__).read_text(encoding="utf-8")
            with self.subTest(module.__name__):
                self.assertNotIn("execute", source)
                self.assertNotIn("sqlite3.connect", source)
                self.assertNotIn("import tkinter", source)
                self.assertNotIn("from tkinter", source)
                self.assertNotIn("import gui\n", source)


class WindowSizeTests(AppTestCase):

    def sizes_on(self, width, height):
        screen = mock.Mock()
        screen.availableGeometry.return_value = QRect(0, 0, width, height)
        with mock.patch.object(self.app, "screen", return_value=screen):
            return self.app.window_sizes()

    def test_window_sizes_on_a_large_screen(self):
        self.assertEqual(self.sizes_on(2560, 1400),
                         ((gui_qt.DEFAULT_WIDTH, gui_qt.MIN_WIDTH),
                          (gui_qt.DEFAULT_HEIGHT, gui_qt.MIN_HEIGHT)))

    def test_window_sizes_never_exceed_a_small_screen(self):
        reserve = gui_qt.TITLE_BAR_RESERVE
        self.assertEqual(self.sizes_on(1024, 600),
                         ((1024, 1024), (600 - reserve, 600 - reserve)))

    def test_minimum_size_fits_a_1280_by_720_screen(self):
        # 720 pixels less a 40-pixel taskbar leaves 680 for the window.
        (_, min_width), (_, min_height) = self.sizes_on(1280, 680 + gui_qt.TITLE_BAR_RESERVE)
        self.assertEqual((min_width, min_height), (gui_qt.MIN_WIDTH, gui_qt.MIN_HEIGHT))


class DropdownTests(AppTestCase):
    """Turning the mouse wheel over a drop-down list must never change the
    choice (the wheel goes on to the form, which scrolls)."""

    def setUp(self):
        super().setUp()
        self.app.show_page("appointments")
        page = self.app.pages["appointments"]
        page.open_tab(page.clients)
        self.field = page.clients.form.fields["client_type"]
        self.field.set_text(database.CLIENT_TYPES[0])

    def wheel(self, delta):
        event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, delta),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(self.field, event)
        return event

    def test_wheel_does_not_change_the_choice_and_is_passed_on(self):
        for delta in (-120, 120, -120, -120):
            event = self.wheel(delta)
            self.assertFalse(event.isAccepted())       # goes on to the form around it
        self.assertEqual(self.field.currentText(), database.CLIENT_TYPES[0])

    def test_keyboard_still_changes_the_choice(self):
        QTest.keyClick(self.field, Qt.Key.Key_Down)
        self.assertEqual(self.field.currentText(), database.CLIENT_TYPES[1])

    def test_only_listed_values_can_be_chosen(self):
        self.assertFalse(self.field.isEditable())
        self.field.set_text("Not a client type")
        self.assertEqual(self.field.currentText(), "")


class NavigationTests(AppTestCase):

    def test_starts_on_the_dashboard(self):
        self.assertEqual(self.app.active_page, "dashboard")
        self.assertEqual(self.app.title_label.text(), "Dashboard")
        self.assertIs(self.app.page_container.currentWidget(), self.app.pages["dashboard"])

    def test_sidebar_buttons_switch_pages(self):
        for name, title in (("appointments", "Appointment Management"),
                            ("transactions", "Transaction Management"),
                            ("dashboard", "Dashboard")):
            with self.subTest(name):
                self.app.nav_buttons[name].click()
                self.assertEqual(self.app.active_page, name)
                self.assertEqual(self.app.title_label.text(), title)
                self.assertIs(self.app.page_container.currentWidget(), self.app.pages[name])
                self.assertEqual({n: b.property("active")
                                  for n, b in self.app.nav_buttons.items()},
                                 {n: "true" if n == name else "false"
                                  for n in self.app.nav_buttons})

    def test_opening_a_page_refreshes_it(self):
        page = self.app.pages["transactions"]
        with mock.patch.object(page, "refresh") as refresh:
            self.app.nav_buttons["transactions"].click()
        refresh.assert_called_once()

    def test_header_date_follows_the_clock(self):
        self.now = datetime(2027, 1, 4, 9, 30)
        self.app.show_page("appointments")
        self.assertEqual(self.app.date_label.text(), "Monday, 4 January 2027")


class DashboardTests(AppTestCase):

    def setUp(self):
        super().setUp()
        services = {s["name"]: s["service_id"]
                    for s in service_manager.list_services(self.connection)}
        self.consultation = services["Legal Consultation"]
        self.ana = client_manager.add_client(self.connection, "Ana Cruz", "Individual",
                                             "09171234567")["client_id"]

    def book(self, day, start):
        return appointment_manager.create_appointment(
            self.connection, self.ana, self.consultation, "Land title concern", "",
            day, start, False, BOOKING_TIME)["appointment_id"]

    def test_empty_dashboard(self):
        self.assertEqual([self.card(k) for k in ("today", "pending", "confirmed")],
                         ["0", "0", "0"])
        table = self.app.pages["dashboard"].table
        self.assertEqual(table.rowCount(), 0)
        self.assertEqual(table.note.text(), "No appointments today.")
        self.assertFalse(table.note.isHidden())

    def test_counts_and_todays_schedule(self):
        first = self.book("2026-12-02", "09:00")
        second = self.book("2026-12-02", "13:00")
        cancelled = self.book("2026-12-02", "15:00")
        self.book("2026-12-03", "09:00")                 # another day, still Pending
        appointment_manager.confirm_appointment(self.connection, second)
        appointment_manager.cancel_appointment(self.connection, cancelled)
        self.app.show_page("dashboard")

        self.assertEqual([self.card(k) for k in ("today", "pending", "confirmed")],
                         ["2", "2", "1"])
        table = self.app.pages["dashboard"].table
        self.assertEqual(table.row_ids(), [first, second])       # cancelled left out
        self.assertEqual(table.values(first),
                         ["09:00 – 10:00", "APT-20261201-0001", "Ana Cruz",
                          "Legal Consultation", "Land title concern", "Pending"])
        self.assertEqual(table.row_colour(second), gui_qt.STATUS_COLOURS["Confirmed"])
        self.assertTrue(table.note.isHidden())

    def test_counts_update_when_the_dashboard_is_opened_again(self):
        self.book("2026-12-02", "09:00")
        self.assertEqual(self.card("today"), "0")            # not reopened yet
        self.app.nav_buttons["appointments"].click()
        self.app.nav_buttons["dashboard"].click()
        self.assertEqual((self.card("today"), self.card("pending")), ("1", "1"))

    def test_database_error_while_loading_is_shown(self):
        with mock.patch.object(appointment_manager, "list_appointments",
                               side_effect=sqlite3.OperationalError("disk I/O error")):
            self.app.show_page("dashboard")
        self.error.assert_called_once()
        parent, title, message = self.error.call_args.args
        self.assertEqual(title, gui_qt.DATABASE_ERROR_TITLE)
        self.assertIn("Nothing was saved", message)
        self.assertIn("disk I/O error", message)
        self.assertIn("(while a database action in the window)", self.error_log_text())

    def test_todays_schedule_follows_the_appointment_date_not_the_booking_time(self):
        today = self.book("2026-12-02", "09:00")          # booked yesterday, for today
        appointment_manager.create_appointment(           # booked today, for tomorrow
            self.connection, self.ana, self.consultation, "Land title concern", "",
            "2026-12-03", "09:00", False, NOW)
        self.app.show_page("dashboard")
        self.assertEqual(self.app.pages["dashboard"].table.row_ids(), [today])
        self.assertEqual(self.card("today"), "1")


class ActionTests(AppTestCase):
    """run_action: how the window reports what the managers say."""

    def test_success_returns_the_result_and_updates_the_status_bar(self):
        self.assertEqual(self.app.run_action(lambda a, b: a + b, 2, 3,
                                             success_message="Done."), 5)
        self.assertEqual(self.app.status_label.text(), "Done.")

    def test_rule_broken_shows_a_warning(self):
        def refuse():
            raise ValueError("Name is required.")

        self.assertIsNone(self.app.run_action(refuse, success_message="Saved."))
        self.warned("Name is required.")
        self.assertEqual(self.app.status_label.text(), "Ready.")
        self.assertFalse(os.path.exists(self.error_log))   # a user mistake is not logged

    def test_database_problem_shows_an_error_and_is_logged(self):
        def fail():
            raise sqlite3.OperationalError("database is locked")

        self.assertIsNone(self.app.run_action(fail))
        parent, title, message = self.error.call_args.args
        self.assertEqual(title, gui_qt.DATABASE_ERROR_TITLE)
        self.assertIn("database is locked", message)
        self.assertIn("The details were written to data/error_log.txt.", message)
        self.assertIn("OperationalError: database is locked", self.error_log_text())

    def test_programming_mistakes_are_not_hidden(self):
        with self.assertRaises(KeyError):
            self.app.run_action(lambda: {}["missing"])

    def test_unexpected_error_is_logged_and_shown(self):
        try:
            raise ZeroDivisionError("division by zero")
        except ZeroDivisionError as error:
            with mock.patch("sys.stderr"):
                self.app.report_unexpected_error(type(error), error, error.__traceback__)
        parent, title, message = self.error.call_args.args
        self.assertEqual(title, "Unexpected error")
        self.assertIn("ZeroDivisionError: division by zero  (while an unexpected error in a "
                      "button or timer)", self.error_log_text())

    def test_error_log_problem_still_shows_the_message(self):
        with mock.patch.object(gui_qt.file_handler, "log_error", side_effect=OSError):
            self.app.run_action(lambda: (_ for _ in ()).throw(sqlite3.DatabaseError("bad")))
        self.assertIn("The details could not be written to the error log.",
                      self.error.call_args.args[2])


class BrandingTests(AppTestCase):

    def test_sidebar_shows_the_compact_logo(self):
        logo = self.app.logo
        self.assertEqual(logo.tagline, gui_qt.SHORT_TAGLINE)
        self.assertEqual(logo.wordmark_colour, gui_qt.WHITE)
        self.assertEqual(gui_qt.WORDMARK, "SCHEDRYN")
        self.assertGreater(logo.sizeHint().width(), logo.mark_size)

    def test_symbol_is_a_navy_calendar_with_gold_details(self):
        picture = QPixmap(100, 100)
        picture.fill(QColor(gui_qt.WHITE))
        painter = QPainter(picture)
        gui_qt.draw_logo_mark(painter, 0, 0, 100)
        painter.end()
        image = picture.toImage()
        self.assertEqual(image.pixelColor(20, 85).name().upper(), gui_qt.NAVY)   # calendar
        self.assertEqual(image.pixelColor(50, 60).name().upper(), gui_qt.GOLD)   # pillar
        self.assertEqual(image.pixelColor(30, 12).name().upper(), gui_qt.GOLD)   # binding tab
        self.assertEqual(image.pixelColor(2, 2).name().upper(), gui_qt.WHITE)    # outside

    def test_wordmark_uses_a_serif_font(self):
        self.assertEqual(self.app.logo.wordmark_font.family(), gui_qt.serif_family())
        self.assertTrue(self.app.logo.wordmark_font.bold())

    def test_full_logo_has_the_full_tagline(self):
        full = gui_qt.Logo(compact=False, on_navy=False)
        self.addCleanup(full.deleteLater)
        self.assertEqual(full.tagline, gui_qt.FULL_TAGLINE)
        self.assertEqual(full.wordmark_colour, gui_qt.NAVY)
        self.assertGreater(full.sizeHint().width(), self.app.logo.sizeHint().width())


class DialogTests(AppTestCase):
    """Every message and question must be readable with Windows in light or
    dark mode (the reported problem: invisible text in dark mode)."""

    KINDS = (("information", QMessageBox.Icon.Information),
             ("warning", QMessageBox.Icon.Warning),
             ("error", QMessageBox.Icon.Critical),
             ("question", QMessageBox.Icon.Question))
    MESSAGE = "Client is required. Please select a client before booking the appointment."

    def use_palette(self, palette):
        previous = QPalette(APPLICATION.palette())
        APPLICATION.setPalette(palette)
        self.addCleanup(APPLICATION.setPalette, previous)

    def box(self, parent, kind, icon, message=MESSAGE):
        buttons = (QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                   if kind == "question" else QMessageBox.StandardButton.Ok)
        box = gui_qt.make_message_box(parent, icon, "Title", message, buttons)
        self.addCleanup(box.deleteLater)
        self.addCleanup(box.hide)
        box.show()
        process_events()
        return box

    def drawn_colours(self, box, widget):
        """How often each colour is drawn where the widget is, in the dialog."""
        image = box.grab().toImage()
        corner = widget.mapTo(box, QPoint(0, 0))
        return Counter(image.pixelColor(corner.x() + x, corner.y() + y).name().upper()
                       for x in range(widget.width()) for y in range(widget.height()))

    def assert_readable(self, box):
        message = box.findChild(QLabel, "qt_msgbox_label")
        self.assertEqual(message.text(), self.MESSAGE)
        colours = self.drawn_colours(box, message)
        self.assertEqual(colours.most_common(1)[0][0], gui_qt.WHITE)     # the background
        self.assertIn(gui_qt.TEXT_DARK, colours)                         # the text
        buttons = box.findChildren(QPushButton)
        self.assertTrue(buttons)
        for button in buttons:
            colours = self.drawn_colours(box, button)
            self.assertEqual(colours.most_common(1)[0][0], gui_qt.WHITE, button.text())
            self.assertTrue({gui_qt.TEXT_DARK, gui_qt.ACCENT} & set(colours), button.text())
        for ink in (gui_qt.TEXT_DARK, gui_qt.ACCENT):
            self.assertGreaterEqual(contrast_ratio(ink, gui_qt.WHITE), 7)

    def test_the_dark_mode_used_here_reproduces_the_reported_problem(self):
        # Control: a plain message box under the window's style sheet in dark
        # mode draws the window's dark text on a dark background.
        self.use_palette(dark_mode_palette())
        box = QMessageBox(QMessageBox.Icon.Warning, "Title", self.MESSAGE,
                          QMessageBox.StandardButton.Ok, self.app)
        self.addCleanup(box.deleteLater)
        self.addCleanup(box.hide)
        box.show()
        process_events()
        colours = self.drawn_colours(box, box.findChild(QLabel, "qt_msgbox_label"))
        background = colours.most_common(1)[0][0]
        self.assertLess(contrast_ratio(gui_qt.TEXT_DARK, background), 1.5)   # unreadable

    def test_every_kind_of_dialog_is_readable_in_dark_mode(self):
        self.use_palette(dark_mode_palette())
        for parent in (self.app, None):                  # None: before the window exists
            for kind, icon in self.KINDS:
                with self.subTest(parent=type(parent).__name__, kind=kind):
                    self.assert_readable(self.box(parent, kind, icon))

    def test_every_kind_of_dialog_is_readable_in_light_mode(self):
        self.use_palette(gui_qt.light_palette())
        for parent in (self.app, None):
            for kind, icon in self.KINDS:
                with self.subTest(parent=type(parent).__name__, kind=kind):
                    self.assert_readable(self.box(parent, kind, icon))

    def test_the_four_dialog_functions_use_the_readable_box(self):
        shown = []

        def answer(box):
            shown.append(box)
            return QMessageBox.StandardButton.Yes

        with mock.patch.object(QMessageBox, "exec", answer):
            REAL_DIALOGS["show_info"](self.app, "Appointment booked", "Booked.")
            REAL_DIALOGS["show_warning"](self.app, gui_qt.WARNING_TITLE, "Fee is required.")
            REAL_DIALOGS["show_error"](None, gui_qt.DATABASE_ERROR_TITLE, "Disk full.")
            self.assertTrue(REAL_DIALOGS["ask_yes_no"](self.app, "Record payment", "Record?"))
        self.assertEqual([(box.icon(), box.windowTitle(), box.text()) for box in shown],
                         [(QMessageBox.Icon.Information, "Appointment booked", "Booked."),
                          (QMessageBox.Icon.Warning, gui_qt.WARNING_TITLE, "Fee is required."),
                          (QMessageBox.Icon.Critical, gui_qt.DATABASE_ERROR_TITLE,
                           "Disk full."),
                          (QMessageBox.Icon.Question, "Record payment", "Record?")])
        style = gui_qt.dialog_style_sheet(gui_qt.font_family())
        for box in shown:
            self.assertEqual(box.styleSheet(), style)
            self.assertEqual(box.textFormat(), Qt.TextFormat.PlainText)
        self.assertEqual(shown[3].defaultButton(),
                         shown[3].button(QMessageBox.StandardButton.No))

    def test_a_question_answered_no_returns_false(self):
        with mock.patch.object(QMessageBox, "exec",
                               lambda box: QMessageBox.StandardButton.No):
            self.assertFalse(REAL_DIALOGS["ask_yes_no"](self.app, "Exit Schedryn", "Exit?",
                                                        warning=True))

    def test_text_is_shown_exactly_as_written(self):
        box = gui_qt.make_message_box(self.app, QMessageBox.Icon.Information, "Saved",
                                      "Client <b>Reyes</b> & Sons")
        self.addCleanup(box.deleteLater)
        self.assertEqual(box.text(), "Client <b>Reyes</b> & Sons")
        self.assertEqual(box.textFormat(), Qt.TextFormat.PlainText)

    def test_a_dialog_is_never_blank(self):
        box = gui_qt.make_message_box(None, QMessageBox.Icon.Warning, "Title", "   ")
        self.addCleanup(box.deleteLater)
        self.assertEqual(box.text(), gui_qt.NO_DETAILS_MESSAGE)
        self.app.show_warning("")
        self.assertEqual(self.warned(), gui_qt.NO_DETAILS_WARNING)
        self.warning.reset_mock()
        self.app.run_action(lambda: (_ for _ in ()).throw(ValueError("")))
        self.assertEqual(self.warned(), gui_qt.NO_DETAILS_WARNING)

    def test_the_program_uses_the_light_theme(self):
        application = mock.Mock()
        gui_qt.apply_light_theme(application)
        if hasattr(QApplication.styleHints(), "setColorScheme"):
            application.styleHints().setColorScheme.assert_called_once_with(
                Qt.ColorScheme.Light)
        palette = application.setPalette.call_args.args[0]
        roles = QPalette.ColorRole
        self.assertEqual(palette.color(roles.Window).name().upper(), gui_qt.WHITE)
        self.assertEqual(palette.color(roles.WindowText).name().upper(), gui_qt.TEXT_DARK)
        self.assertEqual(palette.color(roles.Text).name().upper(), gui_qt.TEXT_DARK)
        self.assertEqual(palette.color(roles.Base).name().upper(), gui_qt.WHITE)
        # main.make_application() applies it to the real application.
        self.use_palette(dark_mode_palette())
        main.make_application()
        self.assertEqual(APPLICATION.palette().color(roles.Window).name().upper(), gui_qt.WHITE)
        self.assertEqual(APPLICATION.palette().color(roles.WindowText).name().upper(),
                         gui_qt.TEXT_DARK)

    def test_the_calendar_is_readable_in_dark_mode(self):
        self.use_palette(dark_mode_palette())
        field = self.app.pages["appointments"].appointments.form.fields["date"]
        calendar = field.calendarWidget()
        calendar.resize(330, 220)
        colours = Counter()
        image = calendar.grab().toImage()
        for x in range(image.width()):
            for y in range(image.height()):
                colours[image.pixelColor(x, y).name().upper()] += 1
        self.assertEqual(colours.most_common(1)[0][0], gui_qt.WHITE)     # the days' background
        self.assertIn(gui_qt.TEXT_DARK, colours)                         # the day numbers
        self.assertIn(gui_qt.NAVY, colours)                              # month and year bar

    # --- Button words, destructive actions and the gold edge -------------------------

    def asked_box(self, answer, **options):
        """The question ask_yes_no shows (answered with answer), and its result."""
        shown = []

        def run(box):
            shown.append(box)
            return answer

        with mock.patch.object(QMessageBox, "exec", run):
            result = REAL_DIALOGS["ask_yes_no"](self.app, "Cancel appointment",
                                                self.MESSAGE, **options)
        box = shown[0]
        self.addCleanup(box.deleteLater)
        return box, result

    def test_questions_name_their_answers(self):
        box, result = self.asked_box(QMessageBox.StandardButton.Yes,
                                     yes_text="Save Changes", no_text="Keep Editing")
        self.assertTrue(result)
        yes = box.button(QMessageBox.StandardButton.Yes)
        no = box.button(QMessageBox.StandardButton.No)
        self.assertEqual((yes.text(), no.text()), ("Save Changes", "Keep Editing"))
        self.assertIs(box.defaultButton(), no)                 # the safe answer
        self.assertIsNone(yes.property("destructive"))

    def test_a_destructive_answer_is_marked(self):
        box, result = self.asked_box(QMessageBox.StandardButton.No, warning=True,
                                     yes_text="Cancel Appointment",
                                     no_text="Keep Appointment", destructive=True)
        self.assertFalse(result)
        self.assertEqual(box.icon(), QMessageBox.Icon.Warning)
        self.assertEqual(box.button(QMessageBox.StandardButton.Yes).property("destructive"),
                         "true")
        self.assertIs(box.defaultButton(), box.button(QMessageBox.StandardButton.No))

    def test_a_destructive_answer_is_drawn_in_red_and_the_dialog_has_a_gold_edge(self):
        for palette in (gui_qt.light_palette(), dark_mode_palette()):
            with self.subTest(palette=palette.color(QPalette.ColorRole.Window).name()):
                self.use_palette(palette)
                box, _ = self.asked_box(QMessageBox.StandardButton.No, destructive=True,
                                        yes_text="Discard Changes", no_text="Keep Editing")
                self.addCleanup(box.hide)
                box.show()
                process_events()
                yes = box.button(QMessageBox.StandardButton.Yes)
                no = box.button(QMessageBox.StandardButton.No)
                self.assertIn(gui_qt.DANGER, self.drawn_colours(box, yes))
                self.assertNotIn(gui_qt.DANGER, self.drawn_colours(box, no))
                image = box.grab().toImage()
                top = Counter(image.pixelColor(x, 1).name().upper()
                              for x in range(image.width()))
                self.assertEqual(top.most_common(1)[0][0], gui_qt.GOLD)
                self.assert_readable_message(box)
                box.hide()

    def assert_readable_message(self, box):
        colours = self.drawn_colours(box, box.findChild(QLabel, "qt_msgbox_label"))
        self.assertEqual(colours.most_common(1)[0][0], gui_qt.WHITE)
        self.assertIn(gui_qt.TEXT_DARK, colours)

    def test_confirm_and_discard_questions_go_through_ask_yes_no(self):
        self.ask.return_value = False
        self.assertFalse(gui_qt.confirm(self.app, "Add client", "Add?", "Add Client"))
        self.ask.assert_called_with(self.app, "Add client", "Add?", warning=False,
                                    yes_text="Add Client", no_text="Cancel",
                                    destructive=False)
        self.assertFalse(gui_qt.ask_discard_changes(self.app, "the New Client form"))
        parent, title, message = self.ask.call_args.args
        self.assertEqual(title, "Discard unsaved changes?")
        self.assertIn("the New Client form", message)
        self.assertEqual(self.ask.call_args.kwargs,
                         {"warning": True, "yes_text": "Discard Changes",
                          "no_text": "Keep Editing", "destructive": True})

    def test_searching_and_selecting_show_no_dialogs(self):
        management = self.app.pages["appointments"]
        self.app.show_page("appointments")
        management.appointments.search_entry.setText("Ana")
        management.open_tab(management.clients)
        management.clients.search_entry.setText("zzz")
        self.app.show_page("transactions")
        self.app.show_page("dashboard")
        for dialog in (self.ask, self.info, self.warning, self.error):
            dialog.assert_not_called()


class BlankDateFieldTests(AppTestCase):
    """DateField(blank_until_chosen=True): a calendar date field that starts
    blank and accepts any date from its earliest one (past dates too). No
    form uses it at the moment: the Notarial Register's entry date is now
    recorded automatically. These checks keep the field itself working."""

    def setUp(self):
        super().setUp()
        self.field = gui_qt.DateField(date(1900, 1, 1), self.app.centralWidget(),
                                      blank_until_chosen=True)
        self.field.setGeometry(10, 10, 140, 30)
        self.addCleanup(self.field.deleteLater)

    def test_it_needs_an_earliest_date(self):
        with self.assertRaises(ValueError):
            gui_qt.DateField(blank_until_chosen=True)

    def test_it_starts_blank(self):
        self.assertTrue(self.field.calendarPopup())
        self.assertEqual(self.field.displayFormat(), "yyyy-MM-dd")
        self.assertTrue(self.field.is_blank())
        self.assertEqual(self.field.text(), "")
        self.field.setText("2026-11-30")
        self.assertEqual(self.field.text(), "2026-11-30")
        self.field.setText("")                            # blank again
        self.assertEqual(self.field.text(), "")

    def test_it_shows_a_calendar_icon(self):
        image = self.field.grab().toImage()
        button = range(self.field.width() - gui_qt.DateField.BUTTON_WIDTH, self.field.width())
        colours = {image.pixelColor(x, y).name().upper()
                   for x in button for y in range(self.field.height())}
        self.assertIn(gui_qt.NAVY, colours)
        self.assertIn(gui_qt.GOLD, colours)

    def test_the_calendar_opens_on_this_month_and_a_click_chooses_the_date(self):
        self.app.show()
        self.field.show()
        process_events()
        calendar = self.field.calendarWidget()
        self.assertFalse(calendar.isVisible())
        QTest.mouseClick(self.field, Qt.MouseButton.LeftButton,
                         pos=QPoint(self.field.width() - gui_qt.DateField.BUTTON_WIDTH // 2,
                                    self.field.height() // 2))
        process_events()
        self.assertTrue(calendar.isVisible())
        today = QDate.currentDate()                       # a blank field opens on this month
        self.assertEqual((calendar.yearShown(), calendar.monthShown()),
                         (today.year(), today.month()))
        calendar.setCurrentPage(2026, 11)
        calendar.setSelectedDate(QDate(2026, 11, 30))
        calendar.clicked.emit(QDate(2026, 11, 30))       # the user clicks 30 November
        process_events()
        self.assertFalse(calendar.isVisible())
        self.assertEqual(self.field.text(), "2026-11-30")

    def test_past_days_are_not_greyed_out(self):
        calendar = self.field.calendarWidget()

        def drawn(day):
            calendar.setCurrentPage(day.year(), day.month())
            pixmap = QPixmap(40, 30)
            pixmap.fill(QColor(gui_qt.WHITE))
            painter = QPainter(pixmap)
            calendar.paintCell(painter, QRect(0, 0, 40, 30), day)
            painter.end()
            image = pixmap.toImage()
            return {image.pixelColor(x, y).name().upper() for x in range(40) for y in range(30)}

        for day in (QDate(2019, 5, 20), QDate(2026, 11, 2), QDate(1900, 1, 1)):
            with self.subTest(day.toString("yyyy-MM-dd")):
                self.assertNotIn(gui_qt.TEXT_DISABLED, drawn(day))

    def test_a_date_can_be_typed_into_the_blank_field(self):
        self.app.show()
        self.field.show()
        process_events()
        self.field.setFocus()
        QTest.keyClicks(self.field, "20251114")
        self.assertEqual(self.field.text(), "2025-11-14")

    def test_the_calendar_is_readable_in_dark_mode(self):
        previous = QPalette(APPLICATION.palette())
        self.addCleanup(APPLICATION.setPalette, previous)
        APPLICATION.setPalette(dark_mode_palette())
        calendar = self.field.calendarWidget()
        calendar.resize(330, 220)
        colours = Counter()
        image = calendar.grab().toImage()
        for x in range(image.width()):
            for y in range(image.height()):
                colours[image.pixelColor(x, y).name().upper()] += 1
        self.assertEqual(colours.most_common(1)[0][0], gui_qt.WHITE)     # the days' background
        self.assertIn(gui_qt.TEXT_DARK, colours)                         # the day numbers
        self.assertIn(gui_qt.NAVY, colours)                              # month and year bar


class MatchingChoicesTests(unittest.TestCase):

    def test_blank_search_lists_everything(self):
        self.assertEqual(gui_qt.matching_choices(["a", "b"], "  "), ["a", "b"])

    def test_any_part_matches_ignoring_letter_case(self):
        choices = ["APT-1 · Ana Cruz", "APT-2 · Ben Reyes"]
        self.assertEqual(gui_qt.matching_choices(choices, "cruz"), ["APT-1 · Ana Cruz"])
        self.assertEqual(gui_qt.matching_choices(choices, "apt-"), choices)

    def test_amounts_in_pesos(self):
        self.assertEqual(gui_qt.format_pesos(150050), "₱1,500.50")
        self.assertEqual(gui_qt.amount_text(30000), "300.00")


# ---------------------------------------------------------------------------
# Appointment Management
# ---------------------------------------------------------------------------

class ManagementTabTestCase(AppTestCase):

    def setUp(self):
        super().setUp()
        self.page = self.app.pages["appointments"]
        self.services = {s["name"]: s["service_id"]
                         for s in service_manager.list_services(self.connection)}

    def open_tab(self, tab):
        self.app.show_page("appointments")
        self.page.open_tab(tab)

    def fill(self, tab, **values):
        tab.form.set(values)

    def click_row(self, table, row_id):
        """Select a row as a click does (the selection signal runs)."""
        table.selectRow(table.row_ids().index(row_id))


class AppointmentManagementTabsTests(ManagementTabTestCase):

    def test_tabs(self):
        notebook = self.page.notebook
        self.assertEqual([notebook.tabText(i) for i in range(notebook.count())],
                         ["Appointments", "Clients", "Legal Services", "Notarial Register"])
        self.assertIs(notebook.currentWidget(), self.page.appointments)

    def test_opening_the_page_refreshes_only_the_open_tab(self):
        self.open_tab(self.page.services)
        with mock.patch.object(self.page.services, "refresh") as refresh, \
                mock.patch.object(self.page.clients, "refresh") as clients_refresh:
            self.app.show_page("appointments")
        refresh.assert_called_once()
        clients_refresh.assert_not_called()

    def test_changing_tab_refreshes_the_new_tab(self):
        with mock.patch.object(self.page.notarial, "refresh") as refresh:
            self.page.notebook.setCurrentWidget(self.page.notarial)
        refresh.assert_called_once()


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
        return self.tab.table.column("name")

    def client_count(self):
        return len(client_manager.list_clients(self.connection))

    def new_client(self, **changes):
        values = {"name": "Carla Santos", "client_type": "Individual",
                  "contact": "0917 765 4321", "email": "", "address": ""}
        values.update(changes)
        return values

    def test_blank_required_fields_are_named_and_nothing_is_saved(self):
        cases = {"name": "Name is required. Please fill in the Name field.",
                 "client_type": "Client type is required. Please choose one from the "
                                "Client type list.",
                 "contact": "Contact is required. Please enter a mobile or landline number "
                            "(for example 0917 123 4567 or (02) 8123 4567)."}
        for key, message in cases.items():
            with self.subTest(key):
                self.warning.reset_mock()
                self.fill(self.tab, **self.new_client(**{key: "  " if key != "client_type"
                                                          else ""}))
                self.tab.add_button.click()
                self.assertEqual(self.warned(), message)
        self.assertEqual(self.client_count(), 2)
        # The same check when saving changes to a client.
        self.click_row(self.tab.table, self.ana)
        self.tab.form.set_value("contact", "")
        self.warning.reset_mock()
        self.tab.save_button.click()
        self.warned("Contact is required.")
        self.assertEqual(client_manager.get_client(self.connection, self.ana)["contact"],
                         "09171234567")

    def test_list_loads_from_the_database(self):
        self.assertEqual(self.names(), ["Ana Cruz", "Ben Reyes"])
        self.assertEqual(self.tab.table.values(self.ana),
                         ["Ana Cruz", "Individual", "09171234567", "ana@example.com"])

    def test_client_type_list_comes_from_the_database_module(self):
        self.assertEqual(self.tab.form.fields["client_type"].values(),
                         list(database.CLIENT_TYPES))

    def test_search_by_name(self):
        self.tab.search_entry.setText("ben")
        QTest.keyClick(self.tab.search_entry, Qt.Key.Key_Return)
        self.assertEqual(self.names(), ["Ben Reyes"])
        self.tab.search_entry.setText("nobody")
        self.tab.search()
        self.assertEqual(self.names(), [])
        self.assertEqual(self.tab.table.note.text(), "No client name matches your search.")
        self.tab.show_all()
        self.assertEqual(self.names(), ["Ana Cruz", "Ben Reyes"])

    def test_add_client(self):
        self.fill(self.tab, **self.new_client(name="  Carla Santos "))
        self.tab.add_button.click()
        self.assertEqual(self.client_count(), 3)
        self.assertIn("Carla Santos", self.names())
        self.assertEqual(self.app.status_label.text(), "Client Carla Santos added.")
        # Saved at once (an ordinary Add asks nothing), then one short message.
        self.ask.assert_not_called()
        self.succeeded("Client added successfully.")
        # The form is cleared for the next client; the new one is not selected.
        self.assertEqual(self.tab.form.get(), {key: "" for key in self.tab.form.get()})
        self.assertEqual(self.tab.form.title_label.text(), "New Client")
        self.assertIsNone(self.tab.selected_id)
        self.assertIsNone(self.tab.table.selected_id())
        self.assertFalse(self.tab.form.is_dirty())

    def test_new_client_is_listed_even_during_a_search(self):
        self.tab.search_entry.setText("ben")
        self.tab.search()
        self.fill(self.tab, **self.new_client())
        self.tab.add_button.click()
        self.assertEqual(self.tab.search_entry.text(), "")
        self.assertIn("Carla Santos", self.names())

    def test_selecting_a_row_loads_the_client_for_editing(self):
        self.click_row(self.tab.table, self.ana)
        self.assertEqual(self.tab.selected_id, self.ana)
        self.assertEqual(self.tab.form.get(),
                         {"name": "Ana Cruz", "client_type": "Individual",
                          "contact": "09171234567", "email": "ana@example.com",
                          "address": "Quezon City"})
        self.assertEqual(self.tab.form.title_label.text(), "Edit Client")

    def test_update_client(self):
        self.click_row(self.tab.table, self.ana)
        self.tab.form.set_value("contact", "0917 000 1111")
        self.tab.save_button.click()
        self.assertEqual(client_manager.get_client(self.connection, self.ana)["contact"],
                         "09170001111")                    # cleaned by the manager
        self.assertEqual(self.client_count(), 2)
        self.assertEqual(self.app.status_label.text(), "Client Ana Cruz updated.")

    def test_invalid_new_client_shows_a_warning_and_saves_nothing(self):
        values = self.new_client(name="", contact="12")
        self.fill(self.tab, **values)
        self.tab.add_button.click()
        self.warned()
        self.assertEqual(self.client_count(), 2)
        self.assertEqual(self.tab.form.get(), values)       # kept as typed

    def test_invalid_change_keeps_the_client_unchanged(self):
        self.click_row(self.tab.table, self.ana)
        self.tab.form.set_value("contact", "0917")
        self.tab.save_button.click()
        self.warned()
        self.assertEqual(client_manager.get_client(self.connection, self.ana)["contact"],
                         "09171234567")
        self.assertEqual(self.tab.form.value("contact"), "0917")   # kept as typed
        self.assertEqual(self.tab.selected_id, self.ana)       # still editing

    def test_buttons_follow_add_and_edit_mode(self):
        self.assertTrue(self.tab.add_button.isEnabled())
        self.assertFalse(self.tab.save_button.isEnabled())
        self.assertEqual(self.tab.clear_button.text(), "Clear")
        self.click_row(self.tab.table, self.ana)
        self.assertFalse(self.tab.add_button.isEnabled())
        self.assertTrue(self.tab.save_button.isEnabled())
        self.assertEqual(self.tab.clear_button.text(), "Cancel Edit")
        self.tab.clear_button.click()
        self.assertTrue(self.tab.add_button.isEnabled())
        self.assertEqual(self.tab.form.get()["name"], "")
        self.assertEqual(self.tab.form.title_label.text(), "New Client")
        self.assertEqual(self.tab.table.selected_id(), None)

    def test_a_client_being_edited_cannot_be_added_again(self):
        self.click_row(self.tab.table, self.ana)
        self.tab.add_button.click()                       # greyed out: nothing happens
        self.tab.add()                                    # and the tab refuses it too
        self.warned("A client is open for editing")
        self.assertEqual(self.client_count(), 2)

    def test_appointment_history_of_the_selected_client(self):
        self.assertEqual(self.tab.history_table.note.text(),
                         "Select a client to see their appointments.")
        appointment = appointment_manager.create_appointment(
            self.connection, self.ana, self.services["Legal Consultation"],
            "Land title concern", "", "2026-12-03", "09:00", False, BOOKING_TIME)
        self.tab.refresh()
        self.click_row(self.tab.table, self.ana)
        self.assertEqual(self.tab.history_title.text(), "Appointment History — Ana Cruz")
        self.assertEqual(self.tab.history_table.values(appointment["appointment_id"]),
                         ["2026-12-03", "09:00 – 10:00", "APT-20261201-0001", "Pending",
                          "Legal Consultation", "Land title concern"])
        self.click_row(self.tab.table, self.ben)
        self.assertEqual(self.tab.history_table.rowCount(), 0)
        self.assertEqual(self.tab.history_table.note.text(),
                         "No appointments for this client yet.")

    def test_buttons_after_saving(self):
        def editing():
            return (not self.tab.add_button.isEnabled() and self.tab.save_button.isEnabled()
                    and self.tab.clear_button.text() == "Cancel Edit")

        self.fill(self.tab, **self.new_client())
        self.tab.add_button.click()                       # back to an empty New form
        self.assertFalse(editing())
        added = client_manager.list_clients(self.connection, "Carla")[0]["client_id"]
        self.click_row(self.tab.table, added)             # one click opens it for editing
        self.assertTrue(editing())
        self.tab.form.set_value("address", "Pasig City")
        self.tab.save_button.click()
        self.assertTrue(editing())
        self.tab.clear_button.click()
        self.assertFalse(editing())
        self.assertTrue(self.tab.add_button.isEnabled())

    def test_history_status_sits_beside_the_reference(self):
        appointment = appointment_manager.create_appointment(
            self.connection, self.ana, self.services["Legal Consultation"],
            "Land title concern", "", "2026-12-02", "09:00", False, BOOKING_TIME)
        self.click_row(self.tab.table, self.ana)
        history = self.tab.history_table
        self.assertEqual(history.keys[2:4], ["reference", "status"])
        self.assertEqual(history.values(appointment["appointment_id"])[2:4],
                         [appointment["appointment_reference"], "Pending"])

    def test_database_problem_while_saving_is_shown(self):
        self.fill(self.tab, **self.new_client())
        with mock.patch.object(client_manager, "add_client",
                               side_effect=sqlite3.OperationalError("database is locked")):
            self.tab.add_button.click()
        self.assertEqual(self.error.call_args.args[1], gui_qt.DATABASE_ERROR_TITLE)
        self.assertEqual(self.tab.form.get()["name"], "Carla Santos")

    # --- New and Edit modes: confirmations, success, unsaved changes ----------------

    def kwargs(self):
        return self.ask.call_args.kwargs

    def test_adding_asks_no_question(self):
        self.ask.return_value = False                 # would stop it, if anything asked
        self.fill(self.tab, **self.new_client())
        self.tab.add_button.click()
        self.ask.assert_not_called()
        self.assertEqual(self.client_count(), 3)
        self.succeeded("Client added successfully.")
        self.warning.assert_not_called()

    def test_a_refused_client_shows_no_success_and_keeps_the_form(self):
        self.fill(self.tab, **self.new_client(name="Ana Cruz", contact="12345"))
        self.tab.add_button.click()
        self.warned()
        self.info.assert_not_called()
        self.ask.assert_not_called()
        self.assertEqual(self.tab.form.get(), self.new_client(name="Ana Cruz",
                                                              contact="12345"))
        self.assertEqual(self.client_count(), 2)

    def test_a_database_problem_while_adding_shows_no_success(self):
        self.fill(self.tab, **self.new_client())
        with mock.patch.object(client_manager, "add_client",
                               side_effect=sqlite3.OperationalError("disk I/O error")):
            self.tab.add_button.click()
        self.error.assert_called_once()
        self.info.assert_not_called()
        self.assertEqual(self.tab.form.get(), self.new_client())       # kept
        self.assertEqual(self.client_count(), 2)

    def test_invalid_details_are_refused_before_asking(self):
        self.fill(self.tab, **self.new_client(contact="12345"))
        self.tab.add_button.click()
        self.warned("Contact number must be")
        self.ask.assert_not_called()
        self.assertEqual(self.client_count(), 2)
        self.assertEqual(self.tab.form.get(), self.new_client(contact="12345"))

    def test_one_click_opens_a_client_in_edit_mode(self):
        self.click_row(self.tab.table, self.ana)
        self.assertEqual(self.tab.form.title_label.text(), "Edit Client")
        self.assertEqual(self.tab.form.value("name"), "Ana Cruz")
        self.assertFalse(self.tab.add_button.isEnabled())
        self.assertTrue(self.tab.save_button.isEnabled())
        self.assertEqual(self.tab.clear_button.text(), "Cancel Edit")
        self.assertFalse(self.tab.form.is_dirty())
        self.ask.assert_not_called()

    def test_saving_changes_asks_first_and_keeps_the_client_selected(self):
        self.click_row(self.tab.table, self.ana)
        self.tab.form.set_value("address", "Pasig City")
        self.tab.save_button.click()
        # Only the short question: no name, changed fields or details.
        self.ask.assert_called_once_with(
            self.app, "Save Changes", "Are you sure you want to save the changes?",
            warning=False, yes_text="Save Changes", no_text="Keep Editing",
            destructive=False)
        self.assertEqual(client_manager.get_client(self.connection, self.ana)["address"],
                         "Pasig City")
        self.succeeded("Client updated successfully.")
        self.assertEqual(self.tab.selected_id, self.ana)
        self.assertEqual(self.tab.table.selected_id(), self.ana)
        self.assertFalse(self.tab.form.is_dirty())

    def test_keep_editing_saves_nothing_and_stays_in_edit_mode(self):
        self.click_row(self.tab.table, self.ana)
        self.tab.form.set_value("address", "Pasig City")
        self.ask.return_value = False
        self.tab.save_button.click()
        self.assertEqual(client_manager.get_client(self.connection, self.ana)["address"],
                         "Quezon City")
        self.assertEqual(self.tab.form.value("address"), "Pasig City")
        self.assertEqual(self.tab.selected_id, self.ana)
        self.assertTrue(self.tab.form.is_dirty())
        self.info.assert_not_called()

    def test_saving_without_changes_asks_nothing(self):
        self.click_row(self.tab.table, self.ana)
        self.tab.save_button.click()
        self.ask.assert_not_called()
        self.assertEqual(self.info.call_args.args[1], "No changes to save")

    def test_cancel_edit_without_changes_asks_nothing(self):
        self.click_row(self.tab.table, self.ana)
        self.tab.clear_button.click()
        self.ask.assert_not_called()
        self.assertEqual(self.tab.form.title_label.text(), "New Client")
        self.assertIsNone(self.tab.table.selected_id())

    def test_cancel_edit_with_changes_asks_to_discard_them(self):
        self.click_row(self.tab.table, self.ana)
        self.tab.form.set_value("name", "Ana C. Cruz")
        self.ask.return_value = False                     # Keep Editing
        self.tab.clear_button.click()
        self.assertEqual((self.kwargs()["yes_text"], self.kwargs()["no_text"]),
                         ("Discard Changes", "Keep Editing"))
        self.assertIn("the client form (editing Ana Cruz)", self.ask.call_args.args[2])
        self.assertEqual(self.tab.form.value("name"), "Ana C. Cruz")
        self.assertEqual(self.tab.selected_id, self.ana)
        self.ask.return_value = True                      # Discard Changes
        self.tab.clear_button.click()
        self.assertEqual(self.tab.form.title_label.text(), "New Client")
        self.assertEqual(self.tab.form.value("name"), "")
        self.assertEqual(client_manager.get_client(self.connection, self.ana)["name"],
                         "Ana Cruz")

    def test_clearing_a_typed_new_client_asks_first(self):
        self.fill(self.tab, **self.new_client())
        self.ask.return_value = False
        self.tab.clear_button.click()
        self.assertIn("the New Client form", self.ask.call_args.args[2])
        self.assertEqual(self.tab.form.get(), self.new_client())
        self.ask.return_value = True
        self.tab.clear_button.click()
        self.assertEqual(self.tab.form.value("name"), "")
        self.assertEqual(self.client_count(), 2)

    def test_choosing_another_client_with_unsaved_changes_asks_first(self):
        self.click_row(self.tab.table, self.ana)
        self.tab.form.set_value("address", "Pasig City")
        self.ask.return_value = False                     # Keep Editing
        self.click_row(self.tab.table, self.ben)
        self.assertEqual(self.tab.selected_id, self.ana)
        self.assertEqual(self.tab.table.selected_id(), self.ana)
        self.assertEqual(self.tab.form.value("address"), "Pasig City")
        self.ask.return_value = True                      # Discard Changes
        self.click_row(self.tab.table, self.ben)
        self.assertEqual(self.tab.selected_id, self.ben)
        self.assertEqual(self.tab.form.value("name"), "Ben Reyes")
        self.assertEqual(client_manager.get_client(self.connection, self.ana)["address"],
                         "Quezon City")

    def test_choosing_another_client_without_changes_asks_nothing(self):
        self.click_row(self.tab.table, self.ana)
        self.click_row(self.tab.table, self.ben)
        self.ask.assert_not_called()
        self.assertEqual(self.tab.form.value("name"), "Ben Reyes")

    def test_added_on_is_recorded_shown_and_kept_when_editing(self):
        self.app.clock = lambda: datetime(2026, 12, 2, 14, 5, 9)
        self.fill(self.tab, **self.new_client())
        self.tab.add_button.click()
        carla = client_manager.list_clients(self.connection, "Carla")[0]
        self.assertEqual(carla["created_at"], "2026-12-02 14:05:09")
        self.assertTrue(self.tab.form.values["created"].isHidden())    # New mode: none
        self.app.clock = lambda: datetime(2026, 12, 9, 10, 0)
        self.click_row(self.tab.table, carla["client_id"])
        self.assertFalse(self.tab.form.values["created"].isHidden())
        self.assertEqual(self.tab.form.values["created"].text(), "2026-12-02 14:05")
        self.tab.form.set_value("address", "Pasig City")
        self.tab.save_button.click()
        self.assertEqual(client_manager.get_client(self.connection, carla["client_id"])
                         ["created_at"], "2026-12-02 14:05:09")        # never changed

    def test_an_older_client_without_a_creation_time_says_so(self):
        with database.write_transaction(self.connection):
            old = self.connection.execute(
                "INSERT INTO clients (name, client_type, contact) "
                "VALUES ('Old Client', 'Individual', '09170000001')").lastrowid
        self.tab.refresh()
        self.click_row(self.tab.table, old)
        self.assertEqual(self.tab.form.values["created"].text(), gui_qt.NOT_RECORDED_TIME)
        self.tab.form.set_value("address", "Davao City")
        self.tab.save_button.click()
        self.assertIsNone(client_manager.get_client(self.connection, old)["created_at"])


    def test_saving_changes_checks_the_details_before_asking(self):
        self.click_row(self.tab.table, self.ana)
        self.tab.form.set_value("contact", "12345")
        self.tab.save_button.click()
        self.warned("Contact number")
        self.ask.assert_not_called()
        self.info.assert_not_called()
        self.assertEqual(client_manager.get_client(self.connection, self.ana)["contact"],
                         "09171234567")
        self.assertEqual(self.tab.form.value("contact"), "12345")     # kept
        self.assertEqual(self.tab.selected_id, self.ana)              # still editing

    def test_no_changes_message_is_short(self):
        self.click_row(self.tab.table, self.ana)
        self.tab.save_button.click()
        self.assertEqual(self.info.call_args.args[1:],
                         ("No changes to save", "There are no changes to save."))


class ServicesTabTests(ManagementTabTestCase):

    def setUp(self):
        super().setUp()
        self.tab = self.page.services
        self.consultation = self.services["Legal Consultation"]
        self.open_tab(self.tab)

    def service_count(self):
        return len(service_manager.list_services(self.connection))

    def test_list_includes_active_and_inactive_services(self):
        service_manager.deactivate_service(self.connection, self.consultation)
        self.tab.refresh()
        self.assertEqual(len(self.tab.table.row_ids()), len(database.DEFAULT_SERVICES))
        self.assertEqual(self.tab.table.values(self.consultation),
                         ["Legal Consultation", "Inactive", "Consultation", "₱1,500.00",
                          "60 min"])
        self.assertEqual(self.tab.table.row_colour(self.consultation),
                         gui_qt.SERVICE_STATUS_COLOURS["Inactive"])

    def test_category_list_comes_from_the_database_module(self):
        self.assertEqual(self.tab.form.fields["category"].values(),
                         list(database.SERVICE_CATEGORIES))

    def test_add_service(self):
        self.fill(self.tab, name="Last Will and Testament", category="Document Preparation",
                  fee="2,500.50", duration="45")
        self.tab.add_button.click()
        self.assertEqual(self.service_count(), len(database.DEFAULT_SERVICES) + 1)
        added = [s for s in service_manager.list_services(self.connection)
                 if s["name"] == "Last Will and Testament"][0]
        self.assertEqual((added["price_centavos"], added["duration_min"]), (250050, 45))
        self.assertEqual(self.app.status_label.text(),
                         "Legal service Last Will and Testament added.")

    def test_selecting_a_row_loads_the_service_for_editing(self):
        self.click_row(self.tab.table, self.consultation)
        self.assertEqual(self.tab.form.get(),
                         {"name": "Legal Consultation", "category": "Consultation",
                          "fee": "1,500.00", "duration": "60"})
        self.assertEqual(self.tab.form.title_label.text(), "Edit Legal Service")

    def test_update_service(self):
        self.click_row(self.tab.table, self.consultation)
        self.tab.form.set_value("fee", "1800")
        self.tab.save_button.click()
        self.assertEqual(service_manager.get_service(self.connection, self.consultation)
                         ["price_centavos"], 180000)
        self.assertEqual(self.tab.table.cell(self.consultation, "fee"), "₱1,800.00")

    def test_add_is_disabled_while_a_service_is_being_edited(self):
        self.assertTrue(self.tab.add_button.isEnabled())
        self.assertFalse(self.tab.save_button.isEnabled())
        self.assertEqual(self.tab.clear_button.text(), "Clear")
        self.click_row(self.tab.table, self.consultation)
        self.assertFalse(self.tab.add_button.isEnabled())
        self.assertTrue(self.tab.save_button.isEnabled())
        self.assertEqual(self.tab.clear_button.text(), "Cancel Edit")

        self.tab.add_button.click()                       # greyed out: nothing happens
        self.tab.add()                                    # and the tab refuses it too
        self.warned("A legal service is open for editing")
        self.assertEqual(self.service_count(), len(database.DEFAULT_SERVICES))

    def test_cancel_edit_discards_the_changes_and_starts_a_new_service(self):
        self.click_row(self.tab.table, self.consultation)
        self.tab.form.set_value("fee", "9999")
        self.tab.clear_button.click()                     # Cancel Edit
        self.assertIsNone(self.tab.selected_id)
        self.assertEqual(self.tab.form.get(),
                         {"name": "", "category": "", "fee": "", "duration": ""})
        self.assertEqual(self.tab.form.title_label.text(), "New Legal Service")
        self.assertTrue(self.tab.add_button.isEnabled())
        self.assertEqual(self.tab.clear_button.text(), "Clear")
        self.assertEqual(service_manager.get_service(self.connection, self.consultation)
                         ["price_centavos"], 150000)        # nothing was saved

    def test_saving_keeps_edit_mode(self):
        self.click_row(self.tab.table, self.consultation)
        self.tab.form.set_value("duration", "90")
        self.tab.save_button.click()
        self.assertEqual(self.tab.selected_id, self.consultation)
        self.assertFalse(self.tab.add_button.isEnabled())
        self.assertEqual(self.tab.table.selected_id(), self.consultation)

    def test_deactivate_and_activate_refresh_the_table(self):
        self.assertFalse(self.tab.activate_button.isEnabled())
        self.assertFalse(self.tab.deactivate_button.isEnabled())
        self.click_row(self.tab.table, self.consultation)
        self.assertTrue(self.tab.deactivate_button.isEnabled())
        self.tab.deactivate_button.click()
        self.assertEqual(self.tab.table.cell(self.consultation, "status"), "Inactive")
        self.assertEqual(self.app.status_label.text(),
                         "Legal service Legal Consultation is now inactive.")
        self.assertTrue(self.tab.activate_button.isEnabled())
        self.tab.activate_button.click()
        self.assertEqual(self.tab.table.cell(self.consultation, "status"), "Active")

    def test_blank_required_fields_are_named(self):
        values = {"name": "Free Advice", "category": "Consultation", "fee": "1500",
                  "duration": "60"}
        cases = {"name": "Name is required.", "category": "Category is required.",
                 "fee": "Fee is required. Please enter the fee in pesos",
                 "duration": "Duration is required. Please choose a duration from the "
                             "list, or choose Custom and enter the number of minutes."}
        for key, text in cases.items():
            with self.subTest(key):
                self.warning.reset_mock()
                self.fill(self.tab, **{**values, key: ""})
                self.tab.add_button.click()
                self.warned(text)
                self.assertEqual(self.tab.form.get(), {**values, key: ""})   # kept
        self.assertEqual(self.service_count(), len(database.DEFAULT_SERVICES))

    def test_invalid_new_service_shows_a_warning_and_saves_nothing(self):
        values = {"name": "Free Advice", "category": "Consultation", "fee": "-5",
                  "duration": "60"}
        self.fill(self.tab, **values)
        self.tab.add_button.click()
        self.warned()
        self.assertEqual(self.service_count(), len(database.DEFAULT_SERVICES))
        self.assertEqual(self.tab.form.get(), values)

    def test_status_sits_beside_the_service_name(self):
        court = self.services["Court Appearance"]
        self.assertEqual(self.tab.table.keys[:2], ["name", "status"])
        self.assertEqual(self.tab.table.values(court)[:2], ["Court Appearance", "Active"])

    def test_invalid_change_keeps_the_service_unchanged(self):
        review = self.services["Contract Review"]
        self.click_row(self.tab.table, review)
        before = service_manager.get_service(self.connection, review)
        cases = {"negative fee": {"fee": "-5"},
                 "taken name": {"fee": "3000", "name": "Court Appearance"}}
        for label, changes in cases.items():
            with self.subTest(label):
                self.warning.reset_mock()
                self.fill(self.tab, **changes)
                self.tab.save_button.click()
                self.warned()
                for key, value in changes.items():
                    self.assertEqual(self.tab.form.value(key), value)   # kept as typed
        self.assertEqual(service_manager.get_service(self.connection, review), before)
        self.assertEqual(self.tab.selected_id, review)        # still editing

    def test_customised_services_survive_a_restart(self):
        self.click_row(self.tab.table, self.consultation)
        self.tab.form.set_value("fee", "2000")
        self.tab.save_button.click()
        self.tab.deactivate_button.click()

        connection = main.open_database(self.db_path)          # the program starts again
        self.addCleanup(connection.close)
        window = gui_qt.SchedrynApp(connection, clock=lambda: NOW)
        self.addCleanup(dispose, window)
        page = window.pages["appointments"]
        window.show_page("appointments")
        page.open_tab(page.services)
        self.assertEqual(page.services.table.values(self.consultation),
                         ["Legal Consultation", "Inactive", "Consultation", "₱2,000.00",
                          "60 min"])
        self.assertEqual(len(page.services.table.row_ids()), len(database.DEFAULT_SERVICES))

    # --- Duration presets, confirmations and unsaved changes -------------------------

    def duration(self):
        return self.tab.form.fields["duration"]

    def new_service(self, **changes):
        return {"name": "Last Will and Testament", "category": "Document Preparation",
                "fee": "2500", "duration": "45", **changes}

    def test_duration_offers_the_usual_minutes_and_custom(self):
        field = self.duration()
        self.assertEqual(field.choice.values(),
                         ["15 minutes", "30 minutes", "45 minutes", "60 minutes",
                          "90 minutes", "120 minutes", "Custom"])
        self.assertIsInstance(field.minutes, QSpinBox)
        self.assertTrue(field.minutes.isHidden())          # only for Custom
        field.choice.set_text("Custom")
        self.assertFalse(field.minutes.isHidden())
        self.assertEqual(field.text(), "")                 # no minutes typed yet
        field.minutes.setValue(75)
        self.assertEqual(field.text(), "75")
        field.choice.set_text("30 minutes")
        self.assertTrue(field.minutes.isHidden())
        self.assertEqual(field.text(), "30")

    def test_the_minutes_box_takes_whole_positive_numbers_only(self):
        box = self.duration().minutes
        box.setValue(-5)
        self.assertEqual(box.value(), 0)                   # below 1: nothing entered
        self.assertEqual(box.minimum(), 0)

    def test_a_custom_duration_is_saved(self):
        self.fill(self.tab, **self.new_service(duration=""))
        self.duration().choice.set_text("Custom")
        self.duration().minutes.setValue(75)
        self.tab.add_button.click()
        added = [s for s in service_manager.list_services(self.connection)
                 if s["name"] == "Last Will and Testament"][0]
        self.assertEqual(added["duration_min"], 75)
        self.assertEqual(self.tab.table.cell(added["service_id"], "duration"), "75 min")

    def test_custom_without_minutes_is_named(self):
        self.fill(self.tab, **self.new_service(duration=""))
        self.duration().choice.set_text("Custom")
        self.tab.add_button.click()
        self.warned("You chose Custom for the duration. Please enter the duration in "
                    "whole minutes")
        self.ask.assert_not_called()
        self.assertEqual(self.service_count(), len(database.DEFAULT_SERVICES))

    def test_editing_keeps_a_duration_that_is_not_on_the_list(self):
        service_manager.update_service(self.connection, self.consultation,
                                       "Legal Consultation", "Consultation", "1500", "75")
        self.tab.refresh()
        self.click_row(self.tab.table, self.consultation)
        self.assertEqual(self.duration().choice.currentText(), "Custom")
        self.assertEqual(self.duration().minutes.value(), 75)
        self.assertFalse(self.tab.form.is_dirty())
        self.tab.form.set_value("fee", "1600")
        self.tab.save_button.click()
        saved = service_manager.get_service(self.connection, self.consultation)
        self.assertEqual((saved["price_centavos"], saved["duration_min"]), (160000, 75))

    def test_a_usual_duration_is_shown_on_the_list(self):
        self.click_row(self.tab.table, self.consultation)       # 60 minutes
        self.assertEqual(self.duration().choice.currentText(), "60 minutes")
        self.assertTrue(self.duration().minutes.isHidden())

    def test_adding_saves_at_once_then_clears_the_form(self):
        self.app.clock = lambda: datetime(2026, 12, 2, 9, 15, 30)
        self.fill(self.tab, **self.new_service())
        self.tab.add_button.click()
        self.ask.assert_not_called()                        # an ordinary Add
        added = [s for s in service_manager.list_services(self.connection)
                 if s["name"] == "Last Will and Testament"][0]
        self.assertEqual(added["created_at"], "2026-12-02 09:15:30")
        self.succeeded("Legal service added successfully.")
        self.assertEqual(self.tab.form.get(),
                         {"name": "", "category": "", "fee": "", "duration": ""})
        self.assertEqual(self.tab.form.title_label.text(), "New Legal Service")
        self.assertIsNone(self.tab.selected_id)
        self.assertIsNone(self.tab.table.selected_id())     # not selected automatically

    def test_a_refused_service_shows_no_success_and_keeps_the_form(self):
        self.fill(self.tab, **self.new_service(name="Legal Consultation"))   # taken
        self.tab.add_button.click()
        self.warned()
        self.ask.assert_not_called()
        self.info.assert_not_called()
        self.assertEqual(self.service_count(), len(database.DEFAULT_SERVICES))
        self.assertEqual(self.tab.form.get(), self.new_service(name="Legal Consultation"))

    def test_saving_changes_still_asks_and_says_so_briefly(self):
        self.click_row(self.tab.table, self.consultation)
        self.tab.form.set_value("fee", "1800")
        self.tab.save_button.click()
        self.ask.assert_called_once()
        self.assertEqual(self.ask.call_args.kwargs["yes_text"], "Save Changes")
        self.succeeded("Legal service updated successfully.")

    def test_saving_changes_asks_with_what_changed(self):
        self.click_row(self.tab.table, self.consultation)
        self.tab.form.set_value("duration", "90")
        self.ask.return_value = False                      # Keep Editing
        self.tab.save_button.click()
        self.assertEqual(self.ask.call_args.args[1:],
                         ("Save Changes", "Are you sure you want to save the changes?"))
        self.info.assert_not_called()
        self.assertEqual(service_manager.get_service(self.connection, self.consultation)
                         ["duration_min"], 60)
        self.assertEqual(self.tab.selected_id, self.consultation)
        self.assertEqual(self.tab.form.value("duration"), "90")

    def test_deactivating_and_activating_ask_first(self):
        before = service_manager.get_service(self.connection, self.consultation)
        self.click_row(self.tab.table, self.consultation)
        self.ask.return_value = False
        self.tab.deactivate_button.click()
        parent, title, message = self.ask.call_args.args
        self.assertEqual(title, "Deactivate legal service")
        self.assertEqual(self.ask.call_args.kwargs["yes_text"], "Deactivate")
        self.assertTrue(self.ask.call_args.kwargs["warning"])
        self.assertEqual(service_manager.get_service(self.connection, self.consultation)
                         ["status"], "Active")
        self.info.assert_not_called()

        self.ask.return_value = True
        self.tab.deactivate_button.click()
        self.assertEqual(self.last_success(), "Legal service deactivated successfully.")
        self.tab.activate_button.click()
        self.assertEqual(self.ask.call_args.args[1], "Activate legal service")
        self.assertEqual(self.last_success(), "Legal service activated successfully.")
        after = service_manager.get_service(self.connection, self.consultation)
        self.assertEqual(after["status"], "Active")
        self.assertEqual(after["created_at"], before["created_at"])   # never changed

    def test_a_status_change_that_does_not_apply_is_refused_before_asking(self):
        self.click_row(self.tab.table, self.consultation)
        self.tab.change_status(activate=True)              # already Active
        self.warned()
        self.ask.assert_not_called()
        self.info.assert_not_called()

    def test_choosing_another_service_with_unsaved_changes_asks_first(self):
        court = self.services["Court Appearance"]
        self.click_row(self.tab.table, self.consultation)
        self.tab.form.set_value("fee", "9999")
        self.ask.return_value = False                      # Keep Editing
        self.click_row(self.tab.table, court)
        self.assertEqual(self.ask.call_args.kwargs["yes_text"], "Discard Changes")
        self.assertEqual(self.tab.selected_id, self.consultation)
        self.assertEqual(self.tab.form.value("fee"), "9999")
        self.ask.return_value = True
        self.click_row(self.tab.table, court)
        self.assertEqual(self.tab.selected_id, court)

    def test_changing_only_the_duration_counts_as_a_change(self):
        self.click_row(self.tab.table, self.consultation)
        self.duration().choice.set_text("Custom")
        self.duration().minutes.setValue(70)
        self.assertTrue(self.tab.form.is_dirty())
        self.assertEqual(self.tab.form.changed_captions(), ["Duration"])

    def test_cancel_edit_without_changes_asks_nothing(self):
        self.click_row(self.tab.table, self.consultation)
        self.tab.clear_button.click()
        self.ask.assert_not_called()
        self.assertIsNone(self.tab.selected_id)


    def test_the_edit_question_is_the_same_short_one(self):
        self.click_row(self.tab.table, self.consultation)
        self.tab.form.set_value("fee", "1800")
        self.tab.save_button.click()
        self.assertEqual(self.ask.call_args.args[1:],
                         ("Save Changes", "Are you sure you want to save the changes?"))
        self.assertEqual((self.ask.call_args.kwargs["yes_text"],
                          self.ask.call_args.kwargs["no_text"]),
                         ("Save Changes", "Keep Editing"))
        self.assertEqual(service_manager.get_service(self.connection, self.consultation)
                         ["price_centavos"], 180000)
        self.assertEqual(self.tab.selected_id, self.consultation)    # still in Edit mode
        self.succeeded("Legal service updated successfully.")

    def test_activation_questions_name_only_the_service(self):
        self.click_row(self.tab.table, self.consultation)
        self.tab.deactivate_button.click()
        message = self.ask.call_args.args[2]
        self.assertTrue(message.startswith("Deactivate Legal Consultation?"))
        self.assertNotIn("₱", message)
        self.tab.activate_button.click()
        self.assertEqual(self.ask.call_args.args[2], "Activate Legal Consultation?")


class AppointmentsTabTests(ManagementTabTestCase):
    """The app's clock is NOW (2 December 2026, 08:00): bookings made through the
    form get references APT-20261202-NNNN; those made earlier (at BOOKING_TIME)
    get APT-20261201-NNNN."""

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
        return next(text for text, cid in self.tab.client_choices.items() if cid == client_id)

    def booking(self, **changes):
        values = {"client": self.label_of(self.ana), "service": "Legal Consultation",
                  "legal_matter": "Land title concern", "adverse_party": "",
                  "date": "2026-12-03", "start_time": "09:00"}
        values.update(changes)
        return values

    def book_existing(self, client_id, day, start, adverse_party="", acknowledged=False):
        appointment = appointment_manager.create_appointment(
            self.connection, client_id, self.services["Legal Consultation"],
            "Land title concern", adverse_party, day, start, acknowledged, BOOKING_TIME)
        self.tab.refresh()
        return appointment["appointment_id"]

    def appointment_count(self):
        return len(appointment_manager.list_appointments(self.connection))

    def detail(self, key):
        return self.tab.details_values[key].text()

    def book_with_form(self, **changes):
        self.fill(self.tab, **self.booking(**changes))
        self.tab.book_button.click()

    def status_of(self, appointment_id):
        return appointment_manager.get_appointment(self.connection, appointment_id)["status"]

    # --- the booking form ----------------------------------------------------

    def test_form_lists_clients_and_only_active_services(self):
        service_manager.deactivate_service(self.connection, self.services["Court Appearance"])
        self.tab.refresh()
        self.assertEqual(self.tab.form.fields["client"].values(),
                         ["Ana Cruz · 09171234567", "Ben Reyes · 09181234567"])
        services = self.tab.form.fields["service"].values()
        self.assertNotIn("Court Appearance", services)
        self.assertEqual(len(services), len(database.DEFAULT_SERVICES) - 1)

    def test_clients_with_the_same_name_and_contact_can_be_told_apart(self):
        twin = client_manager.add_client(self.connection, "Ana Cruz", "Individual",
                                         "09171234567")["client_id"]
        self.tab.refresh()
        self.assertEqual(self.tab.form.fields["client"].values()[:2],
                         ["Ana Cruz · 09171234567 · #" + str(self.ana),
                          "Ana Cruz · 09171234567 · #" + str(twin)])

    def test_lists_are_reloaded_and_the_choice_is_kept(self):
        self.fill(self.tab, client=self.label_of(self.ben), service="Contract Drafting",
                  legal_matter="Lease")
        client_manager.add_client(self.connection, "Carla Santos", "Individual",
                                  "09191234567")
        self.tab.refresh()
        self.assertIn("Carla Santos · 09191234567", self.tab.form.fields["client"].values())
        self.assertEqual(self.tab.form.value("client"), self.label_of(self.ben))
        self.assertEqual(self.tab.form.value("service"), "Contract Drafting")
        self.assertEqual(self.tab.form.value("legal_matter"), "Lease")

    def test_choosing_a_service_shows_its_fee_and_duration(self):
        self.assertEqual(self.tab.form.hints["service"].text(), self.tab.NO_SERVICE_HINT)
        self.tab.form.set_value("service", "Contract Drafting")
        self.assertEqual(self.tab.form.hints["service"].text(), "Fee ₱5,000.00 · 120 minutes")

    def test_office_hours_hint_comes_from_the_manager(self):
        self.assertEqual(self.tab.form.hints["start_time"].text(),
                         "24-hour HH:MM; office hours " + appointment_manager.OFFICE_OPENS
                         + "–" + appointment_manager.OFFICE_CLOSES)

    def test_book_appointment(self):
        self.book_with_form(adverse_party="")
        appointments = appointment_manager.list_appointments(self.connection)
        self.assertEqual(len(appointments), 1)
        booked = appointments[0]
        self.assertEqual((booked["appointment_reference"], booked["status"],
                          booked["start_time"], booked["end_time"], booked["fee_centavos"]),
                         ("APT-20261202-0001", "Pending", "09:00", "10:00", 150000))
        self.ask.assert_not_called()                        # an ordinary booking
        self.succeeded("Appointment booked successfully.")
        self.assertEqual(self.app.status_label.text(), "Appointment APT-20261202-0001 booked.")
        self.assertEqual(self.tab.form.value("legal_matter"), "")      # form cleared
        self.assertFalse(self.tab.form.is_dirty())                      # a fresh New form
        # Listed, but not selected or highlighted.
        self.assertEqual(self.tab.table.row_ids(), [booked["appointment_id"]])
        self.assertIsNone(self.tab.selected_id)
        self.assertIsNone(self.tab.table.selected_id())
        self.assertEqual(self.tab.details_title.text(), self.tab.NO_SELECTION_TITLE)

    def test_new_appointment_is_listed_even_during_a_search(self):
        self.tab.search_entry.setText("nobody")
        self.tab.search()
        self.book_with_form()
        self.assertEqual(self.tab.search_entry.text(), "")
        self.assertEqual(self.tab.table.column("reference"), ["APT-20261202-0001"])

    def test_client_and_service_must_be_chosen(self):
        self.book_with_form(client="")
        self.assertEqual(self.warned(), "Client is required. Please select a client before "
                         "booking the appointment. (New clients are added in the Clients tab.)")
        self.warning.reset_mock()
        self.book_with_form(service="")
        self.assertEqual(self.warned(),
                         "Legal service is required. Please select a legal service.")
        self.assertEqual(self.appointment_count(), 0)
        self.ask.assert_not_called()                      # stopped before the conflict check

    def test_each_blank_required_field_is_named_and_focused(self):
        self.app.show()                                   # so the focus can be checked
        process_events()
        cases = {
            "client": ("Client is required.", self.tab.form.fields["client"]),
            "service": ("Legal service is required.", self.tab.form.fields["service"]),
            "legal_matter": ("Legal matter is required. Please select a legal matter from "
                             "the list, or choose Others and type it in.",
                             self.tab.form.fields["legal_matter"].choice),
            "start_time": ("Start time is required. Please enter a valid start time in "
                           "24-hour HH:MM format", self.tab.form.fields["start_time"]),
        }
        for key, (text, widget) in cases.items():
            with self.subTest(key):
                self.warning.reset_mock()
                self.book_with_form(**{key: ""})
                self.warned(text)
                process_events()
                self.assertIs(QApplication.focusWidget(), widget)
                self.assertEqual(self.tab.form.get(), self.booking(**{key: ""}))  # kept
        self.assertEqual(self.appointment_count(), 0)
        self.info.assert_not_called()

    def test_book_appointment_is_the_one_booking_button(self):
        texts = [button.text() for button in self.tab.findChildren(QPushButton)]
        self.assertIn("Book Appointment", texts)
        self.assertEqual(texts.count("Book Appointment"), 1)
        self.assertNotIn("Create Appointment", texts)
        self.assertEqual(self.tab.book_button.property("kind"), "primary")

    def test_the_booking_message_is_short(self):
        self.book_with_form(legal_matter="Preparation of Affidavit")
        self.succeeded("Appointment booked successfully.")
        self.assertEqual(len(self.tab.table.row_ids()), 1)                  # listed,
        self.assertIsNone(self.tab.table.selected_id())                     # not selected

    def test_invalid_booking_shows_the_managers_message_and_saves_nothing(self):
        cases = {"outside office hours": {"start_time": "16:30"},
                 "not a time": {"start_time": "9.30am"},
                 "no legal matter": {"legal_matter": "  "}}
        for label, changes in cases.items():
            with self.subTest(label):
                self.warning.reset_mock()
                self.book_with_form(**changes)
                self.warned()
                self.assertEqual(self.tab.form.get(), self.booking(**changes))
        self.assertEqual(self.appointment_count(), 0)

    # --- legal matter: a drop-down list with Others ----------------------------

    def test_legal_matter_choices_end_with_others(self):
        field = self.tab.form.fields["legal_matter"]
        self.assertEqual(field.choice.values(),
                         list(appointment_manager.LEGAL_MATTER_CHOICES) + ["Others"])
        self.assertEqual(field.text(), "")                # nothing chosen yet
        self.assertTrue(field.other_entry.isHidden())

    def test_others_shows_a_box_for_the_matter(self):
        field = self.tab.form.fields["legal_matter"]
        field.choice.set_text("Others")
        self.assertFalse(field.other_entry.isHidden())
        self.assertEqual(field.text(), "")
        field.other_entry.setText("Right of way dispute")
        self.assertEqual(self.tab.form.value("legal_matter"), "Right of way dispute")
        field.choice.set_text("Preparation of Affidavit")   # a listed one again
        self.assertTrue(field.other_entry.isHidden())
        self.assertEqual(self.tab.form.value("legal_matter"), "Preparation of Affidavit")

    def test_others_needs_the_matter_typed(self):
        self.app.show()
        process_events()
        field = self.tab.form.fields["legal_matter"]
        self.fill(self.tab, **self.booking(legal_matter=""))
        field.choice.set_text("Others")
        self.tab.book_button.click()
        self.assertEqual(self.warned(), "You chose Others for the legal matter. Please type "
                                        "the legal matter in the box under the list.")
        process_events()
        self.assertIs(QApplication.focusWidget(), field.other_entry)
        self.assertEqual(self.appointment_count(), 0)

    def test_a_listed_or_typed_matter_is_saved_as_shown(self):
        self.book_with_form(legal_matter="Preparation of Affidavit")
        self.book_with_form(legal_matter="Right of way dispute", start_time="11:00")
        matters = [a["legal_matter"] for a in
                   appointment_manager.list_appointments(self.connection)]
        self.assertEqual(matters, ["Preparation of Affidavit", "Right of way dispute"])

    def test_a_typed_matter_is_checked_by_the_manager(self):
        self.book_with_form(legal_matter="x" * 501)
        self.warned("Legal matter must be 500 characters or fewer.")
        self.assertEqual(self.appointment_count(), 0)

    def test_a_matter_that_is_not_listed_is_kept_under_others(self):
        field = self.tab.form.fields["legal_matter"]
        self.tab.form.set_value("legal_matter", "Land title concern")
        self.assertEqual(field.choice.currentText(), "Others")
        self.assertEqual(field.other_entry.text(), "Land title concern")
        self.tab.clear_form()
        self.assertEqual(field.text(), "")
        self.assertTrue(field.other_entry.isHidden())

    # --- date: chosen from a calendar ------------------------------------------

    def test_date_is_chosen_from_a_calendar(self):
        field = self.tab.form.fields["date"]
        self.assertIsInstance(field, gui_qt.DateField)
        self.assertTrue(field.calendarPopup())
        self.assertEqual(field.displayFormat(), "yyyy-MM-dd")
        self.assertEqual(field.text(), "2026-12-02")           # today until another is chosen
        calendar = field.calendarWidget()
        calendar.setSelectedDate(QDate(2026, 12, 9))
        calendar.clicked.emit(QDate(2026, 12, 9))              # the user clicks 9 December
        self.assertEqual(self.tab.form.value("date"), "2026-12-09")
        self.book_with_form(date=self.tab.form.value("date"))
        self.assertEqual(appointment_manager.list_appointments(self.connection)[0]
                         ["appointment_date"], "2026-12-09")

    def test_calendar_shows_year_month_and_day_choices(self):
        calendar = self.tab.form.fields["date"].calendarWidget()
        self.assertTrue(calendar.isNavigationBarVisible())     # month and year pickers
        calendar.setCurrentPage(2027, 3)
        self.assertEqual((calendar.yearShown(), calendar.monthShown()), (2027, 3))

    def test_past_and_impossible_dates_cannot_be_chosen(self):
        field = self.tab.form.fields["date"]
        self.assertEqual(field.minimumDate(), QDate(2026, 12, 2))
        field.setText("2026-11-30")                    # before today: moves up to today
        self.assertEqual(field.text(), "2026-12-02")
        field.setText("2026-12-05")
        field.setText("2026-02-30")                    # no such date: nothing changes
        self.assertEqual(field.text(), "2026-12-05")
        field.setText("")                              # cleared: back to today
        self.assertEqual(field.text(), "2026-12-02")

    def test_days_before_today_are_greyed_out_in_the_calendar(self):
        calendar = self.tab.form.fields["date"].calendarWidget()

        def drawn(day):
            pixmap = QPixmap(40, 30)
            pixmap.fill(QColor(gui_qt.WHITE))
            painter = QPainter(pixmap)
            calendar.paintCell(painter, QRect(0, 0, 40, 30), day)
            painter.end()
            image = pixmap.toImage()
            return {image.pixelColor(x, y).name().upper() for x in range(40) for y in range(30)}

        self.assertIn(gui_qt.TEXT_DISABLED, drawn(QDate(2026, 12, 1)))     # yesterday
        self.assertNotIn(gui_qt.TEXT_DISABLED, drawn(QDate(2026, 12, 3)))  # can be chosen

    def test_earliest_date_follows_the_clock(self):
        self.now = datetime(2026, 12, 10, 8, 0)
        self.tab.refresh()
        self.assertEqual(self.tab.form.fields["date"].minimumDate(), QDate(2026, 12, 10))
        self.assertEqual(self.tab.new_date_entry.minimumDate(), QDate(2026, 12, 10))

    def test_the_date_still_follows_the_booking_rules(self):
        # Today is allowed, but not a start time that has already passed.
        self.now = datetime(2026, 12, 2, 13, 0)
        self.book_with_form(date="2026-12-02", start_time="09:00")
        self.warned("has already passed today")
        self.assertEqual(self.appointment_count(), 0)

    def test_mouse_wheel_does_not_change_the_date(self):
        field = self.tab.form.fields["date"]
        field.setText("2026-12-05")
        field.setFocus()
        event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 120), QPoint(0, 120),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(field, event)
        self.assertEqual(field.text(), "2026-12-05")
        self.assertFalse(event.isAccepted())

    def test_date_field_shows_a_calendar_icon(self):
        field = self.tab.form.fields["date"]
        field.resize(180, 30)
        image = field.grab().toImage()
        button = range(field.width() - gui_qt.DateField.BUTTON_WIDTH, field.width())
        colours = {image.pixelColor(x, y).name().upper()
                   for x in button for y in range(field.height())}
        self.assertIn(gui_qt.NAVY, colours)
        self.assertIn(gui_qt.GOLD, colours)

    def test_time_slot_already_taken(self):
        self.book_existing(self.ben, "2026-12-03", "08:30")
        self.book_with_form()                              # 09:00 – 10:00 overlaps 08:30 – 09:30
        self.warned()
        self.assertEqual(self.appointment_count(), 1)

    def test_conflict_is_shown_and_acknowledged(self):
        self.book_with_form(client=self.label_of(self.ben), adverse_party="Ana Cruz")
        self.ask.assert_called_once()
        self.assertEqual(self.ask.call_args.args[1], "Possible conflict of interest")
        self.assertTrue(self.ask.call_args.kwargs.get("warning"))
        booked = appointment_manager.list_appointments(self.connection)[0]
        self.assertEqual(booked["conflict_check"], "Acknowledged")

    def test_declining_a_conflict_saves_nothing(self):
        self.ask.return_value = False
        self.book_with_form(client=self.label_of(self.ben), adverse_party="Ana Cruz")
        self.assertEqual(self.appointment_count(), 0)
        self.assertIn("Booking stopped", self.app.status_label.text())
        self.info.assert_not_called()

    def test_table_lists_appointments_with_fee_and_payment(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        transaction_manager.record_payment(self.connection, first, "500", "Cash",
                                           now=NOW)
        self.tab.refresh()
        self.assertEqual(self.tab.table.values(first),
                         ["APT-20261201-0001", "Pending", "2026-12-03", "09:00 – 10:00",
                          "Ana Cruz", "Legal Consultation", "Land title concern",
                          "₱1,500.00", "Partially Paid"])
        self.assertEqual(self.tab.table.keys[:2], ["reference", "status"])

    def test_fee_and_duration_are_kept_when_the_service_changes_later(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        service_manager.update_service(self.connection, self.services["Legal Consultation"],
                                       "Legal Consultation", "Consultation", "3000", "120")
        self.tab.refresh()
        self.assertEqual(self.tab.table.cell(first, "fee"), "₱1,500.00")
        self.assertEqual(self.tab.table.cell(first, "time"), "09:00 – 10:00")

    def test_selecting_a_row_shows_its_details_and_payment_summary(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00", adverse_party="Pedro")
        transaction_manager.record_payment(self.connection, first, "500", "Cash",
                                           now=NOW)
        self.tab.refresh()
        self.click_row(self.tab.table, first)
        self.assertEqual(self.tab.details_title.text(), "APT-20261201-0001")
        self.assertEqual(self.tab.details_status.text(), "Pending")
        self.assertEqual({key: self.detail(key) for key in self.tab.details_values},
                         {"client": "Ana Cruz", "service": "Legal Consultation",
                          "when": "2026-12-03, 09:00 – 10:00",
                          "matter": "Land title concern", "adverse": "Pedro",
                          "booked": "2026-12-01 07:00",        # when it was booked
                          "fee": "₱1,500.00", "paid": "₱500.00", "balance": "₱1,000.00",
                          "payment": "Partially Paid", "conflict": "Clear"})
        self.assertEqual((self.tab.new_date_entry.text(), self.tab.new_time_entry.text()),
                         ("2026-12-03", "09:00"))

    def test_search_by_client_or_reference_and_filter_by_date(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        second = self.book_existing(self.ben, "2026-12-04", "09:00")
        self.tab.search_entry.setText("ben")
        self.tab.search()
        self.assertEqual(self.tab.table.row_ids(), [second])
        self.tab.search_entry.setText("")
        self.tab.date_filter_entry.setText("2026-12-03")
        QTest.keyClick(self.tab.date_filter_entry, Qt.Key.Key_Return)
        self.assertEqual(self.tab.table.row_ids(), [first])
        self.tab.search_entry.setText("nobody")
        self.tab.search()
        self.assertEqual(self.tab.table.note.text(), "No appointments match your search.")
        self.tab.show_all()
        self.assertEqual(self.tab.table.row_ids(), [first, second])

    def test_invalid_date_filter_shows_a_warning(self):
        self.tab.date_filter_entry.setText("03/12/2026")
        self.tab.search()
        self.warned()

    def test_buttons_follow_the_status(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.assertEqual(self.tab.enabled_actions(),
                         {"confirm": False, "complete": False, "reschedule": False,
                          "cancel": False})
        self.click_row(self.tab.table, first)
        self.assertEqual(self.tab.enabled_actions(),
                         {"confirm": True, "complete": False, "reschedule": True,
                          "cancel": True})
        appointment_manager.confirm_appointment(self.connection, first)
        self.tab.refresh()
        self.assertEqual(self.tab.enabled_actions(),
                         {"confirm": False, "complete": True, "reschedule": True,
                          "cancel": True})
        appointment_manager.complete_appointment(self.connection, first)
        self.tab.refresh()
        self.assertEqual(self.tab.enabled_actions(),
                         {"confirm": False, "complete": False, "reschedule": False,
                          "cancel": False})

    def test_confirm_then_pay(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.click_row(self.tab.table, first)
        self.tab.confirm_button.click()
        self.assertEqual(self.status_of(first), "Confirmed")
        self.assertEqual(self.ask.call_args.args[1:], (
            "Record a payment?",
            "Appointment confirmed successfully.\n\nDo you want to record a payment now?"))
        self.info.assert_not_called()                     # no second success dialog
        # Transaction Management opens with the appointment chosen; nothing is paid yet.
        self.assertEqual(self.app.active_page, "transactions")
        transactions = self.app.pages["transactions"]
        self.assertEqual(transactions.selected_id, first)
        self.assertTrue(transactions.summary_form.value("appointment")
                        .startswith("APT-20261201-0001"))
        self.assertEqual(transaction_manager.list_payments(self.connection), [])

    def test_confirm_without_paying_now(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.click_row(self.tab.table, first)
        self.ask.side_effect = [True, False]      # confirm it; no payment now
        self.tab.confirm_button.click()
        self.assertEqual(self.status_of(first), "Confirmed")
        self.assertEqual(self.app.active_page, "appointments")
        self.assertEqual(self.tab.details_status.text(), "Confirmed")

    def test_confirming_a_fully_paid_appointment_does_not_offer_a_payment(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        transaction_manager.record_payment(self.connection, first, "1500", "Cash",
                                           now=NOW)
        self.tab.refresh()
        self.click_row(self.tab.table, first)
        self.tab.confirm_button.click()
        # Only the question about confirming; no payment is offered.
        self.ask.assert_called_once()
        self.assertEqual(self.ask.call_args.args[1], "Confirm appointment")
        self.succeeded("Appointment confirmed successfully.")

    def test_complete_asks_first(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        appointment_manager.confirm_appointment(self.connection, first)
        self.tab.refresh()
        self.click_row(self.tab.table, first)
        self.ask.return_value = False
        self.tab.complete_button.click()
        self.assertEqual(self.status_of(first), "Confirmed")
        self.ask.return_value = True
        self.tab.complete_button.click()
        self.assertEqual(self.ask.call_args.args[1], "Complete appointment")
        self.assertEqual(self.status_of(first), "Completed")
        self.assertEqual(self.app.status_label.text(),
                         "Appointment APT-20261201-0001 completed.")

    def test_completing_a_pending_appointment_is_refused_by_the_manager(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.click_row(self.tab.table, first)
        self.tab.complete()                               # the button is greyed out
        self.warned()
        self.assertEqual(self.status_of(first), "Pending")

    def test_cancel_asks_first(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.click_row(self.tab.table, first)
        self.ask.return_value = False
        self.tab.cancel_button.click()
        self.assertEqual(self.status_of(first), "Pending")
        self.ask.return_value = True
        self.tab.cancel_button.click()
        self.assertEqual(self.ask.call_args.args[1], "Cancel appointment")
        self.assertTrue(self.ask.call_args.kwargs.get("warning"))
        self.assertEqual(self.status_of(first), "Cancelled")
        self.assertEqual(self.tab.table.row_colour(first), gui_qt.STATUS_COLOURS["Cancelled"])

    def test_paid_appointment_cannot_be_cancelled(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        transaction_manager.record_payment(self.connection, first, "100", "Cash",
                                           now=NOW)
        self.tab.refresh()
        self.click_row(self.tab.table, first)
        self.assertFalse(self.tab.cancel_button.isEnabled())
        self.assertFalse(self.tab.cancel_note.isHidden())
        self.assertEqual(self.tab.cancel_note.text(),
                         "This appointment has a recorded payment and cannot be cancelled.")
        self.tab.cancel()                                 # even if asked directly
        self.warned()
        self.assertEqual(self.status_of(first), "Pending")

    def test_appointment_linked_to_a_notarial_entry_cannot_be_cancelled(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        notarial_register_manager.create_entry(
            self.connection, book_no="I", series_year_text="2026", page_no_text="1",
            doc_no_text="1", entry_date_text="2026-12-01", entry_time_text="09:00",
            notarial_act="Jurat", document_title="Affidavit", principal_names="Ana Cruz",
            principal_addresses="Manila", personally_known=True, fee_text="300",
            place="Makati City", appointment_id=first, now=NOW)
        self.tab.refresh()
        self.click_row(self.tab.table, first)
        self.assertFalse(self.tab.cancel_button.isEnabled())
        self.assertIn("notarial register entry", self.tab.cancel_note.text())
        self.tab.cancel()
        self.warned()
        self.assertEqual(self.status_of(first), "Pending")

    def test_unlinked_appointment_shows_no_cancel_note(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.click_row(self.tab.table, first)
        self.assertTrue(self.tab.cancel_button.isEnabled())
        self.assertTrue(self.tab.cancel_note.isHidden())

    def test_reschedule(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.click_row(self.tab.table, first)
        self.assertIsInstance(self.tab.new_date_entry, gui_qt.DateField)
        self.tab.new_date_entry.setText("2026-12-05")
        self.tab.new_time_entry.setText("14:00")
        self.tab.reschedule_button.click()
        moved = appointment_manager.get_appointment(self.connection, first)
        self.assertEqual((moved["appointment_date"], moved["start_time"], moved["end_time"]),
                         ("2026-12-05", "14:00", "15:00"))
        self.assertIn("moved to 2026-12-05, 14:00 – 15:00", self.app.status_label.text())

    def test_reschedule_date_is_chosen_from_a_calendar(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.click_row(self.tab.table, first)
        field = self.tab.new_date_entry
        self.assertTrue(field.calendarPopup())
        self.assertEqual(field.displayFormat(), "yyyy-MM-dd")
        self.assertEqual(field.minimumDate(), QDate(2026, 12, 2))  # today: no past days
        field.setText("2026-11-30")                                # before today
        self.assertEqual(field.text(), "2026-12-02")
        calendar = field.calendarWidget()
        calendar.setSelectedDate(QDate(2026, 12, 10))
        calendar.clicked.emit(QDate(2026, 12, 10))                 # the user clicks 10 December
        self.tab.new_time_entry.setText("10:00")
        self.tab.reschedule_button.click()
        moved = appointment_manager.get_appointment(self.connection, first)
        self.assertEqual((moved["appointment_date"], moved["start_time"]),
                         ("2026-12-10", "10:00"))

    def test_invalid_reschedule_changes_nothing(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.click_row(self.tab.table, first)
        self.tab.new_time_entry.setText("18:00")
        self.tab.reschedule_button.click()
        self.warned()
        self.assertEqual(appointment_manager.get_appointment(self.connection, first)
                         ["start_time"], "09:00")

    def test_conflict_names_the_earlier_appointment(self):
        earlier = self.book_existing(self.ben, "2026-12-03", "13:00", adverse_party="Ana Cruz",
                                     acknowledged=True)
        reference = appointment_manager.get_appointment(
            self.connection, earlier)["appointment_reference"]
        self.book_with_form()
        message = self.ask.call_args.args[2]
        self.assertIn("\"Ana Cruz\" was the adverse party in appointment " + reference
                      + " (Pending)", message)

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
            self.book_with_form(adverse_party="Pedro Santos")
        # No question was asked (no conflict was seen then); the save is refused.
        self.ask.assert_not_called()
        self.warned("conflict of interest")
        self.info.assert_not_called()
        self.assertEqual(self.appointment_count(), 0)

    def test_payment_column_matches_each_appointment(self):
        unpaid = self.book_existing(self.ana, "2026-12-03", "09:00")
        partly = self.book_existing(self.ana, "2026-12-03", "10:00")
        paid = self.book_existing(self.ben, "2026-12-03", "13:00")
        transaction_manager.record_payment(self.connection, partly, "200", "Cash", now=NOW)
        transaction_manager.record_payment(self.connection, paid, "1500", "Cash", now=NOW)
        self.tab.refresh()
        self.assertEqual([self.tab.table.cell(i, "payment") for i in (unpaid, partly, paid)],
                         ["Unpaid", "Partially Paid", "Paid"])

    def test_database_problem_while_booking_is_shown(self):
        self.fill(self.tab, **self.booking())
        self.connection.close()
        self.tab.book_button.click()
        self.error.assert_called_once()
        self.assertEqual(self.error.call_args.args[1], gui_qt.DATABASE_ERROR_TITLE)
        self.assertEqual(self.tab.form.get(), self.booking())   # kept as typed

    def test_database_problem_while_loading_is_shown_once(self):
        with mock.patch.object(client_manager, "list_clients",
                               side_effect=sqlite3.OperationalError("disk I/O error")):
            self.tab.refresh()
        self.error.assert_called_once()

    # --- Confirmations, final statuses and the booking time ---------------------------

    def test_an_ordinary_booking_asks_no_question(self):
        self.ask.return_value = False                 # would stop it, if anything asked
        self.book_with_form()
        self.ask.assert_not_called()
        self.assertEqual(self.appointment_count(), 1)
        booked = appointment_manager.list_appointments(self.connection)[0]
        self.assertEqual(booked["created_at"], "2026-12-02 08:00:00")   # the clock
        self.assertEqual(booked["appointment_date"], "2026-12-03")      # kept apart

    def test_a_refused_booking_shows_no_success_and_keeps_the_form(self):
        self.book_existing(self.ben, "2026-12-03", "09:30")         # the slot is taken
        self.book_with_form()
        self.warned()
        self.ask.assert_not_called()
        self.info.assert_not_called()
        self.assertEqual(self.appointment_count(), 1)
        self.assertEqual(self.tab.form.get(), self.booking())

    def test_a_possible_conflict_is_the_only_question(self):
        self.book_with_form(client=self.label_of(self.ben), adverse_party="Ana Cruz")
        self.ask.assert_called_once()
        message = self.ask.call_args.args[2]
        self.assertIn("\"Ana Cruz\" is a client", message)  # the reason is kept
        self.assertNotIn("Legal Consultation", message)        # no booking summary
        self.assertNotIn("2026-12-03", message)
        self.assertEqual((self.ask.call_args.kwargs["yes_text"],
                          self.ask.call_args.kwargs["no_text"]),
                         ("Book Anyway", "Go Back"))
        self.succeeded("Appointment booked successfully.")

    def test_scheduling_problems_are_refused_before_asking(self):
        self.book_existing(self.ben, "2026-12-03", "08:30")
        self.now = datetime(2026, 12, 2, 10, 0)
        cases = {"taken time slot": {},
                 "outside office hours": {"start_time": "16:30"},
                 "time already passed": {"date": "2026-12-02", "start_time": "09:00"}}
        for label, changes in cases.items():
            with self.subTest(label):
                self.warning.reset_mock()
                self.book_with_form(**changes)
                self.warned()
                self.ask.assert_not_called()
        self.assertEqual(self.appointment_count(), 1)

    def test_the_booking_time_is_kept_through_every_change(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.click_row(self.tab.table, first)
        self.assertEqual(self.detail("booked"), "2026-12-01 07:00")
        self.tab.new_date_entry.setText("2026-12-05")
        self.tab.new_time_entry.setText("14:00")
        self.tab.reschedule_button.click()
        self.ask.side_effect = [True, False]                  # confirm; no payment now
        self.tab.confirm_button.click()
        saved = appointment_manager.get_appointment(self.connection, first)
        self.assertEqual((saved["status"], saved["appointment_date"], saved["created_at"]),
                         ("Confirmed", "2026-12-05", "2026-12-01 07:00:00"))
        self.assertEqual(self.detail("booked"), "2026-12-01 07:00")

    def test_an_older_appointment_without_a_booking_time_says_so(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        with database.write_transaction(self.connection):
            self.connection.execute("UPDATE appointments SET created_at = NULL "
                                    "WHERE appointment_id = ?", (first,))
        self.tab.refresh()
        self.click_row(self.tab.table, first)
        self.assertEqual(self.detail("booked"), gui_qt.NOT_RECORDED_TIME)

    def test_confirming_asks_first_and_records_no_payment(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.click_row(self.tab.table, first)
        self.ask.return_value = False
        self.tab.confirm_button.click()
        self.assertEqual(self.ask.call_args.kwargs["yes_text"], "Confirm Appointment")
        self.assertIn("does not record a payment", self.ask.call_args.args[2])
        self.assertEqual(self.status_of(first), "Pending")
        self.ask.return_value = True
        self.ask.side_effect = [True, False]
        self.tab.confirm_button.click()
        self.assertEqual(self.status_of(first), "Confirmed")
        self.assertEqual(transaction_manager.list_payments(self.connection), [])

    def test_completing_asks_with_a_clear_button(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        appointment_manager.confirm_appointment(self.connection, first)
        self.tab.refresh()
        self.click_row(self.tab.table, first)
        self.tab.complete_button.click()
        self.assertEqual(self.ask.call_args.kwargs["yes_text"], "Mark as Completed")
        self.succeeded("Appointment completed successfully.")

    def test_cancelling_frees_the_slot_and_keeps_the_record(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.click_row(self.tab.table, first)
        self.tab.cancel_button.click()
        kwargs = self.ask.call_args.kwargs
        self.assertEqual((kwargs["yes_text"], kwargs["no_text"]),
                         ("Cancel Appointment", "Keep Appointment"))
        self.assertTrue(kwargs["destructive"])
        self.assertIn("Its time slot will be freed", self.ask.call_args.args[2])
        self.succeeded("Appointment cancelled successfully.")
        self.assertEqual(self.status_of(first), "Cancelled")
        self.book_with_form(client=self.label_of(self.ben))   # the same time slot
        self.assertEqual(self.appointment_count(), 2)
        self.assertEqual(self.status_of(first), "Cancelled")   # still on record

    def test_a_paid_appointment_is_refused_before_asking(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        transaction_manager.record_payment(self.connection, first, "100", "Cash", now=NOW)
        self.tab.refresh()
        self.click_row(self.tab.table, first)
        self.tab.cancel()
        self.warned()
        self.ask.assert_not_called()

    def test_rescheduling_asks_with_the_old_and_new_times(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.click_row(self.tab.table, first)
        self.tab.new_date_entry.setText("2026-12-05")
        self.tab.new_time_entry.setText("14:00")
        self.ask.return_value = False
        self.tab.reschedule_button.click()
        message = self.ask.call_args.args[2]
        self.assertIn("From: 2026-12-03, 09:00 – 10:00", message)
        self.assertIn("To: 2026-12-05, 14:00 – 15:00", message)
        self.assertEqual(self.ask.call_args.kwargs["yes_text"], "Reschedule")
        self.assertEqual(appointment_manager.get_appointment(self.connection, first)
                         ["appointment_date"], "2026-12-03")         # declined: unchanged
        self.info.assert_not_called()
        self.ask.return_value = True
        self.tab.reschedule_button.click()
        self.succeeded("Appointment rescheduled successfully.")

    def test_rescheduling_into_a_taken_slot_is_refused_before_asking(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.book_existing(self.ben, "2026-12-05", "14:00")
        self.click_row(self.tab.table, first)
        self.tab.new_date_entry.setText("2026-12-05")
        self.tab.new_time_entry.setText("14:30")
        self.tab.reschedule_button.click()
        self.warned()
        self.ask.assert_not_called()

    def test_a_cancelled_appointment_cannot_be_rescheduled_or_changed(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        appointment_manager.cancel_appointment(self.connection, first)
        self.tab.refresh()
        self.click_row(self.tab.table, first)
        for action in (self.tab.reschedule, self.tab.confirm, self.tab.complete,
                       self.tab.cancel):
            with self.subTest(action.__name__):
                self.warning.reset_mock()
                self.tab.new_date_entry.setText("2026-12-05")
                self.tab.new_time_entry.setText("14:00")
                action()
                self.warned()
        self.ask.assert_not_called()
        saved = appointment_manager.get_appointment(self.connection, first)
        self.assertEqual((saved["status"], saved["appointment_date"]),
                         ("Cancelled", "2026-12-03"))

    def test_clear_asks_only_when_something_was_typed(self):
        self.tab.clear_button.click()
        self.ask.assert_not_called()
        self.fill(self.tab, **self.booking())
        self.ask.return_value = False                         # Keep Editing
        self.tab.clear_button.click()
        self.assertIn("the New Appointment form", self.ask.call_args.args[2])
        self.assertEqual(self.tab.form.get(), self.booking())
        self.ask.return_value = True
        self.tab.clear_button.click()
        self.assertEqual(self.tab.form.value("legal_matter"), "")
        self.assertFalse(self.tab.form.is_dirty())

    def test_a_new_day_is_not_counted_as_typing(self):
        self.now = datetime(2026, 12, 3, 8, 0)
        self.tab.refresh()
        self.assertFalse(self.tab.form.is_dirty())
        self.assertEqual(self.app.unsaved_forms(), [])


    def test_status_questions_name_only_the_reference(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.click_row(self.tab.table, first)
        self.ask.return_value = False
        questions = {}
        for name, button in (("confirm", self.tab.confirm_button),
                             ("cancel", self.tab.cancel_button)):
            button.click()
            questions[name] = self.ask.call_args.args[2]
        self.assertEqual(questions["confirm"], "Confirm appointment APT-20261201-0001?"
                         "\n\nConfirming does not record a payment.")
        self.assertTrue(questions["cancel"].startswith(
            "Cancel appointment APT-20261201-0001?\n\nIts time slot will be freed"))
        for message in questions.values():
            self.assertNotIn("Ana Cruz", message)
            self.assertNotIn("09:00", message)
        self.assertEqual(self.status_of(first), "Pending")              # nothing changed
        self.info.assert_not_called()

    def test_the_reschedule_question_keeps_the_times_only(self):
        first = self.book_existing(self.ana, "2026-12-03", "09:00")
        self.click_row(self.tab.table, first)
        self.tab.new_date_entry.setText("2026-12-05")
        self.tab.new_time_entry.setText("14:00")
        self.tab.reschedule_button.click()
        self.assertEqual(self.ask.call_args.args[2],
                         "Reschedule appointment APT-20261201-0001?\n\n"
                         "From: 2026-12-03, 09:00 – 10:00\nTo: 2026-12-05, 14:00 – 15:00")


class NotarialRegisterTabTests(ManagementTabTestCase):
    """The app's clock is NOW (2 December 2026, 08:00), so entries may be
    dated up to then and must fall within their Series year."""

    def setUp(self):
        super().setUp()
        self.tab = self.page.notarial
        self.open_tab(self.tab)

    def entry(self, **changes):
        # The entry date and time are what the app's clock (NOW) gives when the
        # entry is started; filling them in here only repeats them.
        values = {"book_no": "XII", "series": "2026", "page_no": "3", "doc_no": "1",
                  "entry_date": "2026-12-02", "entry_time": "08:00",
                  "notarial_act": "Acknowledgment", "document_title": "Deed of Sale",
                  "principal_names": "Ana Cruz", "principal_addresses": "12 Mabini St., Manila",
                  "competent_evidence": "Passport P1234567", "witnesses": "",
                  "fee_basis": "Regular", "fee": "500", "place": "Makati City",
                  "appointment": gui_qt.NotarialRegisterTab.NO_LINK, "remarks": ""}
        values.update(changes)
        return values

    def add_existing(self, book_no="XII", series="2026", doc_no="1", day="2026-12-01",
                     title="Deed of Sale", principals="Ana Cruz", appointment_id=None):
        return notarial_register_manager.create_entry(
            self.connection, book_no=book_no, series_year_text=series, page_no_text="1",
            doc_no_text=doc_no, entry_date_text=day, entry_time_text="09:00",
            notarial_act="Jurat", document_title=title, principal_names=principals,
            principal_addresses="Manila", personally_known=True, fee_text="300",
            place="Makati City", appointment_id=appointment_id, now=NOW)

    def entry_count(self):
        return len(notarial_register_manager.list_entries(self.connection))

    def save(self, known=False, **changes):
        self.fill(self.tab, **self.entry(**changes))
        self.tab.personally_known_check.setChecked(known)
        self.tab.save_button.click()

    def book_appointment(self, start="09:00", name="Ana Cruz"):
        client = client_manager.add_client(self.connection, name, "Individual",
                                           "09171234567")["client_id"]
        return appointment_manager.create_appointment(
            self.connection, client, self.services["Notarization of a Document"],
            "Deed of sale", "", "2026-12-03", start, False, BOOKING_TIME)["appointment_id"]

    def link_text(self, appointment_id):
        return next(text for text, aid in self.tab.appointment_choices.items()
                    if aid == appointment_id)

    def test_there_are_no_edit_or_delete_controls(self):
        texts = [button.text().lower() for button in self.tab.findChildren(QPushButton)]
        self.assertFalse([text for text in texts
                          if "edit" in text or "delete" in text or "remove" in text])
        self.assertTrue(self.tab.details.isReadOnly())
        for name in dir(notarial_register_manager):
            self.assertFalse(name.startswith(("update", "delete", "edit")), name)

    def test_form_fields_and_drop_down_lists(self):
        # Exactly these two acts, in this order (written out on purpose).
        self.assertEqual(self.tab.form.fields["notarial_act"].values(),
                         ["Acknowledgment", "Jurat"])
        self.assertEqual(self.tab.form.fields["notarial_act"].values(),
                         list(database.NOTARIAL_ACT_CHOICES))
        self.assertEqual(self.tab.form.fields["appointment"].values(), ["None"])
        self.assertEqual(self.tab.form.value("appointment"), "None")
        self.assertNotIn("appointment_search", self.tab.form.get())

    def test_next_doc_no_for_the_chosen_book_and_series(self):
        self.add_existing(doc_no="7")
        self.tab.form.set({"book_no": "XII", "series": "2026"})
        self.tab.next_doc_button.click()
        self.assertEqual(self.tab.form.value("doc_no"), "8")
        self.assertIn("Nothing has been saved", self.app.status_label.text())
        self.assertEqual(self.entry_count(), 1)

    def test_next_doc_no_needs_a_book_and_series(self):
        self.tab.next_doc_button.click()
        self.warned()
        self.assertEqual(self.tab.form.value("doc_no"), "")

    def test_save_entry_after_the_permanent_warning(self):
        self.save()
        self.ask.assert_called_once()
        parent, title, message = self.ask.call_args.args
        self.assertEqual(title, "Save notarial register entry")
        self.assertIn(gui_qt.NotarialRegisterTab.PERMANENT_WARNING, message)
        self.assertTrue(self.ask.call_args.kwargs.get("warning"))
        entries = notarial_register_manager.list_entries(self.connection)
        self.assertEqual(len(entries), 1)
        self.assertEqual((entries[0]["doc_no"], entries[0]["fee_centavos"]), (1, 50000))
        self.succeeded("Notarial register entry saved successfully.")
        # Ready for the next entry: Book No. and Series kept, the rest cleared
        # (the date and time too: the next entry gets its own).
        self.assertEqual(self.tab.form.get(),
                         {**{key: "" for key in self.entry()}, "book_no": "XII",
                          "series": "2026", "notarial_act": "", "fee_basis": "",
                          "appointment": "None"})
        self.assertFalse(self.tab.form.is_dirty())
        # Listed, but not selected or highlighted.
        self.assertEqual(self.tab.table.row_ids(), [entries[0]["entry_id"]])
        self.assertIsNone(self.tab.selected_id)
        self.assertIsNone(self.tab.table.selected_id())
        self.assertEqual(self.tab.details_text(), self.tab.NO_SELECTION_TEXT)

    def test_declining_the_permanent_warning_saves_nothing(self):
        self.ask.return_value = False
        self.save()
        self.assertEqual(self.entry_count(), 0)
        self.assertEqual(self.tab.form.get(), self.entry())    # kept for another try
        self.assertEqual(self.app.status_label.text(),
                         "Register entry not saved. Nothing was saved.")

    def test_fee_basis_offers_regular_and_retainer(self):
        field = self.tab.form.fields["fee_basis"]
        self.assertEqual(field.values(), list(database.NOTARIAL_FEE_BASES))
        self.assertIn("Retainer", field.values())
        self.assertEqual(self.tab.form.labels["fee_basis"].text(), "Fee basis *")
        self.assertEqual(self.tab.form.hints["fee_basis"].text(), self.tab.NO_FEE_BASIS_HINT)
        field.set_text("Retainer")
        self.assertEqual(self.tab.form.hints["fee_basis"].text(),
                         "Charged to the client's retainer agreement")
        self.assertEqual(self.tab.form.labels["fee"].text(), "Notarial fee (₱) *")

    def test_retainer_entry_is_saved_and_shown(self):
        self.save(fee_basis="Retainer", fee="250")
        self.assertNotIn("₱250.00", self.ask.call_args.args[2])      # not repeated
        entry = notarial_register_manager.list_entries(self.connection)[0]
        self.assertEqual((entry["fee_basis"], entry["fee_centavos"]), ("Retainer", 25000))
        self.succeeded("Notarial register entry saved successfully.")
        self.click_row(self.tab.table, entry["entry_id"])       # one click shows it
        self.assertIn("Fee basis\tRetainer", self.tab.details_text())

    def test_fee_basis_must_be_chosen_before_asking(self):
        self.save(fee_basis="")
        self.assertEqual(self.warned(),
                         "Fee basis is required. Please choose Regular or Retainer.")
        self.ask.assert_not_called()
        self.assertEqual(self.entry_count(), 0)
        self.assertEqual(self.tab.form.get(), self.entry(fee_basis=""))

    def test_blank_required_fields_are_named_before_the_permanent_warning(self):
        cases = {"book_no": "Book No. is required.", "doc_no": "Doc. No. is required.",
                 "entry_time": "Entry date and time are filled in automatically",
                 "document_title": "Document title is required.",
                 "fee": "Notarial fee is required.", "place": "Place is required."}
        for key, text in cases.items():
            with self.subTest(key):
                self.warning.reset_mock()
                self.ask.reset_mock()
                self.save(**{key: ""})
                self.warned(text)
                self.ask.assert_not_called()
        self.assertEqual(self.entry_count(), 0)

    def test_older_entry_without_a_fee_basis_says_so(self):
        entry = self.add_existing()
        with mock.patch.object(notarial_register_manager, "get_entry",
                               return_value={**entry, "fee_basis": None}):
            self.tab.refresh()
            self.click_row(self.tab.table, entry["entry_id"])
        self.assertIn("Fee basis\t" + self.tab.NOT_RECORDED, self.tab.details_text())

    def test_retired_acts_cannot_be_chosen_and_remarks_stay_optional(self):
        for act in ("Oath / Affirmation", "Signature Witnessing", "Copy Certification",
                    "Other"):
            with self.subTest(act):
                self.tab.form.set_value("notarial_act", act)
                self.assertEqual(self.tab.form.value("notarial_act"), "")   # not listed
                self.assertEqual(self.tab.form.labels["remarks"].text(), "Remarks")
                self.assertEqual(self.tab.form.hints["remarks"].text(), "Optional")
        self.save(notarial_act="Jurat", remarks="")       # no remarks needed
        self.warning.assert_not_called()
        self.assertEqual(self.entry_count(), 1)

    def test_older_entries_with_retired_acts_are_listed_as_saved(self):
        # Saved by an earlier version (straight into the table).
        with database.write_transaction(self.connection):
            old_id = self.connection.execute(
                "INSERT INTO notarial_register (book_no, page_no, doc_no, series_year, "
                "entry_date, entry_time, notarial_act, document_title, principal_names, "
                "principal_addresses, personally_known, fee_centavos, fee_basis, place) "
                "VALUES ('IX', 2, 5, 2025, '2025-06-10', '09:15', 'Oath / Affirmation', "
                "'Old oath', 'Lito Santos', 'Davao City', 1, 25000, 'Regular', 'Mati City')"
            ).lastrowid
        before = tuple(self.connection.execute(
            "SELECT * FROM notarial_register WHERE entry_id = ?", (old_id,)).fetchone())
        self.save()                                       # a new entry beside it
        self.tab.refresh()
        self.assertEqual(self.tab.table.cell(old_id, "act"), "Oath / Affirmation")
        self.click_row(self.tab.table, old_id)
        self.assertIn("Oath / Affirmation", self.tab.details_text())
        self.assertEqual(tuple(self.connection.execute(
            "SELECT * FROM notarial_register WHERE entry_id = ?", (old_id,)).fetchone()),
            before)
        self.assertEqual(self.entry_count(), 2)

    # --- entry date and time: captured automatically ------------------------------

    def set_clock(self, moment):
        """Move the app's clock (the computer's local time) to moment."""
        self.app.clock = lambda: moment

    def type_into(self, key, text):
        """Type into a field as the user does (key presses)."""
        field = self.tab.form.fields[key]
        field.setFocus()
        QTest.keyClicks(field, text)

    def stamp(self):
        return self.tab.form.value("entry_date"), self.tab.form.value("entry_time")

    def test_entry_date_and_time_are_read_only_and_blank_until_started(self):
        for key, caption in (("entry_date", "Entry date *"), ("entry_time", "Time *")):
            with self.subTest(key):
                field = self.tab.form.fields[key]
                self.assertIsInstance(field, QLineEdit)
                self.assertTrue(field.isReadOnly())
                self.assertEqual(field.focusPolicy(), Qt.FocusPolicy.NoFocus)
                self.assertEqual(self.tab.form.labels[key].text(), caption)
        self.assertEqual(self.tab.form.hints["entry_date"].text(),
                         "Recorded automatically when you start the entry "
                         "(YYYY-MM-DD, 24-hour HH:MM)")
        self.assertEqual(self.stamp(), ("", ""))          # nothing started yet
        self.tab.refresh()                                # opening the tab starts nothing
        self.assertEqual(self.stamp(), ("", ""))
        self.assertFalse(self.tab.form.is_dirty())

    def test_date_and_time_cannot_be_typed(self):
        self.app.show()
        process_events()
        self.type_into("book_no", "XII")                  # starts the entry
        before = self.stamp()
        for key in ("entry_date", "entry_time"):
            field = self.tab.form.fields[key]
            QTest.keyClicks(field, "1999")
            QTest.keyClick(field, Qt.Key.Key_Backspace)
        self.assertEqual(self.stamp(), before)

    def test_starting_an_entry_captures_the_local_date_and_time_once(self):
        self.app.show()
        process_events()
        self.set_clock(datetime(2026, 12, 2, 7, 45, 59))
        self.type_into("book_no", "X")                    # the first key press starts it
        self.assertEqual(self.stamp(), ("2026-12-02", "07:45"))   # YYYY-MM-DD, 24-hour HH:MM
        # Time passes while the form is filled in: the stamp never moves.
        self.set_clock(datetime(2026, 12, 2, 9, 20))
        self.type_into("book_no", "II")
        self.tab.form.set_value("series", "2026")
        self.tab.form.set_value("notarial_act", "Jurat")
        self.tab.personally_known_check.setChecked(True)
        self.tab.form.set_value("document_title", "Affidavit")
        self.assertEqual(self.stamp(), ("2026-12-02", "07:45"))
        # Saved exactly as captured, not with the time of saving.
        values = self.entry()
        del values["entry_date"], values["entry_time"]
        self.fill(self.tab, **values)
        self.set_clock(datetime(2026, 12, 2, 9, 31))
        self.tab.save_button.click()
        self.warning.assert_not_called()
        self.assertIn("Entry date and time: 2026-12-02, 07:45", self.ask.call_args.args[2])
        saved = notarial_register_manager.list_entries(self.connection)[0]
        self.assertEqual((saved["entry_date"], saved["entry_time"]), ("2026-12-02", "07:45"))
        stored = self.connection.execute(
            "SELECT entry_date, typeof(entry_date), entry_time FROM notarial_register"
        ).fetchone()
        self.assertEqual(tuple(stored), ("2026-12-02", "text", "07:45"))

    def test_any_first_detail_starts_the_entry(self):
        starters = {"page_no": lambda: self.tab.form.set_value("page_no", "4"),
                    "notarial act": lambda: self.tab.form.set_value("notarial_act", "Jurat"),
                    "personally known": lambda: self.tab.personally_known_check.setChecked(True),
                    "fee basis": lambda: self.tab.form.set_value("fee_basis", "Retainer"),
                    "remarks": lambda: self.tab.form.set_value("remarks", "Copy given")}
        for minute, (label, start) in enumerate(starters.items()):
            with self.subTest(label):
                self.tab.clear_form()
                self.set_clock(datetime(2026, 12, 2, 8, minute))
                self.assertEqual(self.stamp(), ("", ""))
                start()
                self.assertEqual(self.stamp(), ("2026-12-02", "08:0" + str(minute)))

    def test_next_doc_no_starts_the_entry(self):
        self.tab.form.set({"book_no": "XII", "series": "2026"})
        self.tab.clear_form()                              # an empty form again
        self.tab.form.set({"book_no": "XII", "series": "2026"})
        self.set_clock(datetime(2026, 12, 2, 8, 3))
        self.tab._reset_form(keep_book=True)               # as after a save: not started
        self.assertEqual(self.stamp(), ("", ""))
        self.tab.next_doc_button.click()
        self.assertEqual(self.stamp(), ("2026-12-02", "08:03"))

    def test_clear_starts_a_new_entry_with_its_own_time(self):
        self.set_clock(datetime(2026, 12, 2, 8, 0))
        self.tab.form.set_value("book_no", "XII")
        self.assertEqual(self.stamp(), ("2026-12-02", "08:00"))
        self.tab.clear_button.click()                     # asks; Discard Changes
        self.assertEqual(self.ask.call_args.kwargs["yes_text"], "Discard Changes")
        self.assertEqual(self.stamp(), ("", ""))
        self.set_clock(datetime(2026, 12, 2, 10, 15))
        self.tab.form.set_value("book_no", "XII")
        self.assertEqual(self.stamp(), ("2026-12-02", "10:15"))

    def test_keep_editing_keeps_the_entry_and_its_time(self):
        self.tab.form.set_value("book_no", "XII")
        before = self.tab.form.get()
        self.ask.return_value = False                     # Keep Editing
        self.tab.clear_button.click()
        self.assertEqual(self.tab.form.get(), before)

    def test_clear_on_an_untouched_form_asks_nothing(self):
        self.tab.clear_button.click()
        self.ask.assert_not_called()

    def test_a_declined_or_refused_save_keeps_the_captured_time(self):
        self.set_clock(datetime(2026, 12, 2, 8, 0))
        self.ask.return_value = False                     # Go Back
        values = self.entry()
        del values["entry_date"], values["entry_time"]
        self.fill(self.tab, **values)
        self.tab.save_button.click()
        self.set_clock(datetime(2026, 12, 2, 11, 0))
        self.assertEqual(self.stamp(), ("2026-12-02", "08:00"))
        self.add_existing(doc_no="1")                     # the Doc. No. is taken meanwhile
        self.ask.return_value = True
        self.tab.save_button.click()
        self.warned("Doc. No. 1 is already used")
        self.assertEqual(self.stamp(), ("2026-12-02", "08:00"))
        self.tab.form.set_value("doc_no", "2")
        self.tab.save_button.click()
        saved = [e for e in notarial_register_manager.list_entries(self.connection)
                 if e["doc_no"] == 2][0]
        self.assertEqual((saved["entry_date"], saved["entry_time"]), ("2026-12-02", "08:00"))

    def test_the_next_entry_gets_its_own_time(self):
        self.set_clock(datetime(2026, 12, 2, 8, 0))
        values = self.entry()
        del values["entry_date"], values["entry_time"]
        self.fill(self.tab, **values)
        self.tab.save_button.click()
        self.assertEqual(self.stamp(), ("", ""))          # cleared with the form
        self.assertFalse(self.tab.form.is_dirty())        # Book and Series kept: clean
        self.set_clock(datetime(2026, 12, 2, 13, 5))
        self.tab.form.set_value("page_no", "4")
        self.assertEqual(self.stamp(), ("2026-12-02", "13:05"))

    def test_blank_entry_date_is_named_before_the_permanent_warning(self):
        self.save(entry_date="")                          # only possible from code
        self.warned("Entry date and time are filled in automatically when you start a "
                    "new entry.")
        self.ask.assert_not_called()
        self.assertEqual(self.entry_count(), 0)

    def test_clear_empties_the_entry_date(self):
        self.tab.form.set_value("book_no", "XII")
        self.assertEqual(self.tab.form.value("entry_date"), "2026-12-02")
        self.tab.clear_button.click()
        self.assertEqual(self.stamp(), ("", ""))

    # --- Book No. and Doc. No. -------------------------------------------------------

    def test_book_no_hint_asks_for_roman_numerals(self):
        self.assertEqual(self.tab.form.hints["book_no"].text(),
                         "Use Roman numerals (e.g., I, II, III).")
        self.assertIsInstance(self.tab.form.fields["book_no"], QLineEdit)   # not a list

    def test_book_no_must_be_a_roman_numeral_before_asking(self):
        cases = {"12": "Book No. must be written in Roman numerals, not digits",
                 "IIII": "Book No. \"IIII\" is not a valid Roman numeral.",
                 "IC": "Book No. \"IC\" is not a valid Roman numeral.",
                 "VX": "Book No. \"VX\" is not a valid Roman numeral.",
                 "xii": "Book No. must be written in capital letters (for example XII"}
        for book, text in cases.items():
            with self.subTest(book):
                self.warning.reset_mock()
                self.ask.reset_mock()
                self.save(book_no=book)
                self.warned(text)
                self.ask.assert_not_called()               # refused before the question
                self.assertEqual(self.tab.form.value("book_no"), book)   # kept
        self.assertEqual(self.entry_count(), 0)
        self.save(book_no="XIV")
        self.assertEqual(notarial_register_manager.list_entries(self.connection)[0]["book_no"],
                         "XIV")

    def test_duplicate_doc_no_is_refused_before_asking(self):
        self.add_existing(doc_no="1")
        self.save(doc_no="1")
        self.warned("Doc. No. 1 is already used in Book XII, Series 2026.")
        self.ask.assert_not_called()
        self.assertEqual(self.entry_count(), 1)

    def test_suggested_doc_no_follows_the_book_and_series(self):
        self.add_existing(book_no="XII", doc_no="7")
        self.add_existing(book_no="XIII", doc_no="2")
        self.add_existing(book_no="XII", series="2025", doc_no="4", day="2025-06-01")
        self.tab.form.set({"book_no": "XII", "series": "2026"})
        self.tab.next_doc_button.click()
        self.assertEqual(self.tab.form.value("doc_no"), "8")
        self.tab.form.set_value("book_no", "XIII")         # another Book: its own numbers
        self.assertEqual(self.tab.form.value("doc_no"), "3")
        self.tab.form.set_value("book_no", "XII")
        self.tab.form.set_value("series", "2025")          # another Series: its own numbers
        self.assertEqual(self.tab.form.value("doc_no"), "5")
        self.tab.form.set_value("book_no", "XIIII")        # not valid: no number
        self.assertEqual(self.tab.form.value("doc_no"), "")
        self.tab.form.set_value("book_no", "XL")           # a new Book starts at 1
        self.assertEqual(self.tab.form.value("doc_no"), "1")
        self.warning.assert_not_called()                   # no warnings while typing
        self.assertEqual(self.entry_count(), 3)            # nothing saved

    def test_a_typed_doc_no_is_never_replaced(self):
        self.add_existing(book_no="XII", doc_no="7")
        self.tab.form.set({"book_no": "XII", "series": "2026"})
        self.tab.next_doc_button.click()
        self.tab.form.set_value("doc_no", "20")            # the lawyer's own number
        self.tab.form.set_value("book_no", "XIII")
        self.assertEqual(self.tab.form.value("doc_no"), "20")

    def test_doc_no_without_a_suggestion_is_left_alone(self):
        self.tab.form.set({"book_no": "XII", "series": "2026", "doc_no": "5"})
        self.tab.form.set_value("series", "2025")
        self.assertEqual(self.tab.form.value("doc_no"), "5")

    def test_older_entries_with_other_book_numbers_stay_readable(self):
        with database.write_transaction(self.connection):
            old_id = self.connection.execute(
                "INSERT INTO notarial_register (book_no, page_no, doc_no, series_year, "
                "entry_date, entry_time, notarial_act, document_title, principal_names, "
                "principal_addresses, personally_known, fee_centavos, fee_basis, place) "
                "VALUES ('12', 2, 5, 2025, '2025-06-10', '09:15', 'Jurat', "
                "'Old affidavit', 'Lito Santos', 'Davao City', 1, 25000, 'Regular', "
                "'Mati City')").lastrowid
        before = tuple(self.connection.execute(
            "SELECT * FROM notarial_register WHERE entry_id = ?", (old_id,)).fetchone())
        self.tab.refresh()
        self.assertEqual(self.tab.table.cell(old_id, "book_no"), "12")
        self.click_row(self.tab.table, old_id)
        self.assertIn("Book No. 12", self.tab.details_text())
        self.tab.book_filter_entry.setText("12")           # still found by its Book No.
        self.tab.search()
        self.assertEqual(self.tab.table.row_ids(), [old_id])
        self.assertEqual(tuple(self.connection.execute(
            "SELECT * FROM notarial_register WHERE entry_id = ?", (old_id,)).fetchone()),
            before)

    def test_appointment_date_still_starts_today_and_greys_out_past_days(self):
        # The appointment pickers keep their own rule (unchanged).
        field = self.page.appointments.form.fields["date"]
        self.assertFalse(field.blank_until_chosen)
        self.assertEqual(field.minimumDate(), QDate(2026, 12, 2))
        field.setText("")
        self.assertEqual(field.text(), "2026-12-02")

    def test_identity_personally_known_or_evidence(self):
        self.assertEqual(self.tab.form.labels["competent_evidence"].text(),
                         "Evidence of identity *")
        self.tab.personally_known_check.setChecked(True)
        self.assertEqual(self.tab.form.labels["competent_evidence"].text(),
                         "Evidence of identity")
        self.assertEqual(self.tab.form.hints["competent_evidence"].text(),
                         "Optional when personally known")
        self.save(competent_evidence="")                  # not known and no evidence
        self.warned("Evidence of identity is required when the principal is not "
                    "personally known.")
        self.warning.reset_mock()
        self.save(competent_evidence="", known=True)
        self.warning.assert_not_called()
        self.assertEqual(self.entry_count(), 1)

    def test_link_an_appointment_and_cancelled_ones_are_not_listed(self):
        linked = self.book_appointment("09:00")
        cancelled = self.book_appointment("11:00")
        appointment_manager.cancel_appointment(self.connection, cancelled)
        self.tab.refresh()
        choices = self.tab.form.fields["appointment"].values()
        self.assertEqual(choices[0], "None")
        self.assertEqual(len(choices), 2)
        self.tab.form.set_value("appointment", choices[1])
        self.assertEqual(self.tab.form.hints["appointment"].text(), "Linked to: " + choices[1])
        self.save(appointment=choices[1])
        entry = notarial_register_manager.list_entries(self.connection)[0]
        self.assertEqual(entry["appointment_id"], linked)

    def test_find_appointment_narrows_the_list_and_keeps_none_first(self):
        self.book_appointment("09:00")
        ben = client_manager.add_client(self.connection, "Ben Reyes", "Individual",
                                        "09181234567")["client_id"]
        appointment_manager.create_appointment(
            self.connection, ben, self.services["Contract Review"], "Lease", "",
            "2026-12-04", "09:00", False, BOOKING_TIME)
        self.tab.refresh()
        search = self.tab.appointment_filter.entry
        search.setText("ben")
        values = self.tab.form.fields["appointment"].values()
        self.assertEqual(values[0], "None")
        self.assertEqual(len(values), 2)
        self.assertIn("Ben Reyes", values[1])
        self.assertEqual(self.tab.form.value("appointment"), "None")     # nothing chosen
        self.assertEqual(self.tab.form.hints["appointment_search"].text(),
                         "1 of 2 appointments match")
        search.setText("zzz")
        self.assertEqual(self.tab.form.hints["appointment_search"].text(),
                         "No appointments match. Clear the search to see all 2.")

    def test_duplicate_doc_no_is_refused(self):
        self.add_existing(doc_no="1")
        self.tab.refresh()
        self.save(doc_no="1")
        self.warned()
        self.assertEqual(self.entry_count(), 1)

    def test_invalid_fields_are_refused_by_the_manager(self):
        cases = {"future date": {"entry_date": "2026-12-25"},
                 "series mismatch": {"series": "2025"},
                 "no title": {"document_title": ""},
                 "bad fee": {"fee": "abc"}}
        for label, changes in cases.items():
            with self.subTest(label):
                self.warning.reset_mock()
                self.save(**changes)
                self.warned()
                self.assertEqual(self.tab.form.get(), self.entry(**changes))
        self.assertEqual(self.entry_count(), 0)

    def test_table_lists_entries_and_filters_them(self):
        first = self.add_existing(doc_no="1", title="Deed of Sale", principals="Ana Cruz")
        second = self.add_existing(book_no="XIII", doc_no="1", title="Affidavit of Loss",
                                   principals="Ben Reyes", day="2026-11-30")
        self.tab.refresh()
        # by entry date: the 30 November entry comes first
        self.assertEqual(self.tab.table.row_ids(), [second["entry_id"], first["entry_id"]])
        self.tab.search_entry.setText("loss")
        self.tab.search()
        self.assertEqual(self.tab.table.row_ids(), [second["entry_id"]])
        self.tab.search_entry.setText("")
        self.tab.book_filter_entry.setText("XII")
        self.tab.search()
        self.assertEqual(self.tab.table.row_ids(), [first["entry_id"]])
        self.tab.show_all()
        self.assertEqual(len(self.tab.table.row_ids()), 2)

    def test_invalid_series_filter_shows_a_warning(self):
        self.tab.series_filter_entry.setText("twenty")
        self.tab.search()
        self.warned()

    def test_selecting_an_entry_shows_its_complete_details_read_only(self):
        entry = self.add_existing(doc_no="4")
        self.tab.refresh()
        self.assertEqual(self.tab.details_text(), self.tab.NO_SELECTION_TEXT)
        self.click_row(self.tab.table, entry["entry_id"])
        text = self.tab.details_text()
        self.assertTrue(text.startswith("Doc. No. 4 · Page No. 1 · Book No. XII · "
                                        "Series of 2026"))
        for line in ("Date and time\t2026-12-01, 09:00", "Notarial act\tJurat",
                     "Personally known\tYes", "Notarial fee\t₱300.00", "Appointment\tNone"):
            self.assertIn(line, text)
        self.assertTrue(self.tab.details.isReadOnly())

    def test_another_doc_no_can_be_typed_after_a_suggestion(self):
        self.add_existing("XII", "2026", "1")
        self.tab.form.set({"book_no": "XII", "series": "2026"})
        self.tab.next_doc_button.click()
        self.assertEqual(self.tab.form.value("doc_no"), "2")
        self.save(doc_no="7")
        self.assertEqual(sorted(e["doc_no"] for e in
                                notarial_register_manager.list_entries(self.connection)),
                         [1, 7])

    def test_clear_button_empties_the_form(self):
        self.fill(self.tab, **self.entry())
        self.tab.personally_known_check.setChecked(True)
        self.tab.appointment_filter.entry.setText("Ana")
        self.tab.clear_button.click()
        self.assertEqual(self.tab.form.get(),
                         {**{key: "" for key in self.entry()}, "appointment": "None"})
        self.assertFalse(self.tab.personally_known_check.isChecked())
        self.assertEqual(self.tab.appointment_filter.entry.text(), "")

    def test_found_appointment_is_linked_and_spelled_out(self):
        ana = self.book_appointment()
        ben = self.book_appointment("13:00", "Ben Reyes")
        self.tab.refresh()
        self.tab.appointment_filter.entry.setText("Ben")
        text = self.link_text(ben)
        self.tab.form.set_value("appointment", text)
        self.assertEqual(self.tab.form.hints["appointment"].text(), "Linked to: " + text)
        self.tab.appointment_filter.entry.setText("Ana")         # the choice is kept
        self.assertEqual(self.tab.form.value("appointment"), text)

        self.save(appointment=text)
        entry = notarial_register_manager.list_entries(self.connection)[0]
        self.assertEqual(entry["appointment_id"], ben)
        self.assertNotEqual(entry["appointment_id"], ana)
        # ready for the next entry: no link, no search
        self.assertEqual(self.tab.appointment_filter.entry.text(), "")
        self.assertEqual(self.tab.form.hints["appointment"].text(), self.tab.LINK_HINT)

    def test_an_appointment_cancelled_meanwhile_cannot_be_linked(self):
        appointment = self.book_appointment()
        self.tab.refresh()
        text = self.link_text(appointment)
        appointment_manager.cancel_appointment(self.connection, appointment)
        self.save(appointment=text)
        reference = appointment_manager.get_appointment(
            self.connection, appointment)["appointment_reference"]
        self.assertEqual(self.warned(), "Appointment " + reference
                         + " is cancelled and cannot be linked to a notarial entry.")
        self.assertEqual(self.entry_count(), 0)
        self.assertEqual(self.tab.form.get(), self.entry(appointment=text))   # kept as typed
        self.tab.refresh()                                   # then it is no longer offered
        self.assertNotIn(appointment, self.tab.appointment_choices.values())
        self.assertEqual(self.tab.form.value("appointment"), "None")

    def test_database_problem_while_suggesting_or_loading_is_shown_once(self):
        self.connection.close()
        for action in (self.tab.next_doc_button.click, self.tab.refresh):
            with self.subTest(action):
                self.error.reset_mock()
                self.tab.form.set({"book_no": "XII", "series": "2026"})
                action()
                self.error.assert_called_once()

    def test_entries_stay_permanent_in_the_database(self):
        entry = self.add_existing()
        with self.assertRaises(sqlite3.DatabaseError):     # the database refuses changes
            with database.write_transaction(self.connection):
                self.connection.execute("UPDATE notarial_register SET fee_centavos = 1 "
                                        "WHERE entry_id = ?", (entry["entry_id"],))
        self.assertEqual(notarial_register_manager.get_entry(
            self.connection, entry["entry_id"])["fee_centavos"], 30000)

    def test_a_wrong_book_no_is_named_even_when_the_suggested_doc_no_is_blank(self):
        self.fill(self.tab, **self.entry(doc_no=""))
        self.tab.next_doc_button.click()                   # Doc. No. follows the Book
        self.tab.form.set_value("book_no", "12")           # not valid: Doc. No. blank
        self.assertEqual(self.tab.form.value("doc_no"), "")
        self.tab.save_button.click()
        self.warned("Book No. must be written in Roman numerals, not digits")
        self.ask.assert_not_called()
        self.assertEqual(self.entry_count(), 0)


    def test_the_permanent_question_keeps_only_the_citation_and_time(self):
        self.save()
        message = self.ask.call_args.args[2]
        self.assertTrue(message.startswith(
            "Doc. No. 1, Page No. 3, Book No. XII, Series of 2026\n"
            "Entry date and time: 2026-12-02, 08:00\n\n"))
        self.assertTrue(message.endswith(gui_qt.NotarialRegisterTab.PERMANENT_WARNING))
        for detail in ("Ana Cruz", "Deed of Sale", "₱"):
            self.assertNotIn(detail, message)
        self.succeeded("Notarial register entry saved successfully.")


# ---------------------------------------------------------------------------
# Transaction Management
# ---------------------------------------------------------------------------

class TransactionPageTests(AppTestCase):
    """Two appointments booked at BOOKING_TIME: FIRST (Ana, Legal Consultation,
    fee ₱1,500.00) and SECOND (Ben, Contract Drafting, fee ₱5,000.00)."""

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

    def book(self, client_id, service, day, start):
        return appointment_manager.create_appointment(
            self.connection, client_id, self.services[service], "Land title concern", "",
            day, start, False, BOOKING_TIME)["appointment_id"]

    def pay_directly(self, appointment_id, amount):
        """A payment saved outside this page; it gets the next OR number."""
        return transaction_manager.record_payment(self.connection, appointment_id, amount,
                                                  "Cash", now=NOW)

    def choose(self, text):
        """Pick an appointment in the drop-down list, as the user does."""
        field = self.page.summary_form.fields["appointment"]
        field.set_text(text)
        field.activated.emit(field.currentIndex())

    def summary(self):
        return {key: self.page.summary_form.values[key].text() for key, _ in self.page.SUMMARY}

    def payment(self, **changes):
        values = {"amount": "500", "method": "Cash", "notes": ""}
        values.update(changes)
        return values

    def pay(self, **changes):
        self.page.form.set(self.payment(**changes))
        self.page.record_button.click()

    def payments(self):
        return transaction_manager.list_payments(self.connection)

    def test_appointment_list_leaves_out_cancelled_appointments(self):
        field = self.page.summary_form.fields["appointment"]
        self.assertEqual(field.values(), [self.FIRST_LABEL, self.SECOND_LABEL])
        appointment_manager.cancel_appointment(self.connection, self.second)
        self.page.refresh()
        self.assertEqual(field.values(), [self.FIRST_LABEL])

    def test_nothing_chosen_yet(self):
        self.assertEqual(set(self.summary().values()), {"—"})
        self.assertEqual(self.page.summary_note.text(), self.page.NO_APPOINTMENT_NOTE)
        self.assertFalse(self.page.record_button.isEnabled())
        self.page.record_payment()
        self.assertEqual(self.warned(), self.page.NO_APPOINTMENT_MESSAGE)
        self.assertIn("Appointment is required.", self.page.NO_APPOINTMENT_MESSAGE)

    def test_choosing_an_appointment_shows_its_payment_summary(self):
        self.pay_directly(self.first, "500")
        self.choose(self.FIRST_LABEL)
        self.assertEqual(self.summary(),
                         {"reference": "APT-20261201-0001", "client": "Ana Cruz",
                          "service": "Legal Consultation", "status": "Pending",
                          "fee": "₱1,500.00", "paid": "₱500.00", "balance": "₱1,000.00",
                          "payment": "Partially Paid"})
        self.assertTrue(self.page.record_button.isEnabled())
        self.assertTrue(self.page.summary_note.isHidden())

    def test_payment_methods_come_from_the_approved_list(self):
        self.assertEqual(self.page.form.fields["method"].values(),
                         list(database.PAYMENT_METHODS))

    def test_record_payment(self):
        self.choose(self.FIRST_LABEL)
        self.pay(amount="1,000.50", method="E-Wallet", notes="first")
        self.ask.assert_called_once()
        parent, title, message = self.ask.call_args.args
        self.assertEqual(title, "Record payment")
        self.assertIn("Amount: ₱1,000.50", message)
        self.assertIn("OR number: OR-0001 (assigned automatically)", message)
        self.assertIn("APT-20261201-0001", message)           # which appointment
        self.assertIn("A saved payment cannot be edited or deleted.", message)
        for detail in ("Ana Cruz", "E-Wallet", "Balance", "first"):   # not repeated
            self.assertNotIn(detail, message)
        payments = self.payments()
        self.assertEqual(len(payments), 1)
        self.assertEqual((payments[0]["amount_centavos"], payments[0]["payment_method"],
                          payments[0]["receipt_number"]), (100050, "E-Wallet", "OR-0001"))
        # One short message; the details are in the summary, history and status bar.
        self.succeeded("Payment recorded successfully.")
        self.assertEqual(self.summary()["balance"], "₱499.50")
        self.assertEqual(payments[0]["payment_date"], "2026-12-02 08:00:00")
        # The whole form is cleared; the new payment is listed but not selected.
        self.assertEqual(self.page.form.get(), {"amount": "", "method": "", "notes": ""})
        self.assertFalse(self.page.form.is_dirty())
        self.assertEqual(self.page.table.column("receipt"), ["OR-0001"])
        self.assertIsNone(self.page.table.selected_id())
        self.assertIn("Payment OR-0001 of ₱1,000.50 recorded", self.app.status_label.text())

    def test_declining_the_confirmation_saves_nothing(self):
        self.choose(self.FIRST_LABEL)
        self.ask.return_value = False
        self.pay()
        self.assertEqual(self.payments(), [])
        self.assertEqual(self.page.form.get(), self.payment())
        self.assertEqual(self.app.status_label.text(),
                         "Payment not recorded. Nothing was saved.")

    def test_invalid_amount_is_refused_before_asking(self):
        self.choose(self.FIRST_LABEL)
        for amount in ("", "abc", "-5", "0", "1.234"):
            with self.subTest(amount):
                self.warning.reset_mock()
                self.pay(amount=amount)
                self.warned()
        self.ask.assert_not_called()
        self.assertEqual(self.payments(), [])

    def test_overpayment_is_refused(self):
        self.choose(self.FIRST_LABEL)
        self.pay(amount="1500.01")
        self.warned()
        self.assertEqual(self.payments(), [])
        self.assertEqual(self.page.form.get(), self.payment(amount="1500.01"))

    def test_or_number_is_automatic_and_cannot_be_typed(self):
        self.assertNotIn("receipt", self.page.form.fields)
        self.assertNotIn("receipt", self.page.form.get())
        self.assertEqual(self.page.form.values["receipt"].text(), self.page.OR_NUMBER_NOTE)
        editable = [entry for entry in self.page.findChildren(QLineEdit)
                    if "OR" in (entry.placeholderText() + entry.toolTip())]
        self.assertEqual(editable, [])

    def test_each_payment_gets_the_next_or_number(self):
        self.pay_directly(self.second, "100")                  # OR-0001, made elsewhere
        self.choose(self.FIRST_LABEL)
        self.pay(amount="100")
        self.pay(amount="200")
        self.assertEqual([p["receipt_number"] for p in self.payments()],
                         ["OR-0001", "OR-0002", "OR-0003"])
        self.assertEqual(self.page.table.column("receipt"), ["OR-0001", "OR-0002", "OR-0003"])
        self.assertIn("Payment OR-0003 of ₱200.00 recorded", self.app.status_label.text())

    def test_the_or_number_is_the_same_in_the_question_the_record_and_the_history(self):
        self.pay_directly(self.second, "100")                  # OR-0001, made elsewhere
        self.choose(self.FIRST_LABEL)
        self.pay(amount="250")
        shown = self.ask.call_args.args[2]
        saved = [p for p in self.payments() if p["appointment_id"] == self.first][0]
        self.assertIn("OR number: OR-0002 (assigned automatically)", shown)
        self.assertEqual(saved["receipt_number"], "OR-0002")
        self.assertIn("Payment OR-0002 of ₱250.00 recorded", self.app.status_label.text())
        self.assertEqual(self.page.table.cell(saved["transaction_id"], "receipt"), "OR-0002")
        self.assertIsNone(self.page.table.selected_id())       # listed, not selected

    def test_a_number_taken_before_saving_is_asked_about_again(self):
        # Another payment (for example from a second Schedryn window) takes the
        # number while the question is open. Nothing is saved with a number the
        # lawyer was not shown: the question is asked again with the new number.
        self.choose(self.FIRST_LABEL)

        def answer(*args, **kwargs):
            if self.ask.call_count == 1:
                self.pay_directly(self.first, "100")           # takes OR-0001 meanwhile
            return True

        self.ask.side_effect = answer
        self.pay(amount="200")
        self.assertEqual(self.ask.call_count, 2)
        first_question = self.ask.call_args_list[0].args[2]
        second_question = self.ask.call_args_list[1].args[2]
        self.assertIn("OR number: OR-0001 (assigned automatically)", first_question)
        self.assertTrue(second_question.startswith(
            "OR-0001 was just used by another payment, so nothing was saved yet.\n"
            "This payment will now receive OR-0002."))
        self.assertIn("OR number: OR-0002 (assigned automatically)", second_question)
        self.assertIn("Amount: ₱200.00", second_question)
        self.assertEqual({p["receipt_number"]: p["amount_centavos"] for p in self.payments()},
                         {"OR-0001": 10000, "OR-0002": 20000})
        self.warning.assert_not_called()
        self.succeeded("Payment recorded successfully.")
        self.assertEqual(sorted(self.page.table.column("receipt")), ["OR-0001", "OR-0002"])
        self.assertIn("Payment OR-0002 of ₱200.00 recorded", self.app.status_label.text())

    def test_declining_after_the_number_changed_saves_nothing(self):
        self.choose(self.FIRST_LABEL)

        def answer(*args, **kwargs):
            if self.ask.call_count == 1:
                self.pay_directly(self.second, "100")          # takes OR-0001 meanwhile
                return True
            return False                                       # "No" to OR-0002

        self.ask.side_effect = answer
        self.pay(amount="200")
        self.assertEqual(self.ask.call_count, 2)
        self.assertEqual([p["appointment_id"] for p in self.payments()], [self.second])
        self.info.assert_not_called()
        self.warning.assert_not_called()
        self.assertEqual(self.app.status_label.text(),
                         "Payment not recorded. Nothing was saved.")
        self.assertEqual(self.page.form.get(), self.payment(amount="200"))
        self.assertEqual(self.page.table.column("receipt"), ["OR-0001"])   # history reloaded

    def test_a_refused_payment_shows_no_success_message(self):
        self.choose(self.FIRST_LABEL)

        def answer(*args, **kwargs):
            appointment_manager.cancel_appointment(self.connection, self.first)
            return True

        self.ask.side_effect = answer
        self.pay()
        self.assertIn("cancelled", self.warned())
        self.info.assert_not_called()
        self.assertEqual(self.payments(), [])
        self.assertEqual(self.page.form.get(), self.payment())

    def test_blank_amount_and_method_are_named_before_asking(self):
        self.choose(self.FIRST_LABEL)
        for changes, text in (({"amount": ""}, "Payment amount is required."),
                              ({"method": ""}, "Payment method is required.")):
            with self.subTest(changes):
                self.warning.reset_mock()
                self.pay(**changes)
                self.warned(text)
                self.assertEqual(self.page.form.get(), self.payment(**changes))
        self.ask.assert_not_called()
        self.assertEqual(self.payments(), [])

    def test_amount_of_zero_is_explained(self):
        self.choose(self.FIRST_LABEL)
        self.pay(amount="0")
        self.assertEqual(self.warned(), "Payment amount must be greater than zero.")

    def test_cancelled_appointment_cannot_be_paid(self):
        self.choose(self.FIRST_LABEL)
        appointment_manager.cancel_appointment(self.connection, self.first)
        self.pay()                                         # chosen before it was cancelled
        self.warned()
        self.assertEqual(self.payments(), [])

    def test_fully_paid_appointment(self):
        self.pay_directly(self.first, "1500")
        self.choose(self.FIRST_LABEL)
        self.assertFalse(self.page.record_button.isEnabled())
        self.assertEqual(self.page.summary_note.text(), self.page.FULLY_PAID_NOTE)
        self.assertEqual(self.summary()["payment"], "Paid")

    def test_other_screens_show_the_new_payment(self):
        self.choose(self.FIRST_LABEL)
        self.pay(amount="1500")
        self.app.show_page("appointments")
        tab = self.app.pages["appointments"].appointments
        self.assertEqual(tab.table.cell(self.first, "payment"), "Paid")

    def test_history_lists_payments_and_filters_them(self):
        self.pay_directly(self.first, "500")
        self.pay_directly(self.second, "700")
        self.page.refresh()
        self.assertEqual(self.page.table.column("receipt"), ["OR-0001", "OR-0002"])
        self.assertEqual(self.page.table.values(self.payments()[0]["transaction_id"])[:5],
                         ["2026-12-02 08:00", "OR-0001", "₱500.00", "APT-20261201-0001",
                          "Ana Cruz"])
        self.page.search_entry.setText("ben")
        QTest.keyClick(self.page.search_entry, Qt.Key.Key_Return)
        self.assertEqual(self.page.table.column("receipt"), ["OR-0002"])
        self.page.search_entry.setText("or-0001")
        self.page.search()
        self.assertEqual(self.page.table.column("receipt"), ["OR-0001"])
        self.page.search_entry.setText("")
        self.page.date_filter_entry.setText("2026-12-01")
        self.page.search()
        self.assertEqual(self.page.table.column("receipt"), [])
        self.assertEqual(self.page.table.note.text(), "No payments match your search.")
        self.page.show_all()
        self.assertEqual(self.page.table.column("receipt"), ["OR-0001", "OR-0002"])

    def test_history_follows_the_chosen_appointment(self):
        self.pay_directly(self.first, "500")
        self.pay_directly(self.second, "700")
        self.page.only_selected_check.setChecked(True)
        self.assertEqual(self.page.table.note.text(),
                         "Choose an appointment on the left to see its payments.")
        self.choose(self.SECOND_LABEL)
        self.assertEqual(self.page.table.column("receipt"), ["OR-0002"])

    def test_invalid_payment_date_filter_shows_a_warning(self):
        self.page.date_filter_entry.setText("yesterday")
        self.page.search()
        self.warned()

    def test_find_appointment_narrows_the_list_without_choosing(self):
        search = self.page.appointment_filter.entry
        search.setText("ben")
        self.assertEqual(self.page.summary_form.fields["appointment"].values(),
                         [self.SECOND_LABEL])
        self.assertIsNone(self.page.selected_id)
        self.assertEqual(self.page.summary_form.hints["appointment_search"].text(),
                         "1 of 2 appointments match")

    def test_chosen_appointment_survives_a_search_and_a_reload(self):
        self.choose(self.FIRST_LABEL)
        self.page.appointment_filter.entry.setText("ben")
        self.page.refresh()
        field = self.page.summary_form.fields["appointment"]
        self.assertEqual(field.currentText(), self.FIRST_LABEL)
        self.assertEqual(field.values(), [self.FIRST_LABEL, self.SECOND_LABEL])
        self.assertEqual(self.page.selected_id, self.first)
        self.assertEqual(self.page.appointment_filter.entry.text(), "ben")

    def test_paying_for_an_appointment_hidden_by_the_search_still_chooses_it(self):
        self.page.appointment_filter.entry.setText("ben")
        self.page.pay_for(self.first)
        self.assertEqual(self.page.summary_form.value("appointment"), self.FIRST_LABEL)
        self.assertEqual(self.summary()["reference"], "APT-20261201-0001")

    def test_enter_in_the_search_moves_to_the_list(self):
        self.app.show()
        self.app.activateWindow()
        process_events()
        search = self.page.appointment_filter.entry
        search.setFocus()
        QTest.keyClick(search, Qt.Key.Key_Return)
        process_events()
        self.assertIs(QApplication.focusWidget(), self.page.summary_form.fields["appointment"])

    def test_database_problem_while_recording_is_shown(self):
        self.choose(self.FIRST_LABEL)
        with mock.patch.object(transaction_manager, "record_payment",
                               side_effect=sqlite3.OperationalError("database is locked")):
            self.pay()
        self.assertEqual(self.error.call_args.args[1], gui_qt.DATABASE_ERROR_TITLE)
        self.assertEqual(self.page.form.get(), self.payment())
        self.info.assert_not_called()                  # no success message
        self.assertEqual(self.payments(), [])

    def test_cancelled_appointments_are_not_found(self):
        appointment_manager.cancel_appointment(self.connection, self.second)
        self.page.refresh()
        self.page.appointment_filter.entry.setText("Ben")
        self.assertEqual(self.page.summary_form.fields["appointment"].values(), [])

    def test_an_appointment_cancelled_meanwhile_is_dropped(self):
        self.choose(self.SECOND_LABEL)
        appointment_manager.cancel_appointment(self.connection, self.second)
        self.page.refresh()
        self.assertIsNone(self.page.selected_id)
        self.assertEqual(self.page.summary_form.value("appointment"), "")
        self.assertFalse(self.page.record_button.isEnabled())

    def test_other_manager_refusals(self):
        self.choose(self.FIRST_LABEL)
        cases = {"notes too long": self.payment(notes="x" * 501)}
        for label, values in cases.items():
            with self.subTest(label):
                self.warning.reset_mock()
                self.ask.reset_mock()
                self.pay(**values)
                self.ask.assert_not_called()                # refused before asking
                self.warned()
                self.assertEqual(self.page.form.get(), values)
        self.assertEqual(self.payments(), [])

    def test_a_refused_confirmation_asks_nothing_more(self):
        self.app.show_page("appointments")
        page = self.app.pages["appointments"]
        page.open_tab(page.appointments)
        tab = page.appointments
        tab.select_appointment(self.first)
        appointment_manager.cancel_appointment(self.connection, self.first)
        tab.confirm()
        self.warned()
        self.ask.assert_not_called()
        self.assertEqual(self.app.active_page, "appointments")

    def test_buttons_stay_in_view_below_the_scrolling_panels(self):
        self.app.setMinimumSize(0, 0)
        self.app.resize(1200, 520)
        self.app.show()
        process_events()
        self.assertTrue(self.page.scroll_area.is_scrolling())
        button = self.page.record_button
        bottom = button.mapTo(self.app, QPoint(0, button.height())).y()
        self.assertLessEqual(bottom, self.app.height())
        self.assertTrue(button.isVisible())

    # --- Checks before asking, the payment time and unsaved changes -------------------

    def test_problems_are_refused_before_asking(self):
        self.choose(self.FIRST_LABEL)
        cases = {"above the balance": {"amount": "1500.01"},
                 "not an amount": {"amount": "abc"},
                 "zero": {"amount": "0"}}
        for label, changes in cases.items():
            with self.subTest(label):
                self.warning.reset_mock()
                self.pay(**changes)
                self.warned()
                self.ask.assert_not_called()
        self.assertEqual(self.payments(), [])

    def test_a_cancelled_appointment_is_refused_before_asking(self):
        self.choose(self.FIRST_LABEL)
        appointment_manager.cancel_appointment(self.connection, self.first)
        self.pay()
        self.warned()
        self.ask.assert_not_called()
        self.assertEqual(self.payments(), [])

    def test_the_payment_time_is_the_clock_when_it_is_saved(self):
        self.choose(self.FIRST_LABEL)
        self.page.form.set(self.payment())
        self.now = datetime(2026, 12, 5, 15, 42, 7)     # time passes while typing
        self.page.record_button.click()
        payment = self.payments()[0]
        self.assertEqual(payment["payment_date"], "2026-12-05 15:42:07")
        self.assertEqual(self.page.table.cell(payment["transaction_id"], "paid_at"),
                         "2026-12-05 15:42")
        self.page.date_filter_entry.setText("2026-12-05")
        self.page._load_history()
        self.assertEqual(self.page.table.row_ids(), [payment["transaction_id"]])
        self.page.date_filter_entry.setText("2026-12-02")
        self.page._load_history()
        self.assertEqual(self.page.table.row_ids(), [])

    def test_a_declined_payment_records_nothing_and_keeps_the_form(self):
        self.choose(self.FIRST_LABEL)
        self.ask.return_value = False
        self.pay(notes="first half")
        self.assertEqual(self.payments(), [])
        self.assertEqual(self.page.form.get(), self.payment(notes="first half"))
        self.assertEqual(self.app.status_label.text(),
                         "Payment not recorded. Nothing was saved.")
        self.info.assert_not_called()

    def test_clear_asks_only_when_something_was_typed(self):
        self.choose(self.FIRST_LABEL)
        self.page.clear_button.click()
        self.ask.assert_not_called()
        self.page.form.set(self.payment())
        self.ask.return_value = False                    # Keep Editing
        self.page.clear_button.click()
        self.assertIn("the Record Payment form", self.ask.call_args.args[2])
        self.assertEqual(self.page.form.get(), self.payment())
        self.ask.return_value = True                     # Discard Changes
        self.page.clear_button.click()
        self.assertEqual(self.page.form.value("amount"), "")
        self.assertEqual(self.payments(), [])


# ---------------------------------------------------------------------------
# Closing, and a new day while the window is open
# ---------------------------------------------------------------------------

class ExitTests(AppTestCase):

    def test_answering_no_keeps_the_window_open(self):
        self.ask.return_value = False
        self.app.show()
        self.app.exit_button.click()
        self.assertEqual(self.ask.call_args.args[1:], ("Exit Schedryn",
                                                       "Do you want to exit Schedryn?"))
        self.assertTrue(self.app.isVisible())
        self.assertTrue(self.app.day_timer.isActive())

    def test_exit_button_closes_the_window(self):
        self.app.show()
        self.app.exit_button.click()
        self.assertFalse(self.app.isVisible())
        self.assertFalse(self.app.day_timer.isActive())

    def test_window_close_button_asks_too(self):
        self.app.show()
        self.ask.return_value = False
        self.app.close()                          # what the title bar's X does
        self.assertTrue(self.app.isVisible())
        self.ask.return_value = True
        self.app.close()
        self.assertFalse(self.app.isVisible())
        self.assertEqual(self.ask.call_count, 2)

    # --- Unsaved changes when leaving ------------------------------------------------

    def type_in_every_form(self):
        management = self.app.pages["appointments"]
        management.appointments.form.set_value("adverse_party", "Pedro Santos")
        management.clients.form.set_value("name", "Carla Lim")
        management.services.form.set_value("name", "Last Will")
        management.notarial.form.set_value("document_title", "Affidavit of Loss")
        self.app.pages["transactions"].form.set_value("notes", "first half")

    def test_unsaved_changes_are_named_before_exiting(self):
        self.app.show()
        self.app.pages["appointments"].clients.form.set_value("name", "Carla Lim")
        self.ask.return_value = False                    # Keep Editing
        self.app.exit_button.click()
        parent, title, message = self.ask.call_args.args
        self.assertEqual(title, "Exit Schedryn")
        self.assertIn("• the New Client form", message)
        kwargs = self.ask.call_args.kwargs
        self.assertEqual((kwargs["yes_text"], kwargs["no_text"]),
                         ("Discard Changes and Exit", "Keep Editing"))
        self.assertTrue(kwargs["destructive"])
        self.assertTrue(self.app.isVisible())
        self.assertEqual(self.app.pages["appointments"].clients.form.value("name"),
                         "Carla Lim")
        self.ask.return_value = True
        self.app.exit_button.click()
        self.assertFalse(self.app.isVisible())

    def test_every_form_is_checked(self):
        self.assertEqual(self.app.unsaved_forms(), [])
        self.type_in_every_form()
        self.assertEqual(self.app.unsaved_forms(),
                         ["the New Appointment form", "the New Client form",
                          "the New Legal Service form", "the New Register Entry form",
                          "the Record Payment form"])

    def test_without_changes_the_plain_question_is_asked(self):
        self.ask.return_value = False
        self.app.show()
        self.app.exit_button.click()
        kwargs = self.ask.call_args.kwargs
        self.assertEqual((kwargs["yes_text"], kwargs["no_text"]), ("Exit", "Stay"))
        self.assertFalse(kwargs.get("destructive", False))

    def test_moving_between_pages_keeps_typed_changes_without_asking(self):
        clients = self.app.pages["appointments"].clients
        self.app.show_page("appointments")
        self.app.pages["appointments"].open_tab(clients)
        clients.form.set_value("name", "Carla Lim")
        self.app.show_page("transactions")
        self.app.show_page("appointments")
        self.ask.assert_not_called()
        self.assertEqual(clients.form.value("name"), "Carla Lim")
        self.assertEqual(self.app.unsaved_forms(), ["the New Client form"])


class NewDayTests(AppTestCase):

    def test_first_check_is_scheduled_at_start(self):
        self.assertTrue(self.app.day_timer.isActive())
        self.assertTrue(self.app.day_timer.isSingleShot())
        self.assertLessEqual(self.app.day_timer.interval(), gui_qt.DAY_CHECK_MAX_MS)

    def test_delay_until_just_after_midnight(self):
        self.now = datetime(2026, 12, 2, 23, 59, 30)
        self.assertEqual(self.app.next_day_check_delay(), 31000)
        self.now = datetime(2026, 12, 2, 12, 0)
        self.assertEqual(self.app.next_day_check_delay(), gui_qt.DAY_CHECK_MAX_MS)

    def test_same_day_changes_nothing_and_reads_no_database(self):
        with mock.patch.object(appointment_manager, "list_appointments") as list_appointments:
            self.app.check_day()
        list_appointments.assert_not_called()
        self.assertEqual(self.app.status_label.text(), "Ready.")
        self.assertTrue(self.app.day_timer.isActive())

    def test_after_midnight_the_date_and_dashboard_are_updated(self):
        ana = client_manager.add_client(self.connection, "Ana Cruz", "Individual",
                                        "09171234567")["client_id"]
        consultation = [s for s in service_manager.list_services(self.connection)
                        if s["name"] == "Legal Consultation"][0]["service_id"]
        appointment_manager.create_appointment(self.connection, ana, consultation, "Matter",
                                               "", "2026-12-03", "09:00", False, BOOKING_TIME)
        self.assertEqual(self.card("today"), "0")
        self.now = datetime(2026, 12, 3, 0, 0, 1)
        self.app.day_timer.timeout.emit()          # the timer fires
        self.assertEqual(self.app.date_label.text(), "Thursday, 3 December 2026")
        self.assertEqual(self.card("today"), "1")
        self.assertEqual(self.app.status_label.text(),
                         "A new day has started: the date and the Dashboard were updated.")
        self.assertTrue(self.app.day_timer.isActive())

    def test_another_page_gets_the_new_date_and_refreshes_when_opened(self):
        self.app.show_page("transactions")
        self.now = datetime(2026, 12, 3, 0, 0, 1)
        with mock.patch.object(self.app.pages["dashboard"], "refresh") as refresh:
            self.app.check_day()
        refresh.assert_not_called()
        self.assertEqual(self.app.date_label.text(), "Thursday, 3 December 2026")

    def test_check_stops_when_the_window_closes(self):
        self.app.exit_button.click()
        self.assertFalse(self.app.day_timer.isActive())

    def test_check_stops_if_the_window_is_destroyed_directly(self):
        timer = self.app.day_timer
        self.app.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        self.assertTrue(sip.isdeleted(timer))               # the timer went with the window


if __name__ == "__main__":
    unittest.main()
