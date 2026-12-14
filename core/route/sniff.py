"""Route detection stage 1 (SNIFF): which source, which document shape, from CONTENT ONLY.

Never reads the file name or extension. Reads magic bytes, then at most: one header row (tabular), the first few data
rows, or the first page of text (PDF). Fully deterministic, no model. Adapters register Signatures; core names no
provider. Unknown stays unknown: nothing matched means source "unknown", never a guess.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from core.schema.route_record import (CostBasisHint, InputFormat, SniffConfidence, SniffResult, UNKNOWN_SOURCE)

HEAD_BYTES = 64 * 1024
FIRST_ROWS = 6


def norm_header(h: str) -> str:
    """Comparable snake_case form of a column name: camelCase split, separators and punctuation to underscores,
    so a slash-separated and an underscore-separated spelling of the same field compare equal."""
    out, prev = [], ""
    for ch in str(h).strip():
        if ch.isupper() and (prev.islower() or prev.isdigit()):
            out.append("_")
        out.append(ch.lower() if ch.isalnum() else "_")
        prev = ch
    return re.sub(r"_+", "_", "".join(out)).strip("_")


@dataclass(frozen=True)
class Signature:
    """One document shape of one source. A signature matches when EVERY rule it lists matches."""
    source: str
    shape: str
    fmt: str                                   # csv | xlsx | pdf
    columns: frozenset = frozenset()           # normalised header names that must all be present
    header_regex: tuple = ()                   # regexes that must each match the joined raw header
    row_regex: tuple = ()                      # regexes that must each match some cell of the first data rows
    text_regex: tuple = ()                     # regexes that must each match the first page text (pdf)
    cost_basis: CostBasisHint = CostBasisHint.UNKNOWN
    ingestible: bool = True
    note: str = ""

    def evidence_count(self) -> int:
        return len(self.columns) + len(self.header_regex) + len(self.row_regex) + len(self.text_regex)


@dataclass(frozen=True)
class Probe:
    fmt: InputFormat
    header: tuple = ()
    rows: tuple = ()
    text: str = ""


def detect_format(head: bytes, path: Path) -> InputFormat:
    if head[:4] == b"%PDF":
        return InputFormat.PDF
    if head[:2] == b"\x1f\x8b":
        return InputFormat.GZIP_CSV
    if head[:4] == b"PAR1":
        return InputFormat.PARQUET
    if head[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(path) as z:
                return InputFormat.XLSX if any(n.startswith("xl/") for n in z.namelist()) else InputFormat.OTHER
        except zipfile.BadZipFile:
            return InputFormat.OTHER
    if head[:3] in (b"\xff\xd8\xff", b"GIF", b"\x89PN") or head[:4] == b"RIFF" or head[4:8] == b"ftyp":
        return InputFormat.OTHER
    try:
        text = head.decode("utf-8-sig")
    except UnicodeDecodeError:
        return InputFormat.OTHER
    first = text.splitlines()[0] if text.strip() else ""
    if first.lstrip().startswith(("<", "#", "{", "[")) or "," not in first and "\t" not in first:
        return InputFormat.OTHER
    return InputFormat.CSV


def _csv_probe(head: bytes) -> tuple[tuple, tuple]:
    rd = csv.reader(io.StringIO(head.decode("utf-8-sig", errors="replace")))
    header = tuple(next(rd, []))
    rows = []
    for i, r in enumerate(rd):
        if i >= FIRST_ROWS:
            break
        rows.append(tuple(r))
    return header, tuple(rows)


def _xlsx_probe(path: Path) -> tuple[tuple, tuple]:
    try:
        import openpyxl
        with open(path, "rb") as fh:                       # a stream: openpyxl refuses paths without a known extension
            ws = openpyxl.load_workbook(fh, read_only=True).worksheets[0]
            return _xlsx_rows(ws)
    except Exception:
        return (), ()


def _xlsx_rows(ws) -> tuple[tuple, tuple]:
    try:
        rows = [tuple("" if c is None else str(c) for c in r) for r in ws.iter_rows(values_only=True, max_row=FIRST_ROWS + 1)]
        return (rows[0] if rows else ()), tuple(rows[1:])
    except Exception:
        return (), ()


def _pdf_first_page(path: Path) -> str:
    try:
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            return (pdf.pages[0].extract_text() or "") if pdf.pages else ""
    except Exception:
        return ""


def probe(path: Path) -> Probe:
    with open(path, "rb") as f:
        head = f.read(HEAD_BYTES)
    fmt = detect_format(head, path)
    if fmt is InputFormat.CSV:
        h, r = _csv_probe(head)
        return Probe(fmt, h, r)
    if fmt is InputFormat.XLSX:
        h, r = _xlsx_probe(path)
        return Probe(fmt, h, r)
    if fmt is InputFormat.PDF:
        return Probe(fmt, text=_pdf_first_page(path))
    return Probe(fmt)


def _matches(sig: Signature, p: Probe) -> bool:
    want = {"csv": InputFormat.CSV, "xlsx": InputFormat.XLSX, "pdf": InputFormat.PDF}[sig.fmt]
    if p.fmt is not want:
        return False
    if sig.fmt in ("csv", "xlsx"):
        have = {norm_header(h) for h in p.header}
        if not sig.columns <= have:
            return False
        joined = " | ".join(p.header)
        if not all(re.search(rx, joined, re.I) for rx in sig.header_regex):
            return False
        cells = [c for r in p.rows for c in r]
        return all(any(re.search(rx, c) for c in cells) for rx in sig.row_regex)
    return all(re.search(rx, p.text, re.I) for rx in sig.text_regex)


def sniff(path: Path, signatures: Iterable[Signature]) -> SniffResult:
    p = probe(path)
    hits = [s for s in signatures if _matches(s, p)]
    if not hits:
        return SniffResult(UNKNOWN_SOURCE, SniffConfidence.NONE, (f"format:{p.fmt.value}",), input_format=p.fmt)
    sources = sorted({s.source for s in hits})
    if len(sources) > 1:
        ev = tuple(f"{s.source}:{s.shape}" for s in hits)
        return SniffResult(UNKNOWN_SOURCE, SniffConfidence.LOW, (f"format:{p.fmt.value}",), conflicting_evidence=ev,
                           input_format=p.fmt)
    best = max(hits, key=lambda s: (s.evidence_count(), s.shape))
    ev = (f"format:{p.fmt.value}",) + tuple(f"column:{c}" for c in sorted(best.columns)) + \
        tuple(f"header:{r}" for r in best.header_regex) + tuple(f"row:{r}" for r in best.row_regex) + \
        tuple(f"text:{r}" for r in best.text_regex)
    conf = SniffConfidence.HIGH if best.evidence_count() >= 3 else SniffConfidence.MEDIUM
    return SniffResult(best.source, conf, ev, input_format=p.fmt, cost_basis_hint=best.cost_basis, shape=best.shape,
                       shape_ingestible=best.ingestible, shape_note=best.note)
