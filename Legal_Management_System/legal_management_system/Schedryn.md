# Schedryn — Project Overview, System Flow, Architecture and Design System

**System:** Schedryn — Law Office Appointment and Legal Fee Management System
**Platform:** Python desktop application (PyQt6, SQLite)

---

## Overview

Schedryn is a desktop program for a single-lawyer law office. It keeps the office's
clients, legal services, appointments, legal fee payments and notarial register in one
SQLite database, and shows them in one PyQt6 window.

| Item | What is used |
|---|---|
| Language | Python 3 (developed and tested with Python 3.14, 64-bit, on Windows 11) |
| Window (GUI) | PyQt6 6.12.1 (Qt 6.12) — the only third-party package |
| Database | SQLite, through Python's built-in `sqlite3` module: `data/schedryn.db` |
| Tests | Python's built-in `unittest` (11 test files) |

What the program does:

- **Dashboard:** today's appointments and the number of Pending and Confirmed appointments.
- **Clients:** add, edit and search clients; see each client's appointment history.
- **Legal Services:** add and edit services with their fee and duration; activate and deactivate them.
- **Appointments:** book, search, confirm, complete, cancel and reschedule, with office-hours, overlap and conflict-of-interest checks.
- **Transaction Management:** record legal fee payments against an appointment, see its balance and payment status, and search the payment history.
- **Notarial Register:** record permanent notarial entries and link them to appointments.

Not part of the program: there is no login or user accounts screen, no reports, no
printed or saved receipts, and no editing or deleting of payments or notarial entries.

---

## Contents

