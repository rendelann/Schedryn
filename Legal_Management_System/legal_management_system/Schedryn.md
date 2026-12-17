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

**The order of every action that saves or changes something** (adding, saving changes,
booking, rescheduling, a status change, a payment, a notarial entry):

```text
 1. Read the form
 2. Required fields and formats ───────────── a problem? warning naming the field ─► STOP
 3. Business rules and the status change ──── checked by the manager's check_…()
    (office hours, overlap, balance, Doc. No., function, which saves nothing;
    Completed/Cancelled are final, …)           a problem? warning ─► STOP
 4. The time it happens is taken from the computer's clock (where one is recorded)
 5. Ordinary additions (Add Client, Add Service, Book Appointment): NO question;
    go straight to 7. Everything else: ONE question that says what will happen,
    with buttons that name the action ("Save Changes" / "Keep Editing", "Cancel
    Appointment" / "Keep Appointment"); the safe answer is the default
 6. The safe answer ─► nothing is saved; the form keeps what was typed ─► STOP
 7. The manager checks everything again inside one locked transaction and saves
 8. A rule broken in the meantime, or a database problem ─► warning or error;
    nothing is saved; the form keeps what was typed; no success message
 9. Only now: one short success message ("Client added successfully."); the
    status bar names the record
10. The table is reloaded
```

