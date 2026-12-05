"""
gui.py - Schedryn's desktop window (Tkinter + ttk): the presentation layer.

SchedrynApp builds the window described in Schedryn.md, section 3:
- a navy sidebar with the logo, the page menu and Exit,
- a white header with the page title and today's date,
- the page area: every page is built once and brought to the front when it
  is opened, then refreshed,
- a status bar showing the last action.

Pages: Dashboard; Appointment Management (tabs: Appointments, Clients,
Legal Services, Notarial Register); Transaction Management (legal fee
payments and the payment history).

Rules (Schedryn.md, sections 1.2 and 2.3):
- The screens never run SQL and never repeat a business rule. They pass what
  the user typed to the manager modules and show what comes back; the
  managers check, clean and save it. database.py is used only for its lists
  of allowed values (the drop-down lists), and validators.py only to show a
  typed amount in pesos before the lawyer confirms a payment (the manager
  checks it again when saving).
- Actions go through SchedrynApp.run_action(): a ValueError (invalid input or
  a broken rule) is shown as a warning, a database problem (sqlite3.Error) as
  an error. Either way nothing is saved and the form keeps what was typed.
- main.py opens the one database connection, passes it in and closes it.
"""

from __future__ import annotations

import sqlite3
import sys
import tkinter as tk
import traceback
from collections.abc import Callable
from datetime import date, datetime
from tkinter import font as tkfont
from tkinter import messagebox, ttk
from typing import Any

import appointment_manager
import client_manager
import database
import file_handler
import notarial_register_manager
import service_manager
import transaction_manager
import validators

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

DEFAULT_WIDTH, DEFAULT_HEIGHT = 1360, 780   # smaller if the screen is smaller
MIN_WIDTH, MIN_HEIGHT = 1100, 640
SIDEBAR_WIDTH = 230
PAGE_PADDING = 12
TABLE_ROW_HEIGHT = 26

WARNING_TITLE = "Please check your input"
DATABASE_ERROR_TITLE = "Database error"

# Branding
WORDMARK = "SCHEDRYN"
SHORT_TAGLINE = "LAW OFFICE"
FULL_TAGLINE = "LAW OFFICE · APPOINTMENTS & LEGAL FEES"
# Elegant serif fonts for the wordmark, best first; "Times" is Tk's own name
# for the system's serif font when none of these is installed.
SERIF_FAMILIES = ("Georgia", "Palatino Linotype", "Book Antiqua", "Cambria",
                  "Times New Roman")


def make_fonts(root: tk.Misc) -> dict[str, tuple]:
    """The type scale: Segoe UI on Windows, otherwise the system's own font."""
    available = set(tkfont.families(root))
    if "Segoe UI" in available:
        family = "Segoe UI"
    else:
        family = tkfont.nametofont("TkDefaultFont", root=root).actual("family")
    serif = next((name for name in SERIF_FAMILIES if name in available), "Times")
    return {
        "card_value": (family, 20, "bold"),
        "page_title": (family, 16, "bold"),
        "wordmark": (serif, 14, "bold"),
        "wordmark_large": (serif, 24, "bold"),
        "section": (family, 11, "bold"),
        "form_title": (family, 10, "bold"),
        "body": (family, 10),
        "button": (family, 10, "bold"),
        "table_heading": (family, 9, "bold"),
        "small": (family, 9),
        "caption": (family, 8, "bold"),
        "tagline": (family, 7, "bold"),
        "hint": (family, 8),
    }


def configure_theme(root: tk.Misc, fonts: dict[str, tuple]) -> ttk.Style:
    """Style the ttk widgets once. 'clam' is used because it honours colours
    (for example the navy table headings) on every system."""
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=fonts["body"], background=BACKGROUND, foreground=TEXT_DARK)
    style.configure("Page.TFrame", background=BACKGROUND)
    style.configure("Panel.TFrame", background=WHITE)
    style.configure("Section.TLabel", background=BACKGROUND, foreground=TEXT_DARK,
                    font=fonts["section"])
    style.configure("Note.TLabel", background=WHITE, foreground=TEXT_MUTED)

    # Tables
    style.configure("Treeview", background=WHITE, fieldbackground=WHITE,
                    foreground=TEXT_DARK, rowheight=TABLE_ROW_HEIGHT,
                    bordercolor=BORDER, borderwidth=1)
    style.map("Treeview", background=[("selected", ROW_SELECTED)],
              foreground=[("selected", TEXT_DARK)])
    style.configure("Treeview.Heading", background=NAVY, foreground=WHITE,
                    font=fonts["table_heading"], relief="flat", padding=(8, 5))
    style.map("Treeview.Heading", background=[("active", NAVY_LIGHT)])

    # Buttons: Primary (main action) and Secondary (Clear, Search, ...)
    style.configure("Primary.TButton", font=fonts["button"], padding=(10, 5),
                    background=ACCENT, foreground=WHITE, bordercolor=ACCENT,
                    lightcolor=ACCENT, darkcolor=ACCENT, focuscolor=WHITE)
    style.map("Primary.TButton",
              background=[("disabled", ACCENT_DISABLED), ("pressed", ACCENT_DARK),
                          ("active", ACCENT_DARK)],
              bordercolor=[("disabled", ACCENT_DISABLED), ("pressed", ACCENT_DARK),
                           ("active", ACCENT_DARK)],
              lightcolor=[("disabled", ACCENT_DISABLED), ("pressed", ACCENT_DARK),
                          ("active", ACCENT_DARK)],
              darkcolor=[("disabled", ACCENT_DISABLED), ("pressed", ACCENT_DARK),
                         ("active", ACCENT_DARK)],
              foreground=[("disabled", WHITE)])
    style.configure("Secondary.TButton", font=fonts["body"], padding=(10, 5),
                    background=WHITE, foreground=TEXT_DARK, bordercolor=BORDER,
                    lightcolor=WHITE, darkcolor=WHITE, focuscolor=ACCENT)
    style.map("Secondary.TButton",
              background=[("pressed", BACKGROUND), ("active", BACKGROUND)],
              lightcolor=[("pressed", BACKGROUND), ("active", BACKGROUND)],
              darkcolor=[("pressed", BACKGROUND), ("active", BACKGROUND)],
              foreground=[("disabled", TEXT_MUTED)])

    # Danger: white with red text and border (Cancel Appointment).
    style.configure("Danger.TButton", font=fonts["body"], padding=(10, 5),
                    background=WHITE, foreground=DANGER, bordercolor=DANGER,
                    lightcolor=WHITE, darkcolor=WHITE, focuscolor=DANGER)
    style.map("Danger.TButton",
              background=[("pressed", DANGER_LIGHT), ("active", DANGER_LIGHT)],
              lightcolor=[("pressed", DANGER_LIGHT), ("active", DANGER_LIGHT)],
              darkcolor=[("pressed", DANGER_LIGHT), ("active", DANGER_LIGHT)],
              foreground=[("disabled", TEXT_MUTED)],
              bordercolor=[("disabled", BORDER)])

    # Text boxes and drop-down lists: white, grey border, blue when selected.
    for widget in ("TEntry", "TCombobox"):
        style.configure(widget, fieldbackground=WHITE, foreground=TEXT_DARK,
                        bordercolor=BORDER, lightcolor=WHITE, darkcolor=WHITE,
                        padding=(6, 4))
        style.map(widget, bordercolor=[("focus", ACCENT)], lightcolor=[("focus", ACCENT)])
    style.configure("TCombobox", arrowcolor=NAVY, background=WHITE)
    style.map("TCombobox", fieldbackground=[("readonly", WHITE)],
              selectbackground=[("readonly", WHITE)],
              selectforeground=[("readonly", TEXT_DARK)],
              bordercolor=[("focus", ACCENT)], lightcolor=[("focus", ACCENT)])
    # Tick boxes on a white form.
    style.configure("Form.TCheckbutton", background=WHITE, foreground=TEXT_DARK)
    style.map("Form.TCheckbutton", background=[("active", WHITE)])
    # A drop-down list whose open list is wider than the box (long choices).
    style.configure("Wide.TCombobox", postoffset=(0, 0, 240, 0))
    root.option_add("*TCombobox*Listbox.font", fonts["body"])
    root.option_add("*TCombobox*Listbox.selectBackground", ROW_SELECTED)
    root.option_add("*TCombobox*Listbox.selectForeground", TEXT_DARK)

    # Tabs: the open tab is white with navy text, the others light grey.
    style.configure("TNotebook", background=BACKGROUND, borderwidth=0,
                    tabmargins=(0, 0, 0, 0))
    style.configure("TNotebook.Tab", font=fonts["body"], padding=(14, 6),
                    background=TAB_GREY, foreground=TEXT_MUTED, bordercolor=BORDER,
                    lightcolor=TAB_GREY)
    style.map("TNotebook.Tab", background=[("selected", WHITE)],
              foreground=[("selected", NAVY)], lightcolor=[("selected", WHITE)])
    return style


def format_long_date(day: date) -> str:
    """date(2026, 12, 2) -> 'Wednesday, 2 December 2026'."""
    return day.strftime("%A") + ", " + str(day.day) + " " + day.strftime("%B %Y")


