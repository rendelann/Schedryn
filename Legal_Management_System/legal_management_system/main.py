"""
main.py - Schedryn (start the program here).

Starting the program (Schedryn.md, sections 1.1 and 2.5):
1. Prepare the database (data/schedryn.db): create the tables if they do not
   exist yet.
2. Open ONE connection and add any of the starting legal services that are
   missing (services the lawyer already has are never changed).
3. Open the desktop window (gui.py) and hand it that connection.
4. Close the connection when the window closes, however it closes.

If the database cannot be opened, an error window explains why and the
program stops.

Run with:  python main.py

The earlier console menu has been retired. Its modules (appointment_system.py,
transaction_system.py, services.py and file_handler.py) are kept for now.
"""

from __future__ import annotations

import sqlite3
import tkinter as tk
from tkinter import messagebox

import database
import gui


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


def main(db_path: database.DbPath | None = None) -> int:
    """
    Run Schedryn until its window is closed. Returns 0 after a normal close,
    or 1 if the database could not be opened.
    """
    root = tk.Tk()
    try:
        try:
            connection = open_database(db_path)
        except (sqlite3.Error, OSError) as error:
            root.withdraw()            # show only the message, not an empty window
            messagebox.showerror(
                "Database error",
                "Schedryn could not open its database, so it will close.\n\n"
                "Details: " + str(error),
                parent=root)
            return 1

        try:
            gui.SchedrynApp(root, connection).run()
        finally:
            connection.close()
        return 0
    finally:
        _destroy_window(root)


def _destroy_window(root: tk.Tk) -> None:
    """Close the window if it is still open (Exit may have closed it already)."""
    try:
        root.destroy()
    except tk.TclError:
        pass


if __name__ == "__main__":
    raise SystemExit(main())
