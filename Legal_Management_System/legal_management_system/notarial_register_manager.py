"""
notarial_register_manager.py - The permanent notarial register.

Every function takes an open database connection (from database.connect())
as its first argument. Entries are returned as plain dictionaries with the
column names of the notarial_register table plus appointment_reference (the
linked appointment's reference, or None). personally_known is returned as
True/False and blank optional values as None.

Entries are PERMANENT: this module can only add, read and list them, and the
database triggers stop_notarial_update / stop_notarial_delete refuse any
change or deletion. A correction can only be explained in a new entry's
remarks. Asking the user to confirm before saving is the GUI's job.

Invalid input, a Doc. No. already used in the same Book and Series, a missing
entry, or a missing or cancelled linked appointment raises ValueError with a
message for the user. Other database problems (sqlite3.Error) are passed on.

Rules (Schedryn.md section 1.5 plus the approved decisions):
- Book No. of a new entry is a valid Roman numeral in capital letters (I, II,
  III, IV, ... up to MMMCMXCIX): digits ("1"), small letters ("iv") and
  invalid combinations ("IIII", "IC", "IL", "VX") are refused. The column is
  text, and entries saved earlier with another Book No. (for example "12")
  are kept and listed exactly as saved. Series is the year; Page No. and
  Doc. No. are whole numbers above zero. A Doc. No. may be used once per
  Book and Series (Book compared ignoring capitals). suggest_next_doc_no()
  only suggests a number; any unused positive Doc. No. is accepted.
- Entry date and time: the screen fills them in automatically with the
  computer's local date and time when a new entry is started (they cannot be
  typed there) and passes them here; this module checks them like any date.
- The entry date may not be in the future and must fall within the Series
  year; an entry dated today may not have a time later than now.
- Identity: the principal is personally known, or competent evidence of
  identity is given (it may also be given when personally known).
- Notarial act: a new entry records one of database.NOTARIAL_ACT_CHOICES
  (Acknowledgment or Jurat). Entries saved by earlier versions with another
  act (Oath / Affirmation, Signature Witnessing, Copy Certification, Other)
  are kept and read back exactly as saved; the database still accepts those
  acts, so their records stay valid.
- Fee basis: Regular (paid for this act) or Retainer (charged to the client's
  retainer agreement), from database.NOTARIAL_FEE_BASES. The fee amount is
  required and above zero either way. Entries saved before the basis was
  recorded (schema 1) have fee_basis None.
- A linked appointment must exist and must not be Cancelled.

check_entry() makes every check of create_entry() without saving, so the
screen can name a problem before asking the lawyer to make the entry
permanent; create_entry() checks everything again inside its locked write.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime

import appointment_manager
import database
import validators

BOOK_NO_MAX_LENGTH = 20
DOCUMENT_TITLE_MAX_LENGTH = 200
PRINCIPAL_NAMES_MAX_LENGTH = 500
PRINCIPAL_ADDRESSES_MAX_LENGTH = 500
COMPETENT_EVIDENCE_MAX_LENGTH = 300
WITNESSES_MAX_LENGTH = 300
PLACE_MAX_LENGTH = 200
REMARKS_MAX_LENGTH = 500

# The range the database accepts for a Series year.
SERIES_FIRST_YEAR = 1900
SERIES_LAST_YEAR = 9999

# English digits only.
_DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIME_PATTERN = re.compile(r"([01]?[0-9]|2[0-3]):([0-5][0-9])")
_WHOLE_NUMBER_PATTERN = re.compile(r"[0-9]+")
# A Roman numeral from 1 to 3999 in standard form (thousands, hundreds, tens,
# units), in capital letters. It also matches "", which is refused separately.
_ROMAN_NUMERAL_PATTERN = re.compile(
    r"M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})")
BOOK_NO_HINT = "Use Roman numerals (e.g., I, II, III)."

_SELECT_ENTRIES = (
    "SELECT n.entry_id, n.book_no, n.page_no, n.doc_no, n.series_year, "
    "n.entry_date, n.entry_time, n.notarial_act, n.document_title, "
    "n.principal_names, n.principal_addresses, n.personally_known, "
    "n.competent_evidence, n.witnesses, n.fee_centavos, n.fee_basis, n.place, "
    "n.appointment_id, n.remarks, a.appointment_reference "
    "FROM notarial_register AS n "
    "LEFT JOIN appointments AS a ON a.appointment_id = n.appointment_id")


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def get_entry(connection: sqlite3.Connection, entry_id: int) -> dict:
    """Return one entry. Raises ValueError if there is no such entry."""
    row = connection.execute(_SELECT_ENTRIES + " WHERE n.entry_id = ?",
                             (entry_id,)).fetchone()
    if row is None:
        raise ValueError("No notarial register entry found with ID " + str(entry_id) + ".")
    return _entry_from_row(row)


def list_entries(connection: sqlite3.Connection, search_text: str = "",
                 book_no: str = "", series_year_text: str = "") -> list[dict]:
    """
    Return entries sorted by entry date and time.
    - search_text: part of the principal names or document title (case ignored)
    - book_no: only that Book (case ignored); blank means every Book
    - series_year_text: only that Series; blank means every Series
    """
    conditions = []
    parameters: list = []
    book_no = book_no.strip()
    if book_no != "":
        conditions.append("n.book_no = ?")          # column is COLLATE NOCASE
        parameters.append(book_no)
    if series_year_text.strip() != "":
        conditions.append("n.series_year = ?")
        parameters.append(_check_series_year(series_year_text))

    sql = _SELECT_ENTRIES
    if conditions:
        sql = sql + " WHERE " + " AND ".join(conditions)
    sql = sql + " ORDER BY n.entry_date, n.entry_time, n.entry_id"
    entries = [_entry_from_row(row) for row in connection.execute(sql, parameters)]

    # Matched in Python so that letter case is ignored for every alphabet
    # (SQL LIKE only does so for English letters) and % and _ are ordinary.
    search_text = search_text.strip().casefold()
    if search_text == "":
        return entries
    return [entry for entry in entries
            if search_text in entry["principal_names"].casefold()
            or search_text in entry["document_title"].casefold()]


def suggest_next_doc_no(connection: sqlite3.Connection, book_no: str,
                        series_year_text: str) -> int:
    """
    Suggest the next Doc. No. for a Book and Series: the highest one used so
    far plus one, or 1 for a new Book or Series. Only a suggestion; the save
    itself checks that the number is unused.
    """
    book_no = check_book_no(book_no)
    series_year = _check_series_year(series_year_text)
    highest = connection.execute(
        "SELECT max(doc_no) FROM notarial_register WHERE book_no = ? AND series_year = ?",
        (book_no, series_year)).fetchone()[0]
    return 1 if highest is None else highest + 1


# ---------------------------------------------------------------------------
# Saving (permanent)
# ---------------------------------------------------------------------------

def create_entry(connection: sqlite3.Connection, *, book_no: str, series_year_text: str,
                 page_no_text: str, doc_no_text: str, entry_date_text: str,
                 entry_time_text: str, notarial_act: str, document_title: str,
                 principal_names: str, principal_addresses: str,
                 personally_known: bool, competent_evidence: str = "",
                 witnesses: str = "", fee_text: str, fee_basis: str = "Regular",
                 place: str, appointment_id: int | None = None, remarks: str = "",
                 now: datetime | None = None) -> dict:
    """
    Check every detail and save a permanent register entry. Returns it.
    All arguments after the connection must be given by name.
    fee_basis is one of database.NOTARIAL_FEE_BASES (the screen always passes
    the lawyer's choice; "Regular" is only the default for other callers).
    'now' is the current date and time (for tests); the entry date and time
    may not be later than it.
    """
    entry = _clean_entry(
        book_no=book_no, series_year_text=series_year_text, page_no_text=page_no_text,
        doc_no_text=doc_no_text, entry_date_text=entry_date_text,
        entry_time_text=entry_time_text, notarial_act=notarial_act,
        document_title=document_title, principal_names=principal_names,
        principal_addresses=principal_addresses, personally_known=personally_known,
        competent_evidence=competent_evidence, witnesses=witnesses, fee_text=fee_text,
        fee_basis=fee_basis, place=place, appointment_id=appointment_id,
        remarks=remarks, now=now)

    # --- recheck and save inside one locked write ---------------------------
    with database.write_transaction(connection):
        entry = _check_entry_in_database(connection, entry)
        cursor = _insert(connection, tuple(entry[key] for key in _INSERT_COLUMNS))
    return get_entry(connection, cursor.lastrowid)


def check_entry(connection: sqlite3.Connection, *, book_no: str, series_year_text: str,
                page_no_text: str, doc_no_text: str, entry_date_text: str,
                entry_time_text: str, notarial_act: str, document_title: str,
                principal_names: str, principal_addresses: str,
                personally_known: bool, competent_evidence: str = "",
                witnesses: str = "", fee_text: str, fee_basis: str = "Regular",
                place: str, appointment_id: int | None = None, remarks: str = "",
                now: datetime | None = None) -> dict:
    """
    Check an entry exactly as create_entry() would, without saving it.
    Returns the cleaned values (the table's column names, personally_known as
    True/False, plus appointment_reference); raises ValueError otherwise.
    """
    entry = _clean_entry(
        book_no=book_no, series_year_text=series_year_text, page_no_text=page_no_text,
        doc_no_text=doc_no_text, entry_date_text=entry_date_text,
        entry_time_text=entry_time_text, notarial_act=notarial_act,
        document_title=document_title, principal_names=principal_names,
        principal_addresses=principal_addresses, personally_known=personally_known,
        competent_evidence=competent_evidence, witnesses=witnesses, fee_text=fee_text,
        fee_basis=fee_basis, place=place, appointment_id=appointment_id,
        remarks=remarks, now=now)
    entry = _check_entry_in_database(connection, entry)
    entry["personally_known"] = bool(entry["personally_known"])
    return entry


def check_book_no(book_no: str) -> str:
    """
    The Book No. of a new entry: a valid Roman numeral in capital letters
    (I, II, III, IV, ...), returned without surrounding spaces. Raises
    ValueError for a blank value, digits, small letters or an invalid
    numeral such as IIII, IC, IL or VX.
    """
    text = book_no.strip()
    if text == "":
        raise ValueError("Book No. is required. " + BOOK_NO_HINT)
    if any(character.isdigit() for character in text):
        raise ValueError("Book No. must be written in Roman numerals, not digits "
                         "(for example I, II, III instead of 1, 2, 3).")
    if len(text) > BOOK_NO_MAX_LENGTH or _ROMAN_NUMERAL_PATTERN.fullmatch(text) is None:
        if _ROMAN_NUMERAL_PATTERN.fullmatch(text.upper()) is not None:
            raise ValueError("Book No. must be written in capital letters (for example "
                             + text.upper() + ", not " + text + ").")
        raise ValueError("Book No. \"" + text + "\" is not a valid Roman numeral. "
                         "Please use a Roman numeral in capital letters, for example "
                         "I, II, III, IV or IX.")
    return text


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

# The columns create_entry() fills, in the order _insert() expects them.
_INSERT_COLUMNS = (
    "book_no", "page_no", "doc_no", "series_year", "entry_date", "entry_time",
    "notarial_act", "document_title", "principal_names", "principal_addresses",
    "personally_known", "competent_evidence", "witnesses", "fee_centavos",
    "fee_basis", "place", "appointment_id", "remarks")


def _clean_entry(*, book_no: str, series_year_text: str, page_no_text: str,
                 doc_no_text: str, entry_date_text: str, entry_time_text: str,
                 notarial_act: str, document_title: str, principal_names: str,
                 principal_addresses: str, personally_known: bool,
                 competent_evidence: str, witnesses: str, fee_text: str,
                 fee_basis: str, place: str, appointment_id: int | None,
                 remarks: str, now: datetime | None) -> dict:
    """Check everything that does not need the database; return the values
    to save by column name (personally_known as 1 or 0)."""
    if now is None:
        now = datetime.now()

    book_no = check_book_no(book_no)
    series_year = _check_series_year(series_year_text)
    page_no = _check_whole_number(page_no_text, "Page No.")
    doc_no = _check_whole_number(doc_no_text, "Doc. No.")
    entry_date = _check_entry_date(entry_date_text, series_year, now)
    entry_time = _check_entry_time(entry_time_text, entry_date, now)

    # Only the acts on the drop-down list may be recorded now. The database
    # accepts every act on database.NOTARIAL_ACTS (older entries may hold one
    # of the others), so this check is what limits new entries.
    notarial_act = notarial_act.strip()
    if notarial_act == "":
        raise ValueError("Notarial act is required.")
    if notarial_act not in database.NOTARIAL_ACT_CHOICES:
        raise ValueError("Please choose a notarial act from the approved list ("
                         + " or ".join(database.NOTARIAL_ACT_CHOICES) + ").")
    remarks = _check_text(remarks, "Remarks", REMARKS_MAX_LENGTH)

    document_title = _check_text(document_title, "Document title",
                                 DOCUMENT_TITLE_MAX_LENGTH, required=True)
    principal_names = _check_text(principal_names, "Principal names",
                                  PRINCIPAL_NAMES_MAX_LENGTH, required=True)
    principal_addresses = _check_text(principal_addresses, "Principal addresses",
                                      PRINCIPAL_ADDRESSES_MAX_LENGTH, required=True)

    if not isinstance(personally_known, bool):
        raise ValueError("Personally known must be True or False.")
    competent_evidence = _check_text(competent_evidence, "Competent evidence of identity",
                                     COMPETENT_EVIDENCE_MAX_LENGTH)
    if not personally_known and competent_evidence is None:
        raise ValueError("Competent evidence of identity is required when the "
                         "principal is not personally known.")

    witnesses = _check_text(witnesses, "Witnesses", WITNESSES_MAX_LENGTH)
    fee_centavos = validators.validate_money_centavos(fee_text, "Fee")
    # The approved bases are enforced by the database itself, like the acts.
    fee_basis = fee_basis.strip()
    if fee_basis == "":
        raise ValueError("Fee basis is required. Please choose "
                         + " or ".join(database.NOTARIAL_FEE_BASES) + ".")
    place = _check_text(place, "Place", PLACE_MAX_LENGTH, required=True)
    return {"book_no": book_no, "page_no": page_no, "doc_no": doc_no,
            "series_year": series_year, "entry_date": entry_date, "entry_time": entry_time,
            "notarial_act": notarial_act, "document_title": document_title,
            "principal_names": principal_names, "principal_addresses": principal_addresses,
            "personally_known": 1 if personally_known else 0,
            "competent_evidence": competent_evidence, "witnesses": witnesses,
            "fee_centavos": fee_centavos, "fee_basis": fee_basis, "place": place,
            "appointment_id": appointment_id, "remarks": remarks}


def _check_entry_in_database(connection: sqlite3.Connection, entry: dict) -> dict:
    """The checks that need the database: the linked appointment can be
    linked, and the Doc. No. is unused in its Book and Series. Returns the
    entry with appointment_reference added."""
    reference = None
    if entry["appointment_id"] is not None:
        appointment = appointment_manager.get_appointment(connection,
                                                          entry["appointment_id"])
        reference = appointment["appointment_reference"]
        if appointment["status"] == "Cancelled":
            raise ValueError("Appointment " + reference
                             + " is cancelled and cannot be linked to a notarial entry.")
    used = connection.execute(
        "SELECT book_no FROM notarial_register "
        "WHERE book_no = ? AND series_year = ? AND doc_no = ?",
        (entry["book_no"], entry["series_year"], entry["doc_no"])).fetchone()
    if used is not None:
        raise ValueError("Doc. No. " + str(entry["doc_no"]) + " is already used in Book "
                         + used["book_no"] + ", Series " + str(entry["series_year"]) + ".")
    return dict(entry, appointment_reference=reference)

def _entry_from_row(row: sqlite3.Row) -> dict:
    entry = dict(row)
    entry["personally_known"] = bool(entry["personally_known"])
    return entry


def _insert(connection: sqlite3.Connection, values: tuple) -> sqlite3.Cursor:
    """Insert an entry; report a notarial act the database refuses as ValueError."""
    try:
        return connection.execute(
            "INSERT INTO notarial_register (book_no, page_no, doc_no, series_year, "
            "entry_date, entry_time, notarial_act, document_title, principal_names, "
            "principal_addresses, personally_known, competent_evidence, witnesses, "
            "fee_centavos, fee_basis, place, appointment_id, remarks) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", values)
    except sqlite3.IntegrityError as error:
        if str(error).startswith("CHECK constraint failed: notarial_act IN"):
            raise ValueError("Please choose a notarial act from the approved list.") from error
        if str(error).startswith("CHECK constraint failed: fee_basis IN"):
            raise ValueError("Please choose a fee basis from the list ("
                             + " or ".join(database.NOTARIAL_FEE_BASES) + ").") from error
        raise


def _check_text(text: str, field_name: str, max_length: int,
                required: bool = False) -> str | None:
    """Trimmed text within max_length; blank gives None (or an error if required)."""
    text = text.strip()
    if text == "":
        if required:
            raise ValueError(field_name + " is required.")
        return None
    if len(text) > max_length:
        raise ValueError(field_name + " must be " + str(max_length)
                         + " characters or fewer.")
    return text


def _check_whole_number(text: str, field_name: str) -> int:
    """A whole number above zero, typed with English digits."""
    text = text.strip()
    if text == "":
        raise ValueError(field_name + " is required.")
    if _WHOLE_NUMBER_PATTERN.fullmatch(text) is None:
        raise ValueError(field_name + " must be a whole number (example: 12).")
    number = int(text)
    if number <= 0:
        raise ValueError(field_name + " must be greater than zero.")
    if number > validators.LARGEST_STORABLE_NUMBER:
        raise ValueError(field_name + " is too large to be saved.")
    return number


def _check_series_year(series_year_text: str) -> int:
    series_year = _check_whole_number(series_year_text, "Series")
    if series_year < SERIES_FIRST_YEAR or series_year > SERIES_LAST_YEAR:
        raise ValueError("Series must be a year from " + str(SERIES_FIRST_YEAR)
                         + " to " + str(SERIES_LAST_YEAR) + ".")
    return series_year


def _check_entry_date(entry_date_text: str, series_year: int, now: datetime) -> str:
    """A real YYYY-MM-DD date, not in the future, within the Series year."""
    text = entry_date_text.strip()
    if text == "":
        raise ValueError("Entry date is required.")
    try:
        if _DATE_PATTERN.fullmatch(text) is None:
            raise ValueError
        entry_date = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("Entry date must be a real date in the format YYYY-MM-DD "
                         "(example: 2026-12-02).") from None
    if entry_date > now.date():
        raise ValueError("Entry date cannot be in the future.")
    if entry_date.year != series_year:
        raise ValueError("Entry date must fall within Series " + str(series_year) + ".")
    return text


def _check_entry_time(entry_time_text: str, entry_date: str, now: datetime) -> str:
    """'9:05' or '09:05' (24-hour) -> '09:05'; not later than now for today's date."""
    text = entry_time_text.strip()
    if text == "":
        raise ValueError("Entry time is required.")
    match = _TIME_PATTERN.fullmatch(text)
    if match is None:
        raise ValueError("Entry time must use the 24-hour format HH:MM (example: 09:30).")
    entry_time = match.group(1).zfill(2) + ":" + match.group(2)
    if entry_date == now.strftime("%Y-%m-%d") and entry_time > now.strftime("%H:%M"):
        raise ValueError("Entry time cannot be later than the current time.")
    return entry_time
