"""
gui_qt.py - Schedryn's desktop window (PyQt6): the presentation layer.

SchedrynApp is the main window described in Schedryn.md, section 3:
- a navy sidebar with the logo, the page menu and Exit,
- a white header with the page title and today's date,
- the page area: every page is built once and brought to the front when it
  is opened, then refreshed,
- a status bar showing the last action.

Pages: Dashboard; Appointment Management (tabs: Appointments, Clients,
Legal Services, Notarial Register); Transaction Management (legal fee
payments and the payment history).

Rules (Schedryn.md, sections 1.2 and 2.3):
- The screens never touch the database directly and never repeat a business
  rule. They pass what the user typed to the manager modules and show what
  comes back; the managers check, clean and save it. database.py is used only
  for its lists of allowed values (the drop-down lists).
- Actions go through SchedrynApp.run_action(): a ValueError (invalid input or
  a broken rule) is shown as a warning, a database problem (sqlite3.Error) as
  an error. Either way nothing is saved and the form keeps what was typed.
- Before saving, every form's required fields are checked
  (SchedrynApp.check_required): a blank one is named in a warning that says
  what to enter, and the cursor is put in it. The managers still check
  everything again when saving.
- Questions and messages go through ask_yes_no() (with confirm() and
  ask_discard_changes() built on it), show_info(), show_warning() and
  show_error(), so every dialog looks the same. Each dialog has its own
  colours (dialog_style_sheet), and main.py gives the program a light palette
  (apply_light_theme), so the text stays readable when Windows uses dark mode.
- Every action that saves or changes something follows the same order: the
  required fields are checked, then the manager's check_... function checks
  the rules without saving, then (except for an ordinary Add) the lawyer
  confirms (buttons named after the action), then the manager saves
  (checking everything again), and only then is success shown. Cancelling
  saves nothing and keeps what was typed.
- Adding a client or a legal service and booking an appointment are
  ordinary additions: they are saved as soon as they pass every check, with
  no question (a possible conflict of interest is still asked about).
  Questions are kept for what is permanent, financial, a status change, a
  change to a saved record, or throws typing away: a payment, a notarial
  entry, Save Changes, Confirm / Complete / Cancel / Reschedule, Activate /
  Deactivate, discarding unsaved changes and Exit.
- Success is shown with show_success(): one short sentence ("Client added
  successfully."), never the record's details, and only after the database
  has saved it. The status bar names the record (and a payment's OR number);
  the tables show the rest.
- Questions are short too. Saving an edited record always asks the same
  thing (confirm_save_changes: "Are you sure you want to save the changes?",
  Save Changes / Keep Editing), with no names or changed fields. Other
  questions name only what is needed to act safely: the appointment's
  reference (and, to reschedule, the old and new times), the service, the
  payment's appointment, amount and OR number, and the notarial entry's
  citation and its date and time.
- A form remembers what it held when it was last cleared, loaded or saved
  (Form.mark_clean), so Clear, Cancel Edit, choosing another record and Exit
  ask before throwing away unsaved typing, and never ask when nothing changed.
  Moving to another page or tab loses nothing (every page keeps its form),
  so it does not ask.
- main.py creates the QApplication, opens the one database connection, passes
  it in and closes it.
"""

from __future__ import annotations

import sqlite3
import sys
import traceback
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from typing import Any

from PyQt6.QtCore import (QDate, QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer,
                          pyqtSignal)
from PyQt6.QtGui import (QCloseEvent, QColor, QFont, QFontDatabase, QFontMetricsF,
                         QGuiApplication, QIcon, QKeyEvent, QPainter, QPainterPath,
                         QPalette, QPen, QPixmap, QTextCharFormat, QTextCursor,
                         QWheelEvent)
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCalendarWidget, QCheckBox,
                             QComboBox, QDateEdit, QFrame, QGridLayout, QHBoxLayout,
                             QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton,
                             QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QTableWidget,
                             QTableWidgetItem, QTabWidget, QTextEdit, QToolButton,
                             QVBoxLayout, QWidget)

import appointment_manager
import client_manager
import database
import file_handler
import notarial_register_manager
import service_manager
import transaction_manager

# ---------------------------------------------------------------------------
# Design (Schedryn.md, sections 3.2 to 3.5)
# ---------------------------------------------------------------------------

NAVY = "#14213D"           # sidebar, table headings, logo
NAVY_LIGHT = "#22335C"     # open page in the sidebar
NAVY_HOVER = "#1B2A4B"     # sidebar item under the mouse
GOLD = "#C9A227"           # logo, open-page marker
ACCENT = "#1F4E9C"         # main buttons, selected text box
ACCENT_DARK = "#173B77"    # main button when pressed
ACCENT_DISABLED = "#9DB2D6"  # main button that cannot be used yet
DANGER = "#C0392B"         # "Cancel Appointment" button
DANGER_LIGHT = "#FDECEA"   # Danger button under the mouse
WHITE = "#FFFFFF"          # header, cards, tables, forms
BACKGROUND = "#F3F4F8"     # page background (light grey)
TAB_GREY = "#E6E8EF"       # tabs that are not open
BORDER = "#D9DDE7"         # card, panel and table borders
TEXT_DARK = "#1A202C"      # main text
TEXT_MUTED = "#6B7280"     # captions, hints, dates, status bar
ROW_STRIPE = "#F7F8FB"     # every second table row
ROW_SELECTED = "#D6E2F7"   # selected table row
EXIT_TEXT = "#F5A3A3"      # "Exit" in light red on the navy sidebar
TEXT_DISABLED = "#9CA3AF"  # greyed-out text (and days before the earliest date)

# Status -> text colour. The status word is always shown too.
STATUS_COLOURS = {
    "Pending": "#B7791F",
    "Confirmed": "#1F4E9C",
    "Completed": "#2F855A",
    "Cancelled": "#9CA3AF",
}
SERVICE_STATUS_COLOURS = {
    "Active": "#2F855A",
    "Inactive": "#9CA3AF",
}
PAYMENT_STATUS_COLOURS = {
    "Unpaid": DANGER,
    "Partially Paid": "#B7791F",
    "Paid": "#2F855A",
}

# Sizes are in Qt's device-independent pixels: Qt enlarges them by itself on
# a high-DPI screen (125 %, 150 %, ...), so no extra scaling is needed.
DEFAULT_WIDTH, DEFAULT_HEIGHT = 1360, 780   # smaller if the screen is smaller
# The smallest size at which every screen shows its details uncut; never more
# than the screen can show (window_sizes).
MIN_WIDTH, MIN_HEIGHT = 1200, 680
# Room the window's title bar takes, so the window always fits the screen
# (the taskbar is already left out of the screen's available area).
TITLE_BAR_RESERVE = 40
SIDEBAR_WIDTH = 230
PAGE_PADDING = 12
TABLE_ROW_HEIGHT = 26
FIELD_WIDTH = 210            # text boxes and drop-down lists in forms
VALUE_WRAP = 230             # read-only values in the details panels

# The header date and the Dashboard are checked for a new day at midnight,
# and at least this often (in case the computer slept or its clock changed).
DAY_CHECK_MAX_MS = 5 * 60 * 1000

WARNING_TITLE = "Please check your input"
DATABASE_ERROR_TITLE = "Database error"
# Shown instead of an empty message, so a dialog is never blank.
NO_DETAILS_MESSAGE = "No further details are available."
NO_DETAILS_WARNING = ("Some information is missing or not valid, so nothing was saved. "
                      "Please check the form and try again.")
ERROR_LOG_NAME = "data/error_log.txt"       # as shown to the user (see file_handler)

# Branding
WORDMARK = "SCHEDRYN"
SHORT_TAGLINE = "LAW OFFICE"
FULL_TAGLINE = "LAW OFFICE · APPOINTMENTS & LEGAL FEES"
# Elegant serif fonts for the wordmark, best first.
SERIF_FAMILIES = ("Georgia", "Palatino Linotype", "Book Antiqua", "Cambria",
                  "Times New Roman")


# ---------------------------------------------------------------------------
# Fonts and the style sheet
# ---------------------------------------------------------------------------

def font_family() -> str:
    """Segoe UI on Windows, otherwise the system's own interface font."""
    if "Segoe UI" in QFontDatabase.families():
        return "Segoe UI"
    return QApplication.font().family()


def serif_family() -> str:
    families = set(QFontDatabase.families())
    return next((name for name in SERIF_FAMILIES if name in families), "serif")


def make_font(size: float, bold: bool = False, family: str | None = None) -> QFont:
    font = QFont(family or font_family())
    font.setPointSizeF(size)
    font.setBold(bold)
    return font


def style_sheet(family: str) -> str:
    """The look of every widget, in one place (Qt style sheet)."""
    return f"""
    QWidget {{ font-family: "{family}"; font-size: 10pt; color: {TEXT_DARK}; }}
    QMainWindow, QFrame[role="page"], QFrame[role="fill"] {{ background: {BACKGROUND}; }}
    QFrame[role="panel"], QFrame[role="card"] {{
        background: {WHITE}; border: 1px solid {BORDER}; }}
    QFrame[role="panelBody"] {{ background: {WHITE}; border: none; }}
    QFrame[role="footer"] {{ background: {WHITE}; border: none;
        border-top: 1px solid {BORDER}; }}
    QFrame[role="header"], QFrame[role="statusBar"] {{ background: {WHITE}; border: none; }}
    QFrame[role="line"] {{ background: {BORDER}; border: none; }}
    QFrame#sidebar {{ background: {NAVY}; border: none; }}
    QScrollArea {{ background: transparent; border: none; }}

    QLabel {{ background: transparent; border: none; }}
    QLabel[role="pageTitle"] {{ font-size: 16pt; font-weight: bold; }}
    QLabel[role="date"], QLabel[role="status"] {{ font-size: 9pt; color: {TEXT_MUTED}; }}
    QLabel[role="section"] {{ font-size: 11pt; font-weight: bold; }}
    QLabel[role="formTitle"] {{ font-weight: bold; color: {NAVY}; }}
    QLabel[role="caption"] {{ font-size: 9pt; color: {TEXT_MUTED}; }}
    QLabel[role="cardCaption"] {{ font-size: 8pt; font-weight: bold; color: {TEXT_MUTED}; }}
    QLabel[role="cardValue"] {{ font-size: 20pt; font-weight: bold; }}
    QLabel[role="hint"] {{ font-size: 8pt; color: {TEXT_MUTED}; }}
    QLabel[role="note"] {{ font-size: 9pt; color: {TEXT_MUTED}; }}
    QLabel[role="tableNote"] {{ color: {TEXT_MUTED}; background: transparent; }}

    QPushButton {{ padding: 5px 14px; border-radius: 3px; min-height: 20px; }}
    QPushButton[kind="primary"] {{ background: {ACCENT}; color: {WHITE};
        border: 1px solid {ACCENT}; font-weight: bold; }}
    QPushButton[kind="primary"]:hover, QPushButton[kind="primary"]:pressed {{
        background: {ACCENT_DARK}; border-color: {ACCENT_DARK}; }}
    QPushButton[kind="primary"]:disabled {{ background: {ACCENT_DISABLED};
        border-color: {ACCENT_DISABLED}; color: {WHITE}; }}
    QPushButton[kind="secondary"] {{ background: {WHITE}; color: {TEXT_DARK};
        border: 1px solid {BORDER}; }}
    QPushButton[kind="secondary"]:hover, QPushButton[kind="secondary"]:pressed {{
        background: {BACKGROUND}; }}
    QPushButton[kind="secondary"]:disabled {{ color: {TEXT_MUTED}; }}
    QPushButton[kind="danger"] {{ background: {WHITE}; color: {DANGER};
        border: 1px solid {DANGER}; }}
    QPushButton[kind="danger"]:hover, QPushButton[kind="danger"]:pressed {{
        background: {DANGER_LIGHT}; }}
    QPushButton[kind="danger"]:disabled {{ color: {TEXT_MUTED}; border-color: {BORDER}; }}
    QPushButton[kind="nav"] {{ text-align: left; padding: 10px 20px 10px 16px;
        border: none; border-left: 4px solid {NAVY}; border-radius: 0;
        background: {NAVY}; color: {WHITE}; }}
    QPushButton[kind="nav"]:hover {{ background: {NAVY_HOVER}; border-left-color: {NAVY_HOVER}; }}
    QPushButton[kind="nav"][active="true"] {{ background: {NAVY_LIGHT};
        border-left-color: {GOLD}; }}
    QPushButton[kind="exit"] {{ text-align: left; padding: 10px 20px 10px 16px;
        border: none; border-left: 4px solid {NAVY}; border-radius: 0;
        background: {NAVY}; color: {EXIT_TEXT}; font-size: 9pt; }}
    QPushButton[kind="exit"]:hover {{ background: {NAVY_HOVER}; border-left-color: {NAVY_HOVER}; }}

    QLineEdit, QComboBox {{ background: {WHITE}; border: 1px solid {BORDER};
        border-radius: 2px; padding: 4px 6px; min-height: 18px; }}
    QLineEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
    QLineEdit[readOnly="true"] {{ background: {BACKGROUND}; color: {TEXT_DARK}; }}
    QSpinBox {{ background: {WHITE}; border: 1px solid {BORDER}; border-radius: 2px;
        padding: 4px 6px; min-height: 18px; }}
    QSpinBox:focus {{ border-color: {ACCENT}; }}
    QComboBox QAbstractItemView {{ background: {WHITE};
        selection-background-color: {ROW_SELECTED}; selection-color: {TEXT_DARK}; }}
    QCheckBox {{ background: transparent; }}

    QTableWidget {{ background: {WHITE}; alternate-background-color: {ROW_STRIPE};
        border: 1px solid {BORDER}; gridline-color: {WHITE};
        selection-background-color: {ROW_SELECTED}; selection-color: {TEXT_DARK}; }}
    QTableWidget::item {{ border: none; padding-left: 6px; }}
    QTableWidget::item:selected {{ background: {ROW_SELECTED}; }}
    QHeaderView::section {{ background: {NAVY}; color: {WHITE}; font-size: 9pt;
        font-weight: bold; padding: 5px 8px; border: none; }}
    QTableCornerButton::section {{ background: {NAVY}; border: none; }}

    QTabWidget::pane {{ border: 1px solid {BORDER}; background: {BACKGROUND}; top: -1px; }}
    QTabBar::tab {{ background: {TAB_GREY}; color: {TEXT_MUTED};
        border: 1px solid {BORDER}; border-bottom: none; padding: 6px 14px; }}
    QTabBar::tab:selected {{ background: {WHITE}; color: {NAVY}; }}
    QTextEdit {{ background: {WHITE}; border: 1px solid {BORDER}; }}

    QDateEdit {{ background: {WHITE}; border: 1px solid {BORDER}; border-radius: 2px;
        padding: 4px 6px; min-height: 18px; }}
    QDateEdit:focus {{ border-color: {ACCENT}; }}
    QDateEdit::drop-down {{ subcontrol-origin: border; subcontrol-position: center right;
        width: {DateField.BUTTON_WIDTH}px; border: none; border-left: 1px solid {BORDER}; }}
    QDateEdit::down-arrow {{ image: none; width: 0; height: 0; }}

    QCalendarWidget QWidget {{ background: {WHITE}; color: {TEXT_DARK}; }}
    QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {NAVY}; }}
    QCalendarWidget QToolButton {{ background: transparent; color: {WHITE};
        font-weight: bold; padding: 4px 8px; border: none; }}
    QCalendarWidget QToolButton:hover {{ background: {NAVY_LIGHT}; }}
    QCalendarWidget QMenu {{ background: {WHITE}; color: {TEXT_DARK}; }}
    QCalendarWidget QSpinBox {{ background: {WHITE}; color: {TEXT_DARK}; }}
    QCalendarWidget QAbstractItemView {{ background: {WHITE}; color: {TEXT_DARK};
        selection-background-color: {ACCENT}; selection-color: {WHITE}; }}
    QCalendarWidget QAbstractItemView:disabled {{ color: {TEXT_DISABLED}; }}
    """


def dialog_style_sheet(family: str) -> str:
    """
    The look of every message and question. A dialog's colours are set on the
    dialog itself, so its text is dark on white whatever the Windows colour
    mode: under dark mode the window's dark text would otherwise be drawn on
    the dark background Windows gives dialogs, and could not be read. Also
    used for dialogs shown before the window exists (start-up errors).
    """
    return f"""
    QMessageBox {{ background: {WHITE}; border-top: 3px solid {GOLD}; }}
    QMessageBox QLabel {{ font-family: "{family}"; font-size: 10pt; color: {TEXT_DARK};
        background: transparent; }}
    QMessageBox QPushButton {{ font-family: "{family}"; font-size: 10pt;
        background: {WHITE}; color: {TEXT_DARK}; border: 1px solid {BORDER};
        border-radius: 3px; padding: 5px 18px; min-width: 64px; min-height: 20px; }}
    QMessageBox QPushButton:hover, QMessageBox QPushButton:pressed {{
        background: {BACKGROUND}; }}
    QMessageBox QPushButton:focus {{ border-color: {ACCENT}; }}
    QMessageBox QPushButton:default {{ border: 1px solid {ACCENT}; color: {ACCENT};
        font-weight: bold; }}
    QMessageBox QPushButton[destructive="true"] {{ border: 1px solid {DANGER};
        color: {DANGER}; font-weight: bold; }}
    QMessageBox QPushButton[destructive="true"]:hover {{ background: {DANGER_LIGHT}; }}
    """


def light_palette() -> QPalette:
    """Schedryn's colours as a light palette, for everything the style sheet
    does not colour itself (pop-up lists, scroll bars, the calendar, dialogs)."""
    palette = QPalette()
    roles = QPalette.ColorRole
    for role, colour in ((roles.Window, WHITE), (roles.WindowText, TEXT_DARK),
                         (roles.Base, WHITE), (roles.AlternateBase, ROW_STRIPE),
                         (roles.Text, TEXT_DARK), (roles.Button, BACKGROUND),
                         (roles.ButtonText, TEXT_DARK), (roles.BrightText, WHITE),
                         (roles.Highlight, ACCENT), (roles.HighlightedText, WHITE),
                         (roles.ToolTipBase, WHITE), (roles.ToolTipText, TEXT_DARK),
                         (roles.PlaceholderText, TEXT_MUTED), (roles.Link, ACCENT)):
        palette.setColor(role, QColor(colour))
    for role in (roles.WindowText, roles.Text, roles.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(TEXT_DISABLED))
    return palette


def apply_light_theme(application: QApplication) -> None:
    """
    Schedryn is designed light (navy, gold and white). Ask Qt for the light
    colour scheme and give the program a light palette, so that Windows dark
    mode cannot put light-designed text on a dark background. (main.py calls
    this once, when the Qt application is made.)
    """
    hints = application.styleHints()
    if hasattr(hints, "setColorScheme"):           # Qt 6.8 and later
        hints.setColorScheme(Qt.ColorScheme.Light)
    application.setPalette(light_palette())


def set_role(widget: QWidget, role: str) -> QWidget:
    """Give a widget its look from the style sheet (see style_sheet)."""
    widget.setProperty("role", role)
    return widget