def amount_text(centavos: int) -> str:
    """150050 -> '1,500.50' (what a fee box shows; the manager reads it back)."""
    return format(centavos // 100, ",") + "." + str(centavos % 100).zfill(2)


def format_pesos(centavos: int) -> str:
    """150050 -> '₱1,500.50'."""
    return "₱" + amount_text(centavos)


# ---------------------------------------------------------------------------
# Logo: a calendar with gold binding tabs and the scales of justice
# ---------------------------------------------------------------------------

def _rounded_rectangle(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float,
                       radius: float, **options: Any) -> int:
    """A rectangle with rounded corners (a smoothed polygon)."""
    r = radius
    points = (x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
              x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1)
    return canvas.create_polygon(points, smooth=True, **options)


def draw_logo_mark(canvas: tk.Canvas, left: float, top: float, size: float) -> None:
    """
    Draw the symbol inside a size x size square: a navy calendar with a thin
    gold edge, two gold binding tabs, and gold scales of justice inside.
    Every shape is tagged "mark". Drawn on a 100 x 100 grid, then scaled, so
    it stays sharp at any size.
    """
    s = size / 100

    def at(x: float, y: float) -> tuple[float, float]:
        return left + x * s, top + y * s

    line = max(1, round(3 * s))
    thin = max(1, round(2 * s))
    tag = "mark"

    _rounded_rectangle(canvas, *at(8, 14), *at(92, 94), radius=12 * s,
                       fill=NAVY, outline=GOLD, width=thin, tags=tag)      # calendar
    canvas.create_line(*at(8, 32), *at(92, 32), fill=GOLD, width=thin, tags=tag)
    for x in (30, 70):                                                     # binding tabs
        _rounded_rectangle(canvas, *at(x - 5, 4), *at(x + 5, 24), radius=4 * s,
                           fill=GOLD, outline=NAVY, width=max(1, round(1.5 * s)),
                           tags=tag)

    canvas.create_line(*at(50, 42), *at(50, 82), fill=GOLD, width=line, tags=tag)  # pillar
    canvas.create_oval(*at(46, 37), *at(54, 45), fill=GOLD, outline=GOLD, tags=tag)
    canvas.create_line(*at(26, 48), *at(74, 48), fill=GOLD, width=line,
                       capstyle="round", tags=tag)                         # beam
    canvas.create_line(*at(38, 84), *at(62, 84), fill=GOLD, width=line + 1,
                       capstyle="round", tags=tag)                         # base
    for x in (26, 74):                                                     # the two pans
        canvas.create_line(*at(x, 48), *at(x - 10, 66), fill=GOLD, width=thin, tags=tag)
        canvas.create_line(*at(x, 48), *at(x + 10, 66), fill=GOLD, width=thin, tags=tag)
        canvas.create_arc(*at(x - 12, 58), *at(x + 12, 74), start=180, extent=180,
                          style="chord", fill=GOLD, outline=GOLD, tags=tag)


def _draw_spaced_text(canvas: tk.Canvas, x: float, y: float, text: str, font: tuple,
                      colour: str, spacing: float, tag: str) -> float:
    """Draw text one letter at a time with extra space between letters.
    Returns the x where the text ends."""
    measure = tkfont.Font(root=canvas, font=font)
    for letter in text:
        canvas.create_text(x, y, text=letter, font=font, fill=colour, anchor="nw", tags=tag)
        x = x + measure.measure(letter) + spacing
    return x - spacing


def make_logo(parent: tk.Misc, fonts: dict[str, tuple], background: str = NAVY,
              compact: bool = True) -> tk.Canvas:
    """
    The Schedryn logo as one canvas: the symbol, the SCHEDRYN wordmark in a
    serif font, and the tagline. compact=True is the sidebar version (smaller,
    "LAW OFFICE"); compact=False is the full version with the full tagline.
    The wordmark is white on navy and navy on a light background.
    """
    if compact:
        mark_size, gap, tagline = 46, 10, SHORT_TAGLINE
        wordmark_font, tagline_font = fonts["wordmark"], fonts["tagline"]
    else:
        mark_size, gap, tagline = 76, 16, FULL_TAGLINE
        wordmark_font, tagline_font = fonts["wordmark_large"], fonts["caption"]
    wordmark_colour = WHITE if background == NAVY else NAVY

    canvas = tk.Canvas(parent, background=background, highlightthickness=0,
                       width=1, height=1)
    draw_logo_mark(canvas, 0, 0, mark_size)
    text_left = mark_size + gap
    wordmark_top = mark_size * 0.12
    wordmark_end = _draw_spaced_text(canvas, text_left, wordmark_top, WORDMARK,
                                     wordmark_font, wordmark_colour, 2, "wordmark")
    wordmark_height = tkfont.Font(root=canvas, font=wordmark_font).metrics("linespace")
    tagline_end = _draw_spaced_text(canvas, text_left + 1, wordmark_top + wordmark_height,
                                    tagline, tagline_font, GOLD, 1.5, "tagline")
    tagline_height = tkfont.Font(root=canvas, font=tagline_font).metrics("linespace")
    canvas.configure(width=max(wordmark_end, tagline_end) + 2,
                     height=max(mark_size, wordmark_top + wordmark_height + tagline_height) + 2)
    return canvas


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------

def make_table(parent: tk.Misc,
               columns: tuple[tuple[str, str, int], ...]) -> tuple[ttk.Frame, ttk.Treeview]:
    """
    A table with scroll bars. columns = ((key, heading, width in pixels), ...).
    Returns (frame holding the table, the Treeview).
    """
    frame = ttk.Frame(parent, style="Panel.TFrame")
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)
    tree = ttk.Treeview(frame, columns=[key for key, _, _ in columns],
                        show="headings", selectmode="browse")
    for key, heading, width in columns:
        tree.heading(key, text=heading, anchor="w")
        tree.column(key, width=width, minwidth=60, anchor="w", stretch=True)
    down = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    across = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=down.set, xscrollcommand=across.set)
    tree.grid(row=0, column=0, sticky="nsew")
    down.grid(row=0, column=1, sticky="ns")
    across.grid(row=1, column=0, sticky="ew")

    tree.tag_configure("even", background=WHITE)
    tree.tag_configure("odd", background=ROW_STRIPE)
    for status, colour in {**STATUS_COLOURS, **SERVICE_STATUS_COLOURS}.items():
        tree.tag_configure(status, foreground=colour)
    return frame, tree


def fill_table(tree: ttk.Treeview, rows: list[tuple[str, tuple, tuple[str, ...]]]) -> None:
    """Replace the table's rows. rows = [(row id, values, extra tags), ...]."""
    tree.delete(*tree.get_children())
    for index, (row_id, values, tags) in enumerate(rows):
        stripe = "odd" if index % 2 else "even"
        tree.insert("", "end", iid=row_id, values=values, tags=(stripe, *tags))


def make_table_note(table_frame: ttk.Frame) -> ttk.Label:
    """A grey note shown in the middle of an empty table (see show_table_note)."""
    return ttk.Label(table_frame, style="Note.TLabel")


def show_table_note(note: ttk.Label, text: str) -> None:
    """Show the note with this text, or hide it when text is ''."""
    if text:
        note.configure(text=text)
        note.place(relx=0.5, rely=0.5, anchor="center")
    else:
        note.place_forget()


def selected_row_id(tree: ttk.Treeview) -> int | None:
    """The database ID of the selected row (rows use the ID as their row id)."""
    selection = tree.selection()
    return int(selection[0]) if selection else None


def select_row(tree: ttk.Treeview, row_id: int) -> None:
    """Select and scroll to a row if the table shows it."""
    key = str(row_id)
    if tree.exists(key) and tree.selection() != (key,):
        tree.selection_set(key)
    if tree.exists(key):
        tree.see(key)


def set_enabled(button: ttk.Button, enabled: bool) -> None:
    button.state(["!disabled"] if enabled else ["disabled"])


# ---------------------------------------------------------------------------
# Forms
# ---------------------------------------------------------------------------

