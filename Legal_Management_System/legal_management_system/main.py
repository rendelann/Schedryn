r"""
main.py - Schedryn (start the program here).

Starting the program (Schedryn.md, sections 1.1 and 2.5):
1. Create the one Qt application (PyQt6). Qt draws sharply on high-resolution
   (high-DPI) screens by itself.
2. Prepare the database (data/schedryn.db): create the tables if they do not
   exist yet.
3. Open ONE connection. A new database gets the starting legal services; an
   existing one is left as the lawyer has it.
4. Open the desktop window (gui_qt.py) and hand it that connection.
5. Close the connection when the window closes, however it closes.

If a step fails (the database cannot be opened or prepared, or the window
cannot be built), the details and the traceback are written to
data/error_log.txt, a message explains what happened, the connection is
closed and the program stops. Nothing fails silently.

Run from the project root (the folder with requirements.txt), using the
project's virtual environment:

    .\run_schedryn.bat
or  .\.venv\Scripts\python.exe .\Legal_Management_System\legal_management_system\main.py
or, with the virtual environment activated (.\.venv\Scripts\Activate.ps1):
    python .\Legal_Management_System\legal_management_system\main.py

If PyQt6 is missing (usually: a Python other than the project's .venv was
used), a short message says how to install it, instead of a traceback.

The window is built with PyQt6 (gui_qt.py). The earlier console menu has been
retired; its modules (appointment_system.py, transaction_system.py and
services.py) are kept for now, and file_handler.py still writes the error log.
"""

from __future__ import annotations

import sqlite3
import sys
import traceback

MISSING_PYQT_MESSAGE = (
    "Schedryn needs PyQt6, which is not installed for this Python:\n"
    "  " + sys.executable + "\n\n"
    "From the project root (the folder with requirements.txt), install it into the\n"
    "project's virtual environment and start Schedryn with that environment:\n"
    "  python -m venv .venv                      (only if .venv does not exist yet)\n"
    "  .\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt\n"
    "  .\\run_schedryn.bat")

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:                    # PyQt6 is not installed for this Python
    raise SystemExit(MISSING_PYQT_MESSAGE) from None

import database
import file_handler
import gui_qt

STARTUP_ERROR_TITLE = "Schedryn could not start"


def open_database(db_path: database.DbPath | None = None) -> sqlite3.Connection:
    """
    Prepare the database and return an open connection with the starting
    legal services added. db_path is data/schedryn.db unless a test gives a
    temporary one. Raises sqlite3.Error or OSError if this is not possible.
    """
    database.init_db(db_path)
    connection = database.connect(db_path)
    try:
        database.seed_default_services(connection)
    except BaseException:
        connection.close()
        raise
    return connection


def make_application() -> QApplication:
    """The one Qt application of the program (an existing one is reused),
    in Schedryn's light colours whatever the Windows colour mode."""
    application = QApplication.instance()
    if application is None:
        application = QApplication(sys.argv)
    application.setApplicationName("Schedryn")
    gui_qt.apply_light_theme(application)
    return application


def main(db_path: database.DbPath | None = None) -> int:
    """
    Run Schedryn until its window is closed. Returns 0 after a normal close,
    or 1 if it could not start (the reason is shown and logged).
    An unexpected error while the window is running is logged and passed on.
    """
    try:
        # Kept in a variable on purpose: PyQt frees an application nobody
        # refers to, and no window can be made without one.
        application = make_application()
    except Exception as error:                 # e.g. no screen to show it on
        where = _log_startup_error(error, "opening the window")
        print("Schedryn could not open its window: " + str(error) + "\n" + where,
              file=sys.stderr)
        return 1

    try:
        connection = open_database(db_path)
    except (sqlite3.Error, OSError) as error:
        where = _log_startup_error(error, "opening the database")
        _show_startup_error("Database error",
                            "Schedryn could not open its database, so it will close."
                            "\n\nDetails: " + str(error) + "\n\n" + where)
        return 1
    except Exception as error:                 # a fault while preparing the database
        where = _log_startup_error(error, "preparing the database")
        _show_startup_error(STARTUP_ERROR_TITLE,
                            "Schedryn could not prepare its database, so it will "
                            "close.\n\nDetails: " + str(error) + "\n\n" + where)
        return 1

    window = None
    try:
        try:
            window = gui_qt.SchedrynApp(connection)
        except Exception as error:
            where = _log_startup_error(error, "building the window")
            _show_startup_error(STARTUP_ERROR_TITLE,
                                "Schedryn could not build its window, so it will "
                                "close. Your records were not changed.\n\n"
                                "Details: " + str(error) + "\n\n" + where)
            return 1
        try:
            window.run()
        except Exception as error:
            _log_startup_error(error, "running the window")
            raise
        return 0
    finally:
        connection.close()
        _destroy_window(window)


def _log_startup_error(error: BaseException, context: str) -> str:
    """Write the error and its traceback to the error log (and to the console,
    if there is one). Returns a sentence saying where the details are."""
    if sys.stderr is not None:                 # None when started without a console
        traceback.print_exception(type(error), error, error.__traceback__, file=sys.stderr)
    try:
        file_handler.log_error(error, context=context)
    except OSError:
        return "The details could not be written to the error log."
    return "The details were written to data/error_log.txt."


def _show_startup_error(title: str, message: str) -> None:
    """Show only the message, not a half-built window. If even the message
    cannot be shown, it is printed instead."""
    try:
        gui_qt.show_error(None, title, message)
    except Exception:
        print(title + ": " + message, file=sys.stderr)


def _destroy_window(window: gui_qt.SchedrynApp | None) -> None:
    """Take the window away if it was made (Exit may have closed it already)."""
    if window is None:
        return
    window.day_timer.stop()
    window.hide()
    window.deleteLater()


if __name__ == "__main__":
    raise SystemExit(main())
