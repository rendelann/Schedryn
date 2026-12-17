# Schedryn — Law Office Appointments and Legal Fees Management System

## Cover Information

| Item | Details |
|---|---|
| Project title | Schedryn — Law Office Appointments and Legal Fees Management System |
| Student name | `[Insert student name]` |
| Course and section | `[Insert course and section]` |
| Examination | CS 26 Exam 3 — Technical Documentation |
| Submission date | `[Insert submission date]` |
| Python version | Python 3.14.10 (64-bit, Windows) |
| PyQt version | PyQt6 6.12.1 (Qt 6.12.0) |
| Database engine | SQLite 3.50.4, used through Python's built-in `sqlite3` module |
| Companion file | `CS26_Exam3_Schedryn_Technical_Documentation.pdf`, the labelled screenshots of the running application |

**How this report maps to the exam's required sections**

| Exam section | Section in this report |
|---|---|
| 3.1 Cover Information | Cover Information |
| 3.2 System Overview, Objectives, and Requirements | 1 |
| 3.3 Object-Oriented Program Design and OOP Principles | 2 |
| 3.4 SQLite Database Design and CRUD Operations | 3 |
| 3.5 PyQt GUI Design and Application Integration | 4 |
| 3.6 Implemented Functions and Workflow | 5 |
| 3.7 Testing, Debugging, and Results | 6 |
| 3.8 Conclusion, Limitations, and References | 7 |

All code excerpts are copied from the project's source files in `Legal_Management_System/legal_management_system/`. Long excerpts are shortened with `...`. Every screenshot was captured from the running PyQt6 window. The window ran on a separate, temporary acceptance-test database filled with fictional people and matters, never on the office database.

**Revision of 17 December 2026.** This report was revised after tester feedback. The text, code excerpts and test results describe the revised program:

- message windows keep dark text on a white background when Windows is in dark mode;
- warnings name the blank or invalid field and put the cursor in it;
- the legal matter is chosen from a list, with **Others** for a matter that is not listed;
- booking and reschedule dates are picked from a calendar that does not offer past days;
- OR numbers are assigned automatically (`OR-0001`, `OR-0002`, …), and the number shown before saving is the number saved;
- notarial entries record a fee basis, **Regular** or **Retainer** (database schema version 2, with an automatic upgrade of older databases);
- success messages list what was saved;
- `run_schedryn.bat` starts the program from the project folder (section 1.9).

The 19 screenshots, in this report and in the companion PDF, were captured on 10 December 2026, **before** this revision, and have not been retaken. They differ from the current screens in these places:

- screenshots 2 and 7: the legal matter and date were typed;
- screenshots 6, 14, 15 and 16: the OR number was typed by the user;
- screenshot 17: there was no Fee basis field;
- screenshots 8, 16 and 19: the success dialogs listed fewer details.

The original test results are kept, dated, beside the results for this revision (section 6.1).

---

## 1. System Overview, Objectives, and Requirements

### 1.1 Problem

A small Philippine law office has to keep several kinds of records:

- **appointments**, each tied to a client, a legal service and a legal matter;
- **legal fee payments**, each with an official receipt (OR) number;
- the lawyer's **notarial register**: the Book, Page and Document numbers of every notarized document.

When these records live in paper logbooks or a spreadsheet, mistakes happen:

- two clients are booked into the same hour;
- an appointment runs past office hours;
- an OR number is used twice;
- a client pays more than the fee;
- a notarial Doc. No. is repeated;
- a notarial entry is quietly changed after the fact.

A conflict of interest is also easy to miss: the person on the other side of a client's case may already be a client of the same office.

### 1.2 Intended users

The intended user is the **lawyer or the law office staff** at a single desk. Schedryn is a single-user desktop program that runs on one computer and has no login screen.

### 1.3 Purpose

Schedryn keeps the office's clients, legal services, appointments, legal fee payments and notarial register in one SQLite database. It enforces the office's rules every time a record is saved:

- no overlapping appointments;
- office hours of 08:00–17:00;
- no payment above the balance;
- each OR number used once (Schedryn assigns OR numbers itself);
- notarial entries are permanent.

### 1.4 Objectives

1. **Prevent scheduling errors.** Refuse any appointment that overlaps a Pending or Confirmed appointment, starts in the past, or does not fit entirely within office hours (08:00–17:00). Calculate the end time automatically from the service's duration.
2. **Flag conflicts of interest before booking.** Warn the lawyer when the adverse party has the same name as an existing client, or when the client was named as an adverse party in an earlier appointment. The lawyer must acknowledge the warning before the booking is saved, and the result is stored as `Clear` or `Acknowledged`.
3. **Track legal fees accurately.** Record payments in whole centavos (no floating-point money). Show the total paid, the balance and the payment status (Unpaid, Partially Paid or Paid). Refuse overpayments and payments on cancelled appointments, and give every payment the next official receipt (OR) number automatically, so no OR number is ever repeated.
4. **Keep a permanent notarial register.** Store notarial entries with a Book No., Page No., Doc. No. and Series. Doc. No. must be unique within each Book and Series. Database triggers prevent any later change or deletion.
5. **Give the office a clear, safe desktop interface.** Build it in PyQt6 with these features:
   - a dashboard of today's appointments;
   - searchable tables;
   - drop-down lists limited to approved values, and a calendar for choosing dates;
   - confirmation dialogs before permanent actions;
   - plain-language warnings that name the field to fix and leave the typed input in place when something is refused;
   - message windows that stay readable when Windows is in dark mode.

### 1.5 Implemented features

These features exist in the current code and are covered by the automated tests.

| Area | Implemented features |
|---|---|
| Dashboard | Count of today's appointments (cancelled ones excluded), Pending and Confirmed counts, today's schedule table; the date refreshes after midnight while the window is open |
| Clients | Add, edit, search by name, view a client's appointment history; Philippine mobile and landline numbers checked and stored as digits |
| Legal Services | Add, edit, activate, deactivate; 8 starting services are added to a new database |
| Appointments | Book with a conflict-of-interest check, overlap and office-hours checks, an automatic reference `APT-YYYYMMDD-NNNN`, and fee and duration copied from the service; legal matter chosen from a list or typed after choosing "Others"; booking and reschedule dates chosen from a calendar that does not offer past days; confirm, complete, cancel, reschedule; search by client, reference and date |
| Transactions | Choose an appointment, see the fee, total paid, balance and payment status; record a payment (amount, method, notes) that receives the next OR number automatically (`OR-0001`, `OR-0002`, …); payment history with search, date filter and "only the chosen appointment" filter |
| Notarial Register | Add a permanent entry after a warning; fee basis Regular or Retainer; suggest the next Doc. No.; optional link to a non-cancelled appointment; search by text, Book No. and Series; read-only details panel |
| Safety | Every write runs in one locked transaction; database errors are logged to `data/error_log.txt` and shown as a message; nothing can be deleted from the screens |

### 1.6 Functional requirements

| ID | Requirement | Where it is enforced |
|---|---|---|
| FR-01 | The system shall store clients with a name, client type, contact number and optional e-mail and address. | `client_manager.add_client`, `update_client`, `clients` CHECK rules |
| FR-02 | The system shall store legal services with a unique name (letter case ignored), category, fee and duration, and allow them to be deactivated instead of deleted. | `service_manager`, `services` UNIQUE/CHECK rules |
| FR-03 | The system shall book an appointment only for an active service, on a present or future date and time, inside office hours, without overlapping a Pending or Confirmed appointment. | `appointment_manager.create_appointment`, `_schedule`, `_check_slot_is_free` |
| FR-04 | The system shall run a conflict-of-interest check and require acknowledgement before saving a booking that has a possible conflict. | `appointment_manager.find_conflicts`, `create_appointment` |
| FR-05 | The system shall allow only these status changes: Pending → Confirmed → Completed, and Pending or Confirmed → Cancelled. An appointment that has a payment or a notarial entry cannot be cancelled. | `appointment_manager._change_status`, `cancellation_block_reason` |
| FR-06 | The system shall record payments in centavos, refuse amounts above the balance, refuse payments on cancelled appointments, and give each payment the next unused OR number inside the same locked write that saves it; the number shown before saving shall be the number saved. | `transaction_manager.record_payment`, `next_or_number`, `transactions.receipt_number` UNIQUE |
| FR-07 | The system shall calculate the total paid, the balance and the payment status from the stored payments rather than store them. | `transaction_manager.get_payment_summary`, `get_payment_summaries` |
| FR-08 | The system shall store notarial register entries permanently, each with a unique Doc. No. within its Book and Series, with identity evidence when the principal is not personally known, and with a fee basis of Regular or Retainer. | `notarial_register_manager.create_entry`, `notarial_register` CHECK/UNIQUE rules and triggers |
| FR-09 | The system shall show invalid input as a warning and database problems as an error message, and save nothing in either case. | `SchedrynApp.run_action`, `database.write_transaction` |

### 1.7 Input–process–output

| Input (typed or chosen in the window) | Process (manager module, then SQLite) | Output (shown in the window) |
|---|---|---|
| Client details | Clean and check the name, type and contact → `INSERT`/`UPDATE clients` | Client listed in the table; status bar message |
| Service name, category, fee, duration | Check; convert the fee to centavos; check the name is unique → `INSERT`/`UPDATE services` | Service listed as Active or Inactive |
| Client, service, legal matter, adverse party, date, start time | Conflict check → office hours → end time = start + duration → overlap check → reference number → `INSERT appointments` | "Appointment booked" dialog; new row selected with its details |
| Appointment, amount, method, notes | Convert the amount to centavos; recheck the balance inside the lock; generate the next OR number (it must be the one shown in the confirmation) → `INSERT transactions` | "Payment recorded" dialog with the OR number, amount, new total, balance and status; row added to the history |
| Book, Series, Page, Doc. No., date, time, act, document, principals, identity, fee basis, fee, place, optional appointment | Check every field; check Doc. No. is unused within the Book and Series → `INSERT notarial_register` (triggers block any later change) | "Register entry saved" dialog with the citation; read-only details |

### 1.8 Limitations

The following are **not implemented**:

- **No login and no user accounts.** The `accounts` table exists in the schema, but no code reads or writes it.
- **No reports.** No collections report, unpaid-fees report or client summary is produced.
- **No receipt generation.** The application assigns each payment its OR number and shows it, but it does not print or save a receipt. (`file_handler.py` still contains a `save_receipt` text-file function from the retired console version of the program. The PyQt application never calls it.)
- **No editing, voiding or deleting** of payments, and no editing or deleting of notarial entries. Both are deliberate.
- **No deleting** of clients, services or appointments from the screens. Services are deactivated and appointments are cancelled instead.
- **Single user, single computer.** One SQLite file; no network or multi-user access control.
- **No weekend or holiday calendar.** The date picker blocks only past days; any other day may be booked, as long as the appointment falls within 08:00–17:00.
- **No backup, export or printing** features.

Possible future enhancements, **not implemented**: a login with hashed passwords (using the existing `accounts` table), summary reports, printable acknowledgement receipts, and database backup.

### 1.9 Installation and launch

All commands are for Windows PowerShell, run from the project folder (the `Schedryn` folder that contains `requirements.txt`). The only third-party package is PyQt6 (`PyQt6==6.12.1`).

```powershell
python -m venv .venv                                            # first time only
.\.venv\Scripts\python.exe -m pip install -r requirements.txt   # first time only

.\.venv\Scripts\Activate.ps1
python .\Legal_Management_System\legal_management_system\main.py
```

The program can also be started without activating the environment, with `.\.venv\Scripts\python.exe .\Legal_Management_System\legal_management_system\main.py`, or with the launcher **`run_schedryn.bat`** in the project folder (`.\run_schedryn.bat`, or a double-click in File Explorer):

- it finds `.venv` and `main.py` from its own folder, so it works whatever the current folder is;
- it only starts the program, and never runs the tests;
- if `.venv` or `main.py` is missing, it prints what to do and waits for a key instead of closing at once.

If PyQt6 is not installed in the Python being used, `main.py` stops with a message that gives the install command, instead of a traceback. The program uses `Legal_Management_System/legal_management_system/data/schedryn.db`, found from the program's own folder; the first start creates it, and a start with a schema version 1 database upgrades it to version 2 (section 3.4).

---

## 2. Object-Oriented Program Design and OOP Principles

### 2.1 Overall design: what is a class and what is not

Schedryn is organised in three layers.

| Layer | Files | Programming style |
|---|---|---|
| Presentation | `gui_qt.py`, `main.py` | **Classes.** `gui_qt.py` defines 19 classes. 17 of them subclass PyQt6 widget classes, and 2 are plain helper classes. `main.py` has functions only. |
| Business logic | `client_manager.py`, `service_manager.py`, `appointment_manager.py`, `transaction_manager.py`, `notarial_register_manager.py`, `validators.py` | **Modules of functions, not classes.** Each public function takes the open `sqlite3.Connection` as its first argument and returns plain dictionaries. Rule violations raise `ValueError`. |
| Data access | `database.py`, `file_handler.py` | **Functions and constants.** The schema, `connect()`, `write_transaction()` and the error log. |

This distinction matters for an honest OOP assessment:

- **The OOP in Schedryn is in the PyQt6 presentation layer.**
- **The business rules are written procedurally.** There are no `Client`, `Appointment`, `Payment` or `NotarialEntry` classes. A client is represented by a `dict` such as `{"client_id": 1, "name": "Maria Santos", ...}`, returned by `client_manager.get_client()`.
- The manager modules act as a service layer. They group related functions behind one module name, which gives a kind of modular encapsulation, but they are **not** classes and are not described as classes in this report.

The only objects outside the GUI are standard-library objects:

- `sqlite3.Connection`, `sqlite3.Cursor` and `sqlite3.Row`;
- the context managers produced by `@contextmanager` (`open_connection`, `write_transaction`);
- `datetime` objects.

### 2.2 Class relationship diagram

Arrows with a hollow head (`──▷`) show inheritance. `◆──` shows composition: the owner creates the part and keeps it.