def label(text: str = "", role: str = "", wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    if role:
        set_role(widget, role)
    widget.setWordWrap(wrap)
    return widget


def set_colour(widget: QLabel, colour: str) -> None:
    """Text colour of a label that changes (status words, card values)."""
    widget.setStyleSheet("color: " + colour + ";")


def repolish(widget: QWidget) -> None:
    """Apply the style sheet again after a property it depends on changed."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def format_long_date(day: date) -> str:
    """date(2026, 12, 2) -> 'Wednesday, 2 December 2026'."""
    return day.strftime("%A") + ", " + str(day.day) + " " + day.strftime("%B %Y")


def amount_text(centavos: int) -> str:
    """150050 -> '1,500.50' (what a fee box shows; the manager reads it back)."""
    return format(centavos // 100, ",") + "." + str(centavos % 100).zfill(2)


def format_pesos(centavos: int) -> str:
    """150050 -> '₱1,500.50'."""
    return "₱" + amount_text(centavos)


# Shown for a record saved before Schedryn recorded when records were made.
NOT_RECORDED_TIME = "Not recorded (saved before Schedryn kept this)"


def format_timestamp(text: str | None) -> str:
    """A stored moment, to the minute: '2026-12-18 14:05:09' -> '2026-12-18
    14:05'. None (an older record) -> NOT_RECORDED_TIME; never made up."""
    return NOT_RECORDED_TIME if not text else text[:16]


def matching_choices(choices: list[str], search_text: str) -> list[str]:
    """The choices that contain search_text (letter case ignored), in their
    order; all of them when search_text is blank."""
    text = search_text.strip().casefold()
    if text == "":
        return list(choices)
    return [choice for choice in choices if text in choice.casefold()]


# ---------------------------------------------------------------------------
# Dialogs: every question and message goes through these four functions
# ---------------------------------------------------------------------------
# The kinds of dialog and what they are for:
# - confirmation (ask_yes_no / confirm): before saving or changing anything;
#   the buttons say what they do ("Save Changes" / "Keep Editing"), and the
#   safe answer is the default, so Enter or Esc never saves by accident;
# - discarding typed changes (ask_discard_changes): "Discard Changes" or
#   "Keep Editing";
# - success and information (show_info): only after the database has saved;
# - warning (show_warning): invalid input or a broken rule, nothing saved;
# - error (show_error): a database or start-up problem, nothing saved.
# Searching, filtering, choosing a record and moving between pages never
# show a dialog.

def make_message_box(parent: QWidget | None, icon: QMessageBox.Icon, title: str,
                     message: str,
                     buttons: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok,
                     default: QMessageBox.StandardButton | None = None) -> QMessageBox:
    """
    A message box in Schedryn's colours (dialog_style_sheet), ready to show.
    The message is shown exactly as written (plain text, so a name such as
    "A <B> & C" is not read as formatting) and is never blank.
    """
    text = message if message.strip() else NO_DETAILS_MESSAGE
    box = QMessageBox(icon, title, text, buttons, parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setStyleSheet(dialog_style_sheet(font_family()))
    if default is not None:
        box.setDefaultButton(default)
    return box


def ask_yes_no(parent: QWidget | None, title: str, message: str,
               warning: bool = False, yes_text: str = "Yes", no_text: str = "No",
               destructive: bool = False) -> bool:
    """
    A question with two answers; the second (No) is the default answer, and
    Esc gives it too. True if the first (Yes) was chosen. yes_text and
    no_text are the buttons' words: name what each does, for example
    "Save Changes" and "Keep Editing". destructive: the first answer throws
    something away or cannot be undone; its button is shown in red.
    """
    box = make_message_box(parent,
                           QMessageBox.Icon.Warning if warning else QMessageBox.Icon.Question,
                           title, message,
                           QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                           default=QMessageBox.StandardButton.No)
    box.button(QMessageBox.StandardButton.Yes).setText(yes_text)
    box.button(QMessageBox.StandardButton.No).setText(no_text)
    if destructive:
        button = box.button(QMessageBox.StandardButton.Yes)
        button.setProperty("destructive", "true")
        # The box's style was applied when it was made: apply it again so the
        # [destructive="true"] rule (red) is used for this button.
        button.style().unpolish(button)
        button.style().polish(button)
    return box.exec() == QMessageBox.StandardButton.Yes


def confirm(parent: QWidget | None, title: str, message: str, action_text: str,
            back_text: str = "Cancel", warning: bool = False,
            destructive: bool = False) -> bool:
    """Ask before an action that saves or changes something. action_text names
    it ("Add Client"); back_text is the answer that changes nothing."""
    return ask_yes_no(parent, title, message, warning=warning, yes_text=action_text,
                      no_text=back_text, destructive=destructive)


SAVE_CHANGES_TITLE = "Save Changes"
SAVE_CHANGES_QUESTION = "Are you sure you want to save the changes?"


def confirm_save_changes(parent: QWidget | None) -> bool:
    """The one question before an edited record is saved (no details).
    True: Save Changes; False: Keep Editing (nothing is saved)."""
    return confirm(parent, SAVE_CHANGES_TITLE, SAVE_CHANGES_QUESTION, "Save Changes",
                   "Keep Editing")


def ask_discard_changes(parent: QWidget | None, what: str) -> bool:
    """Typed changes are about to be thrown away (Clear, Cancel Edit,
    choosing another record). what: where they are ('the New Client form').
    True if the lawyer chose to discard them."""
    return ask_yes_no(parent, "Discard unsaved changes?",
                      "You have changes in " + what + " that have not been saved.\n\n"
                      "Discard them? What you typed will be lost.",
                      warning=True, yes_text="Discard Changes", no_text="Keep Editing",
                      destructive=True)


def show_info(parent: QWidget | None, title: str, message: str) -> None:
    """Information for the lawyer (for example "No changes to save")."""
    make_message_box(parent, QMessageBox.Icon.Information, title, message).exec()


SUCCESS_TITLE = "Success"


def show_success(parent: QWidget | None, message: str) -> None:
    """A saved action, in one short sentence ("Client added successfully.").
    Called only after the database has saved it; the record's details are not
    repeated (the tables and the status bar show them)."""
    show_info(parent, SUCCESS_TITLE, message)


def show_warning(parent: QWidget | None, title: str, message: str) -> None:
    """Invalid input or a broken rule: nothing was saved."""
    make_message_box(parent, QMessageBox.Icon.Warning, title, message).exec()


def show_error(parent: QWidget | None, title: str, message: str) -> None:
    """A problem that is not the user's input (database, start-up)."""
    make_message_box(parent, QMessageBox.Icon.Critical, title, message).exec()


# ---------------------------------------------------------------------------
# Logo: a calendar with gold binding tabs and the scales of justice
# ---------------------------------------------------------------------------

def draw_logo_mark(painter: QPainter, left: float, top: float, size: float) -> None:
    """
    Draw the symbol inside a size x size square: a navy calendar with a thin
    gold edge, two gold binding tabs, and gold scales of justice inside.
    Drawn on a 100 x 100 grid, then scaled, so it stays sharp at any size.
    """
    s = size / 100

    def at(x: float, y: float) -> QPointF:
        return QPointF(left + x * s, top + y * s)

    def box(x1: float, y1: float, x2: float, y2: float) -> QRectF:
        return QRectF(at(x1, y1), at(x2, y2))

    def pen(width: float, cap: Qt.PenCapStyle = Qt.PenCapStyle.FlatCap,
            colour: str = GOLD) -> QPen:
        result = QPen(QColor(colour), width)
        result.setCapStyle(cap)
        return result

    line = max(1.0, 3 * s)
    thin = max(1.0, 2 * s)
    gold, navy = QColor(GOLD), QColor(NAVY)

    painter.setPen(pen(thin))                                    # calendar
    painter.setBrush(navy)
    painter.drawRoundedRect(box(8, 14, 92, 94), 12 * s, 12 * s)
    painter.drawLine(at(8, 32), at(92, 32))
    painter.setPen(pen(max(1.0, 1.5 * s), colour=NAVY))          # binding tabs
    painter.setBrush(gold)
    for x in (30, 70):
        painter.drawRoundedRect(box(x - 5, 4, x + 5, 24), 4 * s, 4 * s)

    painter.setPen(pen(line))                                    # pillar
    painter.drawLine(at(50, 42), at(50, 82))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(box(46, 37, 54, 45))
    painter.setPen(pen(line, Qt.PenCapStyle.RoundCap))           # beam
    painter.drawLine(at(26, 48), at(74, 48))
    painter.setPen(pen(line + 1, Qt.PenCapStyle.RoundCap))       # base
    painter.drawLine(at(38, 84), at(62, 84))
    for x in (26, 74):                                           # the two pans
        painter.setPen(pen(thin))
        painter.drawLine(at(x, 48), at(x - 10, 66))
        painter.drawLine(at(x, 48), at(x + 10, 66))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawChord(box(x - 12, 58, x + 12, 74), 180 * 16, 180 * 16)


class Logo(QWidget):
    """
    The Schedryn logo: the symbol, the SCHEDRYN wordmark in a serif font with
    wide letter spacing, and the tagline in gold. compact=True is the sidebar
    version (smaller, "LAW OFFICE"); compact=False is the full version with
    the full tagline. The wordmark is white on navy and navy on a light
    background.
    """

    def __init__(self, compact: bool = True, on_navy: bool = True,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        serif = serif_family()
        if compact:
            self.mark_size, self.gap, self.tagline = 46.0, 10.0, SHORT_TAGLINE
            self.wordmark_font = make_font(14, True, serif)
            self.tagline_font = make_font(7, True)
        else:
            self.mark_size, self.gap, self.tagline = 76.0, 16.0, FULL_TAGLINE
            self.wordmark_font = make_font(24, True, serif)
            self.tagline_font = make_font(8, True)
        self.wordmark_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2)
        self.tagline_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5)
        self.wordmark_colour = WHITE if on_navy else NAVY
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def _layout(self) -> tuple[float, float, float, float]:
        """(text left, wordmark top, wordmark height, tagline height)"""
        wordmark = QFontMetricsF(self.wordmark_font)
        tagline = QFontMetricsF(self.tagline_font)
        return (self.mark_size + self.gap, self.mark_size * 0.12,
                wordmark.height(), tagline.height())

    def sizeHint(self) -> QSize:
        left, top, wordmark_height, tagline_height = self._layout()
        width = max(QFontMetricsF(self.wordmark_font).horizontalAdvance(WORDMARK),
                    QFontMetricsF(self.tagline_font).horizontalAdvance(self.tagline) + 1)
        height = max(self.mark_size, top + wordmark_height + tagline_height)
        return QSize(int(left + width) + 4, int(height) + 2)

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_logo_mark(painter, 0, 0, self.mark_size)
        left, top, wordmark_height, _ = self._layout()
        painter.setPen(QColor(self.wordmark_colour))
        painter.setFont(self.wordmark_font)
        painter.drawText(QPointF(left, top + QFontMetricsF(self.wordmark_font).ascent()),
                         WORDMARK)
        painter.setPen(QColor(GOLD))
        painter.setFont(self.tagline_font)
        painter.drawText(QPointF(left + 1, top + wordmark_height
                                 + QFontMetricsF(self.tagline_font).ascent()), self.tagline)
        painter.end()


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------

class Table(QTableWidget):
    """
    A read-only table: whole rows are selected, one at a time. columns =
    ((key, heading, width in pixels), ...). Every row carries the database ID
    of what it shows. A grey note can be shown in the middle when it is empty.
    """

    def __init__(self, columns: tuple[tuple[str, str, int], ...],
                 parent: QWidget | None = None) -> None:
        super().__init__(0, len(columns), parent)
        self.keys = [key for key, _, _ in columns]
        self.setHorizontalHeaderLabels([heading for _, heading, _ in columns])
        for index, (_, _, width) in enumerate(columns):
            self.setColumnWidth(index, width)
        header = self.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setStretchLastSection(True)
        header.setHighlightSections(False)
        header.setSectionsClickable(False)
        header.setMinimumSectionSize(60)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(TABLE_ROW_HEIGHT)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._ids: list[int] = []
        self.note = label("", "tableNote")
        self.note.setParent(self.viewport())
        self.note.hide()

    def fill(self, rows: list[tuple[int, tuple, str]]) -> None:
        """Replace the rows. rows = [(database ID, cell texts, status), ...];
        the status (if any) colours the row's text."""
        self.blockSignals(True)
        self.clearSelection()
        self.setRowCount(0)
        self.setRowCount(len(rows))
        self._ids = []
        for row, (row_id, values, status) in enumerate(rows):
            colour = {**STATUS_COLOURS, **SERVICE_STATUS_COLOURS}.get(status)
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if colour:
                    item.setForeground(QColor(colour))
                self.setItem(row, column, item)
            self._ids.append(int(row_id))
        self.blockSignals(False)

    def row_ids(self) -> list[int]:
        return list(self._ids)

    def selected_id(self) -> int | None:
        rows = self.selectionModel().selectedRows()
        return self._ids[rows[0].row()] if rows else None

    def select_id(self, row_id: int) -> None:
        """Select and scroll to a row if the table shows it (no signal)."""
        if row_id in self._ids:
            row = self._ids.index(row_id)
            self.blockSignals(True)
            self.selectRow(row)
            self.blockSignals(False)
            self.scrollToItem(self.item(row, 0))

    def clear_selection(self) -> None:
        self.blockSignals(True)
        self.clearSelection()
        self.blockSignals(False)

    def values(self, row_id: int) -> list[str]:
        row = self._ids.index(row_id)
        return [self.item(row, column).text() for column in range(self.columnCount())]

    def cell(self, row_id: int, key: str) -> str:
        return self.values(row_id)[self.keys.index(key)]

    def column(self, key: str) -> list[str]:
        index = self.keys.index(key)
        return [self.item(row, index).text() for row in range(self.rowCount())]

    def row_colour(self, row_id: int) -> str:
        return self.item(self._ids.index(row_id), 0).foreground().color().name().upper()

    def set_note(self, text: str) -> None:
        """Show a grey note in the middle of the table, or hide it ('')."""
        self.note.setText(text)
        self.note.setVisible(bool(text))
        self._place_note()

    def _place_note(self) -> None:
        self.note.adjustSize()
        area = self.viewport().rect()
        self.note.move(max(0, (area.width() - self.note.width()) // 2),
                       max(0, (area.height() - self.note.height()) // 2))

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._place_note()


# ---------------------------------------------------------------------------
# Form parts
# ---------------------------------------------------------------------------

class ChoiceBox(QComboBox):
    """
    A drop-down list where only the listed values can be chosen. The mouse
    wheel never changes the choice (it would, by accident, while scrolling a
    form): the wheel goes on to the form, which scrolls instead. The arrow
    keys and the open list work as usual. The open list is at least as wide
    as its longest choice.
    """

    def __init__(self, values: tuple[str, ...] | list[str] = (),
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(12)
        self.set_values(list(values))

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()                       # passed on to the form around it

    def showPopup(self) -> None:
        view = self.view()
        view.setMinimumWidth(max(self.width(), view.sizeHintForColumn(0) + 30))
        super().showPopup()

    def set_values(self, values: list[str]) -> None:
        """Replace the list; the current text is kept when it is still listed."""
        current = self.currentText()
        self.blockSignals(True)
        self.clear()
        self.addItems(values)
        self.setCurrentIndex(self.findText(current) if current else -1)
        self.blockSignals(False)
        if self.currentText() != current:
            self.currentTextChanged.emit(self.currentText())

    def values(self) -> list[str]:
        return [self.itemText(index) for index in range(self.count())]

    def set_text(self, text: str) -> None:
        """Choose this value ('' or a value not listed: nothing chosen)."""
        self.setCurrentIndex(self.findText(text) if text else -1)


class ChoiceWithOther(QWidget):
    """
    A drop-down list of common values with an "Others" choice last. Choosing
    Others shows a text box under the list for any other value; otherwise the
    box is hidden and not used.

    For a form it behaves like one text box: text() is the value to save (the
    chosen value, or what was typed under Others; '' when nothing is chosen),
    and setText() chooses a listed value, or chooses Others and puts any other
    text in the box, so a value that is not listed is never lost.
    """

    def __init__(self, choices: tuple[str, ...] | list[str], other: str, noun: str,
                 parent: QWidget | None = None) -> None:
        """other: the text of the Others choice. noun: what is chosen, in
        lower case ('legal matter'), for the placeholder and messages."""
        super().__init__(parent)
        self.other, self.noun = other, noun
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.choice = ChoiceBox(list(choices) + [other])
        self.other_entry = QLineEdit()
        self.other_entry.setPlaceholderText("Type the " + noun)
        layout.addWidget(self.choice)
        layout.addWidget(self.other_entry)
        self.choice.currentTextChanged.connect(lambda text: self._show_other_entry())
        self._show_other_entry()

    def is_other(self) -> bool:
        return self.choice.currentText() == self.other

    def text(self) -> str:
        return self.other_entry.text() if self.is_other() else self.choice.currentText()

    def setText(self, text: str) -> None:
        listed = [value for value in self.choice.values() if value != self.other]
        if text == "" or text in listed:
            self.choice.set_text(text)
            self.other_entry.setText("")
        else:
            self.choice.set_text(self.other)
            self.other_entry.setText(text)

    def _show_other_entry(self) -> None:
        self.other_entry.setHidden(not self.is_other())

    def missing_message(self) -> str:
        """What to do when the value is blank (see Form.missing_message)."""
        name = self.noun[0].upper() + self.noun[1:]
        if self.is_other():
            return ("You chose " + self.other + " for the " + self.noun + ". Please type "
                    "the " + self.noun + " in the box under the list.")
        return (name + " is required. Please select a " + self.noun + " from the list, "
                "or choose " + self.other + " and type it in.")

    def focus_target(self) -> QWidget:
        """Where the cursor goes when the value is missing."""
        return self.other_entry if self.is_other() else self.choice


class MinutesBox(QSpinBox):
    """A box for a whole number of minutes. The mouse wheel never changes it
    (it would, by accident, while scrolling a form); 0 is shown blank and
    means "not entered yet"."""

    # The largest number a QSpinBox can hold.
    MOST = 2_147_483_647

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setRange(0, self.MOST)
        self.setSpecialValueText(" ")          # 0: blank (Qt ignores an empty text)
        self.setSuffix(" minutes")
        self.setMinimumWidth(FIELD_WIDTH)

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()                       # passed on to the form around it


class DurationField(QWidget):
    """
    A service's duration: a drop-down list of the usual durations (PRESETS)
    with Custom last. Choosing Custom shows a box under the list for any
    whole number of minutes; otherwise the box is hidden and not used.

    For a form it behaves like one text box: text() is the number of minutes
    ('60'; '' when nothing is chosen or Custom has no minutes yet), and
    setText('75') shows a duration that is not on the list under Custom, so
    an existing service's duration is never replaced by a preset.
    """

    PRESETS = (15, 30, 45, 60, 90, 120)
    CUSTOM = "Custom"
    changed = pyqtSignal()                   # the duration was changed

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.choice = ChoiceBox([self.preset_text(minutes) for minutes in self.PRESETS]
                                + [self.CUSTOM])
        self.minutes = MinutesBox()
        layout.addWidget(self.choice)
        layout.addWidget(self.minutes)
        self.choice.currentTextChanged.connect(lambda text: self._choice_changed())
        self.minutes.valueChanged.connect(lambda value: self.changed.emit())
        self._show_minutes()

    @staticmethod
    def preset_text(minutes: int) -> str:
        return str(minutes) + " minutes"

    def is_custom(self) -> bool:
        return self.choice.currentText() == self.CUSTOM

    def text(self) -> str:
        if self.is_custom():
            return str(self.minutes.value()) if self.minutes.value() > 0 else ""
        chosen = self.choice.currentText()
        return chosen.split()[0] if chosen else ""

    def setText(self, text: str) -> None:
        text = text.strip()
        number = int(text) if text.isascii() and text.isdigit() else None
        if number in self.PRESETS:
            self.choice.set_text(self.preset_text(number))
            self.minutes.setValue(0)
        elif number is not None and 0 < number <= MinutesBox.MOST:
            self.choice.set_text(self.CUSTOM)
            self.minutes.setValue(number)
        else:                                # '' (or nothing that can be shown)
            self.choice.set_text("")
            self.minutes.setValue(0)
        self._show_minutes()

    def _choice_changed(self) -> None:
        self._show_minutes()
        self.changed.emit()

    def _show_minutes(self) -> None:
        self.minutes.setHidden(not self.is_custom())

    def missing_message(self) -> str:
        """What to do when no duration is given (see Form.missing_message)."""
        if self.is_custom():
            return ("You chose " + self.CUSTOM + " for the duration. Please enter the "
                    "duration in whole minutes in the box under the list (for example 75).")
        return ("Duration is required. Please choose a duration from the list, or choose "
                + self.CUSTOM + " and enter the number of minutes.")

    def focus_target(self) -> QWidget:
        """Where the cursor goes when the duration is missing."""
        return self.minutes if self.is_custom() else self.choice


def draw_calendar_icon(painter: QPainter, area: QRectF) -> None:
    """A small calendar in Schedryn's colours (a navy page with gold binding
    tabs, as in the logo) centred in area: the date fields' calendar button."""
    size = min(area.width(), area.height(), 18.0)
    left = area.center().x() - size / 2
    top = area.center().y() - size / 2
    s = size / 16                                   # drawn on a 16 x 16 grid
    navy, gold = QColor(NAVY), QColor(GOLD)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(navy, max(1.0, 1.2 * s)))
    painter.setBrush(QColor(WHITE))
    painter.drawRoundedRect(QRectF(left + 1 * s, top + 3 * s, 14 * s, 12 * s), 2 * s, 2 * s)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(navy)                          # the page's top band
    painter.drawRect(QRectF(left + 1 * s, top + 3 * s, 14 * s, 3.5 * s))
    painter.setBrush(gold)                          # binding tabs
    for x in (4.5, 10.5):
        painter.drawRoundedRect(QRectF(left + x * s, top + 1 * s, 1.6 * s, 4 * s),
                                0.6 * s, 0.6 * s)
    painter.setBrush(navy)                          # the days
    for row in range(2):
        for column in range(3):
            painter.drawRect(QRectF(left + (3.5 + column * 3.4) * s,
                                    top + (8.5 + row * 3) * s, 2 * s, 1.8 * s))
    painter.restore()


def arrow_icon(pointing_left: bool, colour: str = WHITE) -> QIcon:
    """A thin chevron (< or >), for the calendar's month buttons on navy."""
    pixmap = QPixmap(32, 32)                        # drawn at twice the size: sharp
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(colour), 2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    tip, back = (5.5, 10.5) if pointing_left else (10.5, 5.5)
    painter.drawPolyline([QPointF(back, 3.5), QPointF(tip, 8), QPointF(back, 12.5)])
    painter.end()
    return QIcon(pixmap)


class Calendar(QCalendarWidget):
    """The pop-up calendar of a DateField. Days that cannot be chosen (before
    the earliest allowed date) are drawn in grey, so they look unavailable;
    Qt itself only refuses them."""

    def paintCell(self, painter: QPainter, rect: Any, day: QDate) -> None:
        if self.minimumDate() <= day <= self.maximumDate():
            super().paintCell(painter, rect, day)
            return
        painter.save()
        painter.setPen(QColor(TEXT_DISABLED))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(day.day()))
        painter.restore()


class DateField(QDateEdit):
    """
    A date picked from a calendar (the calendar button on the right opens it)
    or typed, always written YYYY-MM-DD, the format the managers read.
    Days before the earliest allowed date (set_earliest) are greyed out in the
    calendar and cannot be chosen. As in ChoiceBox, the mouse wheel never
    changes the date by accident; it scrolls the form instead.

    For a form it behaves like a text box: text() gives 'YYYY-MM-DD' and
    setText() takes it; setText('') goes back to the earliest allowed date.

    blank_until_chosen=True (it needs an earliest date): the field starts
    blank and setText('') makes it blank again, so text() is '' until a date
    is chosen and a required field can be named as missing. The calendar then
    opens on the current month, and typing a digit starts from today's date,
    as in a field that has one. (Qt's usual way: the day before the earliest
    date stands for "blank" and is shown as BLANK_TEXT.)
    """

    FORMAT = "yyyy-MM-dd"
    BUTTON_WIDTH = 26        # the calendar button (see style_sheet)
    CALENDAR_WIDTH = 330     # the pop-up calendar
    BLANK_TEXT = " "         # shown while blank (Qt ignores an empty special text)

    def __init__(self, earliest: date | None = None, parent: QWidget | None = None,
                 blank_until_chosen: bool = False) -> None:
        super().__init__(parent)
        if blank_until_chosen and earliest is None:
            raise ValueError("A date field that starts blank needs an earliest date.")
        self.blank_until_chosen = blank_until_chosen
        self.setCalendarPopup(True)
        self.setDisplayFormat(self.FORMAT)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip("Choose the date from the calendar, or type it as YYYY-MM-DD")
        calendar = Calendar()
        calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        calendar.setGridVisible(False)
        calendar.setMinimumWidth(self.CALENDAR_WIDTH)  # day names (Mon, Wed) shown whole
        # Light month arrows on the navy month-and-year bar (see style_sheet).
        for name, pointing_left in (("qt_calendar_prevmonth", True),
                                    ("qt_calendar_nextmonth", False)):
            button = calendar.findChild(QToolButton, name)
            if button is not None:
                button.setIcon(arrow_icon(pointing_left))
        self.setCalendarWidget(calendar)
        if earliest is not None:
            self.set_earliest(earliest)
        if blank_until_chosen:
            self.setSpecialValueText(self.BLANK_TEXT)
            self.setDate(self.minimumDate())             # start blank
            calendar.installEventFilter(self)            # see eventFilter

    def set_earliest(self, day: date) -> None:
        """The first date that can be chosen; an earlier date moves up to it."""
        first = QDate(day.year, day.month, day.day)
        # A field that may be blank keeps the day before for "blank".
        self.setMinimumDate(first.addDays(-1) if self.blank_until_chosen else first)

    def is_blank(self) -> bool:
        """True while a blank_until_chosen field has no date chosen."""
        return self.blank_until_chosen and self.date() == self.minimumDate()

    def text(self) -> str:
        return "" if self.is_blank() else self.date().toString(self.FORMAT)

    def setText(self, text: str) -> None:
        """Show a 'YYYY-MM-DD' date ('' = blank, or the earliest allowed date
        when the field cannot be blank). A date that does not exist, or one
        before the earliest, cannot be shown: the field then keeps (or moves
        up to) a date that can be chosen."""
        text = text.strip()
        if text == "":
            self.setDate(self.minimumDate())
            return
        day = QDate.fromString(text, self.FORMAT)
        if day.isValid():
            self.setDate(day)

    def _today(self) -> QDate:
        """Today, or the first date that can be chosen if today is earlier."""
        first = self.minimumDate().addDays(1) if self.blank_until_chosen else self.minimumDate()
        return max(QDate.currentDate(), first)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        # A blank field's calendar would open on the "blank" day itself; open
        # it on the current month instead (nothing is chosen until a click).
        if (watched is self.calendarWidget() and event.type() == QEvent.Type.Show
                and self.is_blank()):
            today = self._today()
            self.calendarWidget().setCurrentPage(today.year(), today.month())
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        # Typing into a blank field: start from today's date with the year
        # selected, so the digits are typed over it as in any date field.
        if self.is_blank() and event.text().isdigit():
            self.setDate(self._today())
            self.setSelectedSection(QDateEdit.Section.YearSection)
        super().keyPressEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()                       # passed on to the form around it

    def paintEvent(self, event: Any) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        draw_calendar_icon(painter, QRectF(self.width() - self.BUTTON_WIDTH, 0,
                                           self.BUTTON_WIDTH, self.height()))
        painter.end()


class FitScrollArea(QScrollArea):
    """
    A vertical scroll area that is as wide as its content (plus room for the
    scroll bar, so nothing moves when the bar appears). fit_height=True: it is
    also only as tall as its content when there is room, so what comes after
    it sits right below the content; when there is not, it shrinks and
    scrolls.
    """

    def __init__(self, content: QWidget, fit_height: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.fit_height = fit_height
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(content)
        content.installEventFilter(self)
        if fit_height:
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.widget() and event.type() == QEvent.Type.LayoutRequest:
            self.updateGeometry()            # the content changed size
        return super().eventFilter(watched, event)

    def _bar_width(self) -> int:
        return self.verticalScrollBar().sizeHint().width()

    def sizeHint(self) -> QSize:
        content = self.widget().sizeHint()
        height = content.height() if self.fit_height else super().sizeHint().height()
        return QSize(content.width() + self._bar_width(), height)

    def minimumSizeHint(self) -> QSize:
        return QSize(self.widget().minimumSizeHint().width() + self._bar_width(), 60)

    def is_scrolling(self) -> bool:
        """True while the content is taller than the space (scroll bar shown)."""
        return self.verticalScrollBar().maximum() > 0


class Form:
    """
    A white panel with a title, labelled fields (label on the left, field on
    the right, required fields marked *), optional hints, and a button row.
    Fields hold exactly what the user typed; the managers check and clean it.
    """

    def __init__(self, app: SchedrynApp, title: str, scrollable: bool = False,
                 row_gap: int = 4) -> None:
        """scrollable: the form scrolls when it is taller than its space (a
        long form on a small screen) and its buttons stay pinned below it.
        row_gap: space between rows."""
        self.app = app
        self.panel = set_role(QFrame(), "panel")
        outer = QVBoxLayout(self.panel)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)
        self.body = set_role(QFrame(), "panelBody")
        self.grid = QGridLayout(self.body)
        self.grid.setContentsMargins(16, 14, 16, 14)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(row_gap)
        self.grid.setColumnStretch(1, 1)
        self.footer: QFrame | None = None
        self.scroll_area: FitScrollArea | None = None
        if scrollable:
            self.scroll_area = FitScrollArea(self.body)
            outer.addWidget(self.scroll_area, 1)
            self.footer = set_role(QFrame(), "footer")
            outer.addWidget(self.footer)
        else:
            outer.addWidget(self.body)
            outer.addStretch(1)
        self.title_label = label(title, "formTitle")
        self.grid.addWidget(self.title_label, 0, 0, 1, 2)
        self.grid.setRowMinimumHeight(0, 30)
        self.fields: dict[str, QWidget] = {}
        self.labels: dict[str, QLabel] = {}
        self.hints: dict[str, QLabel] = {}
        self.values: dict[str, QLabel] = {}      # read-only lines (add_value)
        self.value_captions: dict[str, QLabel] = {}
        self.captions: dict[str, str] = {}       # field captions, without the *
        self.required: dict[str, bool] = {}      # which fields are marked *
        # Messages for a required field left blank, where the standard one
        # (see missing_message) could say more about what to enter.
        self.required_messages: dict[str, str] = {}
        self._text_keys: list[str] = []          # what get() returns
        self._next_row = 1
        # Fields the screen fills in itself (not typed), left out of the
        # unsaved-changes check, e.g. an automatic date and time.
        self.untracked: set[str] = set()
        self._clean: dict[str, Any] | None = None   # see mark_clean

    def add_entry(self, key: str, caption: str, required: bool = False,
                  hint: str = "") -> QLineEdit:
        entry = QLineEdit()
        entry.setMinimumWidth(FIELD_WIDTH)
        self._place(key, caption, required, entry, hint)
        return entry

    def add_choice(self, key: str, caption: str, values: tuple[str, ...] | list[str],
                   required: bool = False, hint: str = "") -> ChoiceBox:
        """A drop-down list: only the listed values can be chosen."""
        box = ChoiceBox(values)
        box.setMinimumWidth(FIELD_WIDTH)
        self._place(key, caption, required, box, hint)
        return box

    def add_choice_with_other(self, key: str, caption: str, choices: tuple[str, ...],
                              other: str, required: bool = False,
                              hint: str = "") -> ChoiceWithOther:
        """A drop-down list with an Others choice that opens a text box
        (see ChoiceWithOther); its value is the chosen or typed text."""
        field = ChoiceWithOther(choices, other, caption.lower())
        field.setMinimumWidth(FIELD_WIDTH)
        self._place(key, caption, required, field, hint)
        return field

    def add_duration(self, key: str, caption: str, required: bool = False,
                     hint: str = "") -> DurationField:
        """A duration chosen from the usual ones, or Custom minutes (see
        DurationField); its value is the number of minutes."""
        field = DurationField()
        field.setMinimumWidth(FIELD_WIDTH)
        self._place(key, caption, required, field, hint)
        return field

    def add_date(self, key: str, caption: str, earliest: date | None = None,
                 required: bool = False, hint: str = "") -> DateField:
        """A date chosen from a calendar (see DateField); its value is 'YYYY-MM-DD'."""
        field = DateField(earliest)
        field.setMinimumWidth(FIELD_WIDTH)
        self._place(key, caption, required, field, hint)
        return field

    def _place(self, key: str, caption: str, required: bool, widget: QWidget,
               hint: str) -> None:
        self._place_widget(key, caption, required, widget, hint)
        self.fields[key] = widget
        self._text_keys.append(key)

    def _place_widget(self, key: str, caption: str, required: bool, widget: QWidget,
                      hint: str) -> None:
        """Put a caption and a widget on the next row, and a hint under it."""
        self.captions[key] = caption
        self.required[key] = required
        self.labels[key] = label(caption + (" *" if required else ""))
        self.grid.addWidget(self.labels[key], self._next_row, 0)
        self.grid.addWidget(widget, self._next_row, 1)
        self._next_row = self._next_row + 1
        if hint:
            self.hints[key] = label(hint, "hint")
            self.grid.addWidget(self.hints[key], self._next_row, 1)
            self._next_row = self._next_row + 1

    def add_entry_pair(self, key: str, caption: str, second_key: str, second_caption: str,
                       required: bool = False, hint: str = "",
                       widths: tuple[int, int] = (90, 70),
                       first: QWidget | None = None) -> QHBoxLayout:
        """Two short related fields on one row (for example Book No. / Series).
        first: a field to use instead of the first text box (for example a
        DateField); it is read and filled like the text boxes.
        Returns the row's layout, so a button can be added after the fields."""
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        first = QLineEdit() if first is None else first
        second = QLineEdit()
        first.setFixedWidth(widths[0])
        second.setFixedWidth(widths[1])
        second_label = label(second_caption + (" *" if required else ""))
        layout.addWidget(first)
        layout.addSpacing(8)
        layout.addWidget(second_label)
        layout.addWidget(second)
        layout.addStretch(1)
        self._place_widget(key, caption, required, row, hint)
        self.labels[second_key] = second_label
        self.captions[second_key] = second_caption
        self.required[second_key] = required
        self.fields[key], self.fields[second_key] = first, second
        self._text_keys += [key, second_key]
        return layout

    def add_check(self, key: str, caption: str, text: str) -> QCheckBox:
        """A tick box (not one of get()'s text values; read it directly)."""
        check = QCheckBox(text)
        self._place_widget(key, caption, False, check, "")
        self.fields[key] = check
        return check

    def add_value(self, key: str, caption: str) -> QLabel:
        """A read-only line: a grey caption and a value the screen fills in."""
        caption_label = label(caption, "caption")
        self.value_captions[key] = caption_label
        self.grid.addWidget(caption_label, self._next_row, 0, Qt.AlignmentFlag.AlignTop)
        value = label("", wrap=True)
        value.setMaximumWidth(VALUE_WRAP)
        self.grid.addWidget(value, self._next_row, 1, Qt.AlignmentFlag.AlignTop)
        self._next_row = self._next_row + 1
        self.values[key] = value
        return value

    def add_note(self) -> QLabel:
        """A line of small text across the form (empty until the screen sets it)."""
        note = label("", "note", wrap=True)
        note.setMaximumWidth(340)
        self.grid.addWidget(note, self._next_row, 0, 1, 2)
        self._next_row = self._next_row + 1
        return note

    def add_field_row(self) -> QHBoxLayout:
        """An empty row under the fields (no caption), e.g. for a small button."""
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        self.grid.addWidget(row, self._next_row, 1)
        self._next_row = self._next_row + 1
        return layout

    def add_button_row(self) -> QHBoxLayout:
        row = QWidget()
        layout = QHBoxLayout(row)
        if self.footer is not None:                 # scrollable: pinned below the form
            footer_layout = QVBoxLayout(self.footer)
            footer_layout.setContentsMargins(16, 10, 16, 12)
            footer_layout.addWidget(row)
            layout.setContentsMargins(0, 0, 0, 0)
        else:
            layout.setContentsMargins(0, 10, 0, 0)
            self.grid.addWidget(row, self._next_row, 0, 1, 2)
            self._next_row = self._next_row + 1
        return layout

    def finish(self) -> None:
        """Keep the rows at the top when the panel is taller than the form."""
        self.grid.setRowStretch(self._next_row, 1)

    # --- values ------------------------------------------------------------

    def value(self, key: str) -> str:
        widget = self.fields[key]
        return widget.currentText() if isinstance(widget, QComboBox) else widget.text()

    def set_value(self, key: str, text: Any) -> None:
        widget = self.fields[key]
        text = "" if text is None else str(text)
        if isinstance(widget, ChoiceBox):
            widget.set_text(text)
        else:
            widget.setText(text)

    def get(self) -> dict[str, str]:
        return {key: self.value(key) for key in self._text_keys}

    def set(self, values: dict[str, Any]) -> None:
        for key, text in values.items():
            self.set_value(key, text)

    def clear(self) -> None:
        for key in self._text_keys:
            self.set_value(key, "")

    def set_title(self, title: str) -> None:
        self.title_label.setText(title)

    def show_value(self, key: str, text: str) -> None:
        """Fill a read-only line (add_value), or hide it, caption too, when
        text is ''."""
        self.values[key].setText(text)
        for widget in (self.values[key], self.value_captions[key]):
            widget.setVisible(bool(text))

    # --- unsaved changes -------------------------------------------------------

    def snapshot(self) -> dict[str, Any]:
        """What the fields hold now (tick boxes included; untracked left out)."""
        values: dict[str, Any] = {key: self.value(key) for key in self._text_keys
                                  if key not in self.untracked}
        for key, widget in self.fields.items():
            if isinstance(widget, QCheckBox):
                values[key] = widget.isChecked()
        return values

    def mark_clean(self) -> None:
        """Remember the fields as they are now: nothing to save. Called when
        the form is cleared, a record is loaded into it, or it was saved."""
        self._clean = self.snapshot()

    def is_dirty(self) -> bool:
        """True when a field was changed since mark_clean (unsaved changes)."""
        return self._clean is not None and self.snapshot() != self._clean

    def changed_captions(self) -> list[str]:
        """The captions of the fields changed since mark_clean, in form order."""
        if self._clean is None:
            return []
        now = self.snapshot()
        return [self.captions.get(key, key).split(" (")[0] for key in now
                if now[key] != self._clean.get(key)]

    def watch(self, callback: Callable[[], Any]) -> None:
        """Call callback whenever any field of the form changes."""
        for widget in self.fields.values():
            if isinstance(widget, QCheckBox):
                widget.toggled.connect(lambda checked: callback())
            elif isinstance(widget, QComboBox):
                widget.currentTextChanged.connect(lambda text: callback())
            elif isinstance(widget, ChoiceWithOther):
                widget.choice.currentTextChanged.connect(lambda text: callback())
                widget.other_entry.textChanged.connect(lambda text: callback())
            elif isinstance(widget, DurationField):
                widget.changed.connect(callback)
            elif isinstance(widget, QDateEdit):
                widget.dateChanged.connect(lambda day: callback())
            elif isinstance(widget, QLineEdit):
                widget.textChanged.connect(lambda text: callback())

    def set_hint(self, key: str, text: str) -> None:
        """Change the hint under a field (the field must have been given one)."""
        self.hints[key].setText(text)

    def set_required(self, key: str, caption: str, required: bool) -> None:
        """Show or remove a field's * when whether it is required changes."""
        self.labels[key].setText(caption + (" *" if required else ""))
        self.captions[key] = caption
        self.required[key] = required

    # --- required fields -------------------------------------------------------

    def missing_field(self) -> str | None:
        """The first required (*) field, in form order, that is blank; None
        when every required field is filled in."""
        for key in self._text_keys:
            if self.required.get(key) and self.value(key).strip() == "":
                return key
        return None

    def missing_message(self, key: str) -> str:
        """Names the blank required field and says what to enter."""
        if key in self.required_messages:
            return self.required_messages[key]
        widget = self.fields[key]
        if isinstance(widget, (ChoiceWithOther, DurationField)):
            return widget.missing_message()
        name = self.captions[key].split(" (")[0]          # "Fee (₱)" -> "Fee"
        if isinstance(widget, QComboBox):
            return name + " is required. Please choose one from the " + name + " list."
        return name + " is required. Please fill in the " + name + " field."

    def focus_field(self, key: str) -> None:
        """Put the cursor in a field (scrolled into view if the form scrolls)."""
        widget = self.fields[key]
        target = (widget.focus_target() if isinstance(widget, (ChoiceWithOther, DurationField))
                  else widget)
        if self.scroll_area is not None:
            self.scroll_area.ensureWidgetVisible(target)
        target.setFocus()


class ChoiceFilter:
    """
    A search box above a drop-down list that narrows the list to the choices
    containing the typed text (see matching_choices). It never chooses
    anything itself: the current choice stays chosen (and stays in the list)
    even when it does not match. Enter moves to the list.

    The box is placed on the form's next row (create it just before adding
    the drop-down list, then attach() the list). It is not one of the form's
    values, so Form.get() and Form.clear() leave it alone.
    """

    HINT = "Type part of the reference, client, date or service"

    def __init__(self, form: Form, key: str, caption: str, noun: str,
                 keep_first: tuple[str, ...] = ()) -> None:
        """noun: what the choices are, plural ('appointments'). keep_first:
        choices always listed first, whatever is typed (e.g. 'None')."""
        self.form, self.key, self.noun = form, key, noun
        self.keep_first = list(keep_first)
        self.choices: list[str] = []
        self.combobox: ChoiceBox | None = None
        self.entry = QLineEdit()
        self.entry.setMinimumWidth(FIELD_WIDTH)
        self.entry.setClearButtonEnabled(True)
        form._place_widget(key, caption, False, self.entry, self.HINT)
        form.hints[key].setWordWrap(True)              # never widens the form
        self.entry.textChanged.connect(lambda text: self.apply())
        self.entry.returnPressed.connect(self._go_to_list)

    def attach(self, combobox: ChoiceBox) -> None:
        self.combobox = combobox
        self.apply()

    def set_choices(self, choices: list[str], keep: str | None = None) -> None:
        """Give the full list (after a reload); the search is applied to it.
        keep: the choice to keep chosen (default: the one chosen now)."""
        self.choices = list(choices)
        self.apply(keep)

    def matches(self) -> list[str]:
        return matching_choices(self.choices, self.entry.text())

    def apply(self, keep: str | None = None) -> None:
        """Narrow the list to the search. keep: the choice to keep chosen and
        listed even if it does not match (default: the one chosen now)."""
        if self.combobox is None:
            return
        found = self.matches()
        current = self.combobox.currentText() if keep is None else keep
        shown = [choice for choice in self.choices if choice in found or choice == current]
        self.combobox.set_values(self.keep_first + shown)
        if keep is not None:
            self.combobox.set_text(keep)
        total = len(self.choices)
        if not self.entry.text().strip():
            hint = self.HINT
        elif not found:
            hint = "No " + self.noun + " match. Clear the search to see all " + str(total) + "."
        else:
            hint = str(len(found)) + " of " + str(total) + " " + self.noun + " match"
        self.form.set_hint(self.key, hint)

    def clear(self) -> None:
        self.entry.setText("")

    def _go_to_list(self) -> None:
        if self.combobox is not None:
            self.combobox.setFocus()


def make_button(text: str, slot: Callable[[], Any], kind: str = "secondary") -> QPushButton:
    """kind: 'primary' (the main action), 'secondary' or 'danger'."""
    button = QPushButton(text)
    button.setProperty("kind", kind)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setAutoDefault(False)
    button.clicked.connect(lambda checked=False: slot())
    return button


def add_buttons(layout: QHBoxLayout, *buttons: QPushButton, stretch: bool = True) -> None:
    for button in buttons:
        layout.addWidget(button)
    if stretch:
        layout.addStretch(1)


def search_entry(width: int, on_enter: Callable[[], Any]) -> QLineEdit:
    entry = QLineEdit()
    entry.setFixedWidth(width)
    entry.returnPressed.connect(on_enter)
    return entry


def hbox(*, margins: tuple[int, int, int, int] = (0, 0, 0, 0),
         spacing: int = 8) -> tuple[QWidget, QHBoxLayout]:
    widget = QWidget()
    layout = QHBoxLayout(widget)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    return widget, layout


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

class Page(QFrame):
    """A page in the content area. Built once; refresh() runs each time it opens."""

    title = ""

    def __init__(self, app: SchedrynApp) -> None:
        super().__init__()
        set_role(self, "page")
        self.app = app

    def refresh(self) -> None:
        """Reload what the page shows. Pages with nothing to reload keep this."""


class DashboardPage(Page):
    """Today's appointments, the Pending and Confirmed counts, today's schedule."""

    title = "Dashboard"

    # (key, caption, stripe and value colour)
    CARDS = (
        ("today", "TODAY'S APPOINTMENTS", NAVY),
        ("pending", "PENDING", STATUS_COLOURS["Pending"]),
        ("confirmed", "CONFIRMED", STATUS_COLOURS["Confirmed"]),
    )
    COLUMNS = (
        ("time", "Time", 110),
        ("reference", "Reference", 150),
        ("client", "Client", 180),
        ("service", "Legal Service", 190),
        ("matter", "Legal Matter", 220),
        ("status", "Status", 100),
    )

    def __init__(self, app: SchedrynApp) -> None:
        super().__init__(app)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(PAGE_PADDING, PAGE_PADDING, PAGE_PADDING, PAGE_PADDING)
        layout.setSpacing(0)
        cards, cards_layout = hbox(spacing=10)
        self.card_values: dict[str, QLabel] = {}
        for key, caption, colour in self.CARDS:
            card, value = self._make_card(caption, colour)
            cards_layout.addWidget(card, 1)
            self.card_values[key] = value
        layout.addWidget(cards)
        layout.addSpacing(18)
        layout.addWidget(label("Today's Schedule", "section"))
        layout.addSpacing(6)
        self.table = Table(self.COLUMNS)
        layout.addWidget(self.table, 1)

    def _make_card(self, caption: str, colour: str) -> tuple[QFrame, QLabel]:
        """A white card with a coloured stripe; returns it and its value label."""
        card = set_role(QFrame(), "card")
        row = QHBoxLayout(card)
        row.setContentsMargins(1, 1, 1, 1)
        row.setSpacing(0)
        stripe = QFrame()
        stripe.setFixedWidth(5)
        stripe.setStyleSheet("background: " + colour + "; border: none;")
        row.addWidget(stripe)
        body = QVBoxLayout()
        body.setContentsMargins(14, 10, 14, 10)
        body.setSpacing(2)
        body.addWidget(label(caption, "cardCaption"))
        value = label("0", "cardValue")
        set_colour(value, colour)
        body.addWidget(value)
        row.addLayout(body, 1)
        return card, value

    def refresh(self) -> None:
        connection = self.app.connection
        today = self.app.today().isoformat()

        def load() -> tuple[list[dict], list[dict]]:
            return (appointment_manager.list_appointments(connection, appointment_date=today),
                    appointment_manager.list_appointments(connection))

        loaded = self.app.run_action(load)
        if loaded is None:
            return                      # the problem has been shown; keep what is there
        todays, everything = loaded

        # Cancelled appointments no longer take place, so they are left out of
        # today's count and schedule (they stay visible in Appointment Management).
        schedule = [a for a in todays if a["status"] != "Cancelled"]
        self.card_values["today"].setText(str(len(schedule)))
        self.card_values["pending"].setText(
            str(sum(1 for a in everything if a["status"] == "Pending")))
        self.card_values["confirmed"].setText(
            str(sum(1 for a in everything if a["status"] == "Confirmed")))
        self.table.fill([
            (a["appointment_id"],
             (a["start_time"] + " – " + a["end_time"], a["appointment_reference"],
              a["client_name"], a["service_name"], a["legal_matter"], a["status"]),
             a["status"])
            for a in schedule])
        self.table.set_note("" if schedule else "No appointments today.")


class EditableListTab(QFrame):
    """
    Shared look and behaviour of the Clients and Legal Services tabs: a form
    on the left and a column with the table on the right.

    New mode (the form is empty): Add and Clear. Clicking a row once loads
    that record into the form in Edit mode: Save Changes and Cancel Edit, and
    Add is greyed out, so the open record cannot be added a second time by
    mistake. Adding saves after a confirmation, then clears the form back to
    New mode without selecting the new record. Saving changes asks first and
    keeps the record selected. Clear, Cancel Edit and clicking another row
    ask before throwing away unsaved typing (and only then).
    """

    NOUN = "record"                   # 'client' (in questions and messages)
    NEW_TITLE = "New Record"          # the form's title in New mode

    def __init__(self, app: SchedrynApp) -> None:
        super().__init__()
        set_role(self, "page")
        self.app = app
        self.selected_id: int | None = None
        self.selected_name = ""
        self.form: Form
        self.table: Table
        self.columns_layout = QHBoxLayout(self)
        self.columns_layout.setContentsMargins(PAGE_PADDING, PAGE_PADDING,
                                               PAGE_PADDING, PAGE_PADDING)
        self.columns_layout.setSpacing(12)

    def _update_edit_buttons(self, add_button: QPushButton, save_button: QPushButton,
                             clear_button: QPushButton) -> None:
        """New mode: Add and Clear. Edit mode: Save Changes and Cancel Edit."""
        editing = self.selected_id is not None
        add_button.setEnabled(not editing)
        save_button.setEnabled(editing)
        clear_button.setText("Cancel Edit" if editing else "Clear")

    # --- unsaved changes -----------------------------------------------------

    def form_place(self) -> str:
        """Where unsaved changes would be, for the questions."""
        if self.selected_id is None:
            return "the " + self.NEW_TITLE + " form"
        return "the " + self.NOUN + " form (editing " + self.selected_name + ")"

    def unsaved_description(self) -> str | None:
        """Where there are unsaved changes, or None (see SchedrynApp.closeEvent)."""
        return self.form_place() if self.form.is_dirty() else None

    def _may_discard(self) -> bool:
        """True when nothing typed would be lost, or the lawyer chose to discard it."""
        return not self.form.is_dirty() or ask_discard_changes(self.app, self.form_place())

    def _on_table_select(self) -> None:
        """One click on a row loads that record for editing."""
        row_id = self.table.selected_id()
        if row_id is None or row_id == self.selected_id:
            return
        if not self._may_discard():
            # Keep editing: the record being edited stays selected (or none).
            if self.selected_id is None:
                self.table.clear_selection()
            else:
                self.table.select_id(self.selected_id)
            self.app.set_status("Your changes were kept in " + self.form_place()
                                + "; nothing was saved.")
            return
        self.select_record(row_id)

    def select_record(self, row_id: int) -> None:
        raise NotImplementedError

    def clear(self) -> None:
        """Clear (New mode) or Cancel Edit (Edit mode): back to an empty New
        form. Asks first when unsaved changes would be lost."""
        if not self._may_discard():
            return
        editing = self.selected_id is not None
        self.reset_form()
        self.app.set_status("Edit cancelled. Nothing was saved." if editing
                            else "Form cleared.")

    def reset_form(self) -> None:
        """Empty the form in New mode and clear the table selection (no question)."""
        raise NotImplementedError

    def _no_changes(self) -> None:
        show_info(self.app, "No changes to save", "There are no changes to save.")


class ClientsTab(EditableListTab):
    """
    Clients: the add/update form on the left; the search bar, the client
    table and the selected client's appointment history on the right.
    Clicking a client once loads it into the form for editing.
    """

    NOUN = "client"
    NEW_TITLE = "New Client"
    COLUMNS = (
        ("name", "Name", 170),
        ("type", "Client Type", 150),
        ("contact", "Contact", 110),
        ("email", "E-mail", 190),
    )
    # Status sits beside the reference, so both are read together.
    HISTORY_COLUMNS = (
        ("date", "Date", 80),
        ("time", "Time", 90),
        ("reference", "Reference", 125),
        ("status", "Status", 75),
        ("service", "Legal Service", 130),
        ("matter", "Legal Matter", 105),
    )

    def __init__(self, app: SchedrynApp) -> None:
        super().__init__(app)

        self.form = Form(app, self.NEW_TITLE)
        self.form.add_entry("name", "Name", required=True)
        self.form.add_choice("client_type", "Client type", database.CLIENT_TYPES,
                             required=True)
        self.form.add_entry("contact", "Contact", required=True,
                            hint="e.g. 0917 123 4567 or (02) 8123 4567")
        self.form.add_entry("email", "E-mail")
        self.form.add_entry("address", "Address")
        self.form.add_value("created", "Added on")       # Edit mode only
        self.form.required_messages["contact"] = (
            "Contact is required. Please enter a mobile or landline number "
            "(for example 0917 123 4567 or (02) 8123 4567).")
        self.add_button = make_button("Add Client", self.add, "primary")
        self.save_button = make_button("Save Changes", self.save_changes)
        self.clear_button = make_button("Clear", self.clear)
        add_buttons(self.form.add_button_row(), self.add_button, self.save_button,
                    self.clear_button)
        self.form.finish()
        self.columns_layout.addWidget(self.form.panel)

        right = QVBoxLayout()
        right.setSpacing(0)
        bar, bar_layout = hbox()
        bar_layout.addWidget(label("Search by name"))
        self.search_entry = search_entry(220, self.search)
        bar_layout.addWidget(self.search_entry)
        add_buttons(bar_layout, make_button("Search", self.search),
                    make_button("Show All", self.show_all))
        right.addWidget(bar)
        right.addSpacing(8)
        self.table = Table(self.COLUMNS)
        self.table.itemSelectionChanged.connect(self._on_table_select)
        right.addWidget(self.table, 3)
        right.addSpacing(14)
        self.history_title = label("Appointment History", "section")
        right.addWidget(self.history_title)
        right.addSpacing(6)
        self.history_table = Table(self.HISTORY_COLUMNS)
        right.addWidget(self.history_table, 2)
        self.columns_layout.addLayout(right, 1)

        self.reset_form()

    # --- loading -----------------------------------------------------------

    def refresh(self) -> None:
        """Reload the table (keeping the search and selection). The form keeps
        whatever is being typed."""
        clients = self.app.run_action(client_manager.list_clients, self.app.connection,
                                      self.search_entry.text())
        if clients is None:
            return
        self.table.fill([
            (c["client_id"], (c["name"], c["client_type"], c["contact"], c["email"] or ""), "")
            for c in clients])
        if clients:
            self.table.set_note("")
        elif self.search_entry.text().strip():
            self.table.set_note("No client name matches your search.")
        else:
            self.table.set_note("No clients yet. Add one with the form.")
        if self.selected_id is not None:
            self.table.select_id(self.selected_id)
        self._show_history()

    def search(self) -> None:
        self.refresh()

    def show_all(self) -> None:
        self.search_entry.setText("")
        self.refresh()

    def select_record(self, row_id: int) -> None:
        self.select_client(row_id)

    def select_client(self, client_id: int) -> None:
        """Load a client into the form for editing and show their appointments."""
        client = self.app.run_action(client_manager.get_client, self.app.connection,
                                     client_id)
        if client is None:
            return
        self.selected_id = client_id
        self._load_form(client)
        self.table.select_id(client_id)
        self._update_buttons()
        self._show_history()

    def _load_form(self, client: dict) -> None:
        """Show a saved client in the form (Edit mode); nothing is unsaved."""
        self.selected_name = client["name"]
        self.form.set({key: client[key]
                       for key in ("name", "client_type", "contact", "email", "address")})
        self.form.set_title("Edit Client")
        self.form.show_value("created", format_timestamp(client["created_at"]))
        self.form.mark_clean()

    def _show_history(self) -> None:
        if self.selected_id is None:
            self.history_title.setText("Appointment History")
            self.history_table.fill([])
            self.history_table.set_note("Select a client to see their appointments.")
            return
        appointments = self.app.run_action(appointment_manager.list_appointments,
                                           self.app.connection, client_id=self.selected_id)
        if appointments is None:
            return
        self.history_title.setText("Appointment History — " + self.selected_name)
        self.history_table.fill([
            (a["appointment_id"],
             (a["appointment_date"], a["start_time"] + " – " + a["end_time"],
              a["appointment_reference"], a["status"], a["service_name"],
              a["legal_matter"]),
             a["status"])
            for a in appointments])
        self.history_table.set_note(
            "" if appointments else "No appointments for this client yet.")

    # --- saving ------------------------------------------------------------

    def _check_form(self) -> tuple[dict[str, str], dict] | None:
        """The typed values and the client as it would be saved, or None if a
        required field is blank or a detail is not valid (already shown)."""
        if not self.app.check_required(self.form):
            return None                              # warning shown; form kept as typed
        values = self.form.get()
        checked = self.app.run_action(
            client_manager.check_client, values["name"], values["client_type"],
            values["contact"], values["email"], values["address"])
        return None if checked is None else (values, checked)

    def add(self) -> None:
        if self.selected_id is not None:            # the button is greyed out then
            self.app.show_warning("A client is open for editing. Use Save Changes, "
                                  "or Cancel Edit to start a new client.")
            return
        checked = self._check_form()
        if checked is None:
            return
        values, client = checked                     # checked: saved at once, no question
        client = self.app.run_action(
            client_manager.add_client, self.app.connection, values["name"],
            values["client_type"], values["contact"], values["email"], values["address"],
            now=self.app.clock())
        if client is None:
            return                                  # warning shown; form kept as typed
        self.app.set_status("Client " + client["name"] + " added.")
        self.search_entry.setText("")               # so the new client is listed
        self.reset_form()                           # ready for the next client
        self.refresh()
        show_success(self.app, "Client added successfully.")

    def save_changes(self) -> None:
        if self.selected_id is None:
            return
        checked = self._check_form()
        if checked is None:
            return
        values, client = checked
        if not self.form.is_dirty():
            self._no_changes()
            return
        if not confirm_save_changes(self.app):
            self.app.set_status("Changes not saved. You are still editing "
                                + self.selected_name + ".")
            return
        client = self.app.run_action(
            client_manager.update_client, self.app.connection, self.selected_id,
            values["name"], values["client_type"], values["contact"], values["email"],
            values["address"])
        if client is None:
            return                                  # warning shown; form kept as typed
        self.app.set_status("Client " + client["name"] + " updated.")
        self._load_form(client)                     # the saved (cleaned) details
        self.refresh()                              # the client stays selected
        show_success(self.app, "Client updated successfully.")

    def reset_form(self) -> None:
        """Empty the form for a new client (New mode); nothing is selected."""
        self.selected_id = None
        self.selected_name = ""
        self.form.clear()
        self.form.set_title(self.NEW_TITLE)
        self.form.show_value("created", "")
        self.table.clear_selection()
        self._update_buttons()
        self._show_history()
        self.form.mark_clean()

    def _update_buttons(self) -> None:
        self._update_edit_buttons(self.add_button, self.save_button, self.clear_button)


class ServicesTab(EditableListTab):
    """
    Legal services: the add/update form on the left; the table of all
    services (active and inactive) with Activate/Deactivate on the right.
    Clicking a service once loads it into the form for editing.
    """

    NOUN = "legal service"
    NEW_TITLE = "New Legal Service"
    # Status sits beside the service name, so both are read together.
    COLUMNS = (
        ("name", "Legal Service", 210),
        ("status", "Status", 80),
        ("category", "Category", 165),
        ("fee", "Fee", 95),
        ("duration", "Duration", 80),
    )

    def __init__(self, app: SchedrynApp) -> None:
        super().__init__(app)
        self.services: dict[int, dict] = {}         # last loaded, by service_id

        self.form = Form(app, self.NEW_TITLE)
        self.form.add_entry("name", "Name", required=True)
        self.form.add_choice("category", "Category", database.SERVICE_CATEGORIES,
                             required=True)
        self.form.add_entry("fee", "Fee (₱)", required=True,
                            hint="In pesos, e.g. 1500 or 1,500.50")
        self.form.add_duration("duration", "Duration", required=True,
                               hint="A usual duration, or Custom for any number of minutes")
        self.form.add_value("created", "Added on")       # Edit mode only
        self.form.required_messages.update({
            "fee": "Fee is required. Please enter the fee in pesos "
                   "(for example 1500 or 1,500.50)."})
        self.add_button = make_button("Add Service", self.add, "primary")
        self.save_button = make_button("Save Changes", self.save_changes)
        self.clear_button = make_button("Clear", self.clear)
        add_buttons(self.form.add_button_row(), self.add_button, self.save_button,
                    self.clear_button)
        self.form.finish()
        self.columns_layout.addWidget(self.form.panel)

        right = QVBoxLayout()
        right.setSpacing(8)
        self.table = Table(self.COLUMNS)
        self.table.itemSelectionChanged.connect(self._on_table_select)
        right.addWidget(self.table, 1)
        actions, actions_layout = hbox()
        self.activate_button = make_button("Activate", lambda: self.change_status(True))
        self.deactivate_button = make_button("Deactivate", lambda: self.change_status(False))
        add_buttons(actions_layout, self.activate_button, self.deactivate_button)
        right.addWidget(actions)
        self.columns_layout.addLayout(right, 1)
        self.reset_form()

    # --- loading -----------------------------------------------------------

    def refresh(self) -> None:
        services = self.app.run_action(service_manager.list_services, self.app.connection)
        if services is None:
            return
        self.services = {s["service_id"]: s for s in services}
        self.table.fill([
            (s["service_id"],
             (s["name"], s["status"], s["category"], format_pesos(s["price_centavos"]),
              str(s["duration_min"]) + " min"),
             s["status"])
            for s in services])
        self.table.set_note("" if services else "No legal services yet. Add one with the form.")
        if self.selected_id is not None:
            self.table.select_id(self.selected_id)
        self._update_buttons()

    def select_record(self, row_id: int) -> None:
        self.select_service(row_id)

    def select_service(self, service_id: int) -> None:
        """Load a service into the form for editing."""
        service = self.app.run_action(service_manager.get_service, self.app.connection,
                                      service_id)
        if service is None:
            return
        self.selected_id = service_id
        self.services[service_id] = service
        self._load_form(service)
        self.table.select_id(service_id)
        self._update_buttons()

    def _load_form(self, service: dict) -> None:
        """Show a saved service in the form (Edit mode); nothing is unsaved. A
        duration that is not one of the usual ones is shown under Custom."""
        self.selected_name = service["name"]
        self.form.set({"name": service["name"], "category": service["category"],
                       "fee": amount_text(service["price_centavos"]),
                       "duration": service["duration_min"]})
        self.form.set_title("Edit Legal Service")
        self.form.show_value("created", format_timestamp(service["created_at"]))
        self.form.mark_clean()

    # --- saving ------------------------------------------------------------

    def _check_form(self) -> tuple[dict[str, str], dict] | None:
        """The typed values and the service as it would be saved, or None if
        a required field is blank or a detail is not valid (already shown)."""
        if not self.app.check_required(self.form):
            return None
        values = self.form.get()
        checked = self.app.run_action(
            service_manager.check_service, self.app.connection, values["name"],
            values["category"], values["fee"], values["duration"], self.selected_id)
        return None if checked is None else (values, checked)

    def add(self) -> None:
        if self.selected_id is not None:            # the button is greyed out then
            self.app.show_warning("A legal service is open for editing. Use Save "
                                  "Changes, or Cancel Edit to start a new service.")
            return
        checked = self._check_form()
        if checked is None:
            return
        values, service = checked                    # checked: saved at once, no question
        service = self.app.run_action(
            service_manager.add_service, self.app.connection, values["name"],
            values["category"], values["fee"], values["duration"], now=self.app.clock())
        if service is None:
            return
        self.app.set_status("Legal service " + service["name"] + " added.")
        self.reset_form()                           # ready for the next service
        self.refresh()
        show_success(self.app, "Legal service added successfully.")

    def save_changes(self) -> None:
        if self.selected_id is None:
            return
        checked = self._check_form()
        if checked is None:
            return
        values, service = checked
        if not self.form.is_dirty():
            self._no_changes()
            return
        if not confirm_save_changes(self.app):
            self.app.set_status("Changes not saved. You are still editing "
                                + self.selected_name + ".")
            return
        service = self.app.run_action(
            service_manager.update_service, self.app.connection, self.selected_id,
            values["name"], values["category"], values["fee"], values["duration"])
        if service is None:
            return
        self.app.set_status("Legal service " + service["name"] + " updated.")
        self.services[self.selected_id] = service
        self._load_form(service)
        self.refresh()                              # the service stays selected
        show_success(self.app, "Legal service updated successfully.")

    def change_status(self, activate: bool) -> None:
        """Activate or Deactivate the selected service, after a confirmation."""
        if self.selected_id is None:
            return
        service = self.app.run_action(service_manager.check_status_change,
                                      self.app.connection, self.selected_id, activate)
        if service is None:
            return                                  # e.g. already active; nothing changed
        name = service["name"]
        if activate:
            asked = confirm(self.app, "Activate legal service",
                            "Activate " + name + "?", "Activate")
        else:
            asked = confirm(self.app, "Deactivate legal service",
                            "Deactivate " + name + "?\n\nIt will not be offered for new "
                            "appointments; booked appointments keep it.",
                            "Deactivate", warning=True)
        if not asked:
            self.app.set_status(name + " was not changed. It is still "
                                + service["status"].lower() + ".")
            return
        action = (service_manager.activate_service if activate
                  else service_manager.deactivate_service)
        service = self.app.run_action(action, self.app.connection, self.selected_id)
        if service is None:
            return
        status = service["status"].lower()
        self.app.set_status("Legal service " + service["name"] + " is now " + status + ".")
        self.refresh()
        show_success(self.app, "Legal service " + ("activated" if activate else "deactivated")
                     + " successfully.")

    def reset_form(self) -> None:
        """Empty the form for a new service (New mode); nothing is selected."""
        self.selected_id = None
        self.selected_name = ""
        self.form.clear()
        self.form.set_title(self.NEW_TITLE)
        self.form.show_value("created", "")
        self.table.clear_selection()
        self._update_buttons()
        self.form.mark_clean()

    def _update_buttons(self) -> None:
        """Grey out actions that do not apply (the managers still check)."""
        self._update_edit_buttons(self.add_button, self.save_button, self.clear_button)
        status = self.services.get(self.selected_id, {}).get("status")
        self.activate_button.setEnabled(status == "Inactive")
        self.deactivate_button.setEnabled(status == "Active")


class AppointmentsTab(QFrame):
    """
    Appointments: the booking form on the left; the search bar, the
    appointment table and the selected appointment's details (with its
    payment summary, Reschedule and the status actions) on the right.

    Every rule (office hours, overlaps, conflicts of interest, which status
    changes are allowed, no cancelling once paid or linked to a notarial
    entry) is checked by appointment_manager. Buttons that cannot apply are
    greyed out only as a hint; the manager still decides.

    Booking, rescheduling and every status change are checked first
    (appointment_manager.check_...), then confirmed, then saved, and only then
    is success shown. A possible conflict of interest is part of the booking
    question, so booking asks once. After booking, the form is cleared and
    nothing is selected.
    """

    # Status sits beside the reference, so both are read together.
    COLUMNS = (
        ("reference", "Reference", 135),
        ("status", "Status", 85),
        ("date", "Date", 85),
        ("time", "Time", 95),
        ("client", "Client", 140),
        ("service", "Legal Service", 150),
        ("matter", "Legal Matter", 150),
        ("fee", "Fee", 90),
        ("payment", "Payment", 105),
    )
    NO_SERVICE_HINT = "Choose a service to see its fee and duration"
    NO_SELECTION_TITLE = "Select an appointment to see its details"
    # (key, caption) for the two columns of the details panel
    DETAILS_LEFT = (("client", "Client"), ("service", "Legal service"),
                    ("when", "Date and time"), ("matter", "Legal matter"),
                    ("adverse", "Adverse party"), ("booked", "Booked on"))
    DETAILS_RIGHT = (("fee", "Fee"), ("paid", "Total paid"), ("balance", "Balance"),
                     ("payment", "Payment status"), ("conflict", "Conflict check"))

    def __init__(self, app: SchedrynApp) -> None:
        super().__init__()
        set_role(self, "page")
        self.app = app
        self.selected_id: int | None = None
        self.current: dict | None = None             # the selected appointment
        self.client_choices: dict[str, int] = {}     # drop-down text -> client_id
        self.service_choices: dict[str, dict] = {}   # service name -> active service
        columns = QHBoxLayout(self)
        columns.setContentsMargins(PAGE_PADDING, PAGE_PADDING, PAGE_PADDING, PAGE_PADDING)
        columns.setSpacing(12)

        # Booking form (left)
        self.form = Form(app, "New Appointment")
        self.form.add_choice("client", "Client", (), required=True,
                             hint="New clients are added in the Clients tab")
        service_field = self.form.add_choice("service", "Legal service", (), required=True,
                                             hint=self.NO_SERVICE_HINT)
        service_field.currentTextChanged.connect(lambda text: self._show_service_details())
        self.form.add_choice_with_other(
            "legal_matter", "Legal matter", appointment_manager.LEGAL_MATTER_CHOICES,
            appointment_manager.OTHER_LEGAL_MATTER, required=True,
            hint="Not listed? Choose " + appointment_manager.OTHER_LEGAL_MATTER
                 + " and type it")
        self.form.add_entry("adverse_party", "Adverse party",
                            hint="Optional; checked for conflicts of interest")
        self.form.add_date("date", "Date", earliest=app.today(), required=True,
                           hint="Click the calendar to choose; YYYY-MM-DD")
        self.form.add_entry("start_time", "Start time", required=True,
                            hint="24-hour HH:MM; office hours "
                                 + appointment_manager.OFFICE_OPENS + "–"
                                 + appointment_manager.OFFICE_CLOSES)
        self.form.required_messages.update({
            "client": "Client is required. Please select a client before booking the "
                      "appointment. (New clients are added in the Clients tab.)",
            "service": "Legal service is required. Please select a legal service.",
            "date": "Appointment date is required. Please select a date.",
            "start_time": "Start time is required. Please enter a valid start time in "
                          "24-hour HH:MM format (for example 09:30), within office hours "
                          + appointment_manager.OFFICE_OPENS + "–"
                          + appointment_manager.OFFICE_CLOSES + "."})
        self.book_button = make_button("Book Appointment", self.book, "primary")
        self.clear_button = make_button("Clear", self.clear_form)
        add_buttons(self.form.add_button_row(), self.book_button, self.clear_button)
        self.form.finish()
        columns.addWidget(self.form.panel)

        # Search bar, table and details (right)
        right = QVBoxLayout()
        right.setSpacing(0)
        bar, bar_layout = hbox()
        bar_layout.addWidget(label("Client or reference"))
        self.search_entry = search_entry(130, self.search)
        bar_layout.addWidget(self.search_entry)
        bar_layout.addSpacing(4)
        bar_layout.addWidget(label("Date"))
        self.date_filter_entry = search_entry(100, self.search)
        bar_layout.addWidget(self.date_filter_entry)
        add_buttons(bar_layout, make_button("Search", self.search),
                    make_button("Show All", self.show_all))
        right.addWidget(bar)
        right.addSpacing(8)
        self.table = Table(self.COLUMNS)
        self.table.itemSelectionChanged.connect(self._on_table_select)
        right.addWidget(self.table, 1)
        right.addSpacing(10)
        right.addWidget(self._build_details())
        columns.addLayout(right, 1)
        self._show_details()
        self.form.mark_clean()

    def _build_details(self) -> QFrame:
        panel = set_role(QFrame(), "panel")
        body = QGridLayout(panel)
        body.setContentsMargins(14, 10, 14, 10)
        body.setHorizontalSpacing(8)
        body.setVerticalSpacing(2)
        body.setColumnStretch(1, 1)
        body.setColumnStretch(3, 1)

        header, header_layout = hbox(spacing=10)
        self.details_title = label("", "formTitle")
        self.details_status = label("", "formTitle")
        header_layout.addWidget(self.details_title)
        header_layout.addWidget(self.details_status)
        header_layout.addStretch(1)
        body.addWidget(header, 0, 0, 1, 4)

        self.details_values: dict[str, QLabel] = {}
        for column, items in ((0, self.DETAILS_LEFT), (2, self.DETAILS_RIGHT)):
            for row, (key, caption) in enumerate(items, start=1):
                caption_label = label(caption, "caption")
                if column == 2:
                    caption_label.setContentsMargins(18, 0, 0, 0)
                body.addWidget(caption_label, row, column, Qt.AlignmentFlag.AlignTop)
                value = label("", wrap=True)
                value.setMaximumWidth(VALUE_WRAP)
                body.addWidget(value, row, column + 1, Qt.AlignmentFlag.AlignTop)
                self.details_values[key] = value

        reschedule, reschedule_layout = hbox(margins=(0, 10, 0, 0), spacing=6)
        reschedule_layout.addWidget(label("Reschedule to"))
        self.new_date_entry = DateField(self.app.today())
        self.new_date_entry.setFixedWidth(130)
        self.new_time_entry = search_entry(60, self.reschedule)
        self.reschedule_button = make_button("Reschedule", self.reschedule)
        for widget in (self.new_date_entry, self.new_time_entry, self.reschedule_button):
            reschedule_layout.addWidget(widget)
        reschedule_layout.addWidget(label("Date from the calendar; time HH:MM", "hint"))
        reschedule_layout.addStretch(1)
        next_row = max(len(self.DETAILS_LEFT), len(self.DETAILS_RIGHT)) + 1
        body.addWidget(reschedule, next_row, 0, 1, 4)

        actions, actions_layout = hbox(margins=(0, 10, 0, 0))
        self.confirm_button = make_button("Confirm", self.confirm, "primary")
        self.complete_button = make_button("Complete", self.complete)
        self.cancel_button = make_button("Cancel Appointment", self.cancel, "danger")
        add_buttons(actions_layout, self.confirm_button, self.complete_button,
                    self.cancel_button)
        body.addWidget(actions, next_row + 1, 0, 1, 4)
        # Says why Cancel is greyed out for an open appointment; on its own line.
        self.cancel_note = label("", "hint", wrap=True)
        body.addWidget(self.cancel_note, next_row + 2, 0, 1, 4)
        self.cancel_note.hide()
        return panel

    # --- loading -----------------------------------------------------------

    def refresh(self) -> None:
        """Reload the drop-down lists, the table and the details. What is
        being typed in the form is kept. Stops at the first problem, so a
        database error is reported once."""
        unchanged = not self.form.is_dirty()
        self._set_earliest_dates()
        if self._load_choices() and self._load_table():
            self._show_details()
        if unchanged:
            # A new day can move the date field on; that is not typing.
            self.form.mark_clean()

    def _set_earliest_dates(self) -> None:
        """Past days cannot be picked in the calendars (the manager refuses
        them too). Updated on every refresh, so a window left open overnight
        moves on to the new day."""
        today = self.app.today()
        self.form.fields["date"].set_earliest(today)
        self.new_date_entry.set_earliest(today)

    def _load_choices(self) -> bool:
        connection = self.app.connection
        loaded = self.app.run_action(lambda: (
            client_manager.list_clients(connection),
            service_manager.list_services(connection, active_only=True)))
        if loaded is None:
            return False
        clients, services = loaded

        # Client: "name · contact"; the ID is added only if that is not unique.
        chosen_client = self.client_choices.get(self.form.value("client"))
        labels = [c["name"] + " · " + c["contact"] for c in clients]
        repeated = {text for text in labels if labels.count(text) > 1}
        self.client_choices = {}
        for client, text in zip(clients, labels):
            if text in repeated:
                text = text + " · #" + str(client["client_id"])
            self.client_choices[text] = client["client_id"]
        client_field: ChoiceBox = self.form.fields["client"]
        client_field.set_values(list(self.client_choices))
        client_field.set_text(next((text for text, client_id in self.client_choices.items()
                                    if client_id == chosen_client), ""))

        # Service: only active services can be booked.
        chosen_service = self.service_choices.get(
            self.form.value("service"), {}).get("service_id")
        self.service_choices = {s["name"]: s for s in services}
        service_field: ChoiceBox = self.form.fields["service"]
        service_field.set_values(list(self.service_choices))
        service_field.set_text(next((name for name, s in self.service_choices.items()
                                     if s["service_id"] == chosen_service), ""))
        self._show_service_details()
        return True

    def _show_service_details(self) -> None:
        service = self.service_choices.get(self.form.value("service"))
        if service is None:
            self.form.set_hint("service", self.NO_SERVICE_HINT)
        else:
            self.form.set_hint("service", "Fee " + format_pesos(service["price_centavos"])
                               + " · " + str(service["duration_min"]) + " minutes")

    def _load_table(self) -> bool:
        connection = self.app.connection
        search_text = self.search_entry.text()
        appointment_date = self.date_filter_entry.text()

        def load() -> tuple[list[dict], dict[int, dict]]:
            appointments = appointment_manager.list_appointments(
                connection, search_text, appointment_date)
            return appointments, transaction_manager.get_payment_summaries(
                connection, appointments)

        loaded = self.app.run_action(load)
        if loaded is None:
            return False                 # e.g. a date filter that is not a real date
        appointments, summaries = loaded
        rows = []
        for a in appointments:
            cells = {
                "reference": a["appointment_reference"],
                "status": a["status"],
                "date": a["appointment_date"],
                "time": a["start_time"] + " – " + a["end_time"],
                "client": a["client_name"],
                "service": a["service_name"],
                "matter": a["legal_matter"],
                "fee": format_pesos(a["fee_centavos"]),
                "payment": summaries[a["appointment_id"]]["payment_status"],
            }
            rows.append((a["appointment_id"], tuple(cells[key] for key in self.table.keys),
                         a["status"]))
        self.table.fill(rows)
        if appointments:
            self.table.set_note("")
        elif search_text.strip() or appointment_date.strip():
            self.table.set_note("No appointments match your search.")
        else:
            self.table.set_note("No appointments yet. Book one with the form.")
        if self.selected_id is not None:
            self.table.select_id(self.selected_id)
        return True

    def search(self) -> None:
        self._load_table()

    def show_all(self) -> None:
        self.search_entry.setText("")
        self.date_filter_entry.setText("")
        self._load_table()

    def _on_table_select(self) -> None:
        appointment_id = self.table.selected_id()
        if appointment_id is not None and appointment_id != self.selected_id:
            self.select_appointment(appointment_id)

    def select_appointment(self, appointment_id: int) -> None:
        """Show an appointment's details and payment summary."""
        self.selected_id = appointment_id
        self.table.select_id(appointment_id)
        self._show_details(reset_reschedule=True)

    def enabled_actions(self) -> dict[str, bool]:
        return {"confirm": self.confirm_button.isEnabled(),
                "complete": self.complete_button.isEnabled(),
                "reschedule": self.reschedule_button.isEnabled(),
                "cancel": self.cancel_button.isEnabled()}

    def _show_details(self, reset_reschedule: bool = False) -> None:
        if self.selected_id is None:
            self.current = None
            self.details_title.setText(self.NO_SELECTION_TITLE)
            self.details_status.setText("")
            for value in self.details_values.values():
                value.setText("")
            self.new_date_entry.setText("")
            self.new_time_entry.setText("")
            for button in (self.confirm_button, self.complete_button,
                           self.reschedule_button, self.cancel_button):
                button.setEnabled(False)
            self._show_cancel_note("")
            return

        connection, appointment_id = self.app.connection, self.selected_id
        loaded = self.app.run_action(lambda: (
            appointment_manager.get_appointment(connection, appointment_id),
            transaction_manager.get_payment_summary(connection, appointment_id),
            appointment_manager.cancellation_block_reason(connection, appointment_id)))
        if loaded is None:
            return
        appointment, summary, cancel_block = loaded
        self.current = appointment
        status = appointment["status"]
        self.details_title.setText(appointment["appointment_reference"])
        self.details_status.setText(status)
        set_colour(self.details_status, STATUS_COLOURS.get(status, TEXT_DARK))
        texts = {
            "client": appointment["client_name"],
            "service": appointment["service_name"],
            "when": (appointment["appointment_date"] + ", " + appointment["start_time"]
                     + " – " + appointment["end_time"]),
            "matter": appointment["legal_matter"],
            "adverse": appointment["adverse_party"] or "None",
            "booked": format_timestamp(appointment["created_at"]),
            "fee": format_pesos(summary["fee_centavos"]),
            "paid": format_pesos(summary["total_paid_centavos"]),
            "balance": format_pesos(summary["balance_centavos"]),
            "payment": summary["payment_status"],
            "conflict": appointment["conflict_check"],
        }
        for key, text in texts.items():
            self.details_values[key].setText(text)
        if reset_reschedule:
            self.new_date_entry.setText(appointment["appointment_date"])
            self.new_time_entry.setText(appointment["start_time"])

        # Hints only; appointment_manager enforces the real rules.
        still_open = status in ("Pending", "Confirmed")
        self.confirm_button.setEnabled(status == "Pending")
        self.complete_button.setEnabled(status == "Confirmed")
        self.reschedule_button.setEnabled(still_open)
        self.cancel_button.setEnabled(still_open and cancel_block is None)
        self._show_cancel_note(cancel_block if still_open and cancel_block else "")

    def _show_cancel_note(self, text: str) -> None:
        """Show why Cancel is greyed out, or take the line away when text is ''."""
        self.cancel_note.setText(text)
        self.cancel_note.setVisible(bool(text))

    # --- booking -----------------------------------------------------------

    def unsaved_description(self) -> str | None:
        """Where there are unsaved changes, or None (see SchedrynApp.closeEvent)."""
        return "the New Appointment form" if self.form.is_dirty() else None

    def book(self) -> None:
        """Book Appointment: check the form and the scheduling rules, ask once
        (about the booking, and any possible conflict of interest), save, then
        clear the form and say what was booked. Nothing is selected."""
        if not self.app.check_required(self.form):
            return                                   # warning shown; form kept as typed
        values = self.form.get()
        client_id = self.client_choices.get(values["client"])
        service = self.service_choices.get(values["service"])
        if client_id is None or service is None:     # not on the lists (should not happen)
            self.app.show_warning("Please select the client and the legal service from "
                                  "their lists, then click Book Appointment again.")
            return
        connection = self.app.connection

        # Office hours, past times, the free time slot and an active service
        # are checked before asking; nothing is saved yet.
        booking = self.app.run_action(
            appointment_manager.check_booking, connection, client_id,
            service["service_id"], values["legal_matter"], values["adverse_party"],
            values["date"], values["start_time"], self.app.clock())
        if booking is None:
            return                                   # warning shown; form kept as typed
        conflicts = self.app.run_action(appointment_manager.find_conflicts, connection,
                                        client_id, values["adverse_party"])
        if conflicts is None:
            return
        acknowledged = False
        if conflicts:
            message = ("Possible conflict of interest:\n\n"
                       + "\n".join("• " + line for line in conflicts)
                       + "\n\nBook this appointment anyway? The conflict check will be "
                         "saved as Acknowledged.")
            if not ask_yes_no(self.app, "Possible conflict of interest", message,
                              warning=True, yes_text="Book Anyway", no_text="Go Back"):
                self.app.set_status("Booking stopped: the possible conflict of interest "
                                    "was not acknowledged. Nothing was saved.")
                return
            acknowledged = True
        # Otherwise an ordinary booking: saved at once, with no question.

        # The manager checks everything again, including the conflict check.
        appointment = self.app.run_action(
            appointment_manager.create_appointment, connection, client_id,
            service["service_id"], values["legal_matter"], values["adverse_party"],
            values["date"], values["start_time"], acknowledged, self.app.clock())
        if appointment is None:
            return                                   # warning shown; form kept as typed
        reference = appointment["appointment_reference"]
        self.app.set_status("Appointment " + reference + " booked.")
        self._reset_form()                           # ready for the next booking
        self.search_entry.setText("")                # so the new appointment is listed
        self.date_filter_entry.setText("")
        self.selected_id = None                      # nothing is selected afterwards
        self.table.clear_selection()
        self._load_table()
        self._show_details()
        show_success(self.app, "Appointment booked successfully.")

    def clear_form(self) -> None:
        """The Clear button: empty the booking form (asks first if anything
        typed would be lost)."""
        if self.form.is_dirty() and not ask_discard_changes(self.app,
                                                            "the New Appointment form"):
            return
        self._reset_form()

    def _reset_form(self) -> None:
        self.form.clear()
        self._show_service_details()
        self.form.mark_clean()

    # --- actions on the selected appointment -------------------------------

    def _check_change(self, new_status: str) -> dict | None:
        """The selected appointment if it may change to new_status (else a
        warning has been shown and None is returned; nothing changed)."""
        if self.selected_id is None:
            return None
        return self.app.run_action(appointment_manager.check_status_change,
                                   self.app.connection, self.selected_id, new_status)

    def confirm(self) -> None:
        """Confirm (after asking), then offer to record a payment. Confirming
        never records one: a payment is saved only from the Record Payment form."""
        appointment = self._check_change("Confirmed")
        if appointment is None:
            return
        if not confirm(self.app, "Confirm appointment",
                       "Confirm appointment " + appointment["appointment_reference"]
                       + "?\n\nConfirming does not record a payment.",
                       "Confirm Appointment", "Go Back"):
            self.app.set_status("Appointment " + appointment["appointment_reference"]
                                + " was not confirmed. It is still Pending.")
            return
        appointment = self._change_status(appointment_manager.confirm_appointment,
                                          "confirmed")
        if appointment is None:
            return
        appointment_id = appointment["appointment_id"]
        summary = self.app.run_action(transaction_manager.get_payment_summary,
                                      self.app.connection, appointment_id)
        if summary is None:
            return
        if summary["balance_centavos"] <= 0:
            show_success(self.app, "Appointment confirmed successfully.")
            return
        # Not fully paid: the success and the offer to pay are one question.
        if ask_yes_no(self.app, "Record a payment?",
                      "Appointment confirmed successfully.\n\n"
                      "Do you want to record a payment now?",
                      yes_text="Record Payment", no_text="Not Now"):
            self.app.open_payment(appointment_id)

    def complete(self) -> None:
        appointment = self._check_change("Completed")
        if appointment is None:
            return
        if not confirm(self.app, "Complete appointment",
                       "Mark appointment " + appointment["appointment_reference"]
                       + " as Completed?\n\nIt cannot be changed afterwards.",
                       "Mark as Completed", "Go Back"):
            self.app.set_status("Appointment " + appointment["appointment_reference"]
                                + " was not changed. It is still Confirmed.")
            return
        appointment = self._change_status(appointment_manager.complete_appointment,
                                          "completed")
        if appointment is not None:
            show_success(self.app, "Appointment completed successfully.")

    def cancel(self) -> None:
        appointment = self._check_change("Cancelled")
        if appointment is None:
            return                                   # e.g. paid: cannot be cancelled
        if not confirm(self.app, "Cancel appointment",
                       "Cancel appointment " + appointment["appointment_reference"]
                       + "?\n\nIts time slot will be freed and it will stay on record "
                       "as Cancelled. This cannot be undone.",
                       "Cancel Appointment", "Keep Appointment", warning=True,
                       destructive=True):
            self.app.set_status("Appointment " + appointment["appointment_reference"]
                                + " was not cancelled.")
            return
        appointment = self._change_status(appointment_manager.cancel_appointment,
                                          "cancelled")
        if appointment is not None:
            show_success(self.app, "Appointment cancelled successfully.")

    def _change_status(self, action: Callable[..., dict], done: str) -> dict | None:
        """Run a status change; returns the changed appointment, or None."""
        if self.selected_id is None:
            return None
        appointment = self.app.run_action(action, self.app.connection, self.selected_id)
        if appointment is None:
            return None
        self.app.set_status("Appointment " + appointment["appointment_reference"] + " "
                            + done + ".")
        self._load_table()
        self._show_details()
        return appointment

    def reschedule(self) -> None:
        if self.selected_id is None:
            return
        moved = self.app.run_action(
            appointment_manager.check_reschedule, self.app.connection, self.selected_id,
            self.new_date_entry.text(), self.new_time_entry.text(), self.app.clock())
        if moved is None:
            return                                   # warning shown; nothing changed
        if not confirm(self.app, "Reschedule appointment",
                       "Reschedule appointment " + moved["appointment_reference"] + "?\n\n"
                       "From: " + moved["appointment_date"] + ", " + moved["start_time"]
                       + " – " + moved["end_time"] + "\n"
                       "To: " + moved["new_date"] + ", " + moved["new_start_time"] + " – "
                       + moved["new_end_time"],
                       "Reschedule", "Go Back"):
            self.app.set_status("Appointment " + moved["appointment_reference"]
                                + " was not rescheduled.")
            return
        appointment = self.app.run_action(
            appointment_manager.reschedule_appointment, self.app.connection,
            self.selected_id, self.new_date_entry.text(), self.new_time_entry.text(),
            self.app.clock())
        if appointment is None:
            return
        when = (appointment["appointment_date"] + ", " + appointment["start_time"] + " – "
                + appointment["end_time"])
        self.app.set_status("Appointment " + appointment["appointment_reference"]
                            + " moved to " + when + ".")
        self._load_table()
        self._show_details(reset_reschedule=True)
        show_success(self.app, "Appointment rescheduled successfully.")


class NotarialRegisterTab(QFrame):
    """
    Notarial Register (Schedryn.md 1.5): the entry form on the left; the
    search bar, the register table and the selected entry's complete details
    (read only) on the right.

    Entries are PERMANENT. This screen can only add and show them: there is
    no edit or delete, and an entry is saved only after the lawyer confirms.
    notarial_register_manager checks every rule (Doc. No. used once per Book
    and Series, dates, identity, the approved acts, linked appointment).

    Entry date and Time are filled in automatically and cannot be typed:
    when a new entry is started (the first detail typed or chosen in an empty
    form, or Next Doc. No.), the computer's local date and time are captured
    once (YYYY-MM-DD, 24-hour HH:MM). They stay the same while the form is
    filled in and are saved exactly as captured; Clear or a successful save
    starts a new entry, which captures its own time.

    Book No. must be a Roman numeral in capital letters (the manager checks
    it). Next Doc. No. fills in the next number for the Book and Series, and
    while that suggestion is untouched it follows any change of Book No. or
    Series. The Notarial act list offers only database.NOTARIAL_ACT_CHOICES;
    older entries with another act (or another kind of Book No.) are shown
    exactly as saved.
    """

    COLUMNS = (
        ("date", "Date", 85),
        ("time", "Time", 55),
        ("doc_no", "Doc. No.", 70),
        ("book_no", "Book No.", 75),
        ("series", "Series", 60),
        ("act", "Notarial Act", 125),
        ("title", "Document Title", 170),
        ("principals", "Principal Names", 170),
        ("fee", "Fee", 85),
        ("appointment", "Appointment", 135),
    )
    NO_LINK = "None"
    LINK_HINT = "Optional; cancelled ones are not listed"
    NO_SELECTION_TEXT = "Select an entry to see its complete details."
    PERMANENT_WARNING = ("Notarial register entries are permanent. Once saved, they "
                         "cannot be edited or deleted. Do you want to continue?")
    EVIDENCE_LABEL = "Evidence of identity"
    REMARKS_LABEL = "Remarks"
    # What each fee basis means, shown under the drop-down list once chosen.
    FEE_BASIS_HINTS = {"Regular": "Paid by the principal for this notarial act",
                       "Retainer": "Charged to the client's retainer agreement"}
    NO_FEE_BASIS_HINT = "Regular fee, or charged to a retainer"
    TIME_HINT = "Recorded automatically when you start the entry (YYYY-MM-DD, 24-hour HH:MM)"
    NOT_RECORDED = "Not recorded (entry saved before the fee basis was asked)"

    def __init__(self, app: SchedrynApp) -> None:
        super().__init__()
        set_role(self, "page")
        self.app = app
        self.selected_id: int | None = None
        self.appointment_choices: dict[str, int | None] = {self.NO_LINK: None}
        self.started_at: datetime | None = None   # when the entry was started
        self.doc_no_follows = False                # Doc. No. is an untouched suggestion
        self._filling = False                      # the screen itself is filling the form
        columns = QHBoxLayout(self)
        columns.setContentsMargins(PAGE_PADDING, PAGE_PADDING, PAGE_PADDING, PAGE_PADDING)
        columns.setSpacing(12)

        # Entry form (left); it scrolls on small screens.
        self.form = Form(app, "New Register Entry", scrollable=True, row_gap=3)
        self.form.add_entry_pair("book_no", "Book No.", "series", "Series", required=True,
                                 hint=notarial_register_manager.BOOK_NO_HINT)
        self.form.add_entry_pair("page_no", "Page No.", "doc_no", "Doc. No.",
                                 required=True, widths=(90, 60))
        self.next_doc_button = make_button("Next Doc. No.", self.suggest_doc_no)
        add_buttons(self.form.add_field_row(), self.next_doc_button)
        # Filled in automatically when the entry is started; cannot be typed.
        self.form.add_entry_pair("entry_date", "Entry date", "entry_time", "Time",
                                 required=True, widths=(100, 60), hint=self.TIME_HINT)
        for key in ("entry_date", "entry_time"):
            field = self.form.fields[key]
            field.setReadOnly(True)
            field.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            field.setToolTip(self.TIME_HINT)
        self.form.untracked.update({"entry_date", "entry_time"})
        self.form.add_choice("notarial_act", "Notarial act", database.NOTARIAL_ACT_CHOICES,
                             required=True)
        self.form.add_entry("document_title", "Document title", required=True)
        self.form.add_entry("principal_names", "Principal names", required=True)
        self.form.add_entry("principal_addresses", "Principal addresses", required=True)
        self.personally_known_check = self.form.add_check(
            "personally_known", "Identity", "Personally known to me")
        self.form.add_entry("competent_evidence", self.EVIDENCE_LABEL, hint=" ")
        self.form.add_entry("witnesses", "Witnesses")
        self.form.add_choice("fee_basis", "Fee basis", database.NOTARIAL_FEE_BASES,
                             required=True, hint=self.NO_FEE_BASIS_HINT)
        self.form.add_entry("fee", "Notarial fee (₱)", required=True,
                            hint="In pesos, e.g. 300 or 1,500.50")
        self.form.add_entry("place", "Place", required=True)
        self.appointment_filter = ChoiceFilter(self.form, "appointment_search",
                                               "Find appointment", "appointments",
                                               keep_first=(self.NO_LINK,))
        link = self.form.add_choice("appointment", "Appointment", (self.NO_LINK,),
                                    hint=self.LINK_HINT)
        link.set_text(self.NO_LINK)
        self.appointment_filter.attach(link)
        self.form.hints["appointment"].setWordWrap(True)
        link.currentTextChanged.connect(lambda text: self._show_linked_appointment())
        self.form.add_entry("remarks", self.REMARKS_LABEL, hint="Optional")
        self.form.required_messages.update({
            "series": "Series is required. Please enter the Series year "
                      "(for example 2026).",
            "entry_date": "Entry date and time are filled in automatically when you "
                          "start a new entry. Please click Clear and enter the details "
                          "again.",
            "entry_time": "Entry date and time are filled in automatically when you "
                          "start a new entry. Please click Clear and enter the details "
                          "again.",
            "competent_evidence": "Evidence of identity is required when the principal is "
                                  "not personally known. Please enter the ID presented "
                                  "(for example: Passport P1234567), or tick \"Personally "
                                  "known to me\".",
            "fee_basis": "Fee basis is required. Please choose "
                         + " or ".join(database.NOTARIAL_FEE_BASES) + ".",
            "fee": "Notarial fee is required. Please enter the fee in pesos "
                   "(for example 300 or 1,500.50)."})
        self.save_button = make_button("Save Entry", self.save_entry, "primary")
        self.clear_button = make_button("Clear", self.clear_form)
        add_buttons(self.form.add_button_row(), self.save_button, self.clear_button)
        self.form.finish()
        # Keep the * mark and hint of Evidence of identity in step with the box.
        self.personally_known_check.toggled.connect(lambda checked: self._show_requirements())
        self.form.fields["fee_basis"].currentTextChanged.connect(
            lambda text: self.form.set_hint(
                "fee_basis", self.FEE_BASIS_HINTS.get(text, self.NO_FEE_BASIS_HINT)))
        # Starting an entry captures its date and time (see _on_form_changed);
        # a suggested Doc. No. follows the Book No. and Series.
        self.form.watch(self._on_form_changed)
        for key in ("book_no", "series"):
            self.form.fields[key].textChanged.connect(lambda text: self._follow_book())
        self.form.fields["doc_no"].textChanged.connect(lambda text: self._doc_no_typed())
        columns.addWidget(self.form.panel)

        # Search bar, register table and details (right)
        right = QVBoxLayout()
        right.setSpacing(0)
        bar, bar_layout = hbox()
        bar_layout.addWidget(label("Search"))
        self.search_entry = search_entry(120, self.search)
        bar_layout.addWidget(self.search_entry)
        bar_layout.addSpacing(4)
        bar_layout.addWidget(label("Book No."))
        self.book_filter_entry = search_entry(60, self.search)
        bar_layout.addWidget(self.book_filter_entry)
        bar_layout.addSpacing(4)
        bar_layout.addWidget(label("Series"))
        self.series_filter_entry = search_entry(60, self.search)
        bar_layout.addWidget(self.series_filter_entry)
        bar_layout.addStretch(1)
        right.addWidget(bar)
        # The buttons sit on the next line, beside the hint, so they stay in
        # view beside the long form on a small screen.
        actions, actions_layout = hbox(margins=(0, 6, 0, 8))
        add_buttons(actions_layout, make_button("Search", self.search),
                    make_button("Show All", self.show_all), stretch=False)
        actions_layout.addWidget(label("Search matches principal names or the document "
                                       "title", "hint"))
        actions_layout.addStretch(1)
        right.addWidget(actions)
        self.table = Table(self.COLUMNS)
        self.table.itemSelectionChanged.connect(self._on_table_select)
        right.addWidget(self.table, 1)
        right.addSpacing(10)
        self.details = QTextEdit()
        self.details.setReadOnly(True)                   # permanent: read only
        self.details.setFixedHeight(220)
        self.details.setTabStopDistance(150)
        right.addWidget(self.details)
        columns.addLayout(right, 1)

        self._show_requirements()
        self._show_details()
        self.form.mark_clean()

    # --- loading -----------------------------------------------------------

    def refresh(self) -> None:
        """Reload the appointment list, the table and the details. What is
        being typed is kept. Stops at the first problem, so a database error
        is reported once."""
        if self._load_choices() and self._load_table():
            self._show_details()

    def _load_choices(self) -> bool:
        appointments = self.app.run_action(appointment_manager.list_appointments,
                                           self.app.connection)
        if appointments is None:
            return False
        unchanged = not self.form.is_dirty()
        self._filling = True                     # reloading the list starts nothing
        try:
            self._fill_choices(appointments)
        finally:
            self._filling = False
        if unchanged:
            self.form.mark_clean()
        return True

    def _fill_choices(self, appointments: list[dict]) -> None:
        chosen = self.appointment_choices.get(self.form.value("appointment"))
        # A cancelled appointment cannot be linked, so it is not offered.
        self.appointment_choices = {self.NO_LINK: None}
        for a in appointments:
            if a["status"] != "Cancelled":
                text = " · ".join((a["appointment_reference"], a["client_name"],
                                   a["appointment_date"], a["service_name"]))
                self.appointment_choices[text] = a["appointment_id"]
        chosen_text = next((text for text, appointment_id in self.appointment_choices.items()
                            if appointment_id == chosen), self.NO_LINK)
        self.appointment_filter.set_choices(
            [text for text in self.appointment_choices if text != self.NO_LINK],
            keep=chosen_text)

    def _show_linked_appointment(self) -> None:
        """Spell out the linked appointment under the list, where the whole
        text fits (the list itself may be too narrow to show it)."""
        text = self.form.value("appointment")
        if self.appointment_choices.get(text) is None:
            self.form.set_hint("appointment", self.LINK_HINT)
        else:
            self.form.set_hint("appointment", "Linked to: " + text)

    def _load_table(self) -> bool:
        search_text = self.search_entry.text()
        book_no = self.book_filter_entry.text()
        series = self.series_filter_entry.text()
        entries = self.app.run_action(notarial_register_manager.list_entries,
                                      self.app.connection, search_text, book_no, series)
        if entries is None:
            return False                 # e.g. a Series filter that is not a year
        rows = []
        for e in entries:
            cells = {"date": e["entry_date"], "time": e["entry_time"],
                     "doc_no": str(e["doc_no"]), "book_no": e["book_no"],
                     "series": str(e["series_year"]), "act": e["notarial_act"],
                     "title": e["document_title"], "principals": e["principal_names"],
                     "fee": format_pesos(e["fee_centavos"]),
                     "appointment": e["appointment_reference"] or ""}
            rows.append((e["entry_id"], tuple(cells[key] for key in self.table.keys), ""))
        self.table.fill(rows)
        if entries:
            self.table.set_note("")
        elif search_text.strip() or book_no.strip() or series.strip():
            self.table.set_note("No register entries match your search.")
        else:
            self.table.set_note("No register entries yet. Record one with the form.")
        if self.selected_id is not None:
            self.table.select_id(self.selected_id)
        return True

    def search(self) -> None:
        self._load_table()

    def show_all(self) -> None:
        self.search_entry.setText("")
        self.book_filter_entry.setText("")
        self.series_filter_entry.setText("")
        self._load_table()

    def _on_table_select(self) -> None:
        entry_id = self.table.selected_id()
        if entry_id is not None and entry_id != self.selected_id:
            self.select_entry(entry_id)

    def select_entry(self, entry_id: int) -> None:
        """Show an entry's complete details (read only)."""
        self.selected_id = entry_id
        self.table.select_id(entry_id)
        self._show_details()

    def _show_details(self) -> None:
        if self.selected_id is None:
            self._write_details(self.NO_SELECTION_TEXT, "", [])
            return
        entry = self.app.run_action(notarial_register_manager.get_entry,
                                    self.app.connection, self.selected_id)
        if entry is None:
            return
        self._write_details(
            "Doc. No. " + str(entry["doc_no"]) + " · Page No. " + str(entry["page_no"])
            + " · Book No. " + entry["book_no"] + " · Series of "
            + str(entry["series_year"]),
            "Permanent entry: it cannot be edited or deleted.",
            [("Date and time", entry["entry_date"] + ", " + entry["entry_time"]),
             ("Notarial act", entry["notarial_act"]),
             ("Document title", entry["document_title"]),
             ("Principal names", entry["principal_names"]),
             ("Principal addresses", entry["principal_addresses"]),
             ("Personally known", "Yes" if entry["personally_known"] else "No"),
             ("Evidence of identity", entry["competent_evidence"] or "None"),
             ("Witnesses", entry["witnesses"] or "None"),
             ("Notarial fee", format_pesos(entry["fee_centavos"])),
             ("Fee basis", entry["fee_basis"] or self.NOT_RECORDED),
             ("Place", entry["place"]),
             ("Appointment", entry["appointment_reference"] or "None"),
             ("Remarks", entry["remarks"] or "None")])

    def _write_details(self, title: str, note: str, lines: list[tuple[str, str]]) -> None:
        self.details.clear()
        cursor = self.details.textCursor()

        def write(text: str, size: float, colour: str, bold: bool = False) -> None:
            text_format = QTextCharFormat()
            text_format.setFont(make_font(size, bold))
            text_format.setForeground(QColor(colour))
            cursor.insertText(text, text_format)

        write(title, 10, NAVY, bold=True)
        if note:
            cursor.insertBlock()
            write(note, 8, TEXT_MUTED)
        for caption, value in lines:
            cursor.insertBlock()
            write(caption + "\t", 9, TEXT_MUTED)
            write(value, 10, TEXT_DARK)
        self.details.moveCursor(QTextCursor.MoveOperation.Start)

    def details_text(self) -> str:
        """The text of the details view (what the user can read there)."""
        return self.details.toPlainText().rstrip("\n")

    # --- the form ----------------------------------------------------------

    def _show_requirements(self) -> None:
        """Mark Evidence of identity * when it is required, and say why. (The
        manager enforces the rule.)"""
        known = self.personally_known_check.isChecked()
        self.form.set_required("competent_evidence", self.EVIDENCE_LABEL, not known)
        self.form.set_hint("competent_evidence",
                           "Optional when personally known" if known
                           else "Required if not personally known")

    def unsaved_description(self) -> str | None:
        """Where there are unsaved changes, or None (see SchedrynApp.closeEvent)."""
        return "the New Register Entry form" if self.form.is_dirty() else None

    # --- the entry's date and time -------------------------------------------

    def _on_form_changed(self) -> None:
        """The first detail typed or chosen in an empty form starts the entry."""
        if self._filling or self.started_at is not None or not self.form.is_dirty():
            return
        self._start_entry()

    def _start_entry(self) -> None:
        """Capture this computer's local date and time once, for this entry."""
        self.started_at = self.app.clock().replace(second=0, microsecond=0)
        self._filling = True
        try:
            self.form.set_value("entry_date", self.started_at.strftime("%Y-%m-%d"))
            self.form.set_value("entry_time", self.started_at.strftime("%H:%M"))
        finally:
            self._filling = False

    # --- Doc. No. ------------------------------------------------------------

    def suggest_doc_no(self) -> None:
        """Put the next Doc. No. for the Book and Series in the form (nothing
        is saved; any other unused number may still be typed). Until the
        number is changed by hand it follows the Book No. and Series."""
        values = self.form.get()
        doc_no = self.app.run_action(notarial_register_manager.suggest_next_doc_no,
                                     self.app.connection, values["book_no"],
                                     values["series"])
        if doc_no is None:
            return
        self._set_doc_no(str(doc_no))
        self.app.set_status("Suggested Doc. No. " + str(doc_no) + " for Book No. "
                            + values["book_no"].strip() + ", Series "
                            + values["series"].strip() + ". Nothing has been saved.")

    def _set_doc_no(self, text: str) -> None:
        """Fill Doc. No. with a suggestion (it then follows Book No. and Series)."""
        self._filling = True
        try:
            self.form.set_value("doc_no", text)
        finally:
            self._filling = False
        self.doc_no_follows = True
        self._on_form_changed()                  # a suggestion also starts the entry

    def _doc_no_typed(self) -> None:
        """A Doc. No. typed (or cleared) by hand is kept as it is."""
        if not self._filling:
            self.doc_no_follows = False

    def _follow_book(self) -> None:
        """Book No. or Series changed: a suggested Doc. No. is worked out again
        for the new Book and Series (left blank while they are not valid)."""
        if self._filling or not self.doc_no_follows:
            return

        def next_number() -> str:
            try:
                return str(notarial_register_manager.suggest_next_doc_no(
                    self.app.connection, self.form.value("book_no"),
                    self.form.value("series")))
            except ValueError:
                return ""                        # e.g. still typing the Book No.

        doc_no = self.app.run_action(next_number)  # a database problem is shown
        if doc_no is None:
            return
        self._set_doc_no(doc_no)
        if doc_no:
            self.app.set_status("Doc. No. " + str(doc_no) + " is the next number for "
                                "Book No. " + self.form.value("book_no").strip()
                                + ", Series " + self.form.value("series").strip()
                                + ". Nothing has been saved.")

    # --- saving --------------------------------------------------------------

    def _entry_values(self) -> dict[str, Any]:
        """The form's values as notarial_register_manager takes them."""
        values = self.form.get()
        return dict(
            book_no=values["book_no"], series_year_text=values["series"],
            page_no_text=values["page_no"], doc_no_text=values["doc_no"],
            entry_date_text=values["entry_date"], entry_time_text=values["entry_time"],
            notarial_act=values["notarial_act"], document_title=values["document_title"],
            principal_names=values["principal_names"],
            principal_addresses=values["principal_addresses"],
            personally_known=self.personally_known_check.isChecked(),
            competent_evidence=values["competent_evidence"],
            witnesses=values["witnesses"], fee_text=values["fee"],
            fee_basis=values["fee_basis"], place=values["place"],
            appointment_id=self.appointment_choices.get(values["appointment"]),
            remarks=values["remarks"])

    @staticmethod
    def citation(entry: dict) -> str:
        return ("Doc. No. " + str(entry["doc_no"]) + ", Page No. " + str(entry["page_no"])
                + ", Book No. " + entry["book_no"] + ", Series of "
                + str(entry["series_year"]))

    def save_entry(self) -> None:
        # Blank required fields and every rule (Roman numeral Book No., an
        # unused Doc. No., identity, fee, linked appointment) are checked
        # before the lawyer is asked to make the entry permanent; the manager
        # checks everything again when saving.
        book_no = self.form.value("book_no")
        if book_no.strip() and self.app.run_action(notarial_register_manager.check_book_no,
                                                   book_no) is None:
            # Checked first: a suggested Doc. No. is left blank while the Book No.
            # is not valid, and "Doc. No. is required" would hide the real problem.
            self.form.focus_field("book_no")
            return
        if not self.app.check_required(self.form):
            return                                   # warning shown; form kept as typed
        details = self._entry_values()
        entry = self.app.run_action(notarial_register_manager.check_entry,
                                    self.app.connection, now=self.app.clock(), **details)
        if entry is None:
            return                                   # warning shown; form kept as typed
        # Only what identifies the permanent entry: its citation and its time.
        summary = (self.citation(entry) + "\n"
                   + "Entry date and time: " + entry["entry_date"] + ", "
                   + entry["entry_time"])
        if not confirm(self.app, "Save notarial register entry",
                       summary + "\n\n" + self.PERMANENT_WARNING, "Save Permanent Entry",
                       "Go Back", warning=True):
            self.app.set_status("Register entry not saved. Nothing was saved.")
            return

        entry = self.app.run_action(notarial_register_manager.create_entry,
                                    self.app.connection, now=self.app.clock(), **details)
        if entry is None:
            return                                   # warning shown; form kept as typed

        citation = self.citation(entry)
        self.app.set_status("Notarial register entry saved: " + citation + ".")
        # Ready for the next entry; the Book and Series in use are kept.
        self._reset_form(keep_book=True)
        self.search_entry.setText("")                # so the new entry is listed
        self.book_filter_entry.setText("")
        self.series_filter_entry.setText("")
        self.selected_id = None                      # nothing is selected afterwards
        self.table.clear_selection()
        self._load_table()
        self._show_details()
        show_success(self.app, "Notarial register entry saved successfully.")

    def clear_form(self) -> None:
        """The Clear button: start again with an empty form (asks first if
        anything typed would be lost). The next entry gets its own time."""
        if self.form.is_dirty() and not ask_discard_changes(self.app,
                                                            "the New Register Entry form"):
            return
        self._reset_form()

    def _reset_form(self, keep_book: bool = False) -> None:
        """Empty the form for a new entry. keep_book keeps Book No. and Series."""
        kept = {key: self.form.value(key) for key in ("book_no", "series")}
        self._filling = True
        try:
            self.form.clear()
            if keep_book:
                self.form.set(kept)
            self.personally_known_check.setChecked(False)
            self.form.set_value("appointment", self.NO_LINK)
            self.appointment_filter.clear()
        finally:
            self._filling = False
        self.started_at = None                       # a new entry, a new time
        self.doc_no_follows = False
        self.form.mark_clean()


class AppointmentManagementPage(Page):
    """Tabs (Schedryn.md 3.6): Appointments, Clients, Legal Services and
    Notarial Register."""

    title = "Appointment Management"

    def __init__(self, app: SchedrynApp) -> None:
        super().__init__(app)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(PAGE_PADDING, PAGE_PADDING, PAGE_PADDING, PAGE_PADDING)
        self.notebook = QTabWidget()
        self.notebook.setDocumentMode(False)
        layout.addWidget(self.notebook)
        self.appointments = AppointmentsTab(app)
        self.clients = ClientsTab(app)
        self.services = ServicesTab(app)
        self.notarial = NotarialRegisterTab(app)
        for tab, text in ((self.appointments, "Appointments"), (self.clients, "Clients"),
                          (self.services, "Legal Services"),
                          (self.notarial, "Notarial Register")):
            self.notebook.addTab(tab, text)
        self.notebook.currentChanged.connect(lambda index: self.refresh())

    def open_tab(self, tab: QWidget) -> None:
        """Open a tab and reload it."""
        if self.notebook.currentWidget() is tab:
            tab.refresh()
        else:
            self.notebook.setCurrentWidget(tab)      # currentChanged reloads it

    def refresh(self) -> None:
        """Reload the open tab."""
        self.notebook.currentWidget().refresh()


class TransactionManagementPage(Page):
    """
    Legal fee payments (Schedryn.md 1.4): on the left, the appointment
    chooser with its payment summary and the Record Payment form; on the
    right, the payment history with its search and filters.

    transaction_manager checks every payment rule (amount, no payments on
    cancelled appointments, nothing above the balance) when saving, and gives
    each payment the next OR number itself: the OR number cannot be typed or
    changed here. Record Payment is greyed out for a fully paid appointment
    only as a hint.
    """

    title = "Transaction Management"

    # The amount comes early so it is in view beside the form on a 1280-pixel
    # screen; the table scrolls sideways to the method and notes.
    COLUMNS = (
        ("paid_at", "Date and Time", 115),
        ("receipt", "OR Number", 85),
        ("amount", "Amount", 90),
        ("reference", "Appointment", 125),
        ("client", "Client", 120),
        ("method", "Method", 100),
        ("notes", "Notes", 160),
    )
    # (key, caption) for the summary lines under the appointment chooser
    SUMMARY = (("reference", "Reference"), ("client", "Client"),
               ("service", "Legal service"), ("status", "Appointment status"),
               ("fee", "Fee"), ("paid", "Total paid"), ("balance", "Balance"),
               ("payment", "Payment status"))
    NO_APPOINTMENT_NOTE = "Choose an appointment to see its payments."
    FULLY_PAID_NOTE = "Fully paid: there is no balance left to pay."
    OR_NUMBER_NOTE = "Assigned automatically when the payment is saved"
    NO_APPOINTMENT_MESSAGE = ("Appointment is required. Please choose an appointment in "
                              "the Payment Summary list before recording a payment.")

    def __init__(self, app: SchedrynApp) -> None:
        super().__init__(app)
        self.selected_id: int | None = None
        self.summary: dict | None = None               # the chosen appointment's
        self.appointment_choices: dict[str, int] = {}  # drop-down text -> appointment_id
        columns = QHBoxLayout(self)
        columns.setContentsMargins(PAGE_PADDING, PAGE_PADDING, PAGE_PADDING, PAGE_PADDING)
        columns.setSpacing(12)

        # Appointment and payment summary, then the payment form (left). The
        # two panels scroll together when they are taller than the window;
        # Record Payment and Clear stay pinned right below them, always in view.
        left = QVBoxLayout()
        left.setSpacing(0)
        panels = set_role(QFrame(), "fill")
        panels_layout = QVBoxLayout(panels)
        panels_layout.setContentsMargins(0, 0, 0, 0)
        panels_layout.setSpacing(10)
        self.summary_form = Form(app, "Payment Summary")
        self.appointment_filter = ChoiceFilter(self.summary_form, "appointment_search",
                                               "Find appointment", "appointments")
        chooser = self.summary_form.add_choice("appointment", "Appointment", (),
                                               required=True,
                                               hint="Cancelled appointments are not listed")
        chooser.activated.connect(lambda index: self._on_appointment_chosen())
        self.appointment_filter.attach(chooser)
        for key, caption in self.SUMMARY:
            self.summary_form.add_value(key, caption)
        self.summary_note = self.summary_form.add_note()
        panels_layout.addWidget(self.summary_form.panel)

        self.form = Form(app, "Record Payment")
        self.form.add_entry("amount", "Amount (₱)", required=True,
                            hint="For example 1500 or 1,500.50")
        self.form.add_choice("method", "Payment method", database.PAYMENT_METHODS,
                             required=True)
        or_number_line = self.form.add_value("receipt", "OR number")   # read only
        or_number_line.setText(self.OR_NUMBER_NOTE)
        set_colour(or_number_line, TEXT_MUTED)
        self.form.add_entry("notes", "Notes")
        self.form.required_messages.update({
            "amount": "Payment amount is required. Please enter an amount greater than "
                      "zero (for example 1500 or 1,500.50).",
            "method": "Payment method is required. Please select how the client paid."})
        panels_layout.addWidget(self.form.panel)
        self.scroll_area = FitScrollArea(panels, fit_height=True)
        left.addWidget(self.scroll_area)

        self.footer = set_role(QFrame(), "panel")
        footer_layout = QHBoxLayout(self.footer)
        footer_layout.setContentsMargins(16, 10, 16, 12)
        self.record_button = make_button("Record Payment", self.record_payment, "primary")
        self.clear_button = make_button("Clear", self.clear_form)
        add_buttons(footer_layout, self.record_button, self.clear_button)
        left.addWidget(self.footer)
        left.addStretch(1)
        columns.addLayout(left)

        # Payment history (right)
        right = QVBoxLayout()
        right.setSpacing(0)
        right.addWidget(label("Payment History", "section"))
        right.addSpacing(6)
        bar, bar_layout = hbox()
        bar_layout.addWidget(label("Search"))
        self.search_entry = search_entry(120, self.search)
        bar_layout.addWidget(self.search_entry)
        bar_layout.addSpacing(4)
        bar_layout.addWidget(label("Payment date"))
        self.date_filter_entry = search_entry(100, self.search)
        bar_layout.addWidget(self.date_filter_entry)
        add_buttons(bar_layout, make_button("Search", self.search),
                    make_button("Show All", self.show_all))
        right.addWidget(bar)
        right.addSpacing(4)
        self.only_selected_check = QCheckBox("Only the chosen appointment")
        self.only_selected_check.toggled.connect(lambda checked: self.search())
        right.addWidget(self.only_selected_check)
        # On its own line, so it is never cut off on a small screen.
        right.addWidget(label("Search matches the OR number, client or reference; "
                              "dates are YYYY-MM-DD", "hint"))
        right.addSpacing(8)
        self.table = Table(self.COLUMNS)
        right.addWidget(self.table, 1)
        columns.addLayout(right, 1)

        self._show_summary()
        self.form.mark_clean()

    def unsaved_description(self) -> str | None:
        """Where there are unsaved changes, or None (see SchedrynApp.closeEvent)."""
        return "the Record Payment form" if self.form.is_dirty() else None

    # --- loading -----------------------------------------------------------

    def refresh(self) -> None:
        """Reload the appointment list, the summary and the history. What is
        being typed is kept. Stops at the first problem, so a database error
        is reported once."""
        if self._load_choices() and self._show_summary():
            self._load_history()

    def _load_choices(self) -> bool:
        appointments = self.app.run_action(appointment_manager.list_appointments,
                                           self.app.connection)
        if appointments is None:
            return False
        # Cancelled appointments cannot receive payments, so they are not offered.
        self.appointment_choices = {
            " · ".join((a["appointment_reference"], a["client_name"],
                        a["appointment_date"], a["service_name"])): a["appointment_id"]
            for a in appointments if a["status"] != "Cancelled"}
        if self.selected_id not in self.appointment_choices.values():
            self.selected_id = None                  # e.g. cancelled meanwhile
        self.appointment_filter.set_choices(list(self.appointment_choices),
                                            keep=self._choice_text())
        return True

    def _choice_text(self) -> str:
        """The chosen appointment's text in the drop-down list ('' if none)."""
        return next((text for text, appointment_id in self.appointment_choices.items()
                     if appointment_id == self.selected_id), "")

    def _on_appointment_chosen(self) -> None:
        appointment_id = self.appointment_choices.get(self.summary_form.value("appointment"))
        if appointment_id is not None and appointment_id != self.selected_id:
            self.select_appointment(appointment_id)

    def select_appointment(self, appointment_id: int) -> None:
        """Choose an appointment (if it can be paid) and show its summary."""
        if appointment_id not in self.appointment_choices.values():
            return
        self.selected_id = appointment_id
        self.appointment_filter.apply(keep=self._choice_text())   # listed and chosen
        if self._show_summary() and self.only_selected_check.isChecked():
            self._load_history()

    def pay_for(self, appointment_id: int) -> None:
        """Choose an appointment and put the cursor in Amount (confirm-then-pay)."""
        self.select_appointment(appointment_id)
        if self.selected_id == appointment_id:
            self.form.fields["amount"].setFocus()

    def _show_summary(self) -> bool:
        values = self.summary_form.values
        if self.selected_id is None:
            self.summary = None
            for value in values.values():
                value.setText("—")
                set_colour(value, TEXT_DARK)
            self._show_note(self.NO_APPOINTMENT_NOTE)
            self.record_button.setEnabled(False)
            return True

        summary = self.app.run_action(transaction_manager.get_payment_summary,
                                      self.app.connection, self.selected_id)
        self.summary = summary
        if summary is None:
            self.record_button.setEnabled(False)
            return False
        texts = {
            "reference": summary["appointment_reference"],
            "client": summary["client_name"],
            "service": summary["service_name"],
            "status": summary["appointment_status"],
            "fee": format_pesos(summary["fee_centavos"]),
            "paid": format_pesos(summary["total_paid_centavos"]),
            "balance": format_pesos(summary["balance_centavos"]),
            "payment": summary["payment_status"],
        }
        for key, text in texts.items():
            values[key].setText(text)
            set_colour(values[key], TEXT_DARK)
        set_colour(values["status"],
                   STATUS_COLOURS.get(summary["appointment_status"], TEXT_DARK))
        set_colour(values["payment"],
                   PAYMENT_STATUS_COLOURS.get(summary["payment_status"], TEXT_DARK))

        # A hint only; transaction_manager refuses a payment on its own.
        fully_paid = summary["balance_centavos"] <= 0
        self._show_note(self.FULLY_PAID_NOTE if fully_paid else "")
        self.record_button.setEnabled(not fully_paid)
        return True

    def _show_note(self, text: str) -> None:
        """Show the note under the summary, or take it away when text is ''."""
        self.summary_note.setText(text)
        self.summary_note.setVisible(bool(text))   # takes no room when empty

    def _load_history(self) -> bool:
        only_selected = self.only_selected_check.isChecked()
        search_text = self.search_entry.text()
        payment_date = self.date_filter_entry.text()
        if only_selected and self.selected_id is None:
            self.table.fill([])
            self.table.set_note("Choose an appointment on the left to see its payments.")
            return True
        payments = self.app.run_action(
            transaction_manager.list_payments, self.app.connection,
            self.selected_id if only_selected else None, search_text, payment_date)
        if payments is None:
            return False                 # e.g. a date filter that is not a real date
        rows = []
        for p in payments:
            cells = {"paid_at": p["payment_date"][:16],       # to the minute
                     "receipt": p["receipt_number"],
                     "amount": format_pesos(p["amount_centavos"]),
                     "reference": p["appointment_reference"],
                     "client": p["client_name"],
                     "method": p["payment_method"],
                     "notes": p["notes"] or ""}
            rows.append((p["transaction_id"], tuple(cells[key] for key in self.table.keys),
                         ""))
        self.table.fill(rows)
        if payments:
            self.table.set_note("")
        elif search_text.strip() or payment_date.strip():
            self.table.set_note("No payments match your search.")
        elif only_selected:
            self.table.set_note("No payments for this appointment yet.")
        else:
            self.table.set_note("No payments recorded yet.")
        return True

    def search(self) -> None:
        self._load_history()

    def show_all(self) -> None:
        self.search_entry.setText("")
        self.date_filter_entry.setText("")
        self.only_selected_check.blockSignals(True)
        self.only_selected_check.setChecked(False)
        self.only_selected_check.blockSignals(False)
        self._load_history()

    # --- recording a payment -------------------------------------------------

    def record_payment(self) -> None:
        if self.selected_id is None or self.summary is None:
            self.app.show_warning(self.NO_APPOINTMENT_MESSAGE)
            self.summary_form.focus_field("appointment")
            return
        if not self.app.check_required(self.form):
            return                                   # warning shown; form kept as typed
        values = self.form.get()
        # Every payment rule (the amount, the method, the notes, a cancelled or
        # fully paid appointment, nothing above the balance) is checked before
        # the lawyer is asked; the manager checks everything again when saving.
        checked = self.app.run_action(transaction_manager.check_payment,
                                      self.app.connection, self.selected_id,
                                      values["amount"], values["method"], values["notes"])
        if checked is None:
            self.form.focus_field("amount")
            return
        amount = checked["amount_centavos"]
        # The number this payment will get. The manager generates it again
        # inside its locked write and saves only if it is this same number, so
        # the number confirmed here is exactly the number saved.
        or_number = self.app.run_action(transaction_manager.next_or_number,
                                        self.app.connection)
        if or_number is None:
            return
        note = ""
        while True:
            summary = self.summary
            if not ask_yes_no(self.app, "Record payment",
                              note + "Record this payment for "
                              + summary["appointment_reference"] + "?\n\n"
                              "Amount: " + format_pesos(amount) + "\n"
                              "OR number: " + or_number + " (assigned automatically)\n\n"
                              "A saved payment cannot be edited or deleted."):
                self.app.set_status("Payment not recorded. Nothing was saved.")
                return
            result = self.app.run_action(self._save_payment, values, or_number)
            if result is None:
                return                               # warning shown; form kept as typed
            if not isinstance(result, transaction_manager.OrNumberChanged):
                payment = result
                break
            # Another payment took the number between the question and the save;
            # nothing was saved. Ask again with the number it would get now.
            or_number = result.next_number
            note = (result.confirmed + " was just used by another payment, so nothing "
                    "was saved yet.\nThis payment will now receive " + or_number + ".\n\n")
            self._load_history()
            if not self._show_summary():
                return                               # error shown by _show_summary
        self.form.clear()                            # ready for the next payment
        self.form.mark_clean()
        self.search_entry.setText("")                # so the new payment is listed
        self.date_filter_entry.setText("")
        self._show_summary()
        self._load_history()                         # listed, not selected

        paid = format_pesos(payment["amount_centavos"])
        self.app.set_status("Payment " + payment["receipt_number"] + " of " + paid
                            + " recorded for " + payment["appointment_reference"] + ".")
        # The OR number, amount and new balance are in the status bar, the
        # Payment History and the Payment Summary; the message is kept short.
        show_success(self.app, "Payment recorded successfully.")

    def _save_payment(self, values: dict[str, str],
                      or_number: str) -> dict | transaction_manager.OrNumberChanged:
        """Save the payment with the confirmed OR number. Returns the saved
        payment, or the OrNumberChanged refusal (nothing saved) so the caller
        can ask again; any other refusal goes to run_action as a warning."""
        try:
            return transaction_manager.record_payment(
                self.app.connection, self.selected_id, values["amount"], values["method"],
                values["notes"], now=self.app.clock(), confirmed_or_number=or_number)
        except transaction_manager.OrNumberChanged as changed:
            return changed

    def clear_form(self) -> None:
        """The Clear button: empty the payment fields (asks first if anything
        typed would be lost); the chosen appointment stays."""
        if self.form.is_dirty() and not ask_discard_changes(self.app,
                                                            "the Record Payment form"):
            return
        self.form.clear()
        self.form.mark_clean()


# (name used by show_page, page class) in sidebar order.
PAGES: tuple[tuple[str, type[Page]], ...] = (
    ("dashboard", DashboardPage),
    ("appointments", AppointmentManagementPage),
    ("transactions", TransactionManagementPage),
)


# ---------------------------------------------------------------------------
# The application window
# ---------------------------------------------------------------------------

class SchedrynApp(QMainWindow):
    """
    The main window. connection is the open database connection from main.py;
    clock gives the current date and time (tests pass a fixed one). A
    QApplication must exist before the window is made (main.py makes it).
    """

    def __init__(self, connection: sqlite3.Connection,
                 clock: Callable[[], datetime] = datetime.now) -> None:
        super().__init__()
        self.connection = connection
        self.clock = clock
        self.active_page: str | None = None
        self.shown_date: date | None = None         # the date in the header
        self._exit_confirmed = False
        self._previous_excepthook: Any = None

        self.setWindowTitle("Schedryn")
        self.setStyleSheet(style_sheet(font_family()))
        width, height = self.window_sizes()
        self.resize(width[0], height[0])
        self.setMinimumSize(width[1], height[1])

        central = QWidget()
        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self._build_sidebar())
        main_area = QVBoxLayout()
        main_area.setSpacing(0)
        main_area.addWidget(self._build_header())
        self.page_container = QStackedWidget()
        main_area.addWidget(self.page_container, 1)
        main_area.addWidget(self._build_status_bar())
        root_layout.addLayout(main_area, 1)
        self.setCentralWidget(central)

        # Every page is built once, in the same spot; show_page() raises one.
        self.pages: dict[str, Page] = {}
        for name, page_class in PAGES:
            page = page_class(self)
            self.page_container.addWidget(page)
            self.pages[name] = page

        # A new day while the window is open (Stage 6D.4): one quiet timer.
        self.day_timer = QTimer(self)
        self.day_timer.setSingleShot(True)
        self.day_timer.timeout.connect(self.check_day)
        self.show_page("dashboard")
        self._schedule_day_check()

    def window_sizes(self) -> tuple[tuple[int, int], tuple[int, int]]:
        """((starting width, minimum width), (starting height, minimum height)),
        never larger than the screen can show."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        usable_width, usable_height = area.width(), area.height() - TITLE_BAR_RESERVE
        return ((min(DEFAULT_WIDTH, usable_width), min(MIN_WIDTH, usable_width)),
                (min(DEFAULT_HEIGHT, usable_height), min(MIN_HEIGHT, usable_height)))

    # --- layout ------------------------------------------------------------

    def _build_sidebar(self) -> QFrame:
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(SIDEBAR_WIDTH)
        layout = QVBoxLayout(self.sidebar)
        layout.setContentsMargins(0, 24, 0, 16)
        layout.setSpacing(0)
        self.logo = Logo(compact=True, on_navy=True)
        logo_row = QHBoxLayout()
        logo_row.setContentsMargins(20, 0, 0, 28)
        logo_row.addWidget(self.logo)
        logo_row.addStretch(1)
        layout.addLayout(logo_row)

        self.nav_buttons: dict[str, QPushButton] = {}
        for name, page_class in PAGES:
            button = QPushButton(page_class.title)
            button.setProperty("kind", "nav")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda checked=False, name=name: self.show_page(name))
            layout.addWidget(button)
            self.nav_buttons[name] = button
        layout.addStretch(1)
        self.exit_button = QPushButton("Exit")
        self.exit_button.setProperty("kind", "exit")
        self.exit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.exit_button.clicked.connect(lambda checked=False: self.request_exit())
        layout.addWidget(self.exit_button)
        return self.sidebar

    def _build_header(self) -> QFrame:
        header = set_role(QFrame(), "header")
        layout = QVBoxLayout(header)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        inner, inner_layout = hbox(margins=(24, 12, 24, 12))
        self.title_label = label("", "pageTitle")
        self.date_label = label("", "date")
        inner_layout.addWidget(self.title_label)
        inner_layout.addStretch(1)
        inner_layout.addWidget(self.date_label)
        layout.addWidget(inner)
        line = set_role(QFrame(), "line")
        line.setFixedHeight(1)
        layout.addWidget(line)
        return header

    def _build_status_bar(self) -> QFrame:
        bar = set_role(QFrame(), "statusBar")
        layout = QVBoxLayout(bar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        line = set_role(QFrame(), "line")
        line.setFixedHeight(1)
        layout.addWidget(line)
        self.status_label = label("Ready.", "status")
        self.status_label.setContentsMargins(24, 4, 24, 4)
        layout.addWidget(self.status_label)
        return bar

    # --- navigation --------------------------------------------------------

    def show_page(self, name: str) -> None:
        """Bring a page to the front, update the header and sidebar, refresh it."""
        page = self.pages[name]
        self.active_page = name
        self.page_container.setCurrentWidget(page)
        self.title_label.setText(page.title)
        self._show_date()
        for page_name, button in self.nav_buttons.items():
            button.setProperty("active", "true" if page_name == name else "false")
            repolish(button)
        page.refresh()

    def _show_date(self) -> None:
        self.shown_date = self.today()
        self.date_label.setText(format_long_date(self.shown_date))

    def open_payment(self, appointment_id: int) -> None:
        """Open Transaction Management with this appointment chosen, ready to
        record a payment (after confirming it). Nothing is saved here."""
        self.show_page("transactions")
        self.pages["transactions"].pay_for(appointment_id)

    # --- a new day while the window is open (Stage 6D.4) ---------------------

    def next_day_check_delay(self) -> int:
        """Milliseconds until just after midnight, but at most DAY_CHECK_MAX_MS."""
        now = self.clock()
        midnight = datetime.combine(now.date() + timedelta(days=1), time.min)
        wait = int((midnight - now).total_seconds() * 1000) + 1000
        return max(1000, min(wait, DAY_CHECK_MAX_MS))

    def _schedule_day_check(self) -> None:
        self.day_timer.start(self.next_day_check_delay())

    def check_day(self) -> None:
        """
        If the date changed since it was shown (the window stayed open past
        midnight), show the new date and reload the Dashboard if it is open.
        Only the clock is read here; the database is used only on a new day.
        Then wait for the next check.
        """
        if self.today() != self.shown_date:
            self._show_date()
            if self.active_page == "dashboard":
                self.pages["dashboard"].refresh()
            self.set_status("A new day has started: the date and the Dashboard "
                            "were updated.")
        self._schedule_day_check()

    # --- shared helpers ----------------------------------------------------

    def today(self) -> date:
        return self.clock().date()

    def set_status(self, message: str) -> None:
        """Show the result of the last action in the status bar."""
        self.status_label.setText(message)

    def show_warning(self, message: str) -> None:
        """The standard warning for invalid input or a broken rule (never blank)."""
        show_warning(self, WARNING_TITLE, message if message.strip() else NO_DETAILS_WARNING)

    def check_required(self, form: Form) -> bool:
        """
        True when every required (*) field of the form is filled in.
        Otherwise warn about the first blank one (naming it and saying what to
        enter), put the cursor in it and return False: nothing is saved and
        everything typed so far is kept.
        """
        key = form.missing_field()
        if key is None:
            return True
        self.show_warning(form.missing_message(key))
        form.focus_field(key)
        return False

    def run_action(self, action: Callable[..., Any], *args: Any,
                   success_message: str = "", **kwargs: Any) -> Any:
        """
        Call a manager function (or a small function that calls managers).
        Returns its result, or None if it failed:
        - ValueError: a warning with the manager's message (nothing was saved),
        - sqlite3.Error: a database error message (nothing was saved); the
          full details are also written to the error log.
        Any other exception is a programming mistake and is passed on.
        """
        try:
            result = action(*args, **kwargs)
        except ValueError as error:
            self.show_warning(str(error))
            return None
        except sqlite3.Error as error:
            where = self.log_error(error, "a database action in the window")
            show_error(self, DATABASE_ERROR_TITLE,
                       "The database could not complete this action. Nothing was saved."
                       "\n\nDetails: " + str(error) + "\n\n" + where)
            return None
        if success_message:
            self.set_status(success_message)
        return result

    def log_error(self, error: BaseException, context: str) -> str:
        """Write the error and its traceback to the error log. Returns a
        sentence for the user saying where the details are."""
        try:
            file_handler.log_error(error, context=context)
        except OSError:
            return "The details could not be written to the error log."
        return "The details were written to " + ERROR_LOG_NAME + "."

    def report_unexpected_error(self, error_type: type[BaseException],
                                error: BaseException, error_traceback: Any) -> None:
        """Called (as sys.excepthook, while the window runs) when a button or
        timer raises an unexpected error: log it, tell the user, carry on."""
        if sys.stderr is not None:              # no console when run with pythonw
            traceback.print_exception(error_type, error, error_traceback)
        if error_traceback is not None and error.__traceback__ is None:
            error = error.with_traceback(error_traceback)
        where = self.log_error(error, "an unexpected error in a button or timer")
        show_error(self, "Unexpected error", "Something unexpected went wrong. " + where)

    # --- running and closing -----------------------------------------------

    def run(self) -> None:
        """Show the window maximised and wait until it is closed. While it
        runs, unexpected errors in buttons and timers are reported instead of
        stopping the program."""
        self._previous_excepthook = sys.excepthook
        sys.excepthook = self.report_unexpected_error
        try:
            self.showMaximized()
            QApplication.instance().exec()
        finally:
            sys.excepthook = self._previous_excepthook

    def request_exit(self) -> None:
        """The Exit button: closing asks first (Schedryn.md 3.7)."""
        self.close()

    def unsaved_forms(self) -> list[str]:
        """Every form holding changes that have not been saved (for Exit)."""
        management = self.pages["appointments"]
        forms = (management.appointments, management.clients, management.services,
                 management.notarial, self.pages["transactions"])
        return [where for where in (form.unsaved_description() for form in forms) if where]

    def closeEvent(self, event: QCloseEvent) -> None:
        """Exit and the window's close button both ask first (once): about
        unsaved changes if there are any, otherwise whether to exit. main.py
        then closes the database connection."""
        if not self._exit_confirmed:
            unsaved = self.unsaved_forms()
            if unsaved:
                leave = ask_yes_no(self, "Exit Schedryn",
                                   "You have changes that have not been saved in:\n\n"
                                   + "\n".join("• " + where for where in unsaved)
                                   + "\n\nExit anyway? These changes will be lost.",
                                   warning=True, yes_text="Discard Changes and Exit",
                                   no_text="Keep Editing", destructive=True)
            else:
                leave = ask_yes_no(self, "Exit Schedryn", "Do you want to exit Schedryn?",
                                   yes_text="Exit", no_text="Stay")
            if not leave:
                event.ignore()
                return
            self._exit_confirmed = True
        self.day_timer.stop()
        event.accept()