class Form:
    """
    A white panel with a title, labelled fields (label on the left, field on
    the right, required fields marked *), optional hints, and a button row.
    Fields hold exactly what the user typed; the managers check and clean it.
    """

    def __init__(self, parent: tk.Misc, app: SchedrynApp, title: str,
                 scrollable: bool = False, row_gap: int = 4) -> None:
        """scrollable: the form scrolls when it is taller than its space (a
        long form on a small screen). row_gap: space above and below a field."""
        self.app = app
        self.row_gap = row_gap
        self.footer: tk.Frame | None = None        # pinned button area (scrollable forms)
        self.panel = tk.Frame(parent, background=WHITE, highlightthickness=1,
                              highlightbackground=BORDER, highlightcolor=BORDER)
        holder = self._make_scrolling() if scrollable else self.panel
        self.body = tk.Frame(holder, background=WHITE)
        self.body.pack(fill="both", expand=True, padx=16, pady=14)
        self.body.columnconfigure(1, weight=1)
        self.title_label = tk.Label(self.body, text=title, background=WHITE,
                                    foreground=NAVY, font=app.fonts["form_title"])
        self.title_label.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        self.variables: dict[str, tk.StringVar] = {}
        self.fields: dict[str, ttk.Widget] = {}
        self.labels: dict[str, tk.Label] = {}
        self.hints: dict[str, tk.Label] = {}
        self.values: dict[str, tk.Label] = {}      # read-only lines (add_value)
        self._next_row = 1

    def _make_scrolling(self) -> tk.Frame:
        """Put the form on a canvas with a scroll bar that appears only when
        the form does not fit; the buttons stay pinned below it, always in
        view. Returns the frame the form is built in."""
        self.footer = tk.Frame(self.panel, background=WHITE)
        self.footer.pack(side="bottom", fill="x")
        tk.Frame(self.footer, background=BORDER, height=1).pack(fill="x")
        self.canvas = tk.Canvas(self.panel, background=WHITE, highlightthickness=0,
                                borderwidth=0)
        self.scrollbar = ttk.Scrollbar(self.panel, orient="vertical",
                                       command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(self.canvas, background=WHITE)
        self.canvas.create_window(0, 0, window=inner, anchor="nw")
        inner.bind("<Configure>", lambda event: self._fit_scrolling(inner))
        self.canvas.bind("<Configure>", lambda event: self._fit_scrolling(inner))
        # The mouse wheel scrolls the form while the pointer is over it.
        self.panel.bind_all("<MouseWheel>", self._on_mouse_wheel, add="+")
        return inner

    def _fit_scrolling(self, inner: tk.Frame) -> None:
        width, height = inner.winfo_reqwidth(), inner.winfo_reqheight()
        self.canvas.configure(width=width, scrollregion=(0, 0, width, height))
        if height > self.canvas.winfo_height() > 1:
            if not self.scrollbar.winfo_manager():
                self.scrollbar.pack(side="right", fill="y", before=self.canvas)
        elif self.scrollbar.winfo_manager():
            self.scrollbar.pack_forget()
            self.canvas.yview_moveto(0)

    def _on_mouse_wheel(self, event: tk.Event) -> None:
        if (self.scrollbar.winfo_manager()
                and str(event.widget).startswith(str(self.panel) + ".")):
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def add_entry(self, key: str, label: str, required: bool = False,
                  hint: str = "") -> ttk.Entry:
        variable = tk.StringVar(self.body)
        entry = ttk.Entry(self.body, textvariable=variable, width=24)
        self._place(key, label, required, variable, entry, hint)
        return entry

    def add_choice(self, key: str, label: str, values: tuple[str, ...],
                   required: bool = False, hint: str = "") -> ttk.Combobox:
        """A read-only drop-down list: only the listed values can be chosen."""
        variable = tk.StringVar(self.body)
        combobox = ttk.Combobox(self.body, textvariable=variable, values=list(values),
                                state="readonly", width=22)
        self._place(key, label, required, variable, combobox, hint)
        return combobox

    def _place(self, key: str, label: str, required: bool, variable: tk.StringVar,
               widget: ttk.Widget, hint: str) -> None:
        self._place_widget(key, label, required, widget, hint)
        self.variables[key] = variable
        self.fields[key] = widget

    def _place_widget(self, key: str, label: str, required: bool, widget: tk.Misc,
                      hint: str) -> None:
        """Grid a caption and a widget on the next row, and a hint under it."""
        self.labels[key] = tk.Label(self.body, text=label + (" *" if required else ""),
                                    background=WHITE, foreground=TEXT_DARK,
                                    font=self.app.fonts["body"])
        self.labels[key].grid(row=self._next_row, column=0, sticky="w", padx=(0, 12),
                              pady=self.row_gap)
        widget.grid(row=self._next_row, column=1, sticky="ew", pady=self.row_gap)
        self._next_row = self._next_row + 1
        if hint:
            self.hints[key] = tk.Label(self.body, text=hint, background=WHITE,
                                       foreground=TEXT_MUTED, font=self.app.fonts["hint"],
                                       justify="left")
            self.hints[key].grid(row=self._next_row, column=1, sticky="w",
                                 pady=(0, self.row_gap))
            self._next_row = self._next_row + 1

    def add_entry_pair(self, key: str, label: str, second_key: str, second_label: str,
                       required: bool = False, hint: str = "",
                       widths: tuple[int, int] = (9, 7)) -> tk.Frame:
        """Two short related fields on one row (for example Book No. / Series).
        Returns the row's frame, so a button can be added after the fields."""
        row = tk.Frame(self.body, background=WHITE)
        first_variable, second_variable = tk.StringVar(self.body), tk.StringVar(self.body)
        first = ttk.Entry(row, textvariable=first_variable, width=widths[0])
        first.pack(side="left")
        second_caption = tk.Label(row, text=second_label + (" *" if required else ""),
                                  background=WHITE, foreground=TEXT_DARK,
                                  font=self.app.fonts["body"])
        second_caption.pack(side="left", padx=(12, 8))
        second = ttk.Entry(row, textvariable=second_variable, width=widths[1])
        second.pack(side="left")
        self._place_widget(key, label, required, row, hint)
        self.labels[second_key] = second_caption
        self.variables[key], self.fields[key] = first_variable, first
        self.variables[second_key], self.fields[second_key] = second_variable, second
        return row

    def add_check(self, key: str, label: str, text: str,
                  variable: tk.BooleanVar) -> ttk.Checkbutton:
        """A tick box. Its variable is the caller's (Form.get() reads text only)."""
        check = ttk.Checkbutton(self.body, text=text, variable=variable,
                                style="Form.TCheckbutton")
        self._place_widget(key, label, False, check, "")
        self.fields[key] = check
        return check

    def add_value(self, key: str, label: str) -> tk.Label:
        """A read-only line: a grey caption and a value the screen fills in."""
        tk.Label(self.body, text=label, background=WHITE, foreground=TEXT_MUTED,
                 font=self.app.fonts["small"]).grid(
            row=self._next_row, column=0, sticky="nw", padx=(0, 12), pady=1)
        value = tk.Label(self.body, background=WHITE, foreground=TEXT_DARK,
                         font=self.app.fonts["body"], anchor="w", justify="left",
                         wraplength=220)
        value.grid(row=self._next_row, column=1, sticky="nw", pady=1)
        self._next_row = self._next_row + 1
        self.values[key] = value
        return value

    def add_note(self) -> tk.Label:
        """A line of small text across the form (empty until the screen sets it)."""
        note = tk.Label(self.body, background=WHITE, foreground=TEXT_MUTED,
                        font=self.app.fonts["small"], anchor="w", justify="left",
                        wraplength=320)
        note.grid(row=self._next_row, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self._next_row = self._next_row + 1
        return note

    def add_field_row(self) -> tk.Frame:
        """An empty row under the fields (no caption), e.g. for a small button."""
        row = tk.Frame(self.body, background=WHITE)
        row.grid(row=self._next_row, column=1, sticky="w", pady=(0, self.row_gap))
        self._next_row = self._next_row + 1
        return row

    def add_button_row(self) -> tk.Frame:
        if self.footer is not None:                  # scrollable: pinned below the form
            row = tk.Frame(self.footer, background=WHITE)
            row.pack(anchor="w", padx=16, pady=(10, 12))
            return row
        row = tk.Frame(self.body, background=WHITE)
        row.grid(row=self._next_row, column=0, columnspan=2, sticky="w", pady=(14, 0))
        self._next_row = self._next_row + 1
        return row

    def get(self) -> dict[str, str]:
        return {key: variable.get() for key, variable in self.variables.items()}

    def set(self, values: dict[str, Any]) -> None:
        for key, value in values.items():
            self.variables[key].set("" if value is None else str(value))

    def clear(self) -> None:
        for variable in self.variables.values():
            variable.set("")

    def set_title(self, title: str) -> None:
        self.title_label.configure(text=title)

    def set_hint(self, key: str, text: str) -> None:
        """Change the hint under a field (the field must have been given one)."""
        self.hints[key].configure(text=text)

    def set_required(self, key: str, label: str, required: bool) -> None:
        """Show or remove a field's * when whether it is required changes."""
        self.labels[key].configure(text=label + (" *" if required else ""))


def _button(parent: tk.Misc, text: str, command: Callable[[], Any],
            primary: bool = False, danger: bool = False) -> ttk.Button:
    style = "Primary.TButton" if primary else "Danger.TButton" if danger else "Secondary.TButton"
    button = ttk.Button(parent, text=text, command=command, style=style)
    button.pack(side="left", padx=(0, 8))
    return button


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

class Page(ttk.Frame):
    """A page in the content area. Built once; refresh() runs each time it opens."""

    title = ""

    def __init__(self, parent: tk.Misc, app: SchedrynApp) -> None:
        super().__init__(parent, style="Page.TFrame", padding=PAGE_PADDING)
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
    # Widths add up to fit the content area of a maximised 1280-pixel-wide
    # screen; wider windows stretch the columns.
    COLUMNS = (
        ("time", "Time", 110),
        ("reference", "Reference", 150),
        ("client", "Client", 180),
        ("service", "Legal Service", 190),
        ("matter", "Legal Matter", 220),
        ("status", "Status", 100),
    )

    def __init__(self, parent: tk.Misc, app: SchedrynApp) -> None:
        super().__init__(parent, app)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        cards = ttk.Frame(self, style="Page.TFrame")
        cards.grid(row=0, column=0, sticky="ew")
        self.card_values: dict[str, tk.Label] = {}
        for index, (key, caption, colour) in enumerate(self.CARDS):
            cards.columnconfigure(index, weight=1, uniform="cards")
            self.card_values[key] = self._make_card(cards, index, caption, colour)

        ttk.Label(self, text="Today's Schedule", style="Section.TLabel").grid(
            row=1, column=0, sticky="w", pady=(18, 6))
        table_frame, self.table = make_table(self, self.COLUMNS)
        table_frame.grid(row=2, column=0, sticky="nsew")
        self.empty_note = make_table_note(table_frame)

    def _make_card(self, parent: tk.Misc, index: int, caption: str,
                   colour: str) -> tk.Label:
        """A white card with a coloured stripe; returns the label for its value."""
        fonts = self.app.fonts
        card = tk.Frame(parent, background=WHITE, highlightthickness=1,
                        highlightbackground=BORDER, highlightcolor=BORDER)
        card.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else 10, 0))
        tk.Frame(card, background=colour, width=5).pack(side="left", fill="y")
        body = tk.Frame(card, background=WHITE)
        body.pack(side="left", fill="both", expand=True, padx=14, pady=10)
        tk.Label(body, text=caption, background=WHITE, foreground=TEXT_MUTED,
                 font=fonts["caption"]).pack(anchor="w")
        value = tk.Label(body, text="0", background=WHITE, foreground=colour,
                         font=fonts["card_value"])
        value.pack(anchor="w")
        return value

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
        self.card_values["today"].configure(text=str(len(schedule)))
        self.card_values["pending"].configure(
            text=str(sum(1 for a in everything if a["status"] == "Pending")))
        self.card_values["confirmed"].configure(
            text=str(sum(1 for a in everything if a["status"] == "Confirmed")))

        fill_table(self.table, [
            (str(a["appointment_id"]),
             (a["start_time"] + " – " + a["end_time"], a["appointment_reference"],
              a["client_name"], a["service_name"], a["legal_matter"], a["status"]),
             (a["status"],))
            for a in schedule])
        show_table_note(self.empty_note, "" if schedule else "No appointments today.")


class ClientsTab(ttk.Frame):
    """
    Clients: the add/update form on the left; the search bar, the client
    table and the selected client's appointment history on the right.
    Selecting a client loads it into the form for editing.
    """

    # Column widths fit a maximised 1280-pixel-wide screen beside the form.
    COLUMNS = (
        ("name", "Name", 170),
        ("type", "Client Type", 150),
        ("contact", "Contact", 110),
        ("email", "E-mail", 190),
    )
    HISTORY_COLUMNS = (
        ("date", "Date", 80),
        ("time", "Time", 90),
        ("reference", "Reference", 125),
        ("service", "Legal Service", 130),
        ("matter", "Legal Matter", 105),
        ("status", "Status", 75),
    )

    def __init__(self, parent: tk.Misc, app: SchedrynApp) -> None:
        super().__init__(parent, style="Page.TFrame", padding=PAGE_PADDING)
        self.app = app
        self.selected_id: int | None = None
        self.selected_name = ""
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        # Form (left)
        self.form = Form(self, app, "New Client")
        self.form.panel.grid(row=0, column=0, sticky="nsw", padx=(0, 12))
        self.form.add_entry("name", "Name", required=True)
        self.form.add_choice("client_type", "Client type", database.CLIENT_TYPES,
                             required=True)
        self.form.add_entry("contact", "Contact", required=True,
                            hint="e.g. 0917 123 4567 or (02) 8123 4567")
        self.form.add_entry("email", "E-mail")
        self.form.add_entry("address", "Address")
        buttons = self.form.add_button_row()
        self.add_button = _button(buttons, "Add Client", self.add, primary=True)
        self.save_button = _button(buttons, "Save Changes", self.save_changes)
        self.clear_button = _button(buttons, "Clear", self.clear)

        # Search bar, client table and history (right)
        right = ttk.Frame(self, style="Page.TFrame")
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=3)
        right.rowconfigure(3, weight=2)

        search_bar = ttk.Frame(right, style="Page.TFrame")
        search_bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(search_bar, text="Search by name").pack(side="left", padx=(0, 8))
        self.search_variable = tk.StringVar(self)
        search_entry = ttk.Entry(search_bar, textvariable=self.search_variable, width=28)
        search_entry.pack(side="left", padx=(0, 8))
        search_entry.bind("<Return>", lambda event: self.search())
        _button(search_bar, "Search", self.search)
        _button(search_bar, "Show All", self.show_all)

        table_frame, self.table = make_table(right, self.COLUMNS)
        table_frame.grid(row=1, column=0, sticky="nsew")
        self.table_note = make_table_note(table_frame)
        self.table.bind("<<TreeviewSelect>>", self._on_table_select)

        self.history_title = ttk.Label(right, text="Appointment History",
                                       style="Section.TLabel")
        self.history_title.grid(row=2, column=0, sticky="w", pady=(14, 6))
        history_frame, self.history_table = make_table(right, self.HISTORY_COLUMNS)
        history_frame.grid(row=3, column=0, sticky="nsew")
        self.history_note = make_table_note(history_frame)

        self._update_buttons()
        self._show_history()

    # --- loading -----------------------------------------------------------

    def refresh(self) -> None:
        """Reload the table (keeping the search and selection). The form keeps
        whatever is being typed."""
        clients = self.app.run_action(client_manager.list_clients, self.app.connection,
                                      self.search_variable.get())
        if clients is None:
            return
        fill_table(self.table, [
            (str(c["client_id"]),
             (c["name"], c["client_type"], c["contact"], c["email"] or ""), ())
            for c in clients])
        if clients:
            show_table_note(self.table_note, "")
        elif self.search_variable.get().strip():
            show_table_note(self.table_note, "No client name matches your search.")
        else:
            show_table_note(self.table_note, "No clients yet. Add one with the form.")
        if self.selected_id is not None:
            select_row(self.table, self.selected_id)
        self._show_history()

    def search(self) -> None:
        self.refresh()

    def show_all(self) -> None:
        self.search_variable.set("")
        self.refresh()

    def _on_table_select(self, event: tk.Event | None = None) -> None:
        client_id = selected_row_id(self.table)
        if client_id is not None and client_id != self.selected_id:
            self.select_client(client_id)

    def select_client(self, client_id: int) -> None:
        """Load a client into the form for editing and show their appointments."""
        client = self.app.run_action(client_manager.get_client, self.app.connection,
                                     client_id)
        if client is None:
            return
        self.selected_id = client_id
        self._load_form(client)
        select_row(self.table, client_id)
        self._update_buttons()
        self._show_history()

    def _load_form(self, client: dict) -> None:
        self.selected_name = client["name"]
        self.form.set({key: client[key]
                       for key in ("name", "client_type", "contact", "email", "address")})
        self.form.set_title("Edit Client")

    def _show_history(self) -> None:
        if self.selected_id is None:
            self.history_title.configure(text="Appointment History")
            fill_table(self.history_table, [])
            show_table_note(self.history_note, "Select a client to see their appointments.")
            return
        appointments = self.app.run_action(appointment_manager.list_appointments,
                                           self.app.connection, client_id=self.selected_id)
        if appointments is None:
            return
        self.history_title.configure(text="Appointment History — " + self.selected_name)
        fill_table(self.history_table, [
            (str(a["appointment_id"]),
             (a["appointment_date"], a["start_time"] + " – " + a["end_time"],
              a["appointment_reference"], a["service_name"], a["legal_matter"],
              a["status"]),
             (a["status"],))
            for a in appointments])
        show_table_note(self.history_note,
                        "" if appointments else "No appointments for this client yet.")

    # --- saving ------------------------------------------------------------

    def add(self) -> None:
        values = self.form.get()
        client = self.app.run_action(
            client_manager.add_client, self.app.connection, values["name"],
            values["client_type"], values["contact"], values["email"], values["address"])
        if client is None:
            return                                  # warning shown; form kept as typed
        self.app.set_status("Client " + client["name"] + " added.")
        self.search_variable.set("")                # so the new client is listed
        self.selected_id = client["client_id"]
        self._load_form(client)                     # shows the saved (cleaned) details
        self._update_buttons()
        self.refresh()

    def save_changes(self) -> None:
        if self.selected_id is None:
            return
        values = self.form.get()
        client = self.app.run_action(
            client_manager.update_client, self.app.connection, self.selected_id,
            values["name"], values["client_type"], values["contact"], values["email"],
            values["address"])
        if client is None:
            return
        self.app.set_status("Client " + client["name"] + " updated.")
        self._load_form(client)
        self.refresh()

    def clear(self) -> None:
        """Empty the form for a new client."""
        self.selected_id = None
        self.selected_name = ""
        self.form.clear()
        self.form.set_title("New Client")
        self.table.selection_remove(*self.table.selection())
        self._update_buttons()
        self._show_history()

    def _update_buttons(self) -> None:
        set_enabled(self.save_button, self.selected_id is not None)