```text
 PyQt6 base classes            Schedryn classes (gui_qt.py)
 ───────────────────           ──────────────────────────────────────────────────────────
 QMainWindow  ◁────────────── SchedrynApp
                                 ◆── pages: dict[str, Page]  (built once, from PAGES)
                                 ◆── nav_buttons: dict[str, QPushButton], exit_button
                                 ◆── day_timer: QTimer, title_label, date_label, status_label
                                 ◆── logo: Logo
                                 └── connection: sqlite3.Connection  (given by main.py)

 QFrame       ◁────────────── Page                       title = ""; refresh() does nothing
                                 ▲
                ┌────────────────┼──────────────────────────────┐
         DashboardPage   AppointmentManagementPage      TransactionManagementPage
          ◆── table:Table   ◆── notebook: QTabWidget       ◆── summary_form, form: Form
          ◆── card_values   ◆── appointments: AppointmentsTab   ◆── appointment_filter: ChoiceFilter
                             ◆── clients: ClientsTab        ◆── scroll_area: FitScrollArea
                             ◆── services: ServicesTab      ◆── table: Table
                             ◆── notarial: NotarialRegisterTab

 QFrame       ◁────────────── EditableListTab            _update_edit_buttons()
                                 ▲
                       ┌─────────┴─────────┐
                   ClientsTab          ServicesTab        each ◆── form: Form, table: Table

 QFrame       ◁────────────── AppointmentsTab            ◆── form: Form, table: Table
 QFrame       ◁────────────── NotarialRegisterTab        ◆── form: Form, table: Table,
                                                              appointment_filter: ChoiceFilter,
                                                              details: QTextEdit (read only)

 QTableWidget ◁────────────── Table                      read-only table; one database ID per row
 QComboBox    ◁────────────── ChoiceBox                  drop-down that ignores the mouse wheel
 QWidget      ◁────────────── ChoiceWithOther            ◆── choice: ChoiceBox (+ "Others"), other_entry: QLineEdit
 QDateEdit    ◁────────────── DateField                  ◆── Calendar (pop-up); YYYY-MM-DD, no past days
 QCalendarWidget ◁─────────── Calendar                   greys out days that cannot be chosen
 QScrollArea  ◁────────────── FitScrollArea              scroll area that fits its content
 QWidget      ◁────────────── Logo                       painted with QPainter

 (object)     ◁────────────── Form                       NOT a widget: builds and holds one panel
                                 ◆── panel: QFrame, grid: QGridLayout, fields/labels/hints/values
 (object)     ◁────────────── ChoiceFilter               NOT a widget: a QLineEdit that narrows a ChoiceBox

 Every Page and tab keeps a reference back to the main window in self.app (association),
 and calls the manager modules through self.app.run_action(...).
```

### 2.3 Classes, responsibilities, attributes and methods

| Class (base) | Responsibility | Key attributes | Key methods |
|---|---|---|---|
| `SchedrynApp` (`QMainWindow`) | The main window: sidebar, header, page area, status bar. Owns the single database connection given by `main.py` and runs every manager call safely. | `connection`, `clock`, `pages`, `nav_buttons`, `exit_button`, `day_timer`, `title_label`, `date_label`, `status_label`, `active_page` | `show_page`, `open_payment`, `run_action`, `check_required`, `log_error`, `report_unexpected_error`, `check_day`, `next_day_check_delay`, `today`, `set_status`, `show_warning`, `run`, `request_exit`, `closeEvent` |
| `Page` (`QFrame`) | Base class of the three sidebar pages | `title` (class attribute), `app` | `refresh` (does nothing by default) |
| `DashboardPage` (`Page`) | Today's counts and schedule | `CARDS`, `COLUMNS`, `card_values`, `table` | `refresh`, `_make_card` |
| `AppointmentManagementPage` (`Page`) | Holds the four tabs | `notebook` (`QTabWidget`), `appointments`, `clients`, `services`, `notarial` | `open_tab`, `refresh` |
| `TransactionManagementPage` (`Page`) | Payment summary, the Record Payment form and the payment history | `summary_form`, `form`, `appointment_filter`, `scroll_area`, `record_button`, `table`, `only_selected_check`, `selected_id`, `summary` | `refresh`, `select_appointment`, `pay_for`, `record_payment`, `_save_payment`, `search`, `show_all`, `clear_form`, `_show_summary`, `_load_history` |
| `EditableListTab` (`QFrame`) | Shared layout and button logic of the Clients and Legal Services tabs | `app`, `selected_id`, `columns_layout` | `_update_edit_buttons` |
| `ClientsTab` (`EditableListTab`) | Add, edit, search clients; show a client's history | `form`, `table`, `history_table`, `search_entry`, `add_button`, `save_button`, `clear_button` | `add`, `save_changes`, `clear`, `select_client`, `refresh`, `search`, `show_all` |
| `ServicesTab` (`EditableListTab`) | Add, edit, activate, deactivate services | `form`, `table`, `activate_button`, `deactivate_button` | `add`, `save_changes`, `change_status`, `clear`, `select_service`, `refresh` |
| `AppointmentsTab` (`QFrame`) | Booking form, appointment table, details panel, status actions | `form`, `table`, `client_choices`, `service_choices`, `selected_id`, `current`, `book_button`, `confirm_button`, `complete_button`, `cancel_button`, `reschedule_button` | `book`, `confirm`, `complete`, `cancel`, `reschedule`, `select_appointment`, `enabled_actions`, `refresh`, `search`, `show_all`, `clear_form` |
| `NotarialRegisterTab` (`QFrame`) | Permanent register entry form, register table, read-only details | `form`, `table`, `details` (`QTextEdit`), `appointment_filter`, `appointment_choices`, `personally_known_check`, `PERMANENT_WARNING`, `NO_LINK` | `save_entry`, `suggest_doc_no`, `select_entry`, `details_text`, `clear_form`, `refresh`, `_show_requirements` |
| `Table` (`QTableWidget`) | A read-only, single-row-selection table. Remembers which database ID each row shows. | `keys`, `_ids`, `note` | `fill`, `row_ids`, `selected_id`, `select_id`, `clear_selection`, `values`, `cell`, `column`, `row_colour`, `set_note`, `resizeEvent` |
| `ChoiceBox` (`QComboBox`) | A drop-down list limited to listed values. The mouse wheel does not change the choice. | — | `set_values`, `values`, `set_text`, `wheelEvent`, `showPopup` |
| `ChoiceWithOther` (`QWidget`) | A drop-down list with "Others" at the end; a text box under it appears only while "Others" is chosen (used for the legal matter) | `choice`, `other_entry`, `other`, `noun` | `text`, `setText`, `is_other`, `missing_message`, `focus_target` |
| `DateField` (`QDateEdit`) | A date shown as `YYYY-MM-DD` with a calendar button; days before the earliest allowed day cannot be chosen; the mouse wheel does not change it | `FORMAT`, `BUTTON_WIDTH`, `CALENDAR_WIDTH` | `set_earliest`, `text`, `setText`, `wheelEvent`, `paintEvent` |
| `Calendar` (`QCalendarWidget`) | The pop-up month calendar of a `DateField`; draws days outside the allowed range in grey | — | `paintCell` |
| `FitScrollArea` (`QScrollArea`) | Scrolls a long form only when the screen is too small | — | `eventFilter`, `sizeHint`, `minimumSizeHint`, `is_scrolling` |
| `Logo` (`QWidget`) | Paints the Schedryn logo | compact/full and on-navy options | `paintEvent`, `sizeHint` |
| `Form` (plain class) | Builds a titled panel of labelled fields with hints and a button row, and reads and writes the field texts | `app`, `panel`, `body`, `grid`, `fields`, `labels`, `hints`, `values`, `title_label` | `add_entry`, `add_choice`, `add_choice_with_other`, `add_date`, `add_entry_pair`, `add_check`, `add_value`, `add_note`, `add_field_row`, `add_button_row`, `finish`, `get`, `set`, `value`, `set_value`, `clear`, `set_title`, `set_hint`, `set_required`, `missing_field`, `missing_message`, `focus_field` |
| `ChoiceFilter` (plain class) | A search box that narrows a `ChoiceBox` without changing the current choice | `HINT`, `form`, `key`, `entry`, `choices`, `combobox`, `keep_first` | `attach`, `set_choices`, `matches`, `apply`, `clear` |

### 2.4 Objects and constructors

`main.main()` creates the program's objects in a fixed order:

1. the single `QApplication`;
2. the connection, through `open_database()`;
3. the single `SchedrynApp` window.

```python
# main.py
application = make_application()        # kept in a variable: see section 6.4
...
connection = open_database(db_path)
...
window = gui_qt.SchedrynApp(connection)
window.run()
```

The `SchedrynApp` constructor receives its two dependencies: the connection, and a `clock` function that the tests replace with a fixed time. It then builds every page **once** and stores the page objects in a dictionary.

```python
# gui_qt.py
class SchedrynApp(QMainWindow):
    def __init__(self, connection: sqlite3.Connection,
                 clock: Callable[[], datetime] = datetime.now) -> None:
        super().__init__()
        self.connection = connection
        self.clock = clock
        ...
        # Every page is built once, in the same spot; show_page() raises one.
        self.pages: dict[str, Page] = {}
        for name, page_class in PAGES:
            page = page_class(self)
            self.page_container.addWidget(page)
            self.pages[name] = page
```

`PAGES` is a tuple of `(name, class)` pairs, so each object is created from a class held in a variable (`page_class(self)`):

```python
PAGES: tuple[tuple[str, type[Page]], ...] = (
    ("dashboard", DashboardPage),
    ("appointments", AppointmentManagementPage),
    ("transactions", TransactionManagementPage),
)
```

Every subclass constructor calls its parent's constructor first. For example, `Table` passes the row and column counts on to `QTableWidget`:

```python
class Table(QTableWidget):
    def __init__(self, columns: tuple[tuple[str, str, int], ...],
                 parent: QWidget | None = None) -> None:
        super().__init__(0, len(columns), parent)
        self.keys = [key for key, _, _ in columns]
        ...
        self._ids: list[int] = []
```

At run time the window holds:

- one `SchedrynApp`;
- three page objects;
- four tab objects inside `AppointmentManagementPage`;
- about ten `Form` and `Table` objects inside those pages.

### 2.5 Encapsulation

Python has no `private` keyword, and Schedryn uses no name mangling (`__name`) or `@property`. Encapsulation is achieved in three ways.

**1. Each object hides how it stores its state behind methods.** For example, `Table` keeps the database ID of each row in the internal list `_ids`. Other code never reads row numbers; it asks for IDs:

```python
def selected_id(self) -> int | None:
    rows = self.selectionModel().selectedRows()
    return self._ids[rows[0].row()] if rows else None
```

Likewise, `Form` hides its `QGridLayout` and the individual `QLineEdit` and `ChoiceBox` widgets behind `get()`, `set()`, `value()`, `set_value()` and `clear()`. A tab therefore reads a whole form as a dictionary of text (`values = self.form.get()`) without knowing which widget holds each value.

**2. Underscore-prefixed names mark internal helpers.** Examples in the GUI include `_load_choices`, `_show_details`, `_load_table`, `_show_summary` and `SchedrynApp._exit_confirmed`. In the manager modules, functions such as `appointment_manager._check_slot_is_free`, `_schedule`, `_next_reference` and `transaction_manager._paid_so_far` are internal. The screens call only the public functions.

**3. Layer encapsulation: the GUI never runs SQL and never repeats a business rule.** The rule is stated in the `gui_qt.py` module docstring:

```python
# gui_qt.py (module docstring)
# - The screens never touch the database directly and never repeat a business
#   rule. They pass what the user typed to the manager modules and show what
#   comes back; the managers check, clean and save it.
```

Database knowledge is therefore encapsulated in `database.py` and the five manager modules. A button greyed out in the window (such as **Cancel Appointment** on a paid appointment) is only a hint; the manager checks the rule again when saving.

### 2.6 Inheritance

Inheritance **is implemented**, in the presentation layer only.

| Inheritance relationship | What is inherited or specialised |
|---|---|
| `DashboardPage`, `AppointmentManagementPage`, `TransactionManagementPage` → `Page` → `QFrame` | `Page.__init__` sets the style role and stores `self.app`. Each subclass overrides the `title` class attribute and the `refresh()` method. |
| `ClientsTab`, `ServicesTab` → `EditableListTab` → `QFrame` | Both tabs inherit the two-column layout (`columns_layout`), `selected_id` and `_update_edit_buttons()`, which switches the form between "new record" and "editing" modes. |
| `SchedrynApp` → `QMainWindow`; `Table` → `QTableWidget`; `ChoiceBox` → `QComboBox`; `ChoiceWithOther` → `QWidget`; `DateField` → `QDateEdit`; `Calendar` → `QCalendarWidget`; `FitScrollArea` → `QScrollArea`; `Logo` → `QWidget`; `AppointmentsTab`, `NotarialRegisterTab` → `QFrame` | Each class extends a PyQt6 widget with Schedryn-specific behaviour and overrides some of its virtual methods (section 2.7). |

```python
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
    title = "Dashboard"
    def __init__(self, app: SchedrynApp) -> None:
        super().__init__(app)
        ...
```

```python
class EditableListTab(QFrame):
    def _update_edit_buttons(self, add_button, save_button, clear_button) -> None:
        editing = self.selected_id is not None
        add_button.setEnabled(not editing)
        save_button.setEnabled(editing)
        clear_button.setText("Cancel Edit" if editing else "Clear")

class ClientsTab(EditableListTab): ...
class ServicesTab(EditableListTab): ...
```

**Not implemented:** there are **no abstract base classes**. The project uses neither `abc.ABC` nor `@abstractmethod`. `Page` is an ordinary concrete class whose `refresh()` simply does nothing, and nothing forces a subclass to override it. There is also no inheritance in the business layer, because it has no classes.

### 2.7 Polymorphism

Polymorphism **is implemented** in three forms, all in the GUI layer.

**(a) Method overriding with dynamic dispatch: `refresh()`.**

- `DashboardPage`, `AppointmentManagementPage` and `TransactionManagementPage` each override `Page.refresh()`.
- `SchedrynApp.show_page()` calls `page.refresh()` without knowing which page class it holds, so Python runs the right version for the object.

```python
def show_page(self, name: str) -> None:
    page = self.pages[name]
    ...
    self.title_label.setText(page.title)        # class attribute, different per subclass
    ...
    page.refresh()                              # DashboardPage.refresh, TransactionManagementPage.refresh, ...
```

The four tabs (`AppointmentsTab`, `ClientsTab`, `ServicesTab` and `NotarialRegisterTab`) each define their own `refresh()`. `AppointmentManagementPage` calls it on whichever tab is open:

```python
def refresh(self) -> None:
    """Reload the open tab."""
    self.notebook.currentWidget().refresh()
```

