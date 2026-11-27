"""Guards for workbooks. Uploaded: an .xlsx is a zip, and a few kilobytes of it can unpack into gigabytes (a "zip bomb") that keep the server busy.
Written: a text that starts with "=" (a name, a station) would open in Excel as a formula; `no_formulas` keeps every text a text.

``check_workbook`` looks at the zip directory only (nothing is unpacked) and refuses a file whose parts are huge or compress far more than a real workbook does.
"""

from __future__ import annotations

import io
import re
import zipfile
from typing import BinaryIO

MAX_UNPACKED = 40 * 1024 * 1024  # all parts together; a 5,000 row workbook is a few MB
MAX_PARTS = 300
MAX_RATIO = 100  # a real sheet compresses 5 to 30 times; a bomb hundreds
BIG_PART = 1024 * 1024  # small parts are not judged by their ratio


def no_formulas(sheet) -> None:
    """Stores any text that openpyxl took for a formula (it starts with "=") as the text it is."""
    for row in sheet.iter_rows():
        for cell in row:
            if cell.data_type == "f":
                cell.data_type = "s"


FORMULA_START = ("=", "+", "-", "@", "\t", "\r", "\n")
PLAIN_NUMBER = re.compile(r"^[+-]?\d[\d,]*(\.\d+)?%?$")


def csv_text(value) -> str:
    """One cell of a CSV file. A text that starts with = + - @ (or a tab or line break) is opened by Excel as a formula, so it gets a leading apostrophe, which Excel
    shows as plain text; a number such as -1,250.50 is left alone."""
    text = "" if value is None else str(value)
    if text.startswith(FORMULA_START) and not PLAIN_NUMBER.match(text.strip()):
        return "'" + text
    return text


def csv_row(cells) -> list[str]:
    return [csv_text(cell) for cell in cells]


class UnsafeWorkbook(ValueError):
    pass


XML_HEAD = 64 * 1024  # a DOCTYPE comes before the root element, so the start of a part is enough to find one


def is_workbook(content: bytes) -> bool:
    """Whether the bytes are an Excel workbook by content, not by name: a zip whose directory has the parts every .xlsx has."""
    if not content.startswith(b"PK\x03\x04"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = set(archive.namelist())
    except zipfile.BadZipFile:
        return False
    return "[Content_Types].xml" in names and "xl/workbook.xml" in names


def check_workbook(source: bytes | BinaryIO | str) -> None:
    """Raises UnsafeWorkbook; a file that is not a zip at all is left for the reader to report."""
    handle = io.BytesIO(source) if isinstance(source, bytes) else source
    try:
        archive = zipfile.ZipFile(handle)
    except zipfile.BadZipFile:
        return
    with archive:
        parts = archive.infolist()
        total = sum(part.file_size for part in parts)
        too_dense = any(part.file_size > BIG_PART and part.file_size > MAX_RATIO * max(part.compress_size, 1) for part in parts)
        if len(parts) > MAX_PARTS or total > MAX_UNPACKED or too_dense:
            raise UnsafeWorkbook("The workbook is too large when unpacked. Save it again from Excel and upload a smaller file.")
        for part in parts:  # Excel never writes a DOCTYPE or an entity; a part that declares one is an XML entity attack (expansion, or reading a file of the server)
            if part.filename.lower().endswith((".xml", ".rels", ".vml")):
                with archive.open(part) as stream:
                    head = stream.read(XML_HEAD).lower()
                if b"<!doctype" in head or b"<!entity" in head or head.startswith((b"\xff\xfe", b"\xfe\xff")):  # Excel writes UTF-8; a UTF-16 part would hide a DOCTYPE from this check
                    raise UnsafeWorkbook("The workbook holds XML that Excel does not write. Save it again from Excel and upload that file.")
    if hasattr(handle, "seek"):
        handle.seek(0)