class ServicesTab(ttk.Frame):
    """
    Legal services: the add/update form on the left; the table of all
    services (active and inactive) with Activate/Deactivate on the right.
    """

    COLUMNS = (
        ("name", "Legal Service", 210),
        ("category", "Category", 165),
        ("fee", "Fee", 95),
        ("duration", "Duration", 80),
        ("status", "Status", 80),
    )

    def __init__(self, parent: tk.Misc, app: SchedrynApp) -> None:
        super().__init__(parent, style="Page.TFrame", padding=PAGE_PADDING)
        self.app = app
        self.selected_id: int | None = None
        self.services: dict[int, dict] = {}         # last loaded, by service_id
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        self.form = Form(self, app, "New Legal Service")
        self.form.panel.grid(row=0, column=0, sticky="nsw", padx=(0, 12))
        self.form.add_entry("name", "Name", required=True)
        self.form.add_choice("category", "Category", database.SERVICE_CATEGORIES,
                             required=True)
        self.form.add_entry("fee", "Fee (₱)", required=True,
                            hint="In pesos, e.g. 1500 or 1,500.50")
        self.form.add_entry("duration", "Duration", required=True,
                            hint="In minutes, e.g. 60")
        buttons = self.form.add_button_row()
        self.add_button = _button(buttons, "Add Service", self.add, primary=True)
        self.save_button = _button(buttons, "Save Changes", self.save_changes)
        self.clear_button = _button(buttons, "Clear", self.clear)

        right = ttk.Frame(self, style="Page.TFrame")
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)
        table_frame, self.table = make_table(right, self.COLUMNS)
        table_frame.grid(row=0, column=0, sticky="nsew")
        self.table_note = make_table_note(table_frame)
        self.table.bind("<<TreeviewSelect>>", self._on_table_select)

        actions = ttk.Frame(right, style="Page.TFrame")
        actions.grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.activate_button = _button(actions, "Activate", lambda: self.change_status(True))
        self.deactivate_button = _button(actions, "Deactivate",
                                         lambda: self.change_status(False))
        self._update_buttons()

    # --- loading -----------------------------------------------------------

    def refresh(self) -> None:
        services = self.app.run_action(service_manager.list_services, self.app.connection)
        if services is None:
            return
        self.services = {s["service_id"]: s for s in services}
        fill_table(self.table, [
            (str(s["service_id"]),
             (s["name"], s["category"], format_pesos(s["price_centavos"]),
              str(s["duration_min"]) + " min", s["status"]),
             (s["status"],))
            for s in services])
        show_table_note(self.table_note,
                        "" if services else "No legal services yet. Add one with the form.")
        if self.selected_id is not None:
            select_row(self.table, self.selected_id)
        self._update_buttons()

    def _on_table_select(self, event: tk.Event | None = None) -> None:
        service_id = selected_row_id(self.table)
        if service_id is not None and service_id != self.selected_id:
            self.select_service(service_id)

    def select_service(self, service_id: int) -> None:
        """Load a service into the form for editing."""
        service = self.app.run_action(service_manager.get_service, self.app.connection,
                                      service_id)
        if service is None:
            return
        self.selected_id = service_id
        self.services[service_id] = service
        self._load_form(service)
        select_row(self.table, service_id)
        self._update_buttons()

    def _load_form(self, service: dict) -> None:
        self.form.set({"name": service["name"], "category": service["category"],
                       "fee": amount_text(service["price_centavos"]),
                       "duration": service["duration_min"]})
        self.form.set_title("Edit Legal Service")

    # --- saving ------------------------------------------------------------

    def add(self) -> None:
        values = self.form.get()
        service = self.app.run_action(
            service_manager.add_service, self.app.connection, values["name"],
            values["category"], values["fee"], values["duration"])
        if service is None:
            return
        self.app.set_status("Legal service " + service["name"] + " added.")
        self.selected_id = service["service_id"]
        self._load_form(service)
        self.refresh()

    def save_changes(self) -> None:
        if self.selected_id is None:
            return
        values = self.form.get()
        service = self.app.run_action(
            service_manager.update_service, self.app.connection, self.selected_id,
            values["name"], values["category"], values["fee"], values["duration"])
        if service is None:
            return
        self.app.set_status("Legal service " + service["name"] + " updated.")
        self._load_form(service)
        self.refresh()

    def change_status(self, activate: bool) -> None:
        if self.selected_id is None:
            return
        action = (service_manager.activate_service if activate
                  else service_manager.deactivate_service)
        service = self.app.run_action(action, self.app.connection, self.selected_id)
        if service is None:
            return
        self.app.set_status("Legal service " + service["name"] + " is now "
                            + service["status"].lower() + ".")
        self.refresh()

    def clear(self) -> None:
        self.selected_id = None
        self.form.clear()
        self.form.set_title("New Legal Service")
        self.table.selection_remove(*self.table.selection())
        self._update_buttons()

    def _update_buttons(self) -> None:
        """Grey out actions that do not apply (the managers still check)."""
        status = self.services.get(self.selected_id, {}).get("status")
        set_enabled(self.save_button, self.selected_id is not None)
        set_enabled(self.activate_button, status == "Inactive")
        set_enabled(self.deactivate_button, status == "Active")