The tabs do **not** share a base class that declares `refresh()`; two of them inherit from `EditableListTab` and two directly from `QFrame`. This call therefore relies on Python's **duck typing**: any object with a `refresh()` method works. It is not overriding of an inherited method.

**(b) Overriding Qt virtual methods.** Qt itself calls these methods on the Schedryn subclass instead of the base class version.

| Class | Overridden method | New behaviour |
|---|---|---|
| `ChoiceBox` | `wheelEvent` | Ignores the wheel, so scrolling a form never changes a drop-down choice by accident |
| `ChoiceBox` | `showPopup` | Widens the open list to fit the longest choice |
| `DateField` | `wheelEvent` | Ignores the wheel, so scrolling a form never changes a date by accident |
| `DateField` | `paintEvent` | Draws the navy-and-gold calendar icon on the date button |
| `Calendar` | `paintCell` | Draws days that cannot be chosen (before today) in grey |
| `Table` | `resizeEvent` | Keeps the empty-table note centred |
| `FitScrollArea` | `eventFilter`, `sizeHint`, `minimumSizeHint` | Sizes itself to its content and scrolls only when needed |
| `Logo` | `paintEvent`, `sizeHint` | Draws the logo with `QPainter` |
| `SchedrynApp` | `closeEvent` | Asks "Do you want to exit Schedryn?" before closing, whether the user clicked **Exit** or the window's close button |

```python
class ChoiceBox(QComboBox):
    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()                       # passed on to the form around it
```

**(c) Class attributes overridden by subclasses.** `title` is `"Dashboard"`, `"Appointment Management"` or `"Transaction Management"`, depending on the class. The sidebar reads `page_class.title` to label its buttons, and the header reads `page.title`.

**Not implemented:** there is no polymorphism among domain objects (for example different kinds of `Service` or `Payment` objects), because the business layer has no classes.

### 2.8 PyQt widget classes compared with manager modules

| | PyQt widget classes (`gui_qt.py`) | Manager modules (`*_manager.py`) |
|---|---|---|
| What they are | Classes; most inherit from PyQt6 widgets | Python modules containing functions |
| Hold state? | Yes: widgets, the selected ID, the current choices | No. Each call receives the connection and returns a new `dict` or `list[dict]`. |
| Know about SQL? | No | Yes. Each runs parameterized SQL through the connection it is given. |
| Know about the screen? | Yes | No. They never import PyQt6. |
| Report problems by | Showing a dialog or a status-bar message | Raising `ValueError` (user error) or letting `sqlite3.Error` propagate |
| Tested with | `tests/test_gui_qt.py` (211 tests, offscreen Qt) | One test module per manager, with temporary databases |

This split keeps the business rules independent of the GUI: the same `create_appointment()` function is called by the window and directly by the tests.

### 2.9 How the classes collaborate in a real operation: booking an appointment

The table below traces what happens when the lawyer fills the **New Appointment** form and clicks **Book Appointment** (screenshots 7 and 8).

| Step | Object or function | What it does |
|---|---|---|
| 1 | `QPushButton` (`AppointmentsTab.book_button`) | Emits `clicked`; `make_button` connected it to `AppointmentsTab.book` |
| 2 | `SchedrynApp.check_required(form)` → `Form.missing_field()` | If a required field is blank, shows a warning that names it (for example "Client is required. Please select a client before booking the appointment."), puts the cursor in it, and stops |
| 3 | `AppointmentsTab.book` → `Form.get()` | Reads all field texts as a dictionary; the legal matter is the listed choice or, with "Others", the typed text; the date is the calendar's date as `YYYY-MM-DD` |
| 4 | `AppointmentsTab.client_choices`, `service_choices` | Turns the chosen drop-down texts into a client ID and a service dictionary |
| 5 | `SchedrynApp.run_action(appointment_manager.find_conflicts, ...)` | Checks for a conflict of interest; any `ValueError` becomes a warning |
| 6 | `ask_yes_no(...)` | Only when there is a conflict: the lawyer chooses **Yes** to acknowledge it, or **No** to stop |
| 7 | `SchedrynApp.run_action(appointment_manager.create_appointment, ...)` | The manager opens `database.write_transaction`, rechecks everything, and runs the `INSERT` |
| 8 | `database.write_transaction` | `BEGIN IMMEDIATE` … `COMMIT`, or `ROLLBACK` if anything raised |
| 9 | `AppointmentsTab._load_table`, `Table.fill`, `_show_details`, `SchedrynApp.set_status`, `show_info` | Reloads the table, selects the new row, shows its details, updates the status bar and opens the "Appointment booked" dialog, which lists the reference, client, service, legal matter, date, time, fee and status |

```python
# AppointmentsTab.book (shortened)
if not self.app.check_required(self.form):
    return                                   # warning shown; form kept as typed
values = self.form.get()
client_id = self.client_choices.get(values["client"])
service = self.service_choices.get(values["service"])
...
conflicts = self.app.run_action(appointment_manager.find_conflicts, connection,
                                client_id, values["adverse_party"])
...
appointment = self.app.run_action(
    appointment_manager.create_appointment, connection, client_id,
    service["service_id"], values["legal_matter"], values["adverse_party"],
    values["date"], values["start_time"], acknowledged, self.app.clock())
if appointment is None:
    return                                   # warning shown; form kept as typed
self.app.set_status("Appointment " + reference + " booked.")
```

---

## 3. SQLite Database Design and CRUD Operations

### 3.1 Database file and connection management