1. [System Flow](#1-system-flow)
2. [Architectural Structure](#2-architectural-structure)
3. [Design System](#3-design-system)
4. [The Application, Section by Section](#4-the-application-section-by-section)
5. [Installing, Launching and Testing](#5-installing-launching-and-testing)

---

# 1. System Flow

## 1.1 Overall Flow

```text
            ┌─────────────────────┐
            │   python main.py    │
            └──────────┬──────────┘
                       ▼
          ┌──────────────────────────┐
          │ Create the Qt application │  (one QApplication, one event loop)
          └────────────┬─────────────┘
                       ▼
          ┌──────────────────────────┐
          │ Prepare the database      │  create the tables, indexes and
          │ (database.init_db)        │  triggers if they do not exist yet
          └────────────┬─────────────┘
                       ▼
          ┌──────────────────────────┐
          │ Open ONE connection;      │  the 8 starting legal services are
          │ add starting services     │  added only to an empty services table
          └────────────┬─────────────┘
                       ▼
             ◇ Database ready? ◇── No ──► [Error message; details in
                       │ Yes                data/error_log.txt] ──► END
                       ▼
          ┌──────────────────────────┐
          │ Build the window          │── fails ──► [Error message] ──► END
          │ (gui_qt.SchedrynApp)      │
          └────────────┬─────────────┘
                       ▼
               ┌────────────────┐
               │   DASHBOARD    │◄─────────────────────────────┐
               └───────┬────────┘                              │
                       ▼  (sidebar menu)                       │
          ┌────────────┴─────────────┬─────────────────────┐   │
          ▼                          ▼                     ▼   │
   APPOINTMENT MANAGEMENT     TRANSACTION MANAGEMENT      EXIT  │
   • Appointments             • Payment summary           ◇ Yes/No ◇
   • Clients                  • Record payment              │ Yes
   • Legal Services           • Payment history             ▼
   • Notarial Register                                 window closes,
          │                          │                 connection closed
          └──────────────────────────┴─────────────────────────┘
                     every page can return to the Dashboard
```

## 1.2 How One Action Travels Through the System

Every button follows the same path. The window never touches the database directly.

```text
 USER types and clicks
        │
        ▼
 gui_qt.py ────────── reads the form fields; calls SchedrynApp.run_action()
        │
        ▼
 Manager module ───── e.g. appointment_manager.create_appointment()
        │   ├── validators.py ─── checks the input (date, time, money…)
        │   ├── business rules ── office hours, overlap, conflict of interest, balance…
        │   └── database.py ───── write_transaction() (BEGIN IMMEDIATE … COMMIT)
        │
        ▼
 SQLite database ──── saves inside one locked transaction
        │
        ▼
 Result goes back up:
   success → the page reloads its table and the status bar says what was done
   rule broken (ValueError) → warning "Please check your input"; nothing is saved
   database problem (sqlite3.Error) → error "Database error"; nothing is saved;
                                      details written to data/error_log.txt
```

## 1.3 Booking an Appointment

```text
 START
   ▼
 Choose CLIENT and LEGAL SERVICE (only active services are listed)
   ▼
 Choose LEGAL MATTER from the list, or choose "Others" and type it (required);
 enter ADVERSE PARTY (optional)
   ▼
 Pick the DATE from the calendar (shown as YYYY-MM-DD; days before today cannot be
 chosen) and enter START TIME (24-hour HH:MM)
   ▼
 [Book Appointment]
   ▼
 ◇ A required field blank? ◇── Yes ─► warning naming the field; the cursor goes there ─► STOP
   ▼ No
 ◇ Conflict of interest? ◇── Yes ─► Warning listing each match:
   │ No                              the adverse party has the name of a client, or
   │                                 this client was an adverse party before
   │                                 ◇ Book anyway? ◇── No ─► STOP (nothing saved)
   │                                        │ Yes
   │                                        ▼
   │                              conflict check = "Acknowledged"
   ▼ conflict check = "Clear"               │
   ◄────────────────────────────────────────┘
   ▼
 Validate: real date, not in the past, valid time, client exists, service active
   ▼
 End time = start time + service duration
   ▼
 ◇ Starts before 08:00 or ends after 17:00? ◇── Yes ─► refused ─► STOP
   │ No
   ▼
 ◇ Overlaps a Pending or Confirmed appointment? ◇── Yes ─► "Time slot already taken" ─► STOP
   │ No   (back-to-back is allowed; cancelled and completed slots are free)
   ▼
 Create reference APT-YYYYMMDD-NNNN (booking date, numbered from 0001 each day)
   ▼
 Save with status "Pending"; the service's fee and duration are copied in
   ▼
 Show "Appointment booked" with the reference, client, service, legal matter,
 date, time, fee and status; the new appointment is selected in the table ─► END
```

The manager checks for conflicts again when saving, so a conflict that appears between
the warning and the save is still refused.

## 1.4 Recording a Legal Fee Payment

```text
 START
   ▼
 Choose an APPOINTMENT (cancelled ones are not listed) ─► the summary shows
   ▼    reference, client, service, appointment status, fee, total paid,
   ▼    balance and payment status
 ◇ Fully paid? ◇── Yes ─► Record Payment is greyed out ─► END
   ▼ No
 Enter AMOUNT, choose METHOD (Cash, Check, Bank Transfer, E-Wallet),
 optional notes. The OR number is not typed: the form shows "Assigned
 automatically when the payment is saved".
   ▼
 ◇ Amount or method blank?                ◇── Yes ─► warning naming the field ─► STOP
 ◇ Amount a valid peso amount above zero? ◇── No  ─► warning ─► STOP
   ▼ Yes
 Confirm: amount, method, the OR number this payment will get (assigned
          automatically), balance before the payment,
          "A saved payment cannot be edited or deleted."           ◄──────────┐
   ▼ Yes                                         (No ─► nothing saved ─► STOP)│
 ◇ Appointment cancelled?                 ◇── Yes ─► warning ─► STOP          │
 ◇ Amount more than the balance?          ◇── Yes ─► warning ─► STOP          │
   ▼                                                                          │
 In the same locked transaction: work out the next OR number (OR-0001, …)     │
 ◇ Same number as the one just confirmed? ◇── No ─► nothing saved; ask again  │
   ▼ Yes                                     with the new number and balance ─┘
 Save the payment with that number, dated now
   ▼
 Recalculate total paid, balance and payment status; show "Payment recorded"
 with the OR number actually saved, the amount, method and new balance
   ▼
 END
```

## 1.5 Recording a Notarial Act

```text
 START
   ▼
 Enter Book No. and Series ─► [Next Doc. No.] suggests the next number (nothing saved)
   ▼
 Enter Page No., Doc. No., date, time, notarial act, document title, principals'
 names and addresses, identity (personally known and/or evidence of identity),
 witnesses, fee basis (Regular or Retainer), notarial fee, place, linked appointment
 (optional), remarks
   ▼
 ◇ A required field blank? ◇── Yes ─► warning naming the field ─► STOP (nothing asked)
   ▼ No
 Confirm: "Notarial register entries are permanent. Once saved, they cannot be
          edited or deleted. Do you want to continue?"
   ▼ Yes
 ◇ Doc. No. already used in this Book and Series?   ◇── Yes ─► warning ─► STOP
 ◇ Date in the future, or outside the Series year?  ◇── Yes ─► warning ─► STOP
 ◇ Not personally known and no evidence of identity? ◇── Yes ─► warning ─► STOP
 ◇ Act is "Other" and no remarks?                    ◇── Yes ─► warning ─► STOP
 ◇ Linked appointment missing or cancelled?         ◇── Yes ─► warning ─► STOP
   ▼ all No
 Save the entry (permanent: the database refuses any change or deletion)
   ▼
 Form cleared for the next entry; Book No. and Series are kept
   ▼
 END
```

## 1.6 Managing Clients and Legal Services

```text
 New record:  fill the form ─► [Add] ─► saved ─► the saved record stays open for editing
 Edit record: click its row ─► form shows it ─► [Save Changes] ─► saved
                                │
                                └─ while editing: Add is greyed out (the open record
                                   cannot be added twice); [Cancel Edit] empties the
                                   form and discards unsaved changes
 Legal service only: [Deactivate] hides it from booking; [Activate] offers it again.
 Clients and services are never deleted.
```

## 1.7 Status Lifecycles

**Appointment status** (changed by the lawyer):

```text
              ┌──────────── Cancel ────────────┐
              │                                ▼
  [Pending] ──┴── Confirm ──► [Confirmed] ──┬──► [Cancelled]   (slot freed)
                                            │
                                            └── Complete ──► [Completed]

  Completed and Cancelled are final: no further changes.
  Only Pending and Confirmed appointments block a time slot and can be rescheduled.
  An appointment with a recorded payment, or linked to a notarial register entry,
  cannot be cancelled.
```

After **Confirm**, the program offers to record a payment. Choosing Yes opens Transaction
Management with that appointment already chosen; nothing is paid until the lawyer saves
a payment there. If the fee is already fully paid, no payment is offered.

**Payment status** (calculated automatically, never typed or stored):

| Total paid | Payment status |
|---|---|
| ₱0.00 | Unpaid |
| More than ₱0, less than the fee | Partially Paid |
| Equal to the fee | Paid |

Appointment status and payment status are separate: an appointment can be *Confirmed*
and *Unpaid* at the same time.

---

# 2. Architectural Structure

## 2.1 Layered Architecture

```text
┌─────────────────────────────────────────────────────────────────┐
│                  START-UP — main.py                              │
│  QApplication · open_database() · error messages · clean exit     │
└───────────────────────────────┬─────────────────────────────────┘
┌───────────────────────────────▼─────────────────────────────────┐
│                PRESENTATION LAYER — gui_qt.py (PyQt6)            │
│  SchedrynApp (sidebar, header, status bar, day check)             │
│  Pages: Dashboard · Appointment Management · Transaction Mgmt     │
└───────────────────────────────┬─────────────────────────────────┘
                                │ calls manager functions; never runs SQL
┌───────────────────────────────▼─────────────────────────────────┐
│                     BUSINESS LOGIC LAYER                         │
│  ┌── SUBSYSTEM 1: APPOINTMENT MGMT ──┐ ┌─ SUBSYSTEM 2: TRANSACTION ─┐│
│  │ client_manager.py                 │ │ transaction_manager.py     ││
│  │ service_manager.py                │ └────────────────────────────┘│
│  │ appointment_manager.py            │                               │
│  │ notarial_register_manager.py      │                               │
│  └───────────────────────────────────┘                               │
└───────────────────────────────┬─────────────────────────────────┘
                                │ every input is checked first
┌───────────────────────────────▼─────────────────────────────────┐
│                VALIDATION LAYER — validators.py                  │
└───────────────────────────────┬─────────────────────────────────┘
┌───────────────────────────────▼─────────────────────────────────┐
│               DATA ACCESS LAYER — database.py                    │
│  connections (foreign keys ON) · schema · write_transaction()     │
└───────────────────────────────┬─────────────────────────────────┘
┌───────────────────────────────▼─────────────────────────────────┐
│                SQLITE DATABASE — data/schedryn.db                │
└─────────────────────────────────────────────────────────────────┘
      Error log: data/error_log.txt (written by file_handler.log_error)
```

## 2.2 Modules and Responsibilities

| Part | Module | Responsibility |
|---|---|---|
| Start-up | `main.py` | Creates the QApplication, prepares and opens the database, builds and runs the window, reports start-up failures, always closes the connection |
| Presentation | `gui_qt.py` | The PyQt6 window: every page, form, table, dialog and the navigation; no SQL and no business rules |
| Data access | `database.py` | Connections, the schema (tables, indexes, triggers), schema version, `write_transaction()`, the lists of allowed values, the starting services |
| Validation | `validators.py` | Shared input checks, including peso amounts converted to whole centavos |
| Subsystem 1 | `client_manager.py` | Client records: list and search, view, add, update |
| Subsystem 1 | `service_manager.py` | Legal services: list, add, update, activate, deactivate |
| Subsystem 1 | `appointment_manager.py` | Booking, office hours, overlaps, conflict of interest, rescheduling, status changes, cancellation rules |
| Subsystem 1 | `notarial_register_manager.py` | Permanent notarial entries, Doc. No. suggestion, search |
| Subsystem 2 | `transaction_manager.py` | Payments, balances, payment status, payment history and search |
| Support | `file_handler.py` | `log_error()`: writes errors and their tracebacks to `data/error_log.txt` |
| Tests | `tests/` (11 files) | Automated `unittest` tests; each uses a temporary database |

**Earlier console version.** `appointment_system.py`, `transaction_system.py`,
`services.py`, the JSON/CSV/receipt functions in `file_handler.py`, and a few console-only
checks in `validators.py` (for example `validate_menu_number`) come from the program's
first, console-menu version. The desktop program does not use them; they are kept, with
their tests (`test_appointments.py`, `test_transactions.py`, `test_file_handler.py`), and
can be retired separately.

## 2.3 Dependency Rules

```text
 main.py ──► database.py, file_handler.py, gui_qt.py
 gui_qt.py ──► client_manager, service_manager, appointment_manager,
               transaction_manager, notarial_register_manager,
               database (allowed-value lists only), validators (amount preview only),
               file_handler (error log)
 managers ──► validators.py, database.py (and other managers they build on)
 validators.py ──► (no project imports)
 database.py   ──► (no project imports)
```

1. `gui_qt.py` may call any manager; managers never import `gui_qt.py` or PyQt6.
2. Only the managers and `database.py` contain SQL.
3. `database.py` and `validators.py` depend on nothing else in the project.
4. The window repeats no business rule: buttons that cannot apply are greyed out only as
   a hint, and the manager still decides when saving.
5. Every manager function takes the open connection as its first argument and returns
   plain dictionaries.

## 2.4 Database Design

```text
┌──────────────┐        ┌──────────────────────┐        ┌──────────────────┐
│   services   │1      *│     appointments     │1      *│   transactions   │
│──────────────│────────│──────────────────────│────────│──────────────────│
│ service_id PK│        │ appointment_id PK     │        │ transaction_id PK│
│ name (unique)│        │ appointment_reference │        │ appointment_id FK│
│ category     │        │ client_id FK          │        │ amount_centavos  │
│ price_centavos│       │ service_id FK         │        │ receipt_number   │
│ duration_min │        │ date, start, end      │        │   (unique)       │
│ status       │        │ fee_centavos,         │        │ payment_method   │
└──────────────┘        │ duration_min (copies) │        │ payment_date     │
                        │ status                │        │ notes            │
┌──────────────┐        │ legal_matter          │        └──────────────────┘
│   clients    │1      *│ adverse_party         │1      *┌──────────────────┐
│──────────────│────────│ conflict_check        │────────│ notarial_register│
│ client_id PK │        └──────────────────────┘ (optional)──────────────────│
│ name         │                                          │ entry_id PK      │
│ client_type  │        ┌──────────────────────┐          │ book/page/doc no.│
│ contact      │        │ accounts (not used)  │          │ series_year      │
│ email        │        │──────────────────────│          │ act, title       │
│ address      │        │ account_id PK        │          │ principals       │
└──────────────┘        │ username, hash, salt │          │ identity, fee    │
                        └──────────────────────┘          │ fee_basis        │
                                                          │ appointment_id FK│
                                                          └──────────────────┘
```

The schema version is 2 (`PRAGMA user_version`). The `accounts` table is part of the
schema but no screen uses it; the program has no login.

**Schema versions and upgrades.** Version 1 was the first released schema. Version 2 adds
one column, `notarial_register.fee_basis` (`Regular` or `Retainer`). When the program
starts with a version 1 database, `init_db()` adds the column with `ALTER TABLE … ADD
COLUMN` and sets the version to 2, all in one transaction: every existing record is kept,
and if the upgrade fails nothing is changed. Entries saved before the upgrade keep an
empty fee basis (`NULL`) and show "Not recorded"; every new entry must have one. The
permanent-entry triggers are not affected (they stop row changes, not new columns).

**OR numbers.** `receipt_number` is filled by `transaction_manager.next_or_number()` inside
the same `BEGIN IMMEDIATE` transaction that saves the payment: `OR-` followed by the next
number, at least four digits (`OR-0001`, `OR-0002`, … `OR-10000`). Numbers typed by hand
in older databases in the same `OR-<digits>` form are counted, so the sequence continues
after them; other old numbers are kept as they are. The `UNIQUE` rule still refuses a
repeated number.

**The number shown is the number saved.** The payment question shows
`next_or_number()`, and the window passes that number to `record_payment()` as
`confirmed_or_number`. Inside the locked transaction the manager works the number out
again; if another payment (for example from a second copy of Schedryn) took it in the
meantime, it raises `OrNumberChanged` (a `ValueError`) and saves nothing, and the window
asks again with the new number. The confirmed number is only compared: the caller cannot
choose a number.

**Allowed values** (one list each in `database.py`, used by both the `CHECK` rules and the
drop-down lists):

| List | Values |
|---|---|
| Client types | Individual · Business / Organization |
| Service categories | Consultation · Notarial Service · Document Preparation · Document Review · Legal Representation |
| Payment methods | Cash · Check · Bank Transfer · E-Wallet |
| Notarial acts | Acknowledgment · Jurat · Oath / Affirmation · Signature Witnessing · Copy Certification · Other |
| Notarial fee bases | Regular · Retainer |
| Appointment statuses | Pending · Confirmed · Completed · Cancelled |

**Starting legal services** (added only when the services table is empty): Legal
Consultation (₱1,500, 60 min), Notarization of a Document (₱300, 15 min), Affidavit
Preparation (₱1,000, 30 min), Special Power of Attorney (₱1,500, 30 min), Contract Review
(₱3,000, 60 min), Contract Drafting (₱5,000, 120 min), Deed of Sale Preparation (₱3,500,
90 min), Court Appearance (₱8,000, 120 min). Changes the lawyer makes are kept on every
later start.

**Safeguards in the database:**

| Safeguard | Purpose |
|---|---|
| Foreign keys (switched on for every connection) with `ON DELETE RESTRICT` | A client, service or appointment in use cannot be deleted |
| `CHECK` rules | Fees, durations and amounts above zero; only the allowed statuses, categories, types, methods and acts |
| `UNIQUE` | Service names (ignoring letter case), appointment references, OR numbers, Doc. No. per Book and Series |
| Triggers `stop_notarial_update` / `stop_notarial_delete` | Notarial entries are permanent |
| Copies of fee and duration in each appointment | Changing a service never changes past appointments |
| Money in whole centavos | No decimal rounding errors (₱1,500.50 is stored as 150050) |
| `BEGIN IMMEDIATE` transactions | The check and the save happen together; two saves cannot slip in at once |

## 2.5 Error Handling, Start-up and Shutdown

| Error type | Raised by | What the user sees | Saved? |
|---|---|---|---|
| `ValueError` (invalid input or broken rule) | validators, managers | Warning "Please check your input" with a plain message; the form keeps what was typed | No |
| `sqlite3.Error` (database problem) | database, managers | Error "Database error" with the details; the traceback is written to `data/error_log.txt` | No (rolled back) |
| Unexpected error in a button or timer | any code run by the window | Error "Unexpected error"; the traceback is written to the error log; the window keeps running | — |
| Database cannot be opened or prepared at start | `main.py` | Error message, then the program stops | — |
| Window cannot be built at start | `main.py` | "Schedryn could not build its window… Your records were not changed." | — |

Every error-log entry starts with the date and time, the error and what the program was
doing (for example `(while opening the database)`), followed by the full traceback. If the
log itself cannot be written, the message says so instead of failing silently.

**Start-up** (`main.main()`): create or reuse the one QApplication → `init_db()` → open one
connection → add the starting services if the table is empty → build `SchedrynApp` →
show it maximised and run the event loop.

**Shutdown:** the Exit button and the window's own close button both ask "Do you want to
exit Schedryn?". Choosing No keeps the window open. Choosing Yes stops the day timer and
closes the window; `main.py` then closes the database connection in a `finally` block, so
it is closed however the window ends.

**A new day while the window is open:** a timer checks the date just after midnight (and
at least every five minutes). On a new day it updates the header date, reloads the
Dashboard if it is open, and says so in the status bar. Between checks it reads only the
clock, not the database.

## 2.6 Folder Structure

```text
Schedryn/                                   project root
├── requirements.txt                        PyQt6==6.12.1
├── run_schedryn.bat                        double-click launcher (uses .venv)
├── .venv/                                  virtual environment (not in Git)
└── Legal_Management_System/legal_management_system/
    ├── main.py                             start here
    ├── gui_qt.py                           presentation layer (PyQt6)
    ├── database.py                         data access layer
    ├── validators.py                       validation layer
    ├── client_manager.py                   Subsystem 1
    ├── service_manager.py                  Subsystem 1
    ├── appointment_manager.py              Subsystem 1
    ├── notarial_register_manager.py        Subsystem 1
    ├── transaction_manager.py              Subsystem 2
    ├── file_handler.py                     error log (plus console-version functions)
    ├── appointment_system.py               console version (not used by the window)
    ├── transaction_system.py               console version (not used by the window)
    ├── services.py                         console version (not used by the window)
    ├── Schedryn.md                         this document
    ├── data/
    │   ├── schedryn.db                     the database (created on first run; not in Git)
    │   └── error_log.txt                   created only when an error is logged
    └── tests/                              automated tests (11 files)
```

---

# 3. Design System

## 3.1 Design Principles

1. **Professional and calm:** a navy-and-gold palette suited to a law office.
2. **Clear status at a glance:** colour-coded statuses, always shown with the status word.
3. **Prevent mistakes before they happen:** hints under fields, Yes/No confirmations for
   permanent actions, greyed-out buttons for actions that do not apply, plain-language messages.
4. **Fits a laptop:** every screen works at the minimum window size of 1200 × 680.
5. **Consistent:** the same colours, fonts, buttons and tables on every page (one Qt style
   sheet in `gui_qt.style_sheet()`).

## 3.2 Colour Palette

| Token | Hex | Used for |
|---|---|---|
| `NAVY` | `#14213D` | Sidebar, table headings, logo calendar, form titles |
| `NAVY_LIGHT` | `#22335C` | Open page in the sidebar |
| `NAVY_HOVER` | `#1B2A4B` | Sidebar item under the mouse |
| `GOLD` | `#C9A227` | Logo details and tagline, open-page marker |
| `ACCENT` | `#1F4E9C` | Primary buttons, selected text box border |
| `ACCENT_DARK` | `#173B77` | Primary button under the mouse or pressed |
| `ACCENT_DISABLED` | `#9DB2D6` | Primary button that cannot be used yet |
| `DANGER` | `#C0392B` | "Cancel Appointment" button, "Unpaid" text |
| `DANGER_LIGHT` | `#FDECEA` | Danger button under the mouse |
| `WHITE` | `#FFFFFF` | Header, cards, panels, tables, text boxes |
| `BACKGROUND` | `#F3F4F8` | Page background |
| `TAB_GREY` | `#E6E8EF` | Tabs that are not open |
| `BORDER` | `#D9DDE7` | Card, panel and table borders |
| `TEXT_DARK` | `#1A202C` | Main text |
| `TEXT_MUTED` | `#6B7280` | Captions, hints, dates, status bar |
| `EXIT_TEXT` | `#F5A3A3` | "Exit" in the sidebar |

## 3.3 Status Colours

| Status | Text colour | Hex |
|---|---|---|
| Pending | Amber | `#B7791F` |
| Confirmed | Blue | `#1F4E9C` |
| Completed | Green | `#2F855A` |
| Cancelled | Grey | `#9CA3AF` |
| Service Active / Inactive | Green / Grey | `#2F855A` / `#9CA3AF` |
| Payment Unpaid / Partially Paid / Paid | Red / Amber / Green | `#C0392B` / `#B7791F` / `#2F855A` |

The status word is always shown in its own column or line, so the meaning does not
depend on colour alone.

## 3.4 Typography

**Typeface:** Segoe UI on Windows (the system interface font elsewhere). The SCHEDRYN
wordmark uses the first available serif font of Georgia, Palatino Linotype, Book Antiqua,
Cambria and Times New Roman.

| Role | Size (pt) | Weight | Example |
|---|---:|---|---|
| Card value | 20 | Bold | "3" on a Dashboard card |
| Page title | 16 | Bold | "Dashboard" in the header |
| Wordmark | 14 | Bold (serif) | "SCHEDRYN" in the sidebar |
| Section heading | 11 | Bold | "Today's Schedule", "Payment History" |
| Form title | 10 | Bold | "New Appointment" |
| Body, buttons, menu | 10 | Regular | Form labels, sidebar items |
| Table heading | 9 | Bold | "Legal Matter" |
| Small text | 9 | Regular | Header date, status bar, value captions |
| Card caption | 8 | Bold | "TODAY'S APPOINTMENTS" |
| Hint | 8 | Regular | "Click the calendar to choose; YYYY-MM-DD" |
| Tagline | 7 | Bold | "LAW OFFICE" under the wordmark |

## 3.5 Layout and Spacing

```text
┌────────────┬──────────────────────────────────────────────────────┐
│            │ HEADER  Page title                         Date      │
│  SIDEBAR   ├──────────────────────────────────────────────────────┤
│  230 px    │                                                      │
│            │  CONTENT                                             │
│  Logo      │  Form panel (left)   │   Search bar + table (right)  │
│  Menu      │                      │   details panel               │
│            │                                                      │
│  Exit      ├──────────────────────────────────────────────────────┤
│            │ STATUS BAR  last action message                      │
└────────────┴──────────────────────────────────────────────────────┘
```

| Item | Value |
|---|---|
| Starting window | 1360 × 780, then shown maximised |
| Minimum window | 1200 × 680 (never more than the screen can show) |
| Sidebar width | 230 px, full height |
| Header padding | 24 px left/right, 12 px top/bottom |
| Page padding | 12 px |
| Table row height | 26 px |
| Space between cards | 10 px |

Sizes are in Qt's device-independent pixels, so Qt enlarges them on high-resolution
(125 %, 150 %) screens. **Page pattern:** management screens put the **form on the left**
and the **search bar and table on the right**. Long forms (Notarial Register, the payment
column) scroll while their buttons stay pinned below them.

## 3.6 Components

**Sidebar**
- Navy background with the logo: a navy calendar with gold binding tabs and gold scales of
  justice, the SCHEDRYN wordmark in white and "LAW OFFICE" in gold (drawn with QPainter).
- Menu: Dashboard, Appointment Management, Transaction Management.
- The **open page** has a lighter navy background and a **4 px gold marker** on its left edge;
  items change shade under the mouse.
- "Exit" in light red at the bottom.

**Header** — white bar: page title on the left, today's date (e.g. "Wednesday, 2 December
2026") on the right, a thin border below.

**Summary cards (Dashboard)** — white card, 1 px border, a 5 px coloured stripe on the left,
uppercase caption and a large coloured number. Three cards: Today's Appointments (navy),
Pending (amber), Confirmed (blue).

**Tables** — navy heading row with white bold text; striped rows (white / `#F7F8FB`); the
selected row light blue (`#D6E2F7`); row text coloured by status; whole rows are selected,
one at a time; a grey note in the middle when the table is empty (for example "No clients
yet. Add one with the form.").

**Buttons**

| Type | Look | Used for |
|---|---|---|
| Primary | Blue fill, white bold text | Add Client, Add Service, Book Appointment, Confirm, Record Payment, Save Entry |
| Secondary | White with grey border | Save Changes, Clear / Cancel Edit, Search, Show All, Complete, Reschedule, Next Doc. No., Activate, Deactivate |
| Danger | White with red text and border | Cancel Appointment |

**Forms**
- Label on the left, field on the right; required fields marked with `*`.
- Text boxes: white, grey border, **blue border when selected**.
- Drop-down lists for choices (client, service, client type, category, method, notarial act,
  fee basis, appointment); only listed values can be chosen, and the mouse wheel never
  changes a choice by accident.
- **List with "Others"** (legal matter): choosing "Others" shows a text box under the list
  for a value that is not listed; the box is hidden otherwise, and is required while
  "Others" is chosen.
- **Date fields** (booking date, reschedule date) show the date as `YYYY-MM-DD` with a
  calendar icon; clicking it opens a month calendar with a navy title bar. Days before
  today are greyed out and cannot be chosen.
- Values the program fills in itself (the OR number) are shown as read-only text, not as a
  text box.
- "Find appointment" search boxes above the appointment lists narrow the list as you type
  ("1 of 4 appointments match") without choosing anything.
- Hints in small grey text under fields that need a format.
- Related short fields side by side (Book No. / Series, Page No. / Doc. No., Entry date / Time).

**Tabs (Appointment Management)** — Appointments · Clients · Legal Services · Notarial
Register. The open tab is white with navy text; the others are light grey with grey text.

## 3.7 Feedback and Messages

| Situation | How it is shown |
|---|---|
| Invalid input or broken rule | Warning window titled "Please check your input" with a plain explanation |
| Database problem | Error window titled "Database error"; nothing is saved |
| Permanent or important action (complete, cancel, payment, notarial entry, exit) | Yes/No confirmation; No is the default |
| Possible conflict of interest | Warning listing each match; the lawyer chooses whether to continue |
| Successful action | Message in the status bar, and an information window after booking, recording a payment, saving a notarial entry or confirming a fully paid appointment |

**Message style:** short, plain sentences that say what went wrong and how to fix it, for
example *"Client is required. Please select a client before booking the appointment."* or
*"Payment amount must be greater than zero."* A blank required field is reported before
any question is asked, and the cursor is put in that field. A message window is never
empty: if no detail is available it says so.

**Message windows in Windows dark mode.** All information, warning, error and Yes/No
windows are built by one function, `make_message_box()`, which gives them their own light
style (white background, `TEXT_DARK` text, white buttons, the default button in `ACCENT`).
At start-up `apply_light_theme()` also asks Qt for the light colour scheme and sets a
light palette, so the text stays readable whether Windows is in light or dark mode.

## 3.8 Accessibility Notes

- Status colours are always paired with the status word.
- Dark text on light backgrounds and white text on navy keep good contrast.
- **Enter** runs the searches; in a "Find appointment" box it moves to the list.
- Drop-down lists can be changed with the arrow keys.
- Required fields are marked, and every warning names the field to fix.

---

# 4. The Application, Section by Section

## 4.1 Dashboard

- **Cards:** Today's Appointments (today's appointments, not counting cancelled ones),
  Pending and Confirmed (on any date).
- **Today's Schedule:** time, reference, client, legal service, legal matter and status of
  today's appointments that are not cancelled; "No appointments today." when there are none.
- Reloaded every time the page is opened, and on a new day (section 2.5).

## 4.2 Clients (Appointment Management tab)

- **Form:** name\*, client type\*, contact\*, e-mail, address.
- **Contact numbers:** mobile `09XX XXX XXXX` or `+63 9XX XXX XXXX`; Metro Manila
  landline `(02) 8XXX XXXX`; provincial landline `(0AA) XXX XXXX`. Spaces, dashes and
  brackets are ignored, and the number is saved in digits only.
- Names may contain letters, digits, spaces and `. , - ' & ( ) /` (up to 100 characters).
  Two clients may share a name or number; the booking list then adds the client ID.
- **Search** by part of the name; **Show All** lists everyone.
- **Appointment History:** click a client to see their appointments (date, time, reference,
  status, service, legal matter).
- Add, edit and Cancel Edit as in section 1.6. Clients are never deleted.

## 4.3 Legal Services (Appointment Management tab)

- **Form:** name\* (unique, letter case ignored), category\*, fee\* in pesos (e.g. `1500`
  or `1,500.50`), duration\* in whole minutes.
- **Table:** all services, active and inactive, with status, category, fee and duration.
- **Activate / Deactivate** under the table; only active services can be booked.
- Add Service is greyed out while a service is open for editing; **Save Changes** saves it
  and **Cancel Edit** discards the changes.
- Changing a fee or duration never changes appointments already booked. Services are never
  deleted, and the lawyer's changes are kept on every later start.

## 4.4 Appointments (Appointment Management tab)

- **Booking form ("New Appointment"):** client\*, legal service\* (the hint shows its fee
  and duration), legal matter\* (chosen from a list of common matters, or "Others" with the
  matter typed in; up to 500 characters), adverse party (up to 200 characters; checked for
  conflicts of interest), date\* (calendar picker, `YYYY-MM-DD`), start time\* (24-hour
  `HH:MM`). The button is **Book Appointment**.
- **Legal matter list:** Annulment / Family Law Matter · Collection of Sum of Money ·
  Contract Drafting or Review · Criminal Complaint · Estate Settlement / Inheritance ·
  Labor / Employment Concern · Land Title / Property Concern · Lease or Rental Concern ·
  Preparation of Affidavit · Sale of Property (Deed of Sale) · Special Power of Attorney ·
  Others. The matter is still saved as text, so older appointments with any wording are
  shown unchanged.
- **Rules:** office hours 08:00–17:00 and the whole appointment must fit; no past dates or
  past times today; no overlap with another Pending or Confirmed appointment; conflict of
  interest asked about first (section 1.3).
- **Table:** reference, status, date, time, client, service, legal matter, fee and payment
  status; **search** by client name or reference, **filter** by date.
- **Details panel** for the selected appointment: client, service, date and time, legal
  matter, adverse party, fee, total paid, balance, payment status and conflict check.
- **Actions:** Reschedule (new date from the calendar and time, same rules as booking), Confirm, Complete,
  Cancel Appointment. Buttons that do not apply to the status are greyed out. When an
  appointment cannot be cancelled, a note under the buttons says why.

## 4.5 Transaction Management

- **Payment Summary:** a "Find appointment" box and the appointment list (cancelled
  appointments are not listed), then the reference, client, service, appointment status,
  fee, total paid, balance and payment status.
- **Record Payment:** amount\*, payment method\*, notes (up to 500 characters). The **OR
  number** line is read only ("Assigned automatically when the payment is saved"): the
  program gives the next number (`OR-0001`, `OR-0002`, …) when the payment is saved. The
  confirmation question shows the number the payment will get, and the payment is saved
  only with that number; if another payment took it first, nothing is saved and the
  question is asked again with the new number. The success message and the Payment
  History show the same number. The method stays chosen for the next payment.
  Record Payment is greyed out once the appointment is fully paid ("Fully paid: there is
  no balance left to pay.").
- Partial payments are allowed; a payment may not be more than the balance. Payments are
  dated when they are saved and cannot be edited or deleted.
- **Payment History:** date and time, OR number, amount, appointment, client, method and
  notes. **Search** by OR number, client or reference; **filter** by payment date; tick
  "Only the chosen appointment" to see one appointment's payments.

## 4.6 Notarial Register (Appointment Management tab)

- **Form:** Book No.\* (text, e.g. `12` or `XII`), Series\* (the year), Page No.\* and
  Doc. No.\* (whole numbers above zero), entry date\* and time\*, notarial act\*, document
  title\*, principal names\* and addresses\*, "Personally known to me", evidence of identity
  (required if not personally known), witnesses, fee basis\* (**Regular**: paid by the
  principal for this act; **Retainer**: charged to the client's retainer agreement),
  notarial fee\* (above zero for both), place\*, linked appointment (optional; cancelled
  ones are not listed), remarks (required for "Other").
- The confirmation and the success message show the fee with its basis, for example
  "₱300.00 (Retainer)". Entries saved before version 2 show the fee basis as "Not
  recorded".
- **Next Doc. No.** suggests the next unused number for the Book and Series; any other
  unused number may be typed instead.
- **Table:** date, time, Doc. No., Book No., Series, act, document title, principals, fee and
  linked appointment; **search** principal names or document title; **filter** by Book No.
  and Series.
- **Details:** the selected entry in full, read only, marked "Permanent entry: it cannot be
  edited or deleted."
- There is no edit or delete button, and the database itself refuses changes.

---

# 5. Installing, Launching and Testing

All commands are for Windows PowerShell and are run from the **project root** (the
`Schedryn` folder that contains `requirements.txt`).

## 5.1 Install the Dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The only third-party package is PyQt6 (`PyQt6==6.12.1`). SQLite and `unittest` come with
Python.

## 5.2 Launch the Application

**With the virtual environment activated** (the documented command):

```powershell
.\.venv\Scripts\Activate.ps1
python .\Legal_Management_System\legal_management_system\main.py
```

If PowerShell refuses to run `Activate.ps1` ("running scripts is disabled"), allow it for
this window only with `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`, or use
one of the two forms below, which need no activation.

**Without activating** (calls the environment's Python directly):

```powershell
.\.venv\Scripts\python.exe .\Legal_Management_System\legal_management_system\main.py
```

**With the launcher** (from PowerShell, or double-click `run_schedryn.bat` in File
Explorer):

```powershell
.\run_schedryn.bat
```

The launcher finds `.venv` and `main.py` from its own folder, so it works from any current
folder. It only starts the program; it never runs the tests. If `.venv` is missing it says
how to create it (section 5.1) and waits for a key instead of closing at once. If PyQt6 is
not installed in the Python being used, `main.py` stops with a message that gives the
install command instead of a traceback.

The program uses `Legal_Management_System/legal_management_system/data/schedryn.db`
(found from the program's own folder, whatever folder the terminal is in). The first run
creates it with the starting legal services.

**Trying the program on a separate database.** `main.main()` accepts another database
path. This leaves the real database and its error log untouched:

```powershell
$testDir = Join-Path $env:TEMP "schedryn_acceptance"
New-Item -ItemType Directory -Force $testDir | Out-Null
$env:SCHEDRYN_TEST_DB  = Join-Path $testDir "acceptance_01.db"
$env:SCHEDRYN_TEST_LOG = Join-Path $testDir "error_log.txt"
$env:PYTHONPATH = ".\Legal_Management_System\legal_management_system"
.\.venv\Scripts\python.exe -c "import os, file_handler, main; file_handler.ERROR_LOG_FILE = os.environ['SCHEDRYN_TEST_LOG']; raise SystemExit(main.main(os.environ['SCHEDRYN_TEST_DB']))"
```

## 5.3 Run the Test Suite

```powershell
$env:PYTHONPATH = ".\Legal_Management_System\legal_management_system"
.\.venv\Scripts\python.exe -m unittest discover -s .\Legal_Management_System\legal_management_system\tests -v
```

- Every test uses its own temporary database and error log, never `data/schedryn.db`.
- The window tests (`test_gui_qt.py`) run Qt on its "offscreen" platform, so no window
  appears, and every dialog is answered by the test. They do not replace trying the
  program with a real mouse and keyboard.
- One start-up test runs `main.main()` in a separate Python process to check that the
  program starts and closes on its own.
- The dialog tests draw every kind of message window under a simulated Windows dark-mode
  palette and measure the text colour against the background. This is a simulation: a
  check on a real Windows computer switched to dark mode is the manual step in 5.4.
- Expected result at this revision: `Ran 528 tests`, `OK` (no failures, errors or skips).

## 5.4 Manual Test Steps

Use a separate database (section 5.2) so test records do not mix with real ones. The
labels below are the ones on screen.

**Book an appointment**
1. Sidebar → **Appointment Management** → **Clients** tab: add a client if there is none.
2. **Appointments** tab → **New Appointment** form.
3. Press **Book Appointment** with the form empty. Expected: "Client is required. Please
   select a client before booking the appointment." and the cursor in the Client list.
4. Choose the client and a legal service.
5. Legal matter: choose **Others**. A text box appears under the list. Press **Book
   Appointment** with it empty. Expected: a message asking you to type the legal matter.
   Type a matter (or choose a listed one: the box disappears).
6. Date: click the calendar icon and choose a day. Days before today are grey and cannot
   be chosen. Start time: type e.g. `09:30`.
7. Press **Book Appointment**. Expected: "Appointment booked" listing the reference
   (`APT-…`), client, service, legal matter, date, time, fee and status Pending; the new
   row is selected in the table.

**Record a payment**
1. Sidebar → **Transaction Management** → choose the appointment.
2. The **OR number** line reads "Assigned automatically when the payment is saved" and
   cannot be typed in.
3. Enter amount `0` and press **Record Payment**. Expected: "Payment amount must be
   greater than zero."
4. Enter a valid amount, choose a method, press **Record Payment**. The question shows
   "OR number: OR-0001 (assigned automatically)" for the first payment. Choose **Yes**.
   Expected: "Payment recorded successfully for APT-…" with the same OR number, the
   amount, method and new balance; the same OR number in **Payment History**.

**Notarial entry with a retainer**
1. **Appointment Management** → **Notarial Register** tab; fill the entry.
2. Fee basis: choose **Retainer**; the hint reads "Charged to the client's retainer
   agreement". Enter the notarial fee and press **Save Entry** → **Yes**. Expected: the
   entry is saved and the message shows the fee with "(Retainer)".

**Dark mode**
1. Windows Settings → Personalization → Colors → **Choose your mode: Dark**.
2. Start Schedryn and trigger a warning (step 3 of booking) and a Yes/No question (Exit).
   Expected: dark text on a white window, readable buttons.