class AppointmentsTab(ttk.Frame):
    """
    Appointments: the booking form on the left; the search bar, the
    appointment table and the selected appointment's details (with its
    payment summary, Reschedule and the status actions) on the right.

    Every rule (office hours, overlaps, conflicts of interest, which status
    changes are allowed, no cancelling once paid) is checked by
    appointment_manager. Buttons that cannot apply are greyed out only as a
    hint; the manager still decides.
    """

    COLUMNS = (
        ("reference", "Reference", 135),
        ("date", "Date", 85),
        ("time", "Time", 95),
        ("client", "Client", 140),
        ("service", "Legal Service", 150),
        ("matter", "Legal Matter", 150),
        ("status", "Status", 85),
        ("fee", "Fee", 90),
        ("payment", "Payment", 105),
    )
    NO_SERVICE_HINT = "Choose a service to see its fee and duration"
    NO_SELECTION_TITLE = "Select an appointment to see its details"
    # (key, caption) for the two columns of the details panel
    DETAILS_LEFT = (("client", "Client"), ("service", "Legal service"),
                    ("when", "Date and time"), ("matter", "Legal matter"),
                    ("adverse", "Adverse party"))
    DETAILS_RIGHT = (("fee", "Fee"), ("paid", "Total paid"), ("balance", "Balance"),
                     ("payment", "Payment status"), ("conflict", "Conflict check"))

    def __init__(self, parent: tk.Misc, app: SchedrynApp) -> None:
        super().__init__(parent, style="Page.TFrame", padding=PAGE_PADDING)
        self.app = app
        self.selected_id: int | None = None
        self.current: dict | None = None             # the selected appointment
        self.client_choices: dict[str, int] = {}     # drop-down text -> client_id
        self.service_choices: dict[str, dict] = {}   # service name -> active service
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        # Booking form (left)
        self.form = Form(self, app, "New Appointment")
        self.form.panel.grid(row=0, column=0, sticky="nsw", padx=(0, 12))
        self.form.add_choice("client", "Client", (), required=True,
                             hint="New clients are added in the Clients tab")
        service_field = self.form.add_choice("service", "Legal service", (), required=True,
                                             hint=self.NO_SERVICE_HINT)
        service_field.bind("<<ComboboxSelected>>", lambda event: self._show_service_details())
        self.form.add_entry("legal_matter", "Legal matter", required=True)
        self.form.add_entry("adverse_party", "Adverse party",
                            hint="Optional; checked for conflicts of interest")
        self.form.add_entry("date", "Date", required=True,
                            hint="YYYY-MM-DD, for example 2026-12-08")
        self.form.add_entry("start_time", "Start time", required=True,
                            hint="24-hour HH:MM; office hours "
                                 + appointment_manager.OFFICE_OPENS + "–"
                                 + appointment_manager.OFFICE_CLOSES)
        buttons = self.form.add_button_row()
        self.book_button = _button(buttons, "Book Appointment", self.book, primary=True)
        self.clear_button = _button(buttons, "Clear", self.clear_form)

        # Search bar, table and details (right)
        right = ttk.Frame(self, style="Page.TFrame")
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)

        search_bar = ttk.Frame(right, style="Page.TFrame")
        search_bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(search_bar, text="Client or reference").pack(side="left", padx=(0, 6))
        self.search_variable = tk.StringVar(self)
        search_entry = ttk.Entry(search_bar, textvariable=self.search_variable, width=18)
        search_entry.pack(side="left", padx=(0, 10))
        ttk.Label(search_bar, text="Date").pack(side="left", padx=(0, 6))
        self.date_filter_variable = tk.StringVar(self)
        date_entry = ttk.Entry(search_bar, textvariable=self.date_filter_variable, width=11)
        date_entry.pack(side="left", padx=(0, 10))
        for entry in (search_entry, date_entry):
            entry.bind("<Return>", lambda event: self.search())
        _button(search_bar, "Search", self.search)
        _button(search_bar, "Show All", self.show_all)

        table_frame, self.table = make_table(right, self.COLUMNS)
        table_frame.grid(row=1, column=0, sticky="nsew")
        self.table_note = make_table_note(table_frame)
        self.table.bind("<<TreeviewSelect>>", self._on_table_select)

        self._build_details(right)
        self._show_details()

    def _build_details(self, parent: tk.Misc) -> None:
        fonts = self.app.fonts
        panel = tk.Frame(parent, background=WHITE, highlightthickness=1,
                         highlightbackground=BORDER, highlightcolor=BORDER)
        panel.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        body = tk.Frame(panel, background=WHITE)
        body.pack(fill="both", expand=True, padx=14, pady=10)
        body.columnconfigure(1, weight=1)
        body.columnconfigure(3, weight=1)

        header = tk.Frame(body, background=WHITE)
        header.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 6))
        self.details_title = tk.Label(header, background=WHITE, foreground=NAVY,
                                      font=fonts["form_title"])
        self.details_title.pack(side="left")
        self.details_status = tk.Label(header, background=WHITE, font=fonts["form_title"])
        self.details_status.pack(side="left", padx=(10, 0))

        self.details_values: dict[str, tk.Label] = {}
        for column, items in ((0, self.DETAILS_LEFT), (2, self.DETAILS_RIGHT)):
            for row, (key, caption) in enumerate(items, start=1):
                tk.Label(body, text=caption, background=WHITE, foreground=TEXT_MUTED,
                         font=fonts["small"]).grid(row=row, column=column, sticky="nw",
                                                   padx=(0 if column == 0 else 18, 8), pady=1)
                value = tk.Label(body, background=WHITE, foreground=TEXT_DARK,
                                 font=fonts["body"], anchor="w", justify="left",
                                 wraplength=230)
                value.grid(row=row, column=column + 1, sticky="nw", pady=1)
                self.details_values[key] = value

        reschedule = tk.Frame(body, background=WHITE)
        reschedule.grid(row=6, column=0, columnspan=4, sticky="w", pady=(10, 0))
        tk.Label(reschedule, text="Reschedule to", background=WHITE, foreground=TEXT_DARK,
                 font=fonts["body"]).pack(side="left", padx=(0, 8))
        self.new_date_variable = tk.StringVar(self)
        ttk.Entry(reschedule, textvariable=self.new_date_variable, width=11).pack(
            side="left", padx=(0, 6))
        self.new_time_variable = tk.StringVar(self)
        ttk.Entry(reschedule, textvariable=self.new_time_variable, width=6).pack(
            side="left", padx=(0, 8))
        self.reschedule_button = _button(reschedule, "Reschedule", self.reschedule)
        tk.Label(reschedule, text="YYYY-MM-DD  HH:MM", background=WHITE,
                 foreground=TEXT_MUTED, font=fonts["hint"]).pack(side="left")

        actions = tk.Frame(body, background=WHITE)
        actions.grid(row=7, column=0, columnspan=4, sticky="w", pady=(10, 0))
        self.confirm_button = _button(actions, "Confirm", self.confirm, primary=True)
        self.complete_button = _button(actions, "Complete", self.complete)
        self.cancel_button = _button(actions, "Cancel Appointment", self.cancel, danger=True)

    # --- loading -----------------------------------------------------------

    def refresh(self) -> None:
        """Reload the drop-down lists, the table and the details. What is
        being typed in the form is kept. Stops at the first problem, so a
        database error is reported once."""
        if self._load_choices() and self._load_table():
            self._show_details()

    def _load_choices(self) -> bool:
        connection = self.app.connection
        loaded = self.app.run_action(lambda: (
            client_manager.list_clients(connection),
            service_manager.list_services(connection, active_only=True)))
        if loaded is None:
            return False
        clients, services = loaded

        # Client: "name · contact"; the ID is added only if that is not unique.
        chosen_client = self.client_choices.get(self.form.variables["client"].get())
        labels = [c["name"] + " · " + c["contact"] for c in clients]
        repeated = {label for label in labels if labels.count(label) > 1}
        self.client_choices = {}
        for client, label in zip(clients, labels):
            if label in repeated:
                label = label + " · #" + str(client["client_id"])
            self.client_choices[label] = client["client_id"]
        self.form.fields["client"].configure(values=list(self.client_choices))
        self.form.variables["client"].set(next(
            (label for label, client_id in self.client_choices.items()
             if client_id == chosen_client), ""))

        # Service: only active services can be booked.
        chosen_service = self.service_choices.get(
            self.form.variables["service"].get(), {}).get("service_id")
        self.service_choices = {s["name"]: s for s in services}
        self.form.fields["service"].configure(values=list(self.service_choices))
        self.form.variables["service"].set(next(
            (name for name, s in self.service_choices.items()
             if s["service_id"] == chosen_service), ""))
        self._show_service_details()
        return True

    def _show_service_details(self) -> None:
        service = self.service_choices.get(self.form.variables["service"].get())
        if service is None:
            self.form.set_hint("service", self.NO_SERVICE_HINT)
        else:
            self.form.set_hint("service", "Fee " + format_pesos(service["price_centavos"])
                               + " · " + str(service["duration_min"]) + " minutes")

    def _load_table(self) -> bool:
        connection = self.app.connection
        search_text = self.search_variable.get()
        appointment_date = self.date_filter_variable.get()

        def load() -> list[tuple[dict, dict]]:
            return [(a, transaction_manager.get_payment_summary(connection,
                                                                a["appointment_id"]))
                    for a in appointment_manager.list_appointments(
                        connection, search_text, appointment_date)]

        rows = self.app.run_action(load)
        if rows is None:
            return False                 # e.g. a date filter that is not a real date
        fill_table(self.table, [
            (str(a["appointment_id"]),
             (a["appointment_reference"], a["appointment_date"],
              a["start_time"] + " – " + a["end_time"], a["client_name"],
              a["service_name"], a["legal_matter"], a["status"],
              format_pesos(a["fee_centavos"]), summary["payment_status"]),
             (a["status"],))
            for a, summary in rows])
        if rows:
            show_table_note(self.table_note, "")
        elif search_text.strip() or appointment_date.strip():
            show_table_note(self.table_note, "No appointments match your search.")
        else:
            show_table_note(self.table_note, "No appointments yet. Book one with the form.")
        if self.selected_id is not None:
            select_row(self.table, self.selected_id)
        return True

    def search(self) -> None:
        self._load_table()

    def show_all(self) -> None:
        self.search_variable.set("")
        self.date_filter_variable.set("")
        self._load_table()

    def _on_table_select(self, event: tk.Event | None = None) -> None:
        appointment_id = selected_row_id(self.table)
        if appointment_id is not None and appointment_id != self.selected_id:
            self.select_appointment(appointment_id)

    def select_appointment(self, appointment_id: int) -> None:
        """Show an appointment's details and payment summary."""
        self.selected_id = appointment_id
        select_row(self.table, appointment_id)
        self._show_details(reset_reschedule=True)

    def _show_details(self, reset_reschedule: bool = False) -> None:
        if self.selected_id is None:
            self.current = None
            self.details_title.configure(text=self.NO_SELECTION_TITLE)
            self.details_status.configure(text="")
            for value in self.details_values.values():
                value.configure(text="")
            self.new_date_variable.set("")
            self.new_time_variable.set("")
            for button in (self.confirm_button, self.complete_button,
                           self.reschedule_button, self.cancel_button):
                set_enabled(button, False)
            return

        connection, appointment_id = self.app.connection, self.selected_id
        loaded = self.app.run_action(lambda: (
            appointment_manager.get_appointment(connection, appointment_id),
            transaction_manager.get_payment_summary(connection, appointment_id)))
        if loaded is None:
            return
        appointment, summary = loaded
        self.current = appointment
        status = appointment["status"]
        self.details_title.configure(text=appointment["appointment_reference"])
        self.details_status.configure(text=status,
                                      foreground=STATUS_COLOURS.get(status, TEXT_DARK))
        texts = {
            "client": appointment["client_name"],
            "service": appointment["service_name"],
            "when": (appointment["appointment_date"] + ", " + appointment["start_time"]
                     + " – " + appointment["end_time"]),
            "matter": appointment["legal_matter"],
            "adverse": appointment["adverse_party"] or "None",
            "fee": format_pesos(summary["fee_centavos"]),
            "paid": format_pesos(summary["total_paid_centavos"]),
            "balance": format_pesos(summary["balance_centavos"]),
            "payment": summary["payment_status"],
            "conflict": appointment["conflict_check"],
        }
        for key, text in texts.items():
            self.details_values[key].configure(text=text)
        if reset_reschedule:
            self.new_date_variable.set(appointment["appointment_date"])
            self.new_time_variable.set(appointment["start_time"])

        # Hints only; appointment_manager enforces the real rules.
        still_open = status in ("Pending", "Confirmed")
        set_enabled(self.confirm_button, status == "Pending")
        set_enabled(self.complete_button, status == "Confirmed")
        set_enabled(self.reschedule_button, still_open)
        set_enabled(self.cancel_button, still_open and summary["payment_count"] == 0)

    # --- booking -----------------------------------------------------------

    def book(self) -> None:
        values = self.form.get()
        client_id = self.client_choices.get(values["client"])
        service = self.service_choices.get(values["service"])
        if client_id is None:
            self.app.show_warning("Please choose a client.")
            return
        if service is None:
            self.app.show_warning("Please choose a legal service.")
            return
        connection = self.app.connection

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
            if not messagebox.askyesno("Possible conflict of interest", message,
                                       icon="warning", parent=self.app.root):
                self.app.set_status("Booking stopped: the possible conflict of interest "
                                    "was not acknowledged. Nothing was saved.")
                return
            acknowledged = True

        # The manager checks everything again, including the conflict check.
        appointment = self.app.run_action(
            appointment_manager.create_appointment, connection, client_id,
            service["service_id"], values["legal_matter"], values["adverse_party"],
            values["date"], values["start_time"], acknowledged, self.app.clock())
        if appointment is None:
            return                                   # warning shown; form kept as typed
        reference = appointment["appointment_reference"]
        self.app.set_status("Appointment " + reference + " booked.")
        self.clear_form()
        self.search_variable.set("")                 # so the new appointment is listed
        self.date_filter_variable.set("")
        self.selected_id = appointment["appointment_id"]
        self._load_table()
        self._show_details(reset_reschedule=True)
        messagebox.showinfo(
            "Appointment booked",
            "Appointment " + reference + " has been booked.\n\n"
            + appointment["client_name"] + " · " + appointment["service_name"] + "\n"
            + appointment["appointment_date"] + ", " + appointment["start_time"] + " – "
            + appointment["end_time"],
            parent=self.app.root)

    def clear_form(self) -> None:
        self.form.clear()
        self._show_service_details()

    # --- actions on the selected appointment -------------------------------

    def confirm(self) -> None:
        """Confirm, then offer to record a payment. Confirming never records
        one: a payment is saved only from the Record Payment form."""
        appointment = self._change_status(appointment_manager.confirm_appointment,
                                          "confirmed")
        if appointment is None:
            return
        appointment_id = appointment["appointment_id"]
        summary = self.app.run_action(transaction_manager.get_payment_summary,
                                      self.app.connection, appointment_id)
        if summary is None:
            return
        reference = appointment["appointment_reference"]
        if summary["balance_centavos"] <= 0:
            messagebox.showinfo(
                "Appointment confirmed",
                "Appointment " + reference + " is confirmed.\n\n"
                "Its legal fee of " + format_pesos(summary["fee_centavos"])
                + " is already fully paid, so no payment is needed.",
                parent=self.app.root)
            return
        if messagebox.askyesno(
                "Record a payment?",
                "Appointment " + reference + " is confirmed.\n\n"
                "Legal fee: " + format_pesos(summary["fee_centavos"]) + "\n"
                "Balance: " + format_pesos(summary["balance_centavos"])
                + " (" + summary["payment_status"] + ")\n\n"
                "Do you want to record a payment now?",
                parent=self.app.root):
            self.app.open_payment(appointment_id)

    def complete(self) -> None:
        if self.current is None:
            return
        if messagebox.askyesno(
                "Complete appointment",
                "Mark " + self.current["appointment_reference"] + " as Completed?\n\n"
                "A completed appointment cannot be changed afterwards.",
                parent=self.app.root):
            self._change_status(appointment_manager.complete_appointment, "completed")

    def cancel(self) -> None:
        if self.current is None:
            return
        a = self.current
        if messagebox.askyesno(
                "Cancel appointment",
                "Cancel " + a["appointment_reference"] + " for " + a["client_name"]
                + " on " + a["appointment_date"] + " at " + a["start_time"] + "?\n\n"
                "Its time slot will be freed. A cancelled appointment cannot be "
                "changed afterwards.",
                icon="warning", parent=self.app.root):
            self._change_status(appointment_manager.cancel_appointment, "cancelled")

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
        appointment = self.app.run_action(
            appointment_manager.reschedule_appointment, self.app.connection,
            self.selected_id, self.new_date_variable.get(), self.new_time_variable.get(),
            self.app.clock())
        if appointment is None:
            return
        self.app.set_status("Appointment " + appointment["appointment_reference"]
                            + " moved to " + appointment["appointment_date"] + ", "
                            + appointment["start_time"] + " – " + appointment["end_time"]
                            + ".")
        self._load_table()
        self._show_details(reset_reschedule=True)