Questions are kept for what is permanent, financial, a status change, a change to a saved
record, or throws typing away: a payment, a notarial entry, Save Changes, Confirm /
Complete / Cancel / Reschedule, Activate / Deactivate, discarding unsaved changes and
Exit. No question is asked for an ordinary addition, searching, filtering, choosing a
record or moving between pages.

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
 Check without saving (appointment_manager.check_booking): real date, not in the
 past, valid time, client exists, service active; end time = start time + service
 duration
   ▼
 ◇ Starts before 08:00 or ends after 17:00? ◇── Yes ─► refused ─► STOP (nothing asked)
   │ No
   ▼
 ◇ Overlaps a Pending or Confirmed appointment? ◇── Yes ─► "Time slot already taken" ─► STOP
   │ No   (back-to-back is allowed; cancelled and completed slots are free)
   ▼
 ◇ Conflict of interest? ◇── Yes ─► ONE warning question listing each match (the
   │ No                              adverse party has the name of a client, or this
   │                                 client was an adverse party before):
   │                                 [Book Anyway] / [Go Back]
   │                                    Go Back ─► STOP (nothing saved)
   │                                    Book Anyway ─► conflict check = "Acknowledged"
   ▼ conflict check = "Clear"                               │
   │ (no question: an ordinary booking is saved at once)    │
   ◄────────────────────────────────────────────────────────┘
   ▼
 Everything is checked again inside the locked transaction
   ▼
 Create reference APT-YYYYMMDD-NNNN (booking date, numbered from 0001 each day)
   ▼
 Save with status "Pending"; the service's fee and duration are copied in, and
 created_at = the moment it was booked (kept apart from the appointment's own date)
   ▼
 Show "Appointment booked successfully." (the status bar gives the reference); the
 form is cleared for the next booking and nothing is selected in the table ─► END
```

The manager checks for conflicts again when saving, so a conflict that appears between
the question and the save is still refused.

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
 Check without saving (transaction_manager.check_payment):
 ◇ Amount a valid peso amount above zero? ◇── No  ─► warning ─► STOP
 ◇ Appointment cancelled?                 ◇── Yes ─► warning ─► STOP
 ◇ Amount more than the balance?          ◇── Yes ─► warning ─► STOP
   ▼ (nothing has been asked yet)
 Confirm: the appointment's reference, the amount, the OR number this payment
          will get (assigned automatically) and
          "A saved payment cannot be edited or deleted."           ◄──────────┐
   ▼ Yes                                         (No ─► nothing saved ─► STOP)│
 Every rule is checked again in the locked transaction                         │
   ▼                                                                          │
 In the same locked transaction: work out the next OR number (OR-0001, …)     │
 ◇ Same number as the one just confirmed? ◇── No ─► nothing saved; ask again  │
   ▼ Yes                                     with the new number and balance ─┘
 Save the payment with that number; payment_date = the computer's local date
 and time at that moment (YYYY-MM-DD HH:MM:SS)
   ▼
 Recalculate total paid, balance and payment status; show "Payment recorded
 successfully." The status bar gives the OR number actually saved and the amount;
 the Payment History lists the payment with its date and time and OR number, and
 the Payment Summary shows the new balance. The payment form is cleared; the new
 payment is listed, not selected
   ▼
 END
```

## 1.5 Recording a Notarial Act

```text
 START
   ▼
 The first detail typed or chosen in an empty form (or Next Doc. No.) starts the
 entry: Entry date (YYYY-MM-DD) and Time (24-hour HH:MM) are taken ONCE from this
 computer's clock. They cannot be typed and do not change while the form is filled in
   ▼
 Enter Book No. (a Roman numeral in capitals: I, II, III …) and Series
 ─► [Next Doc. No.] suggests the next number (nothing saved); while that suggestion
    is not changed by hand it follows any change of Book No. or Series
   ▼
 Enter Page No., Doc. No., notarial act (Acknowledgment or Jurat), document title,
 principals' names and addresses, identity (personally known and/or evidence of
 identity), witnesses, fee basis (Regular or Retainer), notarial fee, place, linked
 appointment (optional), remarks
   ▼
 ◇ Book No. typed but not a valid Roman numeral in capitals? ◇── Yes ─► warning ─► STOP
 ◇ A required field blank? ◇── Yes ─► warning naming the field ─► STOP (nothing asked)
   ▼ No
 Check without saving (notarial_register_manager.check_entry):
 ◇ Doc. No. already used in this Book and Series?   ◇── Yes ─► warning ─► STOP
 ◇ Date in the future, or outside the Series year?  ◇── Yes ─► warning ─► STOP
 ◇ Not personally known and no evidence of identity? ◇── Yes ─► warning ─► STOP
 ◇ Act not Acknowledgment or Jurat?                 ◇── Yes ─► warning ─► STOP
 ◇ Linked appointment missing or cancelled?         ◇── Yes ─► warning ─► STOP
   ▼ all No (nothing has been asked yet)
 Confirm: the entry's citation (Doc. No., Page No., Book No., Series) and its
          entry date and time, then "Notarial register entries are permanent.
          Once saved, they cannot be edited or deleted."
          [Save Permanent Entry] / [Go Back]
   ▼ Save Permanent Entry
 Everything is checked again; save the entry with the date and time exactly as
 captured (permanent: the database refuses any change or deletion)
   ▼
 "Notarial register entry saved successfully."; the form is cleared for the next
 entry (Book No. and Series are kept); the next entry captures its own date and
 time; nothing is selected in the table
   ▼
 END
```

## 1.6 Managing Clients and Legal Services

```text
 New mode:  fill the form ─► [Add Client / Add Service] ─► checked ─► saved at once,
            no question (created_at = now) ─► "Client added successfully." / "Legal
            service added successfully." ─► the form is cleared and stays in New
            mode; nothing is selected. A refused detail: a warning, nothing saved,
            the form keeps what was typed
 Edit mode: ONE click on a row ─► the form shows it ("Edit Client" / "Edit Legal
            Service", with "Added on") ─► change something ─► [Save Changes]
            ─► checked ─► "Save Changes": "Are you sure you want to save the
            changes?" (nothing else: no name, changed fields or details)
            [Save Changes] / [Keep Editing] ─► saved ─► "Client updated
            successfully." / "Legal service updated successfully."; the record
            stays selected and open. Nothing changed ─► "No changes to save" (no
            question). created_at never changes.
                                │
                                └─ while editing: Add is greyed out (the open record
                                   cannot be added twice); [Cancel Edit] goes back to
                                   New mode
 Unsaved changes: Clear, Cancel Edit, clicking another record and Exit ask first,
 "Discard unsaved changes?" [Discard Changes] / [Keep Editing], but only when
 something was changed. Keep Editing leaves the form (and the selected row) as it was.
 Moving to another page or tab asks nothing: every form keeps what was typed.
 Legal service only: [Deactivate] (asks; warning) hides it from booking; [Activate]
 (asks) offers it again. A change that does not apply (already active) is refused
 before asking. Clients and services are never deleted.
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

Every change asks first, after the change has been checked, in a short question that
names only the appointment's reference: **Confirm** ([Confirm Appointment] / [Go Back];
"Confirming does not record a payment"), **Complete** ([Mark as Completed] / [Go Back]),
**Cancel** (a warning; [Cancel Appointment], shown in red, / [Keep Appointment]; the slot
is freed and the record is kept as Cancelled), and **Reschedule** (the old and new times,
"From …" and "To …"; [Reschedule] / [Go Back]). A change
that is not allowed, for example on a Completed or Cancelled appointment or cancelling a
paid one, is refused before any question. Success ("Appointment confirmed successfully.",
"… completed / cancelled / rescheduled successfully.") is shown only after the database has
changed.

After **Confirm**, if a balance is left, the success and the offer to pay are one
question: "Appointment confirmed successfully. Do you want to record a payment now?"
([Record Payment] / [Not Now]).
Choosing Record Payment opens Transaction Management with that appointment already
chosen; nothing is paid until the lawyer saves a payment there. If the fee is already
fully paid, no payment is offered.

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
│ created_at   │        │ duration_min (copies) │        │ payment_date     │
└──────────────┘        │ status                │        │ notes            │
                        │ legal_matter          │        └──────────────────┘
┌──────────────┐        │ adverse_party         │1      *┌──────────────────┐
│   clients    │1      *│ conflict_check        │────────│ notarial_register│
│──────────────│────────│ created_at            │(optional)────────────────│
│ client_id PK │        └──────────────────────┘          │ entry_id PK      │
│ name         │                                          │ book/page/doc no.│
│ client_type  │        ┌──────────────────────┐          │ series_year      │
│ contact      │        │ accounts (not used)  │          │ entry_date, time │
│ email        │        │──────────────────────│          │ act, title       │
│ address      │        │ account_id PK        │          │ principals       │
│ created_at   │        │ username, hash, salt │          │ identity, fee    │
└──────────────┘        └──────────────────────┘          │ fee_basis        │
                                                          │ appointment_id FK│
                                                          └──────────────────┘
```

The schema version is 3 (`PRAGMA user_version`). The `accounts` table is part of the
schema but no screen uses it; the program has no login, so no account or password times
are recorded.

**Schema versions and upgrades.** Version 1 was the first released schema. Version 2 adds
one column, `notarial_register.fee_basis` (`Regular` or `Retainer`). When the program
starts with a version 1 database, `init_db()` adds the column with `ALTER TABLE … ADD
COLUMN` and sets the version to 2, all in one transaction: every existing record is kept,
and if the upgrade fails nothing is changed. Entries saved before the upgrade keep an
empty fee basis (`NULL`) and show "Not recorded"; every new entry must have one. The
permanent-entry triggers are not affected (they stop row changes, not new columns).

Version 3 adds one column, `created_at`, to `clients`, `services` and `appointments`, in
the same way: one `ALTER TABLE … ADD COLUMN` per table and the new version number, all in
one transaction, run once. Every existing record is kept unchanged; its `created_at` is
empty (`NULL`) because the time it was added was never recorded, and the screens show
"Not recorded (saved before Schedryn kept this)". Nothing is made up and no record is
rewritten. A database at version 1 receives both upgrades in turn.

**Times recorded automatically** (never typed; the computer's local date and time):

| Record | Column | Format | When it is taken | Changed later? |
|---|---|---|---|---|
| Client | `created_at` | `YYYY-MM-DD HH:MM:SS` | when the client is saved | Never (editing keeps it) |
| Legal service | `created_at` | `YYYY-MM-DD HH:MM:SS` | when the service is saved (the starting services: when they are first added) | Never (editing, activating and deactivating keep it) |
| Appointment | `created_at` | `YYYY-MM-DD HH:MM:SS` | when the appointment is booked | Never (rescheduling and status changes keep it); it is separate from `appointment_date` |
| Payment | `payment_date` | `YYYY-MM-DD HH:MM:SS` | when the payment is saved | Never (payments cannot be changed) |
| Notarial entry | `entry_date`, `entry_time` | `YYYY-MM-DD`, `HH:MM` | once, when a new entry is started on screen; saved exactly as captured | Never (entries are permanent) |

The format is `database.TIMESTAMP_FORMAT`, the one payments already used, and
`database.timestamp()` makes it. A `CHECK` rule accepts only that format (or `NULL` for
older records). The time is taken only when the save happens: a refused or declined
action records nothing. No separate "status changed at" time is kept: the status itself
is stored, and nothing in the program reads such a time. The Dashboard and the search
filters use the stored dates (an appointment's own date, a payment's `payment_date`),
never the time a record was added.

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
| Notarial acts (new entries) | Acknowledgment · Jurat |
| Notarial acts the register table accepts | Acknowledgment · Jurat · Oath / Affirmation · Signature Witnessing · Copy Certification · Other |
| Notarial fee bases | Regular · Retainer |
| Appointment statuses | Pending · Confirmed · Completed · Cancelled |

The Notarial act list offers only **Acknowledgment** and **Jurat**
(`database.NOTARIAL_ACT_CHOICES`), and `notarial_register_manager` refuses any other act
for a new entry. The register table's own rule still accepts all six acts
(`database.NOTARIAL_ACTS`), unchanged, because entries are permanent: an entry saved by an
earlier version with Oath / Affirmation, Signature Witnessing, Copy Certification or Other
is kept and shown exactly as saved. No schema change was made and no record was rewritten.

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
| `CHECK` rules | Fees, durations and amounts above zero; only the allowed statuses, categories, types, methods and acts; `created_at` in `YYYY-MM-DD HH:MM:SS` or empty |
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
| Danger | White with red text and border | Cancel Appointment (and, in questions, Discard Changes, Cancel Appointment and Discard Changes and Exit) |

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
- **Duration** (legal services): a list of the usual durations (15, 30, 45, 60, 90 and
  120 minutes) and **Custom**, which shows a whole-number minutes box (a `QSpinBox`)
  under the list. Only whole numbers above zero are accepted. A service whose duration is
  not on the list (for example 75 minutes) is shown under Custom with its own number, so
  editing it never replaces the duration.
- Values the program fills in itself are shown as read-only text, not as a text box: the
  OR number, "Added on" / "Booked on", and the notarial **Entry date** and **Time**
  (grey, and they cannot be typed in or selected).
- **Edit mode** title ("Edit Client", "Edit Legal Service") and **New mode** title ("New
  Client", "New Legal Service") show which mode the form is in.
- "Find appointment" search boxes above the appointment lists narrow the list as you type
  ("1 of 4 appointments match") without choosing anything.
- Hints in small grey text under fields that need a format.
- Related short fields side by side (Book No. / Series, Page No. / Doc. No., Entry date / Time).

**Tabs (Appointment Management)** — Appointments · Clients · Legal Services · Notarial
Register. The open tab is white with navy text; the others are light grey with grey text.

## 3.7 Feedback and Messages

| Situation | How it is shown |
|---|---|
| Invalid input or broken rule | Warning window titled "Please check your input" with a plain explanation; shown before any question |
| Database problem | Error window titled "Database error"; nothing is saved |
| Adding a client or a legal service, booking an appointment (ordinary additions) | No question: saved as soon as every check passes |
| Saving changes, rescheduling, any status change, activating or deactivating a service, a payment, a notarial entry, exit | One confirmation question; its buttons name the action ("Save Changes" / "Keep Editing", "Save Permanent Entry" / "Go Back", "Cancel Appointment" / "Keep Appointment"); the safe answer is the default. The payment question keeps its Yes/No buttons and shows the OR number |
| Unsaved changes about to be lost (Clear, Cancel Edit, choosing another record, Exit) | Warning "Discard unsaved changes?" with [Discard Changes] (red) / [Keep Editing]; asked only when something was changed |
| Saving an edited record (Clients, Legal Services) | Always the same question, titled "Save Changes": "Are you sure you want to save the changes?" [Save Changes] / [Keep Editing]. No names, changed fields or details |
| Possible conflict of interest | One warning question listing each match (the reason is kept): [Book Anyway] / [Go Back] |
| Successful action | One short sentence in a window titled "Success", only after the database has saved it, never repeating the record's details: "Client added successfully.", "Client updated successfully.", "Legal service added / updated / activated / deactivated successfully.", "Appointment booked / confirmed / completed / cancelled / rescheduled successfully.", "Payment recorded successfully.", "Notarial register entry saved successfully." The status bar names the record (and a payment's OR number and amount); the tables show the rest |
| Saving with nothing changed | Information "No changes to save"; nothing is asked or saved |
| Searching, filtering, choosing a record, moving between pages | No dialog |

**Message style:** short, plain sentences that say what went wrong and how to fix it, for
example *"Client is required. Please select a client before booking the appointment."* or
*"Payment amount must be greater than zero."* A blank required field is reported before
any question is asked, and the cursor is put in that field. A message window is never
empty: if no detail is available it says so.

**One place for every dialog.** `gui_qt.py` has the dialog functions every screen uses:
`show_success()` (one short sentence after a save), `show_info()`, `show_warning()`, `show_error()`,
`ask_yes_no()`, `confirm()` (a question before an action, with the action's own button
words) and `ask_discard_changes()`. A destructive answer is marked
(`destructive=True`) and drawn in red.

**Message windows in Windows dark mode.** All information, warning, error and Yes/No
windows are built by one function, `make_message_box()`, which gives them their own light
style (white background with a gold line along the top, `TEXT_DARK` text, white buttons,
the default button in `ACCENT`, a destructive button in red).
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
- **Added on:** shown in Edit mode (the time the client was saved; "Not recorded" for
  clients saved before version 3).
- Add, edit, Cancel Edit and the unsaved-changes question as in section 1.6. After adding,
  the form is cleared and the new client is not selected. Clients are never deleted.

## 4.3 Legal Services (Appointment Management tab)

- **Form:** name\* (unique, letter case ignored), category\*, fee\* in pesos (e.g. `1500`
  or `1,500.50`), duration\* (15, 30, 45, 60, 90 or 120 minutes, or Custom with any whole
  number of minutes; section 3.6). In Edit mode, **Added on** is shown.
- **Table:** all services, active and inactive, with status, category, fee and duration.
- **Activate / Deactivate** under the table (each asks first); only active services can
  be booked.
- Add Service is greyed out while a service is open for editing; **Save Changes** saves it
  (after asking) and **Cancel Edit** goes back to New mode (asking first if something was
  changed).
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
  matter, adverse party, fee, total paid, balance, payment status, conflict check and
  **Booked on** (when it was booked; "Not recorded" for appointments booked before
  version 3).
- **Actions:** Reschedule (new date from the calendar and time, same rules as booking), Confirm, Complete,
  Cancel Appointment. Each is checked, then asked (section 1.7), then saved. Buttons that
  do not apply to the status are greyed out. When an appointment cannot be cancelled, a
  note under the buttons says why.
- After booking, the form is cleared and nothing is selected; **Clear** asks first only
  if something was typed.

## 4.5 Transaction Management

- **Payment Summary:** a "Find appointment" box and the appointment list (cancelled
  appointments are not listed), then the reference, client, service, appointment status,
  fee, total paid, balance and payment status.
- **Record Payment:** amount\*, payment method\*, notes (up to 500 characters). The **OR
  number** line is read only ("Assigned automatically when the payment is saved"): the
  program gives the next number (`OR-0001`, `OR-0002`, …) when the payment is saved. The
  confirmation question shows the number the payment will get, and the payment is saved
  only with that number; if another payment took it first, nothing is saved and the
  question is asked again with the new number. The status bar and the Payment History
  show the same number (the success message is only "Payment recorded successfully.").
  After a payment is saved, the whole payment form
  (amount, method and notes) is cleared and the new payment is listed but not selected.
  **Clear** asks first only if something was typed.
  Record Payment is greyed out once the appointment is fully paid ("Fully paid: there is
  no balance left to pay.").
- Partial payments are allowed; a payment may not be more than the balance (refused before
  the question). Payments are dated with the computer's local date and time at the moment
  they are saved (shown in the Payment History) and cannot be edited, reversed or
  deleted.
- **Payment History:** date and time, OR number, amount, appointment, client, method and
  notes. **Search** by OR number, client or reference; **filter** by payment date; tick
  "Only the chosen appointment" to see one appointment's payments.

## 4.6 Notarial Register (Appointment Management tab)

- **Form:** Book No.\* (a text box; a Roman numeral in capital letters, e.g. `I`, `II`,
  `XII`; hint "Use Roman numerals (e.g., I, II, III)."), Series\* (the year), Page No.\*
  and Doc. No.\* (whole numbers above zero), **Entry date** (`YYYY-MM-DD`) and **Time**
  (24-hour `HH:MM`), filled in automatically and read only, notarial act\*
  (**Acknowledgment** or **Jurat**), document
  title\*, principal names\* and addresses\*, "Personally known to me", evidence of identity
  (required if not personally known), witnesses, fee basis\* (**Regular**: paid by the
  principal for this act; **Retainer**: charged to the client's retainer agreement),
  notarial fee\* (above zero for both), place\*, linked appointment (optional; cancelled
  ones are not listed), remarks (optional).
- **Book No.** is checked as a whole Roman numeral (I to MMMCMXCIX): digits (`12`), small
  letters (`xii`), blanks and invalid numerals (`IIII`, `IC`, `IL`, `VX`) are refused
  with a message that says what to type. Books saved earlier in another form (for example
  `12`) are still listed and shown exactly as saved.
- **Entry date and Time** are taken from this computer's clock once, when a new entry is
  started (the first detail typed or chosen in an empty form, or Next Doc. No.). They do
  not change while the form is filled in, are shown in the confirmation, and are saved
  exactly as captured. Clear (after asking, if something was typed) or a successful save
  starts a new entry, which captures its own time; declining the question or a refused
  save keeps the captured time.
- Entries saved by an earlier version with Oath / Affirmation, Signature Witnessing, Copy
  Certification or Other are still listed and shown in the details exactly as saved; only
  new entries are limited to the two acts.
- The confirmation shows only the entry's citation and its entry date and time with the
  permanent-entry warning; the success message is only "Notarial register entry saved
  successfully."; the details panel shows the fee with its basis, for example
  "₱300.00 (Retainer)". Entries saved before version 2 show the fee basis as "Not
  recorded".
- **Next Doc. No.** suggests the next unused number for the Book and Series (numbered
  separately for each Book No. and Series); any other unused number may be typed instead.
  While the suggestion is not changed by hand, it is worked out again whenever Book No. or
  Series changes; a number typed by hand is never replaced.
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
- Expected result at this revision: `Ran 663 tests`, `OK` (no failures, errors or skips).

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
7. Press **Book Appointment**. Expected: no question; "Appointment booked successfully.";
   the status bar gives the reference (`APT-…`); the form is cleared and no row is
   selected. Click the new row: its details show "Booked on" with the current date and
   time.
8. Book the same date and time again. Expected: "Time slot already taken …", no success
   message, and the form keeps what you typed.

**Record a payment**
1. Sidebar → **Transaction Management** → choose the appointment.
2. The **OR number** line reads "Assigned automatically when the payment is saved" and
   cannot be typed in.
3. Enter amount `0` and press **Record Payment**. Expected: "Payment amount must be
   greater than zero."
4. Enter a valid amount, choose a method, press **Record Payment**. The question shows
   the appointment's reference, the amount and "OR number: OR-0001 (assigned
   automatically)" for the first payment (not the client, method or balance). Choose
   **Yes**.
   Expected: "Payment recorded successfully."; the status bar and **Payment History**
   show the same OR number (with the date and time in the history); the summary shows the
   new balance; the payment form is empty again.

**Notarial entry date, time, Book No. and act**
1. **Appointment Management** → **Notarial Register** tab. Expected: Entry date and Time
   are empty, grey and cannot be typed in; the **Notarial act** list shows only
   **Acknowledgment** and **Jurat**.
2. Type `XII` in Book No. Expected: Entry date and Time now show this computer's date
   (`YYYY-MM-DD`) and time (`HH:MM`). Wait a minute and fill other fields: they do not
   change.
3. Type the Series and press **Next Doc. No.**, then change Book No. to `XIII`. Expected:
   the Doc. No. changes to the next number for Book XIII.
4. Change Book No. to `12` and press **Save Entry**. Expected: "Book No. must be written
   in Roman numerals, not digits …"; nothing is asked or saved. Put `XII` back.
5. Fill the rest and press **Save Entry**. Expected: the question shows the entry date and
   time captured in step 2, with **Save Permanent Entry** and **Go Back**. Save. Expected:
   the table and details show exactly that date and time; the form is cleared (Book No.
   and Series kept) and the next entry captures its own time.

**Notarial entry with a retainer**
1. **Appointment Management** → **Notarial Register** tab; fill the entry.
2. Fee basis: choose **Retainer**; the hint reads "Charged to the client's retainer
   agreement". Enter the notarial fee and press **Save Entry**; choose **Save Permanent
   Entry**. Expected: "Notarial register entry saved successfully."; click the entry: its
   details show the fee and Fee basis Retainer.

**Unsaved changes**
1. **Clients** tab: click a client once. Expected: the form shows it in Edit mode with
   **Save Changes** and **Cancel Edit**.
2. Change the address and click another client. Expected: "Discard unsaved changes?" with
   **Discard Changes** (red) and **Keep Editing**. Keep Editing leaves your change and the
   first client selected.
3. Press **Save Changes**. Expected: "Save Changes" — "Are you sure you want to save the
   changes?" with **Save Changes** and **Keep Editing** and nothing else. Keep Editing
   saves nothing. Press it again and choose Save Changes; after saving, "Client updated successfully." and
   the client stays selected.
4. Press **Clear** on an empty form, then add a new client. Expected: no question;
   "Client added successfully."; the form is empty again.
5. Type in any form and press **Exit**. Expected: a question naming the form with
   **Discard Changes and Exit** and **Keep Editing**.

**Dark mode**
1. Windows Settings → Personalization → Colors → **Choose your mode: Dark**.
2. Start Schedryn and trigger a warning (step 3 of booking) and a Yes/No question (Exit).
   Expected: dark text on a white window, readable buttons.