| Item | Value |
|---|---|
| File | `Legal_Management_System/legal_management_system/data/schedryn.db` (`database.DEFAULT_DB_PATH`, found relative to `database.py` itself, so it does not depend on the terminal's current folder) |
| Created by | `database.init_db()`, called by `main.open_database()` at every start; it is safe to run repeatedly: a new database (version 0) is created, an older one is upgraded, a current one is left alone |
| Schema version | `SCHEMA_VERSION = 2`, stored in `PRAGMA user_version`; a database created by a newer version is refused. Version 1 was the first released schema; version 2 adds `notarial_register.fee_basis` (section 3.4) |
| Starting data | `database.seed_default_services()` adds the 8 `DEFAULT_SERVICES`, but only when the `services` table is empty |
| Connections | `main.py` opens **one** connection and passes it to the window; `main.main()` closes it in a `finally:` block however the window closes |

```python
def connect(db_path: DbPath | None = None) -> sqlite3.Connection:
    ...
    connection = sqlite3.connect(
        db_path, timeout=BUSY_TIMEOUT_SECONDS, isolation_level=None)
    try:
        connection.row_factory = sqlite3.Row
        # Foreign keys are OFF by default in SQLite and the setting belongs to
        # each connection, so it is switched on every time.
        connection.execute("PRAGMA foreign_keys = ON")
        if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise sqlite3.DatabaseError("Foreign keys could not be switched on.")
    except BaseException:
        connection.close()
        raise
    return connection
```

`connect()` sets three things:

- **`isolation_level=None`.** Python's `sqlite3` module does not start transactions on its own; every write group starts its own transaction explicitly (section 3.5).
- **`row_factory = sqlite3.Row`.** Rows can be read by column name and turned into dictionaries with `dict(row)`.
- **Foreign keys switched on and checked.** SQLite enforces foreign keys only when `PRAGMA foreign_keys = ON` has been run on that connection, so `connect()` switches them on and refuses to continue if the setting did not take effect.

### 3.2 Tables

The schema has six tables, five indexes and two triggers (`database.SCHEMA_STATEMENTS`). All money columns are `INTEGER` **centavos**: ₱1,500.50 is stored as `150050`.

**`clients`**

| Column | Type | Constraints |
|---|---|---|
| `client_id` | INTEGER | PRIMARY KEY AUTOINCREMENT |
| `name` | TEXT | NOT NULL, CHECK not blank |
| `client_type` | TEXT | NOT NULL, CHECK IN ('Individual', 'Business / Organization') |
| `contact` | TEXT | NOT NULL, CHECK not blank (the manager stores digits only, e.g. `09171234567`) |
| `email`, `address` | TEXT | optional (NULL) |

**`services`**

| Column | Type | Constraints |
|---|---|---|
| `service_id` | INTEGER | PRIMARY KEY AUTOINCREMENT |
| `name` | TEXT | NOT NULL, **COLLATE NOCASE UNIQUE**, CHECK not blank |
| `category` | TEXT | NOT NULL, CHECK IN (Consultation, Notarial Service, Document Preparation, Document Review, Legal Representation) |
| `price_centavos` | INTEGER | NOT NULL, CHECK `typeof = 'integer'` AND > 0 |
| `duration_min` | INTEGER | NOT NULL, CHECK `typeof = 'integer'` AND > 0 |
| `status` | TEXT | NOT NULL DEFAULT 'Active', CHECK IN ('Active', 'Inactive') |

**`appointments`**

| Column | Type | Constraints |
|---|---|---|
| `appointment_id` | INTEGER | PRIMARY KEY AUTOINCREMENT |
| `appointment_reference` | TEXT | NOT NULL **UNIQUE**, CHECK GLOB `APT-########-####` |
| `client_id` | INTEGER | NOT NULL, **FK → clients ON DELETE RESTRICT** |
| `service_id` | INTEGER | NOT NULL, **FK → services ON DELETE RESTRICT** |
| `appointment_date` | TEXT | NOT NULL, CHECK a real `YYYY-MM-DD` date |
| `start_time`, `end_time` | TEXT | NOT NULL, CHECK `HH:MM` |
| `fee_centavos` | INTEGER | NOT NULL, CHECK integer > 0 (**snapshot**) |
| `duration_min` | INTEGER | NOT NULL, CHECK integer > 0 (**snapshot**) |
| `status` | TEXT | NOT NULL DEFAULT 'Pending', CHECK IN (Pending, Confirmed, Completed, Cancelled) |
| `legal_matter` | TEXT | NOT NULL, CHECK not blank |
| `adverse_party` | TEXT | optional |
| `conflict_check` | TEXT | NOT NULL, CHECK IN ('Clear', 'Acknowledged') |
| *(table rules)* | | CHECK `end_time` = `start_time` + `duration_min` minutes; CHECK `end_time > start_time` |

**`transactions`** (legal fee payments)

| Column | Type | Constraints |
|---|---|---|
| `transaction_id` | INTEGER | PRIMARY KEY AUTOINCREMENT |
| `appointment_id` | INTEGER | NOT NULL, **FK → appointments ON DELETE RESTRICT** |
| `amount_centavos` | INTEGER | NOT NULL, CHECK integer > 0 |
| `receipt_number` | TEXT | NOT NULL **UNIQUE**, CHECK not blank and already trimmed (the OR number, generated by `transaction_manager.next_or_number()`: `OR-0001`, `OR-0002`, …) |
| `payment_method` | TEXT | NOT NULL, CHECK IN (Cash, Check, Bank Transfer, E-Wallet) |
| `payment_date` | TEXT | NOT NULL, CHECK `YYYY-MM-DD HH:MM:SS` |
| `notes` | TEXT | optional |

**`accounts`** (in the schema, **not used by the application**)

| Column | Type | Constraints |
|---|---|---|
| `account_id` | INTEGER | PRIMARY KEY AUTOINCREMENT |
| `username` | TEXT | NOT NULL COLLATE NOCASE UNIQUE, CHECK 3–30 characters, trimmed |
| `password_hash`, `salt` | TEXT | NOT NULL, CHECK not blank |

**`notarial_register`** (permanent)

| Column | Type | Constraints |
|---|---|---|
| `entry_id` | INTEGER | PRIMARY KEY AUTOINCREMENT |
| `book_no` | TEXT | NOT NULL COLLATE NOCASE, CHECK not blank and trimmed (allows "12" or "XII") |
| `page_no`, `doc_no` | INTEGER | NOT NULL, CHECK integer > 0 |
| `series_year` | INTEGER | NOT NULL, CHECK integer between 1900 and 9999 |
| `entry_date` / `entry_time` | TEXT | NOT NULL, CHECK real date / `HH:MM` |
| `notarial_act` | TEXT | NOT NULL, CHECK IN (Acknowledgment, Jurat, Oath / Affirmation, Signature Witnessing, Copy Certification, Other) |
| `document_title`, `principal_names`, `principal_addresses`, `place` | TEXT | NOT NULL, CHECK not blank |
| `personally_known` | INTEGER | NOT NULL DEFAULT 0, CHECK IN (0, 1) |
| `competent_evidence`, `witnesses`, `remarks` | TEXT | optional (see the table rules) |
| `fee_centavos` | INTEGER | NOT NULL, CHECK integer > 0 |
| `fee_basis` | TEXT | CHECK IN ('Regular', 'Retainer'); added in schema version 2. NULL only for entries saved before version 2 (shown as "Not recorded"); `create_entry` requires it for every new entry |
| `appointment_id` | INTEGER | optional, **FK → appointments ON DELETE RESTRICT** |
| *(table rules)* | | **UNIQUE (book_no, series_year, doc_no)**; CHECK the entry year = `series_year`; CHECK personally known OR competent evidence given; CHECK act 'Other' requires remarks |

**Indexes:** `idx_appointments_client`, `idx_appointments_service`, `idx_appointments_schedule` (date, start time), `idx_transactions_appointment`, `idx_notarial_appointment`.

### 3.3 Relationship diagram

```text
 ┌──────────────┐ 1        * ┌────────────────────┐ *        1 ┌──────────────┐
 │   clients    │────────────│    appointments    │────────────│   services   │
 │ client_id PK │  RESTRICT  │ appointment_id PK  │  RESTRICT  │ service_id PK│
 └──────────────┘            │ client_id FK       │            └──────────────┘
                             │ service_id FK      │
                             │ fee_centavos  ◄─ snapshot of services.price_centavos
                             │ duration_min  ◄─ snapshot of services.duration_min
                             └─────────┬──────────┘
                           1           │           0..1
              ┌────────────────────────┼─────────────────────────┐
              │ *  RESTRICT                              RESTRICT │ *
   ┌─────────────────────┐                           ┌──────────────────────────┐
   │    transactions     │                           │    notarial_register     │
   │ transaction_id PK   │                           │ entry_id PK              │
   │ appointment_id FK   │                           │ appointment_id FK (NULL ok)
   │ receipt_number UQ   │                           │ UQ(book_no, series_year, │
   └─────────────────────┘                           │    doc_no)               │
                                                     │ triggers: no UPDATE,     │
                                                     │           no DELETE      │
 ┌──────────────┐                                    └──────────────────────────┘
 │   accounts   │  stand-alone; not used by the application
 └──────────────┘
```

- One client has many appointments; one service has many appointments.
- One appointment has zero or more payments.
- One appointment can be linked to zero or more notarial entries. An entry may also be linked to no appointment.

**ON DELETE RESTRICT** means SQLite refuses to delete a client, service or appointment that another row still refers to. The test `test_records_in_use_cannot_be_deleted` verifies this. The application offers no delete function at all; the restriction is a second line of defence that protects the history if someone edits the file with another tool.

### 3.4 Schema excerpts from `database.py`

The allowed-value lists are defined **once** as Python tuples. The same tuples are used to build the CHECK rules and to fill the GUI's drop-down lists, so the two can never disagree:

```python
PAYMENT_METHODS: tuple[str, ...] = ("Cash", "Check", "Bank Transfer", "E-Wallet")

def _sql_in_list(values: tuple[str, ...]) -> str:
    """('Cash', "Bank Transfer") -> "'Cash', 'Bank Transfer'" for a CHECK ... IN (...)."""
    return ", ".join("'" + value.replace("'", "''") + "'" for value in values)
```

The appointment table, including its foreign keys, snapshots and end-time rule:

```sql
CREATE TABLE IF NOT EXISTS appointments (
    appointment_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    appointment_reference TEXT NOT NULL UNIQUE
        CHECK (appointment_reference GLOB
               'APT-[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9]'),
    client_id        INTEGER NOT NULL
                     REFERENCES clients (client_id) ON DELETE RESTRICT,
    service_id       INTEGER NOT NULL
                     REFERENCES services (service_id) ON DELETE RESTRICT,
    appointment_date TEXT NOT NULL
                     CHECK (date(appointment_date) IS appointment_date),
    start_time       TEXT NOT NULL
                     CHECK (strftime('%H:%M', start_time) IS start_time),
    end_time         TEXT NOT NULL
                     CHECK (strftime('%H:%M', end_time) IS end_time),
    fee_centavos     INTEGER NOT NULL
                     CHECK (typeof(fee_centavos) = 'integer' AND fee_centavos > 0),
    duration_min     INTEGER NOT NULL
                     CHECK (typeof(duration_min) = 'integer' AND duration_min > 0),
    status           TEXT NOT NULL DEFAULT 'Pending'
                     CHECK (status IN ('Pending', 'Confirmed', 'Completed', 'Cancelled')),
    legal_matter     TEXT NOT NULL CHECK (length(trim(legal_matter)) > 0),
    adverse_party    TEXT,
    conflict_check   TEXT NOT NULL
                     CHECK (conflict_check IN ('Clear', 'Acknowledged')),
    -- End time = start time + duration, on the same day (no overnight).
    CHECK (end_time IS strftime('%H:%M', start_time,
                                '+' || duration_min || ' minutes')),
    CHECK (end_time > start_time)
)
```

In the source, the status list is built with `{_sql_in_list(APPOINTMENT_STATUSES)}`; the excerpt above shows the result.

Three details of these rules matter:

- **`typeof(x) = 'integer'`.** SQLite's type affinity would otherwise silently store `1500.5` or the text `'abc'` in an INTEGER column. This check keeps money and durations whole numbers.
- **`IS` rather than `=` in the date and time checks.** A CHECK that evaluates to NULL counts as passed in SQLite, while `IS` is always true or false. It also rejects impossible dates: `date('2026-02-30')` returns `'2026-03-02'`, which does not match the stored text.
- **The end-time rule ties `end_time` to the duration snapshot**, so an inconsistent row cannot be stored even by a program other than Schedryn.

**Fee and duration snapshots.** When an appointment is booked, `create_appointment` copies `services.price_centavos` into `appointments.fee_centavos` and `services.duration_min` into `appointments.duration_min`. Later price changes or deactivation of the service never change past appointments or their balances. The test `test_fee_and_duration_are_snapshots` changes the service to ₱2,000 and 90 minutes, deactivates it, and confirms that the stored appointment still has `150000` centavos, `60` minutes and an end time of `11:00`.

**Permanent notarial records.** A notarial register is a legal record, so Schedryn makes its entries **append-only** at the database level, not just in the GUI:

```sql
CREATE TRIGGER IF NOT EXISTS stop_notarial_update
BEFORE UPDATE ON notarial_register
BEGIN
    SELECT RAISE(ABORT, 'Notarial register entries are permanent and cannot be changed.');
END

CREATE TRIGGER IF NOT EXISTS stop_notarial_delete
BEFORE DELETE ON notarial_register
BEGIN
    SELECT RAISE(ABORT, 'Notarial register entries are permanent and cannot be deleted.');
END
```

Any `UPDATE` or `DELETE` on `notarial_register`, from Schedryn or from any other SQLite tool, is aborted with `sqlite3.IntegrityError`. This is verified by `test_entries_cannot_be_updated` and `test_entries_cannot_be_deleted`. Because an entry can never be corrected, every rule is checked before saving:

- the `UNIQUE (book_no, series_year, doc_no)` rule;
- the identity rule: the principal is personally known, or competent evidence is given;
- the rule that the act 'Other' requires remarks;
- the rule that the entry year matches the Series.

The GUI also asks for confirmation with a permanent-record warning (screenshot 18).

**Schema version 2 and the upgrade of older databases.** Version 2 adds one column, `notarial_register.fee_basis`. The column definition is written once and used both in `CREATE TABLE` (new databases) and in the upgrade step (older databases), so both get the same rule:

```python
NOTARIAL_FEE_BASES: tuple[str, ...] = ("Regular", "Retainer")

_FEE_BASIS_COLUMN = (
    f"fee_basis TEXT CHECK (fee_basis IN ({_sql_in_list(NOTARIAL_FEE_BASES)}))")

# _UPGRADES[n] turns a schema n - 1 database into schema n.
_UPGRADES: dict[int, tuple[str, ...]] = {
    2: ("ALTER TABLE notarial_register ADD COLUMN " + _FEE_BASIS_COLUMN,),
}
```

`init_db()` reads `PRAGMA user_version` inside `write_transaction`, then:

- version 0 (new file): runs `SCHEMA_STATEMENTS`;
- version 1: runs `_UPGRADES[2]`, then sets `user_version = 2`;
- version 2: does nothing, so the upgrade runs only once;
- a version above 2: refuses the file.

Because the step and the version change run in one transaction, a failed upgrade is rolled back completely and the database stays at version 1 with every record; the next start tries again. `ALTER TABLE … ADD COLUMN` does not touch existing rows, so it is not stopped by the permanent-entry triggers (they block `UPDATE` and `DELETE` of rows). Existing entries keep `fee_basis = NULL`, which the details panel shows as "Not recorded (entry saved before the fee basis was asked)". No default value is written into them, because the register cannot be changed after the fact and the basis of an old fee is not known.

The upgrade is tested on schema-1 databases built in temporary folders (`UpgradeTests` in `test_database.py`): every record is kept, the column has the same CHECK rule as in a new database, the triggers still block changes, a second start changes nothing, a failed upgrade leaves version 1 with every record and can be retried, and `PRAGMA integrity_check` and `PRAGMA foreign_key_check` pass afterwards.

### 3.5 Transactions, commit and rollback

All writes go through one context manager:

```python
@contextmanager
def write_transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    # Outside the try: if BEGIN fails there is nothing of ours to roll back.
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
        connection.execute("COMMIT")
    except BaseException:
        # SQLite may already have rolled back by itself after some errors.
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise
```

- Because the connection uses `isolation_level=None`, Schedryn issues `COMMIT` and `ROLLBACK` as SQL statements rather than calling `connection.commit()` and `connection.rollback()`. The effect is the same, but it is explicit and visible in one place.
- `BEGIN IMMEDIATE` takes SQLite's write lock **before** the checks. The check "is this time slot still free?", or the choice of the next OR number, and the `INSERT` that depends on it therefore cannot be interleaved with another writer.
- If any check raises `ValueError`, or SQLite raises `sqlite3.Error`, the whole group is rolled back and nothing is saved. Tests such as `test_conflict_must_be_acknowledged` assert `self.assertFalse(self.connection.in_transaction)` after a refused save.

**Database error handling:**

- The managers turn a SQLite CHECK failure on an approved-value list into a friendly `ValueError`, for example in `client_manager._run_save`. Other `sqlite3.Error`s propagate.
- In the window, `SchedrynApp.run_action` catches them:
  - `ValueError` → warning dialog **"Please check your input"**;
  - `sqlite3.Error` → error dialog **"Database error"** with the text "Nothing was saved", and the details written to `data/error_log.txt` by `file_handler.log_error`.

### 3.6 CRUD operations

Every value from the user is passed as a `?` parameter, never pasted into the SQL text. This prevents SQL injection and quoting errors.

| Operation | Manager function | Table |
|---|---|---|
| **Create** | `client_manager.add_client` | clients |
| | `service_manager.add_service` | services |
| | `appointment_manager.create_appointment` | appointments |
| | `transaction_manager.record_payment` | transactions |
| | `notarial_register_manager.create_entry` | notarial_register |
| **Read** | `list_clients`, `get_client` | clients |
| | `list_services(active_only)`, `get_service` | services |
| | `list_appointments(search_text, appointment_date, client_id)`, `get_appointment`, `find_conflicts`, `cancellation_block_reason` | appointments (joined with clients and services) |
| | `list_payments`, `get_payment`, `get_payment_summary`, `get_payment_summaries` | transactions (joined; `SUM` aggregate) |
| | `list_entries`, `get_entry`, `suggest_next_doc_no` | notarial_register |
| **Update** | `update_client` | clients |
| | `update_service`, `activate_service`, `deactivate_service` | services |
| | `confirm_appointment`, `complete_appointment`, `cancel_appointment`, `reschedule_appointment` | appointments |
| **Delete** | **None, by design** | — |

**Create:** `client_manager.add_client`

```python
def add_client(connection, name, client_type, contact, email="", address=""):
    details = _check_details(name, client_type, contact, email, address)
    with database.write_transaction(connection):
        cursor = _run_save(
            connection,
            "INSERT INTO clients (name, client_type, contact, email, address) "
            "VALUES (?, ?, ?, ?, ?)",
            details)
    return get_client(connection, cursor.lastrowid)
```

**Create with checks inside the lock:** `appointment_manager.create_appointment` (shortened)

```python
with database.write_transaction(connection):
    client_manager.get_client(connection, client_id)          # must exist
    service = service_manager.get_service(connection, service_id)
    if service["status"] != "Active":
        raise ValueError(...)
    conflicts = find_conflicts(connection, client_id, adverse_party or "")
    if conflicts and not conflict_acknowledged:
        raise ValueError("Possible conflict of interest: " + ...)
    conflict_check = "Acknowledged" if conflicts else "Clear"
    start_time, end_time = _schedule(start, service["duration_min"])
    _check_slot_is_free(connection, appointment_date, start_time, end_time)
    cursor = connection.execute(
        "INSERT INTO appointments (appointment_reference, client_id, service_id, "
        "appointment_date, start_time, end_time, fee_centavos, duration_min, "
        "status, legal_matter, adverse_party, conflict_check) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?, ?, ?)",
        (_next_reference(connection, now), client_id, service_id,
         appointment_date, start_time, end_time, service["price_centavos"],
         service["duration_min"], legal_matter, adverse_party, conflict_check))
```

The overlap check is a parameterized interval query. Two time ranges overlap when each starts before the other ends, so back-to-back appointments are allowed:

```python
row = connection.execute(
    "SELECT appointment_reference, start_time, end_time FROM appointments "
    "WHERE appointment_date = ? AND status IN ('Pending', 'Confirmed') "
    "AND start_time < ? AND end_time > ? AND appointment_id IS NOT ? "
    "ORDER BY start_time LIMIT 1",
    (appointment_date, end_time, start_time, appointment_id)).fetchone()
```

**Create with a generated number:** `transaction_manager.record_payment` (shortened). The OR number is not typed by the user. It is chosen last, inside the same locked write as the `INSERT`, so no other payment can take it first:

```python
with database.write_transaction(connection):
    appointment = appointment_manager.get_appointment(connection, appointment_id)
    ...                                        # cancelled? already paid? more than the balance?
    receipt_number = next_or_number(connection)
    if confirmed_or_number is not None and receipt_number != confirmed_or_number:
        raise OrNumberChanged(confirmed_or_number, receipt_number)   # rolled back
    cursor = _insert(connection, (appointment_id, amount_centavos, receipt_number,
                                  payment_method, payment_date, notes))
```

`next_or_number()` finds the highest number already saved in the form `OR-<digits>` (letter case ignored), adds one and writes it with at least four digits: `OR-0001` … `OR-9999`, then `OR-10000`. Numbers typed by hand before automatic numbering are kept unchanged; those in the `OR-<digits>` form are counted, so the sequence continues after them. A candidate that is already saved in another letter case is skipped, and the `UNIQUE` rule on `receipt_number` is the last line of defence.

`confirmed_or_number` keeps what the lawyer sees and what is saved identical. The window shows `next_or_number()` in the "Record this payment?" question and passes that number back. If another payment (for example from a second copy of Schedryn) took it in the meantime, the manager raises `OrNumberChanged`, a subclass of `ValueError`, and saves nothing; the window then asks again with the new number (section 5.5). The confirmed number is only compared, never saved as given, so the caller cannot choose a number.

**Read with a join:** `appointment_manager.get_appointment`

```python
_SELECT_APPOINTMENTS = (
    "SELECT a.appointment_id, a.appointment_reference, a.client_id, a.service_id, "
    "a.appointment_date, a.start_time, a.end_time, a.fee_centavos, a.duration_min, "
    "a.status, a.legal_matter, a.adverse_party, a.conflict_check, "
    "c.name AS client_name, s.name AS service_name "
    "FROM appointments AS a "
    "JOIN clients AS c ON c.client_id = a.client_id "
    "JOIN services AS s ON s.service_id = a.service_id")

row = connection.execute(_SELECT_APPOINTMENTS + " WHERE a.appointment_id = ?",
                         (appointment_id,)).fetchone()
```

Text search is done in Python with `str.casefold()` rather than SQL `LIKE`. `LIKE` ignores letter case only for English letters (so "peña" would not find "PEÑA") and treats `%` and `_` as wildcards.

**Read with an aggregate:** `transaction_manager._paid_so_far`. The balance is calculated, never stored:

```python
row = connection.execute(
    "SELECT coalesce(sum(amount_centavos), 0), count(*) FROM transactions "
    "WHERE appointment_id = ?", (appointment_id,)).fetchone()
```

**Update:** `service_manager.update_service` and the status changes

```python
_run_save(connection,
          "UPDATE services SET name = ?, category = ?, price_centavos = ?, "
          "duration_min = ? WHERE service_id = ?",
          (name, category, price_centavos, duration_min, service_id))

# appointment_manager._change_status (used by confirm, complete and cancel)
with database.write_transaction(connection):
    appointment = get_appointment(connection, appointment_id)
    if appointment["status"] not in allowed_from:
        raise ValueError("Only " + " or ".join(allowed_from) + " appointments can be ...")
    if new_status == "Cancelled":
        _check_can_cancel(connection, appointment_id)
    connection.execute("UPDATE appointments SET status = ? WHERE appointment_id = ?",
                       (new_status, appointment_id))
```

**Delete: deliberately not provided.** There is no delete button and no delete function in any manager. This is a design decision for a law office, where history must be kept:

- **Services** are deactivated (`deactivate_service`) instead of deleted. Inactive services cannot be booked, but past appointments keep them.
- **Appointments** are cancelled (status `Cancelled`), which frees the time slot but keeps the record. An appointment that has a payment or a notarial entry cannot even be cancelled.
- **Payments** cannot be edited or deleted. The confirmation dialog says so (screenshot 15).
- **Notarial entries** cannot be changed or deleted, enforced by the two triggers.
- At the database level, `ON DELETE RESTRICT` blocks deleting any referenced row. An *unreferenced* client could be deleted with raw SQL (`test_unused_client_can_be_deleted` shows the schema allows it), but no Schedryn screen or function does so.

---

## 4. PyQt GUI Design and Application Integration

### 4.1 Main window and navigation

`SchedrynApp` (`QMainWindow`) is the only window. Its central widget is a `QHBoxLayout` with two parts:

- **Sidebar** (`QFrame`, fixed width): the `Logo`, three navigation `QPushButton`s (Dashboard, Appointment Management, Transaction Management) and an **Exit** button at the bottom.
- **Main area** (`QVBoxLayout`):
  - a header with the page title (`title_label`) and today's long date (`date_label`);
  - a `QStackedWidget` (`page_container`) holding the three pages;
  - a status bar (`status_label`) that shows the result of the last action.

Each navigation button is connected to `show_page(name)`. That method raises the page in the `QStackedWidget`, updates the header, highlights the active button and calls `page.refresh()`. Inside **Appointment Management**, a `QTabWidget` (`notebook`) holds the Appointments, Clients, Legal Services and Notarial Register tabs. Its `currentChanged` signal reloads the newly opened tab.

The window opens maximised (`showMaximized()` in `run()`). Its starting size is 1360×780 and its minimum size is 1200×680 (`DEFAULT_WIDTH`, `MIN_WIDTH`, …), reduced if the screen is smaller. A one-shot `QTimer` (`day_timer`) checks for a new day just after midnight and refreshes the date and the Dashboard.

### 4.2 Screens

| Screen | Purpose | Main widgets | Screenshot |
|---|---|---|---|
| Dashboard | Today at a glance | 3 count cards (`QFrame` + `QLabel`), today's schedule `Table` | 1 |
| Appointments tab | Book, find and manage appointments | `Form` "New Appointment" (client and service `ChoiceBox`, legal matter `ChoiceWithOther`, adverse party and start time `QLineEdit`, date `DateField`), search `QLineEdit`s, `Table`, details panel with a `DateField` and a time box for Reschedule, and Confirm, Complete and Cancel Appointment buttons | 2, 7, 12 |
| Clients tab | Add, edit and find clients; view a client's history | `Form` (Name, Client type, Contact, E-mail, Address), search, clients `Table`, appointment-history `Table` | 3 |
| Legal Services tab | Maintain the service list | `Form` (Name, Category, Fee, Duration), `Table`, Activate and Deactivate buttons | 4 |
| Notarial Register tab | Add permanent entries; view them | Scrollable `Form` with `QCheckBox` "Personally known to me", a Fee basis `ChoiceBox` (Regular, Retainer), **Next Doc. No.** button, `ChoiceFilter` + `ChoiceBox` for the optional appointment; search fields; `Table`; read-only `QTextEdit` details | 5, 17 |
| Transaction Management | Payment summary, Record Payment, payment history | `Form` "Payment Summary" with `ChoiceFilter` and appointment `ChoiceBox` and read-only value labels; `Form` "Record Payment" (amount, method, a read-only OR number line, notes); `FitScrollArea`; history `Table` with search, date filter and `QCheckBox` "Only the chosen appointment" | 6, 14 |

![Screenshot 1 — Dashboard](screenshots/01_dashboard.png)

*Screenshot 1: The Dashboard on Thursday, 10 December 2026: 3 appointments today (the cancelled 15:00 appointment is excluded), 2 Pending, 2 Confirmed, and today's schedule with each row coloured by status.*

![Screenshot 2 — Appointments tab](screenshots/02_appointments_tab.png)

*Screenshot 2: The Appointments tab right after booking APT-20261210-0001. The new row is selected, the details panel shows the fee, balance, payment status and conflict check, and the status bar reads "Appointment APT-20261210-0001 booked."*

![Screenshot 3 — Clients tab](screenshots/03_clients_tab.png)

*Screenshot 3: The Clients tab with Maria Santos open for editing. **Add Client** is greyed out while a client is open; the appointment history for the selected client is shown below the list.*

![Screenshot 4 — Legal Services tab](screenshots/04_legal_services_tab.png)

*Screenshot 4: The Legal Services tab. The selected service, "Barangay Conciliation Assistance", is Inactive, so **Deactivate** is greyed out and **Activate** is available.*

![Screenshot 5 — Notarial Register tab](screenshots/05_notarial_register_tab_entry_details.png)

*Screenshot 5: The Notarial Register tab after saving Doc. No. 3. The read-only details panel starts with "Permanent entry: it cannot be edited or deleted." Book No. and Series are kept in the form for the next entry.*

![Screenshot 6 — Transaction Management](screenshots/06_transaction_management_payment_history.png)

*Screenshot 6: Transaction Management after recording OR-2026-0004: fee ₱1,500.00, total paid ₱1,000.00, balance ₱500.00, payment status Partially Paid. The new payment is selected in the payment history. (Captured before automatic OR numbering, when the OR number was typed; see the revision note at the top.)*

### 4.3 Widgets actually used

| Widget or class | Where and why |
|---|---|
| `QMainWindow` | `SchedrynApp`, the main window |
| `QWidget`, `QFrame` | Containers, cards, panels, the sidebar; base of `Logo`, `Page`, the tabs |
| `QStackedWidget` | `SchedrynApp.page_container`: one page visible at a time |
| `QTabWidget` | `AppointmentManagementPage.notebook`: the four tabs |
| `QLabel` | Titles, captions, hints, read-only values, the status bar |
| `QPushButton` | Navigation, Exit, and every form and action button |
| `QLineEdit` | Text fields, search boxes, the `ChoiceFilter` search box |
| `QComboBox` (as `ChoiceBox`) | Client, service, client type, category, payment method, notarial act, fee basis, legal matter and appointment lists |
| `QDateEdit` (as `DateField`) | The booking date and the reschedule date: `YYYY-MM-DD` with a calendar pop-up |
| `QCalendarWidget` (as `Calendar`) | The month calendar that a `DateField` opens; days before today are greyed out and cannot be chosen |
| `QCheckBox` | "Personally known to me", "Only the chosen appointment" |
| `QTableWidget` / `QTableWidgetItem` (as `Table`) | Every list on screen |
| `QTextEdit` (read only) | The notarial entry details |
| `QScrollArea` (as `FitScrollArea`) | Long forms on small screens |
| `QMessageBox` | All questions, warnings and errors, through `ask_yes_no`, `show_info`, `show_warning` and `show_error`, which all build the box with `make_message_box` (explicit light colours, plain text, never blank) |
| `QPalette`, `QStyleHints` | `apply_light_theme`: the light colour scheme and palette set once at start, so Windows dark mode cannot darken Schedryn's light design |
| `QHBoxLayout`, `QVBoxLayout`, `QGridLayout` | Layout of every screen; `Form` uses a two-column `QGridLayout` (label on the left, field on the right) |
| `QTimer` | `day_timer`: the new-day check |
| `QPainter`, `QFont`, `QFontMetricsF`, `QTextCharFormat` | Drawing the logo; text measurement; formatting the notarial details |

### 4.4 Signals and slots actually connected

| Signal | Emitted by | Connected slot (actual code) |
|---|---|---|
| `clicked` | Every button made by `make_button` | `button.clicked.connect(lambda checked=False: slot())`, e.g. `AppointmentsTab.book`, `ClientsTab.add`, `TransactionManagementPage.record_payment`, `NotarialRegisterTab.save_entry` |
| `clicked` | Sidebar buttons | `lambda checked=False, name=name: self.show_page(name)` |
| `clicked` | Exit button | `self.request_exit()` → `close()` → `closeEvent` |
| `returnPressed` | Search boxes (`search_entry`) | the tab's `search` method |
| `returnPressed` | `ChoiceFilter.entry` | `ChoiceFilter._go_to_list` (moves the focus to the drop-down) |
| `textChanged` | `ChoiceFilter.entry` | `lambda text: self.apply()` (narrows the list while typing) |
| `itemSelectionChanged` | The main tables in each tab | `_on_table_select` (loads the record into the form or details) |
| `currentTextChanged` | Service `ChoiceBox` (booking form) | `_show_service_details` (shows the fee and duration) |
| `currentTextChanged` | Notarial act `ChoiceBox`; appointment link `ChoiceBox` | `_show_requirements`; `_show_linked_appointment` |
| `currentTextChanged` | `ChoiceWithOther.choice` (legal matter) | `_show_other_entry` (shows the text box only while "Others" is chosen) |
| `currentTextChanged` | Fee basis `ChoiceBox` (notarial form) | updates the hint ("Paid by the principal for this notarial act" or "Charged to the client's retainer agreement") |
| `toggled` | "Personally known to me" `QCheckBox` | `_show_requirements` (marks Evidence of identity as required or optional) |
| `toggled` | "Only the chosen appointment" `QCheckBox` | `TransactionManagementPage.search` |
| `activated` | Appointment `ChoiceBox` on Transaction Management | `_on_appointment_chosen` |
| `currentChanged` | `QTabWidget` notebook | `lambda index: self.refresh()` |
| `timeout` | `day_timer` | `SchedrynApp.check_day` |

```python
def make_button(text: str, slot: Callable[[], Any], kind: str = "secondary") -> QPushButton:
    """kind: 'primary' (the main action), 'secondary' or 'danger'."""
    button = QPushButton(text)
    button.setProperty("kind", kind)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setAutoDefault(False)
    button.clicked.connect(lambda checked=False: slot())
    return button
```

The `lambda checked=False:` wrapper is needed because `clicked` sends a `checked` boolean. Without the wrapper that value would be passed to slots that take no arguments.

### 4.5 From user action to SQLite and back

Every action follows the same path:

**user action → Qt signal → slot in a tab or page → `SchedrynApp.run_action(manager_function, …)` → manager checks and runs parameterized SQL inside `write_transaction` → result `dict` → table reload, status bar message and dialog**

`run_action` is the single place where the window turns exceptions into feedback:

```python
def run_action(self, action, *args, success_message="", **kwargs):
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
```

Example: recording a payment (`TransactionManagementPage.record_payment`, shortened):

```python
if not self.app.check_required(self.form):
    return                                   # warning names the blank field
values = self.form.get()
amount = self.app.run_action(validators.validate_money_centavos,
                             values["amount"], "Payment amount")   # only to show it exactly
...
or_number = self.app.run_action(transaction_manager.next_or_number,
                                self.app.connection)
note = ""
while True:
    if not ask_yes_no(self.app, "Record payment", note + "Record this payment?\n\n" + ...
                      + "OR number: " + or_number + " (assigned automatically)\n\n" + ...):
        self.app.set_status("Payment not recorded. Nothing was saved.")
        return
    result = self.app.run_action(self._save_payment, values, or_number)
    if result is None:
        return                               # warning shown; form kept as typed
    if not isinstance(result, transaction_manager.OrNumberChanged):
        payment = result
        break
    # Another payment took the number; nothing was saved. Ask again.
    or_number = result.next_number
    note = (result.confirmed + " was just used by another payment, so nothing "
            "was saved yet.\nThis payment will now receive " + or_number + ".\n\n")
    ...                                      # reload the history and the balance
...
self._show_summary()
self._load_history()
self.table.select_id(payment["transaction_id"])
show_info(self.app, "Payment recorded", "\n".join(lines))   # the saved OR number first
```

`_save_payment` calls `transaction_manager.record_payment(..., confirmed_or_number=or_number)` and returns the `OrNumberChanged` refusal instead of raising it, so that `run_action` does not turn it into a warning and the loop can ask again. Any other refusal still becomes a warning, and a database problem an error, with no success message.

### 4.6 Tables, forms, search, drop-down lists and dialogs

- **Tables** (`Table`) are read-only. Selecting a row selects the whole row, one row at a time. Rows are coloured by status (Pending, Confirmed, Completed, Cancelled; Active or Inactive). Each row carries its database ID, so a selection is turned into an ID with `selected_id()`, never with a row number. An empty table shows a grey note such as "No appointments today."
- **Forms** (`Form`) mark required fields with `*` and show a hint under fields that need a format, for example "Click the calendar to choose; YYYY-MM-DD" or "24-hour HH:MM; office hours 08:00–17:00". Before anything is asked or saved, `SchedrynApp.check_required(form)` checks that the required fields are filled; a blank one is named in a warning and gets the cursor. The fields hold exactly what was typed; cleaning and checking the values are left to the managers.
- **Legal matter** (`ChoiceWithOther`): a list of 11 common matters (Annulment / Family Law Matter, Collection of Sum of Money, Contract Drafting or Review, Criminal Complaint, Estate Settlement / Inheritance, Labor / Employment Concern, Land Title / Property Concern, Lease or Rental Concern, Preparation of Affidavit, Sale of Property (Deed of Sale), Special Power of Attorney) followed by **Others**. Choosing Others shows a text box under the list, and the matter must then be typed there. The matter is still saved as text (`appointment_manager.LEGAL_MATTER_CHOICES` only fills the list), so older appointments keep their wording.
- **Dates** (`DateField`) for booking and rescheduling show `YYYY-MM-DD` and open a calendar. The earliest date is today (it follows the clock, also after midnight), days before it are grey and cannot be chosen, and a typed impossible date such as `2026-02-30` is ignored. The manager still checks the date and the start time when saving (for example a time that has already passed today).
- **OR number** on the Record Payment form is a read-only line, "Assigned automatically when the payment is saved", not a text box.
- **Search and filtering:**
  - clients by name;
  - appointments by client or reference, plus a date;
  - payments by OR number, client or reference, plus a payment date and "only the chosen appointment";
  - notarial entries by principal names or document title, plus Book No. and Series.

  Search runs when **Search** is clicked or Enter is pressed. **Show All** clears the filters.
- **Drop-down lists** (`ChoiceBox`) offer only approved values. They are filled from `database.CLIENT_TYPES`, `SERVICE_CATEGORIES`, `PAYMENT_METHODS`, `NOTARIAL_ACTS` and `NOTARIAL_FEE_BASES`, from `appointment_manager.LEGAL_MATTER_CHOICES`, or from the database: active services only, and non-cancelled appointments only. The long appointment lists have a `ChoiceFilter` search box ("Find appointment") that narrows the list and shows a count such as "1 of 2 appointments match".
- **Dialogs** all go through four helper functions, which build every box with `make_message_box`, so they look the same throughout. Each box carries its own light style sheet (white background, dark text, white buttons, the default button in blue), so its text stays readable when Windows is in dark mode, where the background Windows gives dialogs is dark. Messages are shown as plain text, and an empty message is replaced by a sentence saying no details were given. `ask_yes_no` makes **No** the default answer, so pressing Enter by accident cancels. A Yes/No confirmation is asked before every action that cannot be undone:
  - recording a payment (screenshot 15);
  - saving a notarial entry, which carries the permanent warning (screenshot 18);
  - completing or cancelling an appointment;
  - booking despite a conflict (screenshot 11);
  - exiting.

### 4.7 Validation feedback

| Feedback | When | Example |
|---|---|---|
| Warning dialog "Please check your input" naming a blank field | `check_required` found a required field empty, before any question is asked; the cursor is put in that field | "Client is required. Please select a client before booking the appointment."; "Payment method is required. Please select how the client paid."; "You chose Others for the legal matter. Please type the legal matter in the box under the list." |
| Warning dialog "Please check your input" | A manager raised `ValueError`; nothing is saved and the form keeps what was typed | Screenshot 9 (slot taken), screenshot 10 (office hours); "Payment amount must be greater than zero." |
| The payment question asked again | The OR number shown was taken by another payment before saving (`OrNumberChanged`); nothing was saved | "OR-0001 was just used by another payment, so nothing was saved yet. This payment will now receive OR-0002." followed by the usual question |
| Yes/No warning | Possible conflict of interest | Screenshot 11; choosing **No** saves nothing (screenshot 12) |
| Error dialog "Database error" | `sqlite3.Error`; details written to `data/error_log.txt` | (not triggered during the screenshot session) |
| Status bar | The result of every action | "Booking stopped: the possible conflict of interest was not acknowledged. Nothing was saved." |
| Greyed-out buttons | Hints only: **Add Client** while editing; **Confirm** or **Complete** when the status does not allow it; **Cancel Appointment** for a paid appointment; **Record Payment** when fully paid | Screenshots 3 and 4 |
| Required marks and dynamic hints | Notarial form: Evidence of identity becomes required when "Personally known to me" is not ticked; Remarks becomes required for the act 'Other'; the Fee basis hint explains Regular or Retainer. Booking form: the legal matter text box appears when "Others" is chosen | Screenshot 17 (taken before the Fee basis field was added) |
| Success dialogs | After a save that really happened | "Appointment booked" (reference, client, service, legal matter, date, time, fee, status); "Payment recorded" (OR number actually saved, amount, method, date, new balance); "Register entry saved" (citation, fee and basis) |

![Screenshot 9 — Slot already taken warning](screenshots/09_validation_slot_taken_warning.png)

*Screenshot 9: The warning dialog (title "Please check your input") after trying to book 10:15 on 2026-12-11. The manager reports the overlapping appointment and its time.*

![Screenshot 10 — Office hours warning](screenshots/10_validation_office_hours_warning.png)

*Screenshot 10: The same form with a start time of 16:30 for a 60-minute service. The appointment would end at 17:30, after office hours, so it is refused.*

### 4.8 Scrolling and layout behaviour

- `FitScrollArea` lets a form grow to its natural height and scroll only when the window is too short. Room is reserved for the scroll bar, so nothing moves when the bar appears.
- The Notarial Register form is a scrollable `Form` (`scrollable=True`). Its **Save Entry** and **Clear** buttons stay pinned below the scrolling area.
- On Transaction Management, the summary and payment panels scroll together, and **Record Payment** stays pinned below them. A real-window check at the minimum size of 1200×680 confirmed the button stays in view (section 6.3, check 10).
- `ChoiceBox.wheelEvent` and `DateField.wheelEvent` ignore the mouse wheel, so scrolling a long form never changes a drop-down choice or a date by accident.
- Wide tables scroll sideways pixel by pixel; the last column stretches to fill the space.

---

## 5. Implemented Functions and Workflows

### 5.1 Client management

- **Add:** fill Name, Client type, Contact and the optional E-mail and Address, then click **Add Client**. This calls `client_manager.add_client`.
- **Edit:** click a row; the form title changes to "Edit Client" and **Save Changes** calls `update_client`. While a client is open, **Add Client** is greyed out, so the same client cannot be added twice; **Cancel Edit** returns to a blank form.
- **Validation:**
  - Name: required, at most 100 characters, letters, digits and name punctuation, with at least one letter.
  - Contact: a Philippine mobile number (`09XX XXX XXXX` or `+63 9XX …`) or a landline with its area code. It is stored as digits, e.g. `09171234567`.
  - E-mail: checked when given.
- **History:** selecting a client fills the appointment-history table via `list_appointments(connection, client_id=...)`.

### 5.2 Legal services management

- Add or edit a service with a name (unique, letter case ignored), category, fee in pesos (converted to centavos) and duration in minutes.
- **Activate** and **Deactivate** call `activate_service` and `deactivate_service`. An inactive service disappears from the booking drop-down but stays in past appointments.

### 5.3 Appointment booking and scheduling checks

`create_appointment` applies these rules, all inside one locked transaction:

1. The legal matter is required; the adverse party is optional (at most 200 characters). In the window the matter is chosen from the list, or typed after choosing "Others".
2. The date must be a real `YYYY-MM-DD` date and not in the past. A start time earlier than now on today's date is also refused. In the window the date comes from the calendar, which does not offer past days; the manager checks it again regardless.
3. The client must exist and the service must be **Active**.
4. Conflict of interest: `find_conflicts` lists every match. The booking is refused unless `conflict_acknowledged=True`, and the result is stored as `Clear` or `Acknowledged`.
5. End time = start time + the service duration. The whole appointment must fit between 08:00 and 17:00, and overnight appointments are refused.
6. No overlap with a Pending or Confirmed appointment on the same date. Back-to-back is allowed, and Cancelled and Completed appointments do not block.
7. The reference is `APT-<booking date>-NNNN`, numbered from 0001 each day.
8. The fee and duration are copied from the service (snapshots).

### 5.4 Confirmation, completion, cancellation and rescheduling

| Action | Allowed from | Effect |
|---|---|---|
| Confirm (`confirm_appointment`) | Pending | Status becomes Confirmed. The window then offers "Do you want to record a payment now?" (screenshot 13); **Yes** opens Transaction Management with the appointment chosen. Confirming never records a payment by itself. |
| Complete (`complete_appointment`) | Confirmed | Status becomes Completed (final), after a Yes/No question |
| Cancel (`cancel_appointment`) | Pending, Confirmed | Status becomes Cancelled (final) and the slot is freed. Refused if the appointment has a payment or a notarial entry (`cancellation_block_reason`). |
| Reschedule (`reschedule_appointment`) | Pending, Confirmed | New date (from the calendar) and start time. The end time is recalculated from the appointment's own duration snapshot, and the office-hours, past-time and overlap checks are repeated. The appointment may overlap its own old time. |

### 5.5 Payment recording and payment history

- Only Pending, Confirmed and Completed appointments are offered; cancelled ones are not listed.
- The amount is converted to centavos by `validators.validate_money_centavos` **without floating point**, so `'1,500.50'` becomes `150050`. It must be more than zero and not more than the balance.
- A blank amount or method is named in a warning before anything is asked.
- The OR number is **not typed**. The form shows "Assigned automatically when the payment is saved". The question "Record this payment?" shows the number the payment will get (`next_or_number()`), and `record_payment` saves the payment only with exactly that number (`confirmed_or_number`, section 3.6). If another payment took it in the meantime, nothing is saved and the question is asked again with the new number and the refreshed balance; answering **No** saves nothing.
- A refused or failed payment uses no number and shows no success message.
- The payment date and time are set from the clock, so there is no backdating.
- After saving, the "Payment recorded" dialog lists the saved OR number, the amount, method and date, and the new total paid, balance and status (Unpaid, Partially Paid or Paid). The payment history lists the payment, selected, with the same OR number.

### 5.6 Notarial entry creation and viewing

- **Next Doc. No.** suggests the highest Doc. No. used in that Book and Series plus one. It is only a suggestion; nothing is saved.
- **Save Entry** first shows a summary of the entry and the permanent-record warning (screenshot 18), then calls `create_entry`. The function checks every field, refuses a future date or time, refuses a Doc. No. already used in the same Book and Series (Book letter case ignored), and refuses a link to a cancelled appointment.
- **Fee basis** (required): **Regular**, paid by the principal for this notarial act, or **Retainer**, charged to the client's retainer agreement. The notarial fee must still be above zero for both. The summary in the question and the success dialog show the fee with its basis, for example "₱300.00 (Retainer)". Entries saved before schema version 2 show "Not recorded".
- After saving, a dialog shows the citation "Doc. No. 3, Page No. 2, Book No. 1, Series of 2026" (screenshot 19). The details panel is read-only, and the screen has no edit or delete control.

### 5.7 Validation and error handling summary

| Kind of problem | Raised by | Shown as | Saved? |
|---|---|---|---|
| Blank required field | Window: `check_required` | Warning naming the field; the cursor goes to it | No; nothing is asked or saved |
| Invalid or missing input, broken business rule | Manager: `ValueError` | Warning dialog with the manager's message | No; the form keeps the typed values |
| OR number shown was taken before saving | Manager: `OrNumberChanged` (a `ValueError`) | The payment question again, with the new number | No, until the lawyer confirms the new number |
| Database problem (locked, constraint, disk) | SQLite: `sqlite3.Error` | "Database error" dialog; details in `data/error_log.txt` | No; rolled back |
| Problem at start-up (database cannot be opened, window cannot be built) | `main.main()` | "Schedryn could not start" or "Database error" message; error logged | Program exits with code 1; connection closed |
| Unexpected programming error in a button or timer | `sys.excepthook` → `report_unexpected_error` | "Unexpected error" dialog; error logged | The window keeps running |

### 5.8 End-to-end workflow: booking an appointment and recording a payment

This workflow was carried out in the real window for the screenshots. The clock was fixed at 10 December 2026, 08:30, and the database was a temporary one with fictional records.

> **Recorded before the revision of 17 December 2026.** The steps below are kept as they were carried out. With the current version these steps differ: in step 2 the legal matter is chosen from the list (or typed after choosing **Others**) and the date is picked from the calendar; in step 8 there is no OR number to type; in steps 9–11 the question shows the number the payment will receive, and that same number is saved, shown in the "Payment recorded" dialog and listed in the history. In the database used here, whose earlier OR numbers were typed in the form `OR-2026-…` (screenshot 14), which is not the `OR-<digits>` form, that number would be `OR-0001`.

1. Open **Appointment Management**. The **Appointments** tab is shown, and `AppointmentsTab.refresh()` loads the client and active-service drop-downs and the appointment table.
2. In **New Appointment**, fill in the form:
   - Client: `Roberto Garcia · 09205550101`;
   - Legal service: `Special Power of Attorney` (the hint shows the fee ₱1,500.00 and 30 minutes);
   - Legal matter: `SPA for the sale of a family lot`;
   - Date: `2026-12-11`;
   - Start time: `10:00`.

   *(Screenshot 7.)*
3. Click **Book Appointment**. `AppointmentsTab.book` calls `find_conflicts`, which returns no conflicts, and then `create_appointment`. Inside `BEGIN IMMEDIATE` the manager checks the client, the active service, office hours (10:00–10:30 fits) and overlaps (none), creates reference **APT-20261210-0001**, inserts the row with `fee_centavos = 150000` and `duration_min = 30`, and commits.
4. The dialog **"Appointment booked"** confirms the reference, client, service, date and time *(screenshot 8)*. The new row is selected with status Pending, payment status Unpaid and conflict check Clear, and the status bar reads "Appointment APT-20261210-0001 booked." *(screenshot 2)*.
5. *(Validation, shown for evidence.)* Booking Juan dela Cruz at 10:15 on the same day is refused: "Time slot already taken: appointment APT-20261210-0001 runs from 10:00 to 10:30 on 2026-12-11." *(screenshot 9)*. A 60-minute booking at 16:30 is refused for office hours *(screenshot 10)*. Booking Maria Santos with the adverse party "Juan dela Cruz", an existing client, raises the conflict-of-interest question. Answering **No** saves nothing *(screenshots 11 and 12)*.
6. With APT-20261210-0001 selected, click **Confirm**. `confirm_appointment` changes Pending to Confirmed. Because the balance is ₱1,500.00, the window asks "Do you want to record a payment now?" *(screenshot 13)*.
7. Choose **Yes**. `SchedrynApp.open_payment()` opens **Transaction Management** with the appointment chosen; the summary shows fee ₱1,500.00, total paid ₱0.00, balance ₱1,500.00, Unpaid.
8. Fill in the payment:
   - Amount: `1,000`;
   - Payment method: `E-Wallet`;
   - OR number: `OR-2026-0004`;
   - Notes: `Partial payment; balance due on signing`.

   *(Screenshot 14.)*
9. Click **Record Payment**. The confirmation "Record this payment?" shows the amount ₱1,000.00, the method, the OR number, "Balance before this payment: ₱1,500.00" and "A saved payment cannot be edited or deleted." *(screenshot 15)*.
10. Choose **Yes**. `transaction_manager.record_payment` converts `1,000` to `100000` centavos. Inside `BEGIN IMMEDIATE` it checks that OR-2026-0004 is unused, that the appointment is not cancelled, and that 100000 ≤ the balance of 150000. It then inserts the payment with `payment_date = '2026-12-10 08:30:00'` and commits.
11. The dialog **"Payment recorded"** shows the new total paid ₱1,000.00, balance ₱500.00 and status Partially Paid *(screenshot 16)*. The payment history lists the payment, selected, and the status bar reads "Payment OR-2026-0004 of ₱1,000.00 recorded for APT-20261210-0001." *(screenshot 6)*.
12. Back in the Appointments tab, **Cancel Appointment** for APT-20261210-0001 would now be refused, because the appointment has a recorded payment (`cancellation_block_reason`).

![Screenshot 7 — Booking form](screenshots/07_appointment_booking_form.png)

*Screenshot 7: The New Appointment form filled in before **Book Appointment** is clicked.*

![Screenshot 8 — Appointment booked](screenshots/08_appointment_booked_dialog.png)

*Screenshot 8: The "Appointment booked" information dialog.*

![Screenshot 11 — Conflict of interest](screenshots/11_conflict_of_interest_question.png)

*Screenshot 11: The conflict-of-interest question (title "Possible conflict of interest"). The adverse party "Juan dela Cruz" is an existing client.*

![Screenshot 12 — Booking stopped](screenshots/12_booking_stopped_status_bar.png)

*Screenshot 12: After answering **No**, nothing was saved. The status bar explains why, and the form still holds the typed values.*

![Screenshot 13 — Confirm, then record a payment?](screenshots/13_confirm_then_record_payment_question.png)

*Screenshot 13: After **Confirm**, the window offers to record a payment.*

![Screenshot 14 — Payment form](screenshots/14_payment_form_filled.png)

*Screenshot 14: Transaction Management opened with APT-20261210-0001 chosen and the Record Payment form filled in.*

![Screenshot 15 — Record payment confirmation](screenshots/15_record_payment_confirmation.png)

*Screenshot 15: The "Record payment" confirmation.*

![Screenshot 16 — Payment recorded](screenshots/16_payment_recorded_dialog.png)

*Screenshot 16: The "Payment recorded" dialog with the updated total, balance and payment status.*

![Screenshot 17 — Notarial entry form](screenshots/17_notarial_entry_form_filled.png)

*Screenshot 17: The New Register Entry form filled in. Doc. No. 3 was suggested by **Next Doc. No.** Evidence of identity is marked required because "Personally known to me" is not ticked.*

![Screenshot 18 — Permanent warning](screenshots/18_notarial_permanent_warning.png)

*Screenshot 18: The "Save notarial register entry" confirmation, which summarises the entry and warns that it is permanent.*

![Screenshot 19 — Register entry saved](screenshots/19_notarial_entry_saved_dialog.png)

*Screenshot 19: The "Register entry saved" dialog with the full citation.*

---

## 6. Testing, Debugging, and Results

### 6.1 Automated test suite

The tests use Python's built-in `unittest` framework. Every test creates its own **temporary database**; the office database is never opened. The GUI tests run with Qt's `offscreen` platform and replace the four dialog helpers with recorders, so they can check what the user would have been asked or told.

**Command** (from the project folder):

```text
$env:PYTHONPATH = ".\Legal_Management_System\legal_management_system"
.\.venv\Scripts\python.exe -m unittest discover -s .\Legal_Management_System\legal_management_system\tests -v
```

**Result of the run made for this revision (17 December 2026):**

```text
----------------------------------------------------------------------
Ran 528 tests in 39.108s

OK
```

That is 528 tests run, 528 passed, 0 failures, 0 errors and 0 skipped.

**Result of the run made for the original report (10 December 2026)**, kept for the record: `Ran 458 tests in 26.478s`, `OK` (458 passed, 0 failures, 0 errors). Between the two runs, 75 tests were added and 5 were removed (458 − 5 + 75 = 528). The 5 removed tests checked the OR number **typed by the user**, a feature that no longer exists: `OrNumberTests.test_valid_or_numbers`, `test_invalid_or_numbers`, `test_duplicate_or_numbers_are_refused` and `test_submitted_letter_case_is_kept` in `test_transaction_manager.py`, and `TransactionPageTests.test_duplicate_or_number_is_refused` in `test_gui_qt.py`. They were replaced by tests of the generated numbers (TC-07, TC-14), including one showing that the database's `UNIQUE` rule still refuses a repeated number and rolls the whole payment back (`test_database_still_refuses_a_duplicate_and_saves_nothing`).

| Test module | Tests | Covers |
|---|---:|---|
| `test_gui_qt.py` | 211 | Start-up and shutdown, navigation, every tab and page, dialogs in light and simulated dark mode, required-field warnings, the legal matter list, the date pickers, OR numbers in the question, the record and the history, fee basis, drop-down filtering, window sizes, Exit, the new-day timer |
| `test_database.py` | 73 | Schema creation, foreign keys, CHECK and UNIQUE rules, triggers, `write_transaction`, default services, the schema 1 → 2 upgrade |
| `test_appointment_manager.py` | 59 | Booking, office hours, overlaps, conflicts, status changes, rescheduling, listing |
| `test_transaction_manager.py` | 52 | Payments, generated OR numbers, the confirmed OR number, methods, eligibility, summaries, history, locking with two connections |
| `test_notarial_register_manager.py` | 36 | Entries, acts, numbers, dates, identity, fee basis, Doc. No. uniqueness, appointment link, permanence |
| `test_client_manager.py` | 31 | Names, client types, contact numbers, update, foreign keys |
| `test_service_manager.py` | 27 | Add, update, activate, deactivate, duplicates |
| `test_appointments.py`, `test_transactions.py`, `test_validators.py`, `test_file_handler.py` | 13 + 8 + 8 + 10 | Earlier console-version modules still in the project, validators, the error log |
| **Total** | **528** | |

**What the automated GUI tests can and cannot show.** They run on Qt's offscreen platform. Dark mode is **simulated**: the tests give the application the colours Windows uses in dark mode (a `#202020` window with light text), draw every kind of message window, and measure the text colour against the background. A control test first shows that this simulation reproduces the reported problem with an unstyled box. A check on a real Windows computer switched to dark mode is a separate, manual step (section 6.3).

### 6.2 Test cases

The **Actual result** column is the observed outcome. The verbose run of the 40 test methods named in this table, made for this revision, printed `... ok` for every one (`Ran 40 tests`, `OK`). Screenshots are the additional evidence from the real window (taken before the revision; see the note at the top). TC-07 was rewritten for automatic OR numbers, and TC-14 to TC-20 were added in the revision.

| ID | Feature | Input / precondition | Expected result | Actual result | Status | Evidence |
|---|---|---|---|---|---|---|
| TC-01 | Booking inside office hours (valid boundary) | Start 08:00 Legal Consultation (60 min); 15:00 Contract Drafting (120 min); 16:00 Legal Consultation; 16:45 Notarization (15 min) | Saved, with end times 09:00, 17:00, 17:00, 17:00 | All four saved with those end times | Pass | `OfficeHoursTests.test_boundaries_that_fit` … ok |
| TC-02 | Booking outside office hours (invalid boundary) | Start 07:59; 15:01 Contract Drafting; 16:01 Legal Consultation; 16:46 Notarization; 17:00; 00:30 | Each refused with `ValueError`; nothing saved | All six refused; count unchanged | Pass | `OfficeHoursTests.test_boundaries_that_do_not_fit` … ok; screenshot 10 (16:30 + 60 min refused in the window) |
| TC-03 | Overlap refused, back-to-back allowed | Existing Pending 10:00–11:00. Try 10:00, 10:30, 09:30, 09:00 Contract Drafting (encloses it), 10:15 Notarization (inside it). Separately book 09:00–10:00 and 11:00. | The five overlaps refused; the back-to-back bookings saved | Overlaps refused; 09:00–10:00 and 11:00 saved | Pass | `OverlapTests.test_overlapping_times_are_refused`, `test_back_to_back_is_allowed` … ok; screenshot 9 |
| TC-04 | Conflict of interest must be acknowledged | Adverse party "Ben Reyes", who is an existing client; first `acknowledged=False`, then `True` | First: `ValueError` mentioning "conflict of interest", no open transaction, 0 rows. Second: saved with `conflict_check = 'Acknowledged'` | As expected | Pass | `ConflictTests.test_conflict_must_be_acknowledged` … ok; screenshots 11 and 12 |
| TC-05 | Payment up to the exact balance (boundary) | Fee ₱1,500.00. Pay `1,499.99`, then try `0.02`, then pay `0.01` | Balance 1 centavo after the first payment; 0.02 refused; 0.01 accepted, status Paid | As expected | Pass | `RecordPaymentTests.test_exact_balance_accepted_and_one_centavo_more_refused` … ok |
| TC-06 | Overpayment refused (invalid) | Fee ₱1,500.00, nothing paid; pay `1,500.01` | `ValueError` "more than the remaining balance"; 0 payments | As expected | Pass | `RecordPaymentTests.test_overpayment_is_refused` … ok (a GUI test with the same name also passes) |
| TC-07 | OR numbers generated automatically and never repeated | Three payments on two appointments; then 25 payments; then a call that tries to pass an OR number | `OR-0001`, `OR-0002`, `OR-0003` in order, next `OR-0004`; 25 different numbers ending `OR-0025`; passing a number raises `TypeError` and saves nothing | As expected | Pass | `OrNumberTests.test_numbers_are_generated_in_order`, `test_every_saved_number_is_unique`, `test_or_number_cannot_be_given_by_the_caller` … ok |
| TC-08 | A paid appointment cannot be cancelled | A Pending appointment with one payment; call `cancel_appointment` | `ValueError`; status stays Pending | As expected | Pass | `EligibilityTests.test_paid_appointment_can_no_longer_be_cancelled` … ok |
| TC-09 | Fee and duration snapshots | Book Legal Consultation (₱1,500, 60 min); change the service to ₱2,000 and 90 min; deactivate it | The appointment still has 150000 centavos, 60 min, end 11:00 | As expected | Pass | `BookingTests.test_fee_and_duration_are_snapshots` … ok |
| TC-10 | Notarial entries are permanent (database triggers) | One entry; raw SQL `UPDATE notarial_register SET remarks = 'changed'`, then `DELETE FROM notarial_register` | Both raise `sqlite3.IntegrityError` containing "permanent"; the row is unchanged | As expected | Pass | `NotarialRegisterTests.test_entries_cannot_be_updated`, `test_entries_cannot_be_deleted` … ok |
| TC-11 | Doc. No. unique per Book and Series | Book "XII", Doc. No. 5 saved; save Doc. No. 5 again in "XII", and in "xii" | Both refused ("already used") | As expected | Pass | `DocNumberTests.test_doc_no_is_unique_per_book_and_series` … ok |
| TC-12 | Records in use cannot be deleted (ON DELETE RESTRICT) | A client, service and appointment with a payment; raw `DELETE` on each | `sqlite3.IntegrityError`; rows kept | As expected | Pass | `ForeignKeyTests.test_records_in_use_cannot_be_deleted` … ok |
| TC-13 | Start-up in a fresh process (regression for section 6.4) | Run `main.main(temporary db)` in a new Python process; Exit is clicked automatically | Return code 0; "result 0" printed; 8 default services | As expected | Pass | `MainTests.test_starts_and_closes_in_a_fresh_process` … ok |
| TC-14 | The OR number shown is the OR number saved | (a) Question shows `OR-0002`; saved, success dialog and selected history row compared. (b) `OR-0001` shown, then another payment takes `OR-0001` before **Yes**. (c) As (b), then **No**. (d) Two connections both show `OR-0001` | (a) `OR-0002` everywhere. (b) Nothing saved; asked again with "OR-0001 was just used by another payment…", `OR-0002` and the refreshed balance ₱1,400.00; saved as `OR-0002`, shown and listed as `OR-0002`; no warning. (c) Nothing saved, no success message. (d) The second save raises `OrNumberChanged` (next `OR-0002`) and saves nothing | As expected | Pass | `TransactionPageTests.test_the_or_number_is_the_same_in_the_question_the_record_and_the_history`, `test_a_number_taken_before_saving_is_asked_about_again`, `test_declining_after_the_number_changed_saves_nothing`; `OrNumberTests.test_a_confirmed_number_taken_meanwhile_saves_nothing`; `LockedWriteTests.test_a_number_shown_in_one_window_and_taken_in_another_is_never_saved_twice` … ok. With the earlier behaviour (the confirmed number ignored) the two GUI tests (b) and (c) fail |
| TC-15 | Schema 1 → 2 upgrade | A schema-1 database with one record in each table; start; start again; a start whose upgrade is forced to fail | Version 2, `fee_basis` added, every record unchanged, old entry's `fee_basis` NULL; second start changes nothing; failed upgrade leaves version 1 with every record and the next start succeeds; `integrity_check` ok, no foreign-key problems | As expected | Pass | `UpgradeTests.test_upgrade_adds_the_column_and_keeps_every_record`, `test_the_upgrade_step_runs_only_once`, `test_a_failed_upgrade_keeps_every_record_and_can_be_retried`, `test_upgraded_database_passes_the_integrity_checks` … ok |
| TC-16 | Fee basis Regular or Retainer | Entries with Regular and Retainer; a blank and an unlisted basis; a Retainer entry saved from the window | Both bases saved; blank and unlisted refused; the window shows "₱… (Retainer)" | As expected | Pass | `IdentityAndFeeTests.test_fee_basis_regular_or_retainer`, `test_fee_basis_is_required_and_must_be_listed`; `NotarialRegisterTabTests.test_retainer_entry_is_saved_and_shown` … ok |
| TC-17 | Message windows readable in light and (simulated) dark mode | Control: an unstyled box under a dark-mode palette; then information, warning, error and question windows, with and without a parent window, under dark and light palettes; a blank message | Control text contrast below 1.5 (the reported problem); every Schedryn window draws its message in `TEXT_DARK` on a white background, with white buttons, and a text-to-background contrast of at least 7:1; a blank message replaced by a sentence | As expected | Pass | `DialogTests.test_the_dark_mode_used_here_reproduces_the_reported_problem`, `test_every_kind_of_dialog_is_readable_in_dark_mode`, `test_every_kind_of_dialog_is_readable_in_light_mode`, `test_a_dialog_is_never_blank` … ok (simulated; see 6.3 for the manual check) |
| TC-18 | Blank required fields are named | Book with each required field left blank in turn; record a payment with no amount, then no method | Each warning names the field and the cursor goes to it; nothing asked or saved | As expected | Pass | `AppointmentsTabTests.test_each_blank_required_field_is_named_and_focused`; `TransactionPageTests.test_blank_amount_and_method_are_named_before_asking` … ok |
| TC-19 | Legal matter list with Others | Choose Others and type a matter; choose a listed matter again; book with Others and the box empty | The box appears only with Others and its text becomes the legal matter; it hides again for a listed matter; the empty box is refused with "You chose Others for the legal matter. Please type the legal matter in the box under the list.", the cursor goes to the box and nothing is saved | As expected | Pass | `AppointmentsTabTests.test_others_shows_a_box_for_the_matter`, `test_others_needs_the_matter_typed` … ok |
| TC-20 | Calendar date pickers | Booking date set to a past day and to 2026-02-30; reschedule date picked from the calendar | Past day moved to today; impossible date ignored; reschedule saved with the picked date | As expected | Pass | `AppointmentsTabTests.test_past_and_impossible_dates_cannot_be_chosen`, `test_reschedule_date_is_chosen_from_a_calendar` … ok |

### 6.3 Real-window testing (separate from the automated tests)

The automated GUI tests use an offscreen Qt platform and recorded dialogs. To check the real, visible window, two additional runs were made.

**1. Scripted visible-window run (Stage 7).**

- A script started the program through `main.main()` on a temporary database, on the normal Windows display.
- It clicked buttons, table rows and tabs with the mouse (`QTest.mouseClick`) and typed text key by key.
- Drop-down choices were set by the script, and dialogs were answered by the script and recorded.
- It covered:
  - launch and navigation;
  - clients and services;
  - booking, conflicts and status changes;
  - payments;
  - notarial entries;
  - the Dashboard counts;
  - the minimum window size (1200×680), with **Record Payment** still in view;
  - absence of unexpected errors;
  - Exit, with the database connection closed afterwards.
- **Result: 50 of 50 checks passed.**

This run found the start-up crash described in section 6.4. Because the script sets drop-downs and answers dialogs itself, it does not replace a person using the mouse and keyboard.

**2. Screenshot session (this report).**

- The real `SchedrynApp` window was shown on the Windows display with a temporary database and fictional data.
- Typing and clicks were sent with `QTest`, and real `QMessageBox` dialogs were shown, captured and answered.
- All 9 expected dialogs appeared with the expected text, and no unexpected errors were raised.
- The 19 screenshots in this report and in the companion PDF come from this session.

**3. Checks for this revision (17 December 2026).**

- Real Windows-platform renders (not offscreen) of the Appointments tab with the legal matter list and calendar fields, the Notarial Register tab with Fee basis, the Transaction Management page with the read-only OR number line, a question dialog and the open calendar were inspected for layout. The computer was in Windows light mode.
- `run_schedryn.bat` was run on a scratch copy of the project: started from another folder, the program opened on the copy's database; with no `.venv`, the launcher printed the setup instructions and exited with code 1.
- **Not yet done: a check on a real Windows computer switched to dark mode.** The dark-mode fix is verified by the simulated dark-mode tests (TC-17), which reproduce the reported problem first. Windows' own dark mode could not be switched on for this revision, so a person should open Schedryn once with *Settings → Personalization → Colors → Choose your mode: Dark* and look at a warning, a question and the Exit question.

**Manual acceptance test: user-reported.** The student ran the application manually on an isolated acceptance-test database, using the safe-launch commands prepared in Stage 7, and **reported the manual acceptance test as successful**. This result is user-reported. It was not independently reproduced, and no separate log of it is attached. Only the automated results in 6.1–6.2 and the scripted runs above were reproduced for this report.

### 6.4 Debugging investigation 1: the QApplication lifetime start-up crash (Stage 7)

- **Symptom.** During the scripted visible-window run, the program died silently while building the window. The script process ended with exit code 127 and no Python traceback.
- **Why the unit tests did not catch it.** `test_gui_qt.py` creates and keeps its own `QApplication` at module level. When the tests called `main.main()`, an application object already existed and stayed alive.
- **Investigation.**
  - In the original `main.main()`, the line `make_application()` created the `QApplication` but did not keep the returned object in a variable.
  - When nothing in Python refers to a PyQt object, PyQt can free the underlying C++ object.
  - With the `QApplication` gone, creating the first widget (`SchedrynApp`) crashed the process inside Qt. That is why no Python exception or traceback appeared.
- **Fix.** Keep the application in a local variable for the whole of `main()`, with a comment explaining why:

  ```python
  try:
      # Kept in a variable on purpose: PyQt frees an application nobody
      # refers to, and no window can be made without one.
      application = make_application()
  except Exception as error:                 # e.g. no screen to show it on
      ...
  ```

- **Regression test.** `MainTests.test_starts_and_closes_in_a_fresh_process` runs `main.main()` in a **new Python process**, where no test `QApplication` exists. It replaces `ask_yes_no` so Exit is confirmed automatically, and replaces `run()` with a click on **Exit**. Its docstring reads: "In a new process (where this test run's application does not exist) main() must keep its own application alive while the window is built."
- **Retest.**
  - Before the fix, the regression test failed: the subprocess return code was 3221226505 (0xC0000409, a Windows abnormal termination).
  - After the fix, it passed.
  - The full suite was re-run (then 610 tests, all passing), and so was the scripted visible-window run (50/50).
  - The suite of 458 tests at the original report, and of 528 tests at the revision, includes this test, and it passes (TC-13).

### 6.5 Debugging investigation 2: the appointment search box lost the "None" choice

- **Symptom.** On the Notarial Register tab, typing in "Find appointment" narrowed the list, but the **None** choice (no linked appointment) disappeared from the top of the list and the chosen value changed.
- **Cause.**
  - `ChoiceFilter.apply(self, keep=None)` takes an optional `keep` argument: the choice to keep selected.
  - The `textChanged(str)` signal had been connected directly to `apply`.
  - Qt therefore passed the typed text as `keep`, and `apply` tried to keep a choice equal to whatever was typed.
- **Fix.** Connect through a lambda that drops the text: `self.entry.textChanged.connect(lambda text: self.apply())`.
- **Evidence.** `NotarialRegisterTabTests.test_find_appointment_narrows_the_list_and_keeps_none_first` types "ben" and checks four things:
  - the list is `["None", "<the Ben Reyes appointment>"]`;
  - the chosen value is still "None";
  - the hint says "1 of 2 appointments match";
  - typing "zzz" gives "No appointments match. Clear the search to see all 2."

  The test passes.
- **Related fix.** An appointment chosen on Transaction Management was dropped when the list was reloaded under a search that did not match it. The fix added the `keep` parameter to `ChoiceFilter.set_choices()` and `apply()`. It is covered by `test_chosen_appointment_survives_a_search_and_a_reload` and `test_paying_for_an_appointment_hidden_by_the_search_still_chooses_it`, both passing.

### 6.6 Verification of database safety

- **The office database was not touched.**
  - The SHA-256 hash of `data/schedryn.db` was `B0D178395EDE7396FA9F7056C02456D22EBE790CFA9E10D09E1744F057A40E9B` before the test run and the screenshot session, and unchanged afterwards.
  - The `data/` folder still contains only `.gitkeep` and `schedryn.db`; no error log was written there.
- **The screenshot script refuses to use the office database.** It asserts that its database path differs from `database.DEFAULT_DB_PATH`, and it redirects the error log to a temporary folder.
- **Revision (17 December 2026).** The office database is still at schema version 1 (the program upgrades it at its next start). Its SHA-256 hash was still `B0D178395EDE7396FA9F7056C02456D22EBE790CFA9E10D09E1744F057A40E9B` before and after the revision's test runs and migration check. The migration was checked only on **copies**, made with SQLite's backup function from a read-only connection:
  - a plain copy: upgraded to version 2 with the same row counts in all six tables (8 services, all other tables empty), `fee_basis` added, the two triggers kept, `integrity_check` = `ok`, no foreign-key problems; a second start changed nothing;
  - a copy with one notarial entry added before upgrading (the office database has none): the entry kept all its values and received `fee_basis` NULL;
  - a copy whose upgrade was forced to fail: still version 1 and identical to before, and the next normal start upgraded it.

---

## 7. Conclusion, Limitations, and References

### 7.1 Achieved objectives

| Objective | Status | Evidence |
|---|---|---|
| 1. Prevent scheduling errors | Achieved | TC-01, TC-02, TC-03; screenshots 9 and 10 |
| 2. Flag conflicts of interest | Achieved | TC-04; screenshots 11 and 12 |
| 3. Track legal fees accurately (centavos, balance, OR numbers) | Achieved | TC-05 to TC-08, TC-14; screenshots 6, 14, 15 and 16 (taken before automatic OR numbering) |
| 4. Permanent notarial register | Achieved | TC-10, TC-11, TC-15, TC-16; screenshots 5, 17, 18 and 19 |
| 5. Clear, safe PyQt6 interface | Achieved, with one manual check outstanding | Section 4; 211 GUI tests, including TC-17 to TC-20; 50/50 scripted real-window checks; user-reported manual acceptance. Dark mode is verified by simulation; a check on a real dark-mode Windows computer is still to be done (section 6.3) |

Schedryn is a working PyQt6 desktop application backed by a constrained SQLite database. It covers clients, services, appointments, payments and the notarial register, with every rule checked in the business layer and, where possible, again by the database itself.

### 7.2 Implemented capabilities

- **Create:** clients, services, appointments, payments and notarial entries.
- **Read:** lists with search and filters, appointment histories, payment summaries.
- **Update:** clients, services, service status, appointment status, rescheduling.
- **Locked transactions** with rollback for every write, including the choice of the next OR number.
- **Schema versioning** with an automatic, all-or-nothing upgrade of older databases (version 1 → 2).
- **Foreign keys enforced** on every connection.
- **Permanent notarial records** protected by database triggers.
- **Error logging** to `data/error_log.txt`.

### 7.3 Technical limitations and features not implemented

- **Login: not implemented.** There is no login screen and no user accounts. The `accounts` table exists in the schema but is unused.
- **Reports: not implemented.** There are no collections, unpaid-fees, client-summary or notarial-acts reports.
- **Receipt generation: not implemented.** Schedryn assigns and records each payment's OR number but does not print or save a receipt. The legacy `file_handler.save_receipt` is not used by the application.
- **Retainer entries still need a fee above zero.** The fee basis records whether the fee is Regular or charged to a retainer; a ₱0 retainer entry is refused by the `fee_centavos > 0` rule, which could be relaxed only by rebuilding the table.
- **Start time and the notarial entry date are typed.** Only the booking and reschedule dates use the calendar.
- **No deletion from the screens; no editing or voiding of payments; no editing of notarial entries.** All are deliberate design decisions (section 3.6).
- **The OOP is limited to the presentation layer.**
  - There are no domain-model classes (`Client`, `Appointment`, `Payment` and so on) and no abstract base classes.
  - The business layer is procedural: modules of functions that exchange dictionaries.
  - To add domain-level OOP, the work would be to:
    - introduce dataclasses for the records (e.g. `@dataclass class Appointment`);
    - move the managers' functions into repository or service classes that hold the connection;
    - use an `abc.ABC` base class for `Page` with an abstract `refresh()`, if subclasses must be forced to implement it.
- **Single user and single computer**; no backup or export; no weekend or holiday calendar.

**Future enhancements (not yet implemented):**

- login with salted password hashes using the `accounts` table;
- summary reports;
- printable acknowledgement receipts;
- database backup and restore;
- a holiday calendar.

### 7.4 References

1. Python Software Foundation. *sqlite3 — DB-API 2.0 interface for SQLite databases*. Python 3 documentation. https://docs.python.org/3/library/sqlite3.html
2. Python Software Foundation. *unittest — Unit testing framework*. Python 3 documentation. https://docs.python.org/3/library/unittest.html
3. Python Software Foundation. *contextlib — Utilities for with-statement contexts* (`@contextmanager`). https://docs.python.org/3/library/contextlib.html
4. Python Software Foundation. *Classes* (inheritance, private-name conventions). The Python Tutorial. https://docs.python.org/3/tutorial/classes.html
5. SQLite. *CREATE TABLE* (CHECK, UNIQUE and type affinity). https://www.sqlite.org/lang_createtable.html
6. SQLite. *SQLite Foreign Key Support* (`PRAGMA foreign_keys`, ON DELETE RESTRICT). https://www.sqlite.org/foreignkeys.html
7. SQLite. *CREATE TRIGGER* (`RAISE(ABORT, ...)`). https://www.sqlite.org/lang_createtrigger.html
8. SQLite. *BEGIN TRANSACTION* (DEFERRED, IMMEDIATE, EXCLUSIVE). https://www.sqlite.org/lang_transaction.html
9. SQLite. *Date And Time Functions*. https://www.sqlite.org/lang_datefunc.html
10. Riverbank Computing. *PyQt6 Reference Guide* (signals and slots, `sip`). https://www.riverbankcomputing.com/static/Docs/PyQt6/
11. The Qt Company. *Qt Widgets — C++ classes* (`QMainWindow`, `QTableWidget`, `QComboBox`, `QMessageBox`, `QScrollArea`, …). Qt 6 documentation. https://doc.qt.io/qt-6/qtwidgets-module.html
12. The Qt Company. *Signals & Slots*. Qt 6 documentation. https://doc.qt.io/qt-6/signalsandslots.html
13. The Qt Company. *Qt Test — QTest namespace* (used for the scripted real-window checks). https://doc.qt.io/qt-6/qtest.html
14. SQLite. *ALTER TABLE* (`ADD COLUMN`). https://www.sqlite.org/lang_altertable.html
15. SQLite. *Pragma statements* (`user_version`, `integrity_check`, `foreign_key_check`). https://www.sqlite.org/pragma.html
16. The Qt Company. *QStyleHints* (`colorScheme`, `setColorScheme`) and *QDateEdit* / *QCalendarWidget*. Qt 6 documentation. https://doc.qt.io/qt-6/qstylehints.html, https://doc.qt.io/qt-6/qdateedit.html, https://doc.qt.io/qt-6/qcalendarwidget.html