class NotarialRegisterTab(ttk.Frame):
    """
    Notarial Register (Schedryn.md 1.5): the entry form on the left; the
    search bar, the register table and the selected entry's complete details
    (read only) on the right.

    Entries are PERMANENT. This screen can only add and show them: there is
    no edit or delete, and an entry is saved only after the lawyer confirms.
    notarial_register_manager checks every rule (Doc. No. used once per Book
    and Series, dates, identity, 'Other' needs remarks, linked appointment).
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
    NO_SELECTION_TEXT = "Select an entry to see its complete details."
    PERMANENT_WARNING = ("Notarial register entries are permanent. Once saved, they "
                         "cannot be edited or deleted. Do you want to continue?")
    EVIDENCE_LABEL = "Evidence of identity"
    REMARKS_LABEL = "Remarks"
    OTHER_ACT = "Other"

    def __init__(self, parent: tk.Misc, app: SchedrynApp) -> None:
        super().__init__(parent, style="Page.TFrame", padding=PAGE_PADDING)
        self.app = app
        self.selected_id: int | None = None
        self.appointment_choices: dict[str, int | None] = {self.NO_LINK: None}
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        # Entry form (left); it scrolls on small screens.
        self.form = Form(self, app, "New Register Entry", scrollable=True, row_gap=3)
        self.form.panel.grid(row=0, column=0, sticky="nsw", padx=(0, 12))
        self.form.add_entry_pair("book_no", "Book No.", "series", "Series", required=True)
        self.form.add_entry_pair("page_no", "Page No.", "doc_no", "Doc. No.",
                                 required=True, widths=(9, 5))
        suggest_row = self.form.add_field_row()
        self.next_doc_button = _button(suggest_row, "Next Doc. No.", self.suggest_doc_no)
        self.form.add_entry_pair("entry_date", "Entry date", "entry_time", "Time",
                                 required=True, widths=(11, 6),
                                 hint="YYYY-MM-DD and 24-hour HH:MM")
        self.form.add_choice("notarial_act", "Notarial act", database.NOTARIAL_ACTS,
                             required=True)
        self.form.add_entry("document_title", "Document title", required=True)
        self.form.add_entry("principal_names", "Principal names", required=True)
        self.form.add_entry("principal_addresses", "Principal addresses", required=True)
        self.personally_known_variable = tk.BooleanVar(self, value=False)
        self.form.add_check("personally_known", "Identity",
                            "Personally known to me",
                            self.personally_known_variable)
        self.form.add_entry("competent_evidence", self.EVIDENCE_LABEL, hint=" ")
        self.form.add_entry("witnesses", "Witnesses")
        self.form.add_entry("fee", "Notarial fee (₱)", required=True)
        self.form.add_entry("place", "Place", required=True)
        link = self.form.add_choice("appointment", "Appointment", (self.NO_LINK,),
                                    hint="Optional; cancelled ones are not listed")
        link.configure(style="Wide.TCombobox")
        self.form.add_entry("remarks", self.REMARKS_LABEL, hint=" ")
        buttons = self.form.add_button_row()
        self.save_button = _button(buttons, "Save Entry", self.save_entry, primary=True)
        self.clear_button = _button(buttons, "Clear", self.clear_form)
        # Keep the * marks and hints in step with the act and the identity box.
        self.form.variables["notarial_act"].trace_add(
            "write", lambda *args: self._show_requirements())
        self.personally_known_variable.trace_add(
            "write", lambda *args: self._show_requirements())

        # Search bar, register table and details (right)
        right = ttk.Frame(self, style="Page.TFrame")
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(2, weight=1)

        search_bar = ttk.Frame(right, style="Page.TFrame")
        search_bar.grid(row=0, column=0, sticky="ew")
        ttk.Label(search_bar, text="Search").pack(side="left", padx=(0, 6))
        self.search_variable = tk.StringVar(self)
        self.book_filter_variable = tk.StringVar(self)
        self.series_filter_variable = tk.StringVar(self)
        search_entry = ttk.Entry(search_bar, textvariable=self.search_variable, width=12)
        search_entry.pack(side="left", padx=(0, 10))
        ttk.Label(search_bar, text="Book No.").pack(side="left", padx=(0, 6))
        book_entry = ttk.Entry(search_bar, textvariable=self.book_filter_variable, width=5)
        book_entry.pack(side="left", padx=(0, 10))
        ttk.Label(search_bar, text="Series").pack(side="left", padx=(0, 6))
        series_entry = ttk.Entry(search_bar, textvariable=self.series_filter_variable,
                                 width=5)
        series_entry.pack(side="left", padx=(0, 10))
        for entry in (search_entry, book_entry, series_entry):
            entry.bind("<Return>", lambda event: self.search())
        _button(search_bar, "Search", self.search)
        _button(search_bar, "Show All", self.show_all)
        tk.Label(right, text="Search matches principal names or the document title",
                 background=BACKGROUND, foreground=TEXT_MUTED,
                 font=app.fonts["hint"]).grid(row=1, column=0, sticky="w", pady=(2, 6))

        table_frame, self.table = make_table(right, self.COLUMNS)
        table_frame.grid(row=2, column=0, sticky="nsew")
        self.table_note = make_table_note(table_frame)
        self.table.bind("<<TreeviewSelect>>", self._on_table_select)

        self._build_details(right)
        self._show_requirements()
        self._show_details()

    def _build_details(self, parent: tk.Misc) -> None:
        """A read-only view of the selected entry (text that cannot be edited)."""
        fonts = self.app.fonts
        panel = tk.Frame(parent, background=WHITE, highlightthickness=1,
                         highlightbackground=BORDER, highlightcolor=BORDER)
        panel.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        panel.columnconfigure(0, weight=1)
        self.details = tk.Text(panel, height=9, wrap="word", background=WHITE,
                               foreground=TEXT_DARK, font=fonts["body"], relief="flat",
                               borderwidth=0, highlightthickness=0, padx=14, pady=8,
                               cursor="arrow", tabs=(150,))
        scrollbar = ttk.Scrollbar(panel, orient="vertical", command=self.details.yview)
        self.details.configure(yscrollcommand=scrollbar.set)
        self.details.grid(row=0, column=0, sticky="ew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.details.tag_configure("title", font=fonts["form_title"], foreground=NAVY,
                                   spacing3=6)
        self.details.tag_configure("note", font=fonts["hint"], foreground=TEXT_MUTED,
                                   spacing3=6)
        self.details.tag_configure("caption", font=fonts["small"], foreground=TEXT_MUTED)
        self.details.tag_configure("line", lmargin2=150, spacing1=1)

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
        chosen = self.appointment_choices.get(self.form.variables["appointment"].get())
        # A cancelled appointment cannot be linked, so it is not offered.
        self.appointment_choices = {self.NO_LINK: None}
        for a in appointments:
            if a["status"] != "Cancelled":
                label = " · ".join((a["appointment_reference"], a["client_name"],
                                    a["appointment_date"], a["service_name"]))
                self.appointment_choices[label] = a["appointment_id"]
        self.form.fields["appointment"].configure(values=list(self.appointment_choices))
        self.form.variables["appointment"].set(next(
            (label for label, appointment_id in self.appointment_choices.items()
             if appointment_id == chosen), self.NO_LINK))
        return True

    def _load_table(self) -> bool:
        search_text = self.search_variable.get()
        book_no = self.book_filter_variable.get()
        series = self.series_filter_variable.get()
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
            rows.append((str(e["entry_id"]),
                         tuple(cells[key] for key, _, _ in self.COLUMNS), ()))
        fill_table(self.table, rows)
        if entries:
            show_table_note(self.table_note, "")
        elif search_text.strip() or book_no.strip() or series.strip():
            show_table_note(self.table_note, "No register entries match your search.")
        else:
            show_table_note(self.table_note,
                            "No register entries yet. Record one with the form.")
        if self.selected_id is not None:
            select_row(self.table, self.selected_id)
        return True

    def search(self) -> None:
        self._load_table()

    def show_all(self) -> None:
        self.search_variable.set("")
        self.book_filter_variable.set("")
        self.series_filter_variable.set("")
        self._load_table()

    def _on_table_select(self, event: tk.Event | None = None) -> None:
        entry_id = selected_row_id(self.table)
        if entry_id is not None and entry_id != self.selected_id:
            self.select_entry(entry_id)

    def select_entry(self, entry_id: int) -> None:
        """Show an entry's complete details (read only)."""
        self.selected_id = entry_id
        select_row(self.table, entry_id)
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
             ("Place", entry["place"]),
             ("Appointment", entry["appointment_reference"] or "None"),
             ("Remarks", entry["remarks"] or "None")])

    def _write_details(self, title: str, note: str, lines: list[tuple[str, str]]) -> None:
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("end", title + "\n", "title")
        if note:
            self.details.insert("end", note + "\n", "note")
        for caption, value in lines:
            self.details.insert("end", caption + "\t", ("caption", "line"))
            self.details.insert("end", value + "\n", "line")
        self.details.configure(state="disabled")     # read only

    def details_text(self) -> str:
        """The text of the details view (what the user can read there)."""
        return self.details.get("1.0", "end-1c").rstrip("\n")

    # --- the form ----------------------------------------------------------

    def _show_requirements(self) -> None:
        """Mark Remarks and Evidence of identity * when they are required, and
        say why. (The manager enforces both rules.)"""
        other = self.form.variables["notarial_act"].get() == self.OTHER_ACT
        self.form.set_required("remarks", self.REMARKS_LABEL, other)
        self.form.set_hint("remarks", "Required for 'Other': name the act"
                           if other else "Optional")
        known = self.personally_known_variable.get()
        self.form.set_required("competent_evidence", self.EVIDENCE_LABEL, not known)
        self.form.set_hint("competent_evidence",
                           "Optional when personally known" if known
                           else "Required if not personally known")

    def suggest_doc_no(self) -> None:
        """Put the next Doc. No. for the Book and Series in the form (nothing
        is saved; any other unused number may still be typed)."""
        values = self.form.get()
        doc_no = self.app.run_action(notarial_register_manager.suggest_next_doc_no,
                                     self.app.connection, values["book_no"],
                                     values["series"])
        if doc_no is None:
            return
        self.form.variables["doc_no"].set(str(doc_no))
        self.app.set_status("Suggested Doc. No. " + str(doc_no) + " for Book No. "
                            + values["book_no"].strip() + ", Series "
                            + values["series"].strip() + ". Nothing has been saved.")

    def save_entry(self) -> None:
        values = self.form.get()
        appointment_id = self.appointment_choices.get(values["appointment"])
        summary = ("Doc. No. " + values["doc_no"].strip() + ", Page No. "
                   + values["page_no"].strip() + ", Book No. " + values["book_no"].strip()
                   + ", Series " + values["series"].strip() + "\n"
                   + values["notarial_act"] + " · " + values["document_title"].strip()
                   + "\n" + values["principal_names"].strip())
        if not messagebox.askyesno("Save notarial register entry",
                                   summary + "\n\n" + self.PERMANENT_WARNING,
                                   icon="warning", parent=self.app.root):
            self.app.set_status("Register entry not saved. Nothing was saved.")
            return

        entry = self.app.run_action(
            notarial_register_manager.create_entry, self.app.connection,
            book_no=values["book_no"], series_year_text=values["series"],
            page_no_text=values["page_no"], doc_no_text=values["doc_no"],
            entry_date_text=values["entry_date"], entry_time_text=values["entry_time"],
            notarial_act=values["notarial_act"], document_title=values["document_title"],
            principal_names=values["principal_names"],
            principal_addresses=values["principal_addresses"],
            personally_known=self.personally_known_variable.get(),
            competent_evidence=values["competent_evidence"],
            witnesses=values["witnesses"], fee_text=values["fee"],
            place=values["place"], appointment_id=appointment_id,
            remarks=values["remarks"], now=self.app.clock())
        if entry is None:
            return                                   # warning shown; form kept as typed

        citation = ("Doc. No. " + str(entry["doc_no"]) + ", Page No. "
                    + str(entry["page_no"]) + ", Book No. " + entry["book_no"]
                    + ", Series of " + str(entry["series_year"]))
        self.app.set_status("Notarial register entry saved: " + citation + ".")
        # Ready for the next entry; the Book and Series in use are kept.
        self.clear_form(keep_book=True)
        self.search_variable.set("")                 # so the new entry is listed
        self.book_filter_variable.set("")
        self.series_filter_variable.set("")
        self.selected_id = entry["entry_id"]
        self._load_table()
        self._show_details()
        messagebox.showinfo(
            "Register entry saved",
            "The notarial register entry has been saved.\n\n" + citation + "\n"
            + entry["entry_date"] + ", " + entry["entry_time"] + " · "
            + entry["notarial_act"] + "\n" + entry["document_title"] + "\n"
            + entry["principal_names"] + "\nFee: " + format_pesos(entry["fee_centavos"])
            + "\nAppointment: " + (entry["appointment_reference"] or "None"),
            parent=self.app.root)

    def clear_form(self, keep_book: bool = False) -> None:
        """Empty the form. keep_book keeps Book No. and Series for the next entry."""
        kept = {key: self.form.variables[key].get() for key in ("book_no", "series")}
        self.form.clear()
        if keep_book:
            self.form.set(kept)
        self.personally_known_variable.set(False)
        self.form.variables["appointment"].set(self.NO_LINK)


class AppointmentManagementPage(Page):
    """Tabs (Schedryn.md 3.6): Appointments, Clients, Legal Services and
    Notarial Register."""

    title = "Appointment Management"

    def __init__(self, parent: tk.Misc, app: SchedrynApp) -> None:
        super().__init__(parent, app)
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)
        self.appointments = AppointmentsTab(self.notebook, app)
        self.clients = ClientsTab(self.notebook, app)
        self.services = ServicesTab(self.notebook, app)
        self.notarial = NotarialRegisterTab(self.notebook, app)
        self.notebook.add(self.appointments, text="Appointments")
        self.notebook.add(self.clients, text="Clients")
        self.notebook.add(self.services, text="Legal Services")
        self.notebook.add(self.notarial, text="Notarial Register")
        self.notebook.bind("<<NotebookTabChanged>>", lambda event: self.refresh())

    def open_tab(self, tab: ttk.Frame) -> None:
        self.notebook.select(tab)
        tab.refresh()

    def refresh(self) -> None:
        """Reload the open tab."""
        self.notebook.nametowidget(self.notebook.select()).refresh()


class TransactionManagementPage(Page):
    """
    Legal fee payments (Schedryn.md 1.4): on the left, the appointment
    chooser with its payment summary and the Record Payment form; on the
    right, the payment history with its search and filters.

    transaction_manager checks every payment rule (amount, OR number used
    once, no payments on cancelled appointments, nothing above the balance)
    when saving. Record Payment is greyed out for a fully paid appointment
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

    def __init__(self, parent: tk.Misc, app: SchedrynApp) -> None:
        super().__init__(parent, app)
        self.selected_id: int | None = None
        self.summary: dict | None = None               # the chosen appointment's
        self.appointment_choices: dict[str, int] = {}  # drop-down text -> appointment_id
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        # Appointment and payment summary, then the payment form (left)
        left = ttk.Frame(self, style="Page.TFrame")
        left.grid(row=0, column=0, sticky="nsw", padx=(0, 12))
        self.summary_form = Form(left, app, "Payment Summary")
        self.summary_form.panel.pack(fill="x")
        chooser = self.summary_form.add_choice("appointment", "Appointment", (),
                                               required=True,
                                               hint="Cancelled appointments are not listed")
        chooser.configure(style="Wide.TCombobox", width=22)
        chooser.bind("<<ComboboxSelected>>", lambda event: self._on_appointment_chosen())
        for key, caption in self.SUMMARY:
            self.summary_form.add_value(key, caption)
        self.summary_note = self.summary_form.add_note()

        self.form = Form(left, app, "Record Payment")
        self.form.panel.pack(fill="x", pady=(10, 0))
        self.form.add_entry("amount", "Amount (₱)", required=True,
                            hint="For example 1500 or 1,500.50")
        self.form.add_choice("method", "Payment method", database.PAYMENT_METHODS,
                             required=True)
        self.form.add_entry("receipt", "OR number", required=True,
                            hint="Letters, digits, - and /; for example OR-0001")
        self.form.add_entry("notes", "Notes")
        buttons = self.form.add_button_row()
        self.record_button = _button(buttons, "Record Payment", self.record_payment,
                                     primary=True)
        self.clear_button = _button(buttons, "Clear", self.clear_form)

        # Payment history (right)
        right = ttk.Frame(self, style="Page.TFrame")
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(3, weight=1)
        ttk.Label(right, text="Payment History", style="Section.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 6))

        search_bar = ttk.Frame(right, style="Page.TFrame")
        search_bar.grid(row=1, column=0, sticky="ew")
        ttk.Label(search_bar, text="Search").pack(side="left", padx=(0, 6))
        self.search_variable = tk.StringVar(self)
        search_entry = ttk.Entry(search_bar, textvariable=self.search_variable, width=18)
        search_entry.pack(side="left", padx=(0, 10))
        ttk.Label(search_bar, text="Payment date").pack(side="left", padx=(0, 6))
        self.date_filter_variable = tk.StringVar(self)
        date_entry = ttk.Entry(search_bar, textvariable=self.date_filter_variable, width=11)
        date_entry.pack(side="left", padx=(0, 10))
        for entry in (search_entry, date_entry):
            entry.bind("<Return>", lambda event: self.search())
        _button(search_bar, "Search", self.search)
        _button(search_bar, "Show All", self.show_all)

        filter_bar = ttk.Frame(right, style="Page.TFrame")
        filter_bar.grid(row=2, column=0, sticky="ew", pady=(4, 8))
        self.only_selected_variable = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(filter_bar, text="Only the chosen appointment",
                        variable=self.only_selected_variable,
                        command=self.search).pack(side="left", padx=(0, 14))
        tk.Label(filter_bar, text="Search matches the OR number, client or reference; "
                                  "dates are YYYY-MM-DD",
                 background=BACKGROUND, foreground=TEXT_MUTED,
                 font=app.fonts["hint"]).pack(side="left")

        table_frame, self.table = make_table(right, self.COLUMNS)
        table_frame.grid(row=3, column=0, sticky="nsew")
        self.table_note = make_table_note(table_frame)

        self._show_summary()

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
        self.summary_form.fields["appointment"].configure(
            values=list(self.appointment_choices))
        if self.selected_id not in self.appointment_choices.values():
            self.selected_id = None                  # e.g. cancelled meanwhile
        self._show_choice()
        return True

    def _show_choice(self) -> None:
        """Show the chosen appointment's text in the drop-down list."""
        self.summary_form.variables["appointment"].set(next(
            (label for label, appointment_id in self.appointment_choices.items()
             if appointment_id == self.selected_id), ""))

    def _on_appointment_chosen(self) -> None:
        appointment_id = self.appointment_choices.get(
            self.summary_form.variables["appointment"].get())
        if appointment_id is not None and appointment_id != self.selected_id:
            self.select_appointment(appointment_id)

    def select_appointment(self, appointment_id: int) -> None:
        """Choose an appointment (if it can be paid) and show its summary."""
        if appointment_id not in self.appointment_choices.values():
            return
        self.selected_id = appointment_id
        self._show_choice()
        if self._show_summary() and self.only_selected_variable.get():
            self._load_history()

    def pay_for(self, appointment_id: int) -> None:
        """Choose an appointment and put the cursor in Amount (confirm-then-pay)."""
        self.select_appointment(appointment_id)
        if self.selected_id == appointment_id:
            self.form.fields["amount"].focus_set()

    def _show_summary(self) -> bool:
        values = self.summary_form.values
        if self.selected_id is None:
            self.summary = None
            for value in values.values():
                value.configure(text="—", foreground=TEXT_DARK)
            self._show_note(self.NO_APPOINTMENT_NOTE)
            set_enabled(self.record_button, False)
            return True

        summary = self.app.run_action(transaction_manager.get_payment_summary,
                                      self.app.connection, self.selected_id)
        self.summary = summary
        if summary is None:
            set_enabled(self.record_button, False)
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
            values[key].configure(text=text, foreground=TEXT_DARK)
        values["status"].configure(
            foreground=STATUS_COLOURS.get(summary["appointment_status"], TEXT_DARK))
        values["payment"].configure(
            foreground=PAYMENT_STATUS_COLOURS.get(summary["payment_status"], TEXT_DARK))

        # A hint only; transaction_manager refuses a payment on its own.
        fully_paid = summary["balance_centavos"] <= 0
        self._show_note(self.FULLY_PAID_NOTE if fully_paid else "")
        set_enabled(self.record_button, not fully_paid)
        return True

    def _show_note(self, text: str) -> None:
        """Show the note under the summary, or take it away when text is ''."""
        self.summary_note.configure(text=text)
        if text:
            self.summary_note.grid()
        else:
            self.summary_note.grid_remove()       # takes no room on small screens

    def _load_history(self) -> bool:
        only_selected = self.only_selected_variable.get()
        search_text = self.search_variable.get()
        payment_date = self.date_filter_variable.get()
        if only_selected and self.selected_id is None:
            fill_table(self.table, [])
            show_table_note(self.table_note,
                            "Choose an appointment on the left to see its payments.")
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
            rows.append((str(p["transaction_id"]),
                         tuple(cells[key] for key, _, _ in self.COLUMNS), ()))
        fill_table(self.table, rows)
        if payments:
            show_table_note(self.table_note, "")
        elif search_text.strip() or payment_date.strip():
            show_table_note(self.table_note, "No payments match your search.")
        elif only_selected:
            show_table_note(self.table_note, "No payments for this appointment yet.")
        else:
            show_table_note(self.table_note, "No payments recorded yet.")
        return True

    def search(self) -> None:
        self._load_history()

    def show_all(self) -> None:
        self.search_variable.set("")
        self.date_filter_variable.set("")
        self.only_selected_variable.set(False)
        self._load_history()

    # --- recording a payment -------------------------------------------------

    def record_payment(self) -> None:
        if self.selected_id is None or self.summary is None:
            self.app.show_warning("Please choose an appointment.")
            return
        values = self.form.get()
        # Read the amount the same way the manager will, to show it exactly in
        # the confirmation; the manager checks everything again when saving.
        amount = self.app.run_action(validators.validate_money_centavos,
                                     values["amount"], "Amount")
        if amount is None:
            return
        summary = self.summary
        if not messagebox.askyesno(
                "Record payment",
                "Record this payment?\n\n"
                "Appointment: " + summary["appointment_reference"] + " · "
                + summary["client_name"] + "\n"
                "Amount: " + format_pesos(amount) + "\n"
                "Method: " + values["method"] + "\n"
                "OR number: " + values["receipt"].strip() + "\n\n"
                "Balance before this payment: " + format_pesos(summary["balance_centavos"])
                + "\n\nA saved payment cannot be edited or deleted.",
                parent=self.app.root):
            self.app.set_status("Payment not recorded. Nothing was saved.")
            return

        payment = self.app.run_action(
            transaction_manager.record_payment, self.app.connection, self.selected_id,
            values["amount"], values["method"], values["receipt"], values["notes"],
            now=self.app.clock())
        if payment is None:
            return                                   # warning shown; form kept as typed
        for key in ("amount", "receipt", "notes"):  # the method is kept for the next one
            self.form.variables[key].set("")
        self.search_variable.set("")                 # so the new payment is listed
        self.date_filter_variable.set("")
        self._show_summary()
        self._load_history()
        select_row(self.table, payment["transaction_id"])

        paid = format_pesos(payment["amount_centavos"])
        self.app.set_status("Payment " + payment["receipt_number"] + " of " + paid
                            + " recorded for " + payment["appointment_reference"] + ".")
        lines = ["Payment recorded for " + payment["appointment_reference"] + " ("
                 + payment["client_name"] + ").", "",
                 "Amount: " + paid,
                 "Method: " + payment["payment_method"],
                 "OR number: " + payment["receipt_number"],
                 "Date: " + payment["payment_date"][:16]]
        if self.summary is not None:
            lines += ["",
                      "Total paid: " + format_pesos(self.summary["total_paid_centavos"]),
                      "Balance: " + format_pesos(self.summary["balance_centavos"]),
                      "Payment status: " + self.summary["payment_status"]]
        messagebox.showinfo("Payment recorded", "\n".join(lines), parent=self.app.root)

    def clear_form(self) -> None:
        """Clear the payment fields; the chosen appointment stays."""
        self.form.clear()


# (name used by show_page, page class) in sidebar order.
PAGES: tuple[tuple[str, type[Page]], ...] = (
    ("dashboard", DashboardPage),
    ("appointments", AppointmentManagementPage),
    ("transactions", TransactionManagementPage),
)


# ---------------------------------------------------------------------------
# The application window
# ---------------------------------------------------------------------------

class SchedrynApp:
    """
    The main window. root is the Tk window; connection is the open database
    connection from main.py; clock gives the current date and time (tests pass
    a fixed one).
    """

    def __init__(self, root: tk.Tk, connection: sqlite3.Connection,
                 clock: Callable[[], datetime] = datetime.now) -> None:
        self.root = root
        self.connection = connection
        self.clock = clock
        self.fonts = make_fonts(root)
        self.style = configure_theme(root, self.fonts)
        self.active_page: str | None = None
        self.hovered_page: str | None = None

        root.title("Schedryn")
        root.geometry(str(min(DEFAULT_WIDTH, root.winfo_screenwidth())) + "x"
                      + str(min(DEFAULT_HEIGHT, root.winfo_screenheight())))
        root.minsize(MIN_WIDTH, MIN_HEIGHT)
        root.configure(background=BACKGROUND)
        root.protocol("WM_DELETE_WINDOW", self.request_exit)
        root.report_callback_exception = self.report_unexpected_error
        root.columnconfigure(1, weight=1)
        root.rowconfigure(0, weight=1)

        self._build_sidebar()
        main_area = tk.Frame(root, background=BACKGROUND)
        main_area.grid(row=0, column=1, sticky="nsew")
        main_area.columnconfigure(0, weight=1)
        main_area.rowconfigure(1, weight=1)
        self._build_header(main_area)
        self.page_container = ttk.Frame(main_area, style="Page.TFrame")
        self.page_container.grid(row=1, column=0, sticky="nsew")
        self.page_container.columnconfigure(0, weight=1)
        self.page_container.rowconfigure(0, weight=1)
        self._build_status_bar(main_area)

        # Every page is built once, in the same spot; show_page() raises one.
        self.pages: dict[str, Page] = {}
        for name, page_class in PAGES:
            page = page_class(self.page_container, self)
            page.grid(row=0, column=0, sticky="nsew")
            self.pages[name] = page
        self.show_page("dashboard")

    # --- layout ------------------------------------------------------------

    def _build_sidebar(self) -> None:
        fonts = self.fonts
        self.sidebar = tk.Frame(self.root, background=NAVY, width=SIDEBAR_WIDTH)
        self.sidebar.grid(row=0, column=0, sticky="ns")
        self.sidebar.pack_propagate(False)      # keep the fixed width

        self.logo = make_logo(self.sidebar, fonts, background=NAVY, compact=True)
        self.logo.pack(anchor="w", padx=20, pady=(24, 28))

        self.nav_buttons: dict[str, tk.Button] = {}
        self.nav_markers: dict[str, tk.Frame] = {}
        for name, page_class in PAGES:
            row = tk.Frame(self.sidebar, background=NAVY)
            row.pack(fill="x")
            marker = tk.Frame(row, background=NAVY, width=4)
            marker.pack(side="left", fill="y")
            button = self._sidebar_button(row, page_class.title, WHITE, fonts["body"],
                                          lambda name=name: self.show_page(name))
            button.pack(side="left", fill="x", expand=True)
            button.bind("<Enter>", lambda event, name=name: self.hover_page(name))
            button.bind("<Leave>", lambda event: self.hover_page(None))
            self.nav_buttons[name] = button
            self.nav_markers[name] = marker

        exit_row = tk.Frame(self.sidebar, background=NAVY)
        exit_row.pack(side="bottom", fill="x", pady=(0, 16))
        tk.Frame(exit_row, background=NAVY, width=4).pack(side="left", fill="y")  # lines up with the menu
        self.exit_button = self._sidebar_button(exit_row, "Exit", EXIT_TEXT,
                                                fonts["small"], self.request_exit)
        self.exit_button.pack(side="left", fill="x", expand=True)
        self.exit_button.bind("<Enter>", lambda event: self.exit_button.configure(
            background=NAVY_HOVER))
        self.exit_button.bind("<Leave>", lambda event: self.exit_button.configure(
            background=NAVY))

    def _sidebar_button(self, parent: tk.Misc, text: str, colour: str, font: tuple,
                        command: Callable[[], Any]) -> tk.Button:
        """A flat sidebar button (a real button, so the keyboard can use it too)."""
        return tk.Button(parent, text=text, command=command, anchor="w", font=font,
                         foreground=colour, background=NAVY,
                         activeforeground=colour, activebackground=NAVY_LIGHT,
                         relief="flat", borderwidth=0, highlightthickness=0,
                         padx=20, pady=10, cursor="hand2")

    def _build_header(self, parent: tk.Misc) -> None:
        header = tk.Frame(parent, background=WHITE)
        header.grid(row=0, column=0, sticky="ew")
        inner = tk.Frame(header, background=WHITE)
        inner.pack(fill="x", padx=24, pady=12)
        self.title_label = tk.Label(inner, background=WHITE, foreground=TEXT_DARK,
                                    font=self.fonts["page_title"])
        self.title_label.pack(side="left")
        self.date_label = tk.Label(inner, background=WHITE, foreground=TEXT_MUTED,
                                   font=self.fonts["small"])
        self.date_label.pack(side="right")
        tk.Frame(header, background=BORDER, height=1).pack(fill="x", side="bottom")

    def _build_status_bar(self, parent: tk.Misc) -> None:
        bar = tk.Frame(parent, background=WHITE)
        bar.grid(row=2, column=0, sticky="ew")
        tk.Frame(bar, background=BORDER, height=1).pack(fill="x", side="top")
        self.status_label = tk.Label(bar, text="Ready.", anchor="w", background=WHITE,
                                     foreground=TEXT_MUTED, font=self.fonts["small"])
        self.status_label.pack(fill="x", padx=24, pady=4)

    # --- navigation --------------------------------------------------------

    def show_page(self, name: str) -> None:
        """Bring a page to the front, update the header and sidebar, refresh it."""
        page = self.pages[name]
        self.active_page = name
        page.tkraise()
        self.title_label.configure(text=page.title)
        self.date_label.configure(text=format_long_date(self.today()))
        for page_name in self.nav_buttons:
            self._paint_nav_item(page_name)
        page.refresh()

    def open_payment(self, appointment_id: int) -> None:
        """Open Transaction Management with this appointment chosen, ready to
        record a payment (after confirming it). Nothing is saved here."""
        self.show_page("transactions")
        self.pages["transactions"].pay_for(appointment_id)

    def hover_page(self, name: str | None) -> None:
        """Shade the sidebar item under the mouse (None: the mouse has left)."""
        previous, self.hovered_page = self.hovered_page, name
        for page_name in (previous, name):
            if page_name is not None:
                self._paint_nav_item(page_name)

    def _paint_nav_item(self, name: str) -> None:
        """Open page: lighter navy and a gold marker. Under the mouse: hover shade."""
        if name == self.active_page:
            background, marker = NAVY_LIGHT, GOLD
        elif name == self.hovered_page:
            background, marker = NAVY_HOVER, NAVY
        else:
            background, marker = NAVY, NAVY
        self.nav_buttons[name].configure(background=background)
        self.nav_markers[name].configure(background=marker)

    # --- shared helpers ----------------------------------------------------

    def today(self) -> date:
        return self.clock().date()

    def set_status(self, message: str) -> None:
        """Show the result of the last action in the status bar."""
        self.status_label.configure(text=message)

    def show_warning(self, message: str) -> None:
        """The standard warning for invalid input or a broken rule."""
        messagebox.showwarning(WARNING_TITLE, message, parent=self.root)

    def run_action(self, action: Callable[..., Any], *args: Any,
                   success_message: str = "", **kwargs: Any) -> Any:
        """
        Call a manager function (or a small function that calls managers).
        Returns its result, or None if it failed:
        - ValueError: a warning with the manager's message (nothing was saved),
        - sqlite3.Error: a database error message (nothing was saved).
        Any other exception is a programming mistake and is passed on.
        """
        try:
            result = action(*args, **kwargs)
        except ValueError as error:
            self.show_warning(str(error))
            return None
        except sqlite3.Error as error:
            messagebox.showerror(
                DATABASE_ERROR_TITLE,
                "The database could not complete this action. Nothing was saved.\n\n"
                "Details: " + str(error),
                parent=self.root)
            return None
        if success_message:
            self.set_status(success_message)
        return result

    def report_unexpected_error(self, error_type: type[BaseException],
                                error: BaseException, error_traceback: Any) -> None:
        """Tk calls this when a button or timer raises an unexpected error."""
        if sys.stderr is not None:              # no console when run with pythonw
            traceback.print_exception(error_type, error, error_traceback)
        try:
            file_handler.log_error(error)
            where = "The details were written to data/error_log.txt."
        except OSError:
            where = "The details could not be written to the error log."
        messagebox.showerror("Unexpected error",
                             "Something unexpected went wrong. " + where,
                             parent=self.root)

    # --- running and closing -----------------------------------------------

    def run(self) -> None:
        """Show the window maximised where the system allows it, and wait."""
        try:
            self.root.state("zoomed")
        except tk.TclError:
            pass                                # not supported here: default size
        self.root.mainloop()

    def request_exit(self) -> None:
        """Exit button and the window's close button: ask first (Schedryn.md 3.7)."""
        if messagebox.askyesno("Exit Schedryn", "Do you want to exit Schedryn?",
                               parent=self.root):
            self.close()

    def close(self) -> None:
        """Close the window; main.py then closes the database connection."""
        self.root.destroy()
