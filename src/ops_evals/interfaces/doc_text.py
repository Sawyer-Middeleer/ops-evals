"""Standalone multi-format document text extraction (plain text, PDF, DOCX, PPTX, XLSX, DOC).

Designed to run both on the host (for grading and validation) and copied flat inside
Harbor containers alongside the Drive MCP server without importing `ops_evals`.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unicodedata
import warnings
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

_SLIDE_RE = re.compile(r"^ppt/slides/slide(\d+)\.xml$")
_SHEET_RE = re.compile(r"^xl/worksheets/sheet(\d+)\.xml$")
_WORD_HEADER_FOOTER_RE = re.compile(r"^word/(header|footer)\d+\.xml$")


def normalize_text(text: str) -> str:
    """Apply Unicode NFKC normalization (e.g. PDF ligatures) and collapse whitespace."""
    return " ".join(unicodedata.normalize("NFKC", text).split())


def _clean_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\x0c", "\n\n")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _docx_paragraph_text(para: ET.Element) -> str:
    parts: list[str] = []
    for elem in para.iter():
        name = _local(elem.tag)
        if name == "t" and elem.text:
            parts.append(elem.text)
        elif name == "tab":
            parts.append("\t")
        elif name in ("br", "cr"):
            parts.append("\n")
    return "".join(parts).strip()


def _docx_extract_container(container: ET.Element, out: list[str]) -> None:
    for child in container:
        name = _local(child.tag)
        if name == "p":
            line = _docx_paragraph_text(child)
            if line:
                out.append(line)
        elif name == "tbl":
            for row in child:
                if _local(row.tag) != "tr":
                    continue
                cells: list[str] = []
                for cell in row:
                    if _local(cell.tag) != "tc":
                        continue
                    cell_lines: list[str] = []
                    _docx_extract_container(cell, cell_lines)
                    cell_text = " ".join(cell_lines).strip()
                    if cell_text:
                        cells.append(cell_text)
                if cells:
                    out.append(" | ".join(cells))
        elif name in ("sdt", "sdtContent", "body"):
            _docx_extract_container(child, out)


def _extract_docx(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            xml_parts: list[str] = []
            headers = sorted(n for n in names if _WORD_HEADER_FOOTER_RE.match(n) and "header" in n)
            footers = sorted(n for n in names if _WORD_HEADER_FOOTER_RE.match(n) and "footer" in n)
            ordered = [*headers, *(["word/document.xml"] if "word/document.xml" in names else []), *footers]
            for part_name in ordered:
                root = ET.fromstring(zf.read(part_name))
                body = next((c for c in root if _local(c.tag) == "body"), root)
                _docx_extract_container(body, xml_parts)
            return "\n".join(xml_parts)
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError) as exc:
        raise ValueError(f"failed to extract DOCX text from {path.name}: {exc}") from exc


def _extract_pptx(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as zf:
            slide_entries: list[tuple[int, str]] = []
            for name in zf.namelist():
                match = _SLIDE_RE.match(name)
                if match:
                    slide_entries.append((int(match.group(1)), name))
            slide_entries.sort()
            slides: list[str] = []
            for _, slide_name in slide_entries:
                root = ET.fromstring(zf.read(slide_name))
                lines: list[str] = []
                # Track table paragraph IDs so table text is emitted as structured rows without duplication.
                table_para_ids: set[int] = set()
                for elem in root.iter():
                    if _local(elem.tag) == "tbl":
                        for row in elem:
                            if _local(row.tag) != "tr":
                                continue
                            cells: list[str] = []
                            for cell in row:
                                if _local(cell.tag) != "tc":
                                    continue
                                cell_parts: list[str] = []
                                for para in cell.iter():
                                    if _local(para.tag) == "p":
                                        table_para_ids.add(id(para))
                                        txt = "".join(t.text for t in para.iter() if _local(t.tag) == "t" and t.text)
                                        if txt.strip():
                                            cell_parts.append(txt.strip())
                                if cell_parts:
                                    cells.append(" ".join(cell_parts))
                            if cells:
                                lines.append(" | ".join(cells))
                for elem in root.iter():
                    if _local(elem.tag) == "p" and id(elem) not in table_para_ids:
                        txt = "".join(t.text for t in elem.iter() if _local(t.tag) == "t" and t.text)
                        if txt.strip():
                            lines.append(txt.strip())
                if lines:
                    slides.append("\n".join(lines))
            return "\n\n".join(slides)
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError) as exc:
        raise ValueError(f"failed to extract PPTX text from {path.name}: {exc}") from exc


def _extract_xlsx(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            shared_strings: list[str] = []
            if "xl/sharedStrings.xml" in names:
                ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in ss_root:
                    if _local(si.tag) == "si":
                        shared_strings.append("".join(t.text for t in si.iter() if _local(t.tag) == "t" and t.text))

            sheet_entries: list[tuple[int, str]] = []
            for name in names:
                match = _SHEET_RE.match(name)
                if match:
                    sheet_entries.append((int(match.group(1)), name))
            sheet_entries.sort()

            sheets: list[str] = []
            for _, sheet_name in sheet_entries:
                root = ET.fromstring(zf.read(sheet_name))
                rows_out: list[str] = []
                for row in root.iter():
                    if _local(row.tag) != "row":
                        continue
                    cells: list[str] = []
                    for cell in row:
                        if _local(cell.tag) != "c":
                            continue
                        ctype = cell.attrib.get("t")
                        val = ""
                        if ctype == "inlineStr":
                            val = "".join(t.text for t in cell.iter() if _local(t.tag) == "t" and t.text)
                        else:
                            v_elem = next((c for c in cell if _local(c.tag) == "v"), None)
                            if v_elem is not None and v_elem.text is not None:
                                if ctype == "s":
                                    idx = int(v_elem.text)
                                    val = shared_strings[idx] if 0 <= idx < len(shared_strings) else ""
                                else:
                                    val = v_elem.text
                        if val.strip():
                            cells.append(val.strip())
                    if cells:
                        rows_out.append(" | ".join(cells))
                if rows_out:
                    sheets.append("\n".join(rows_out))
            return "\n\n".join(sheets)
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError, ValueError) as exc:
        raise ValueError(f"failed to extract XLSX text from {path.name}: {exc}") from exc


def _ocr_pdf_tesseract(path: Path) -> str:
    pdftoppm = shutil.which("pdftoppm")
    tesseract = shutil.which("tesseract")
    if not pdftoppm or not tesseract:
        return ""
    with tempfile.TemporaryDirectory(prefix="ops-evals-ocr-") as tmp:
        prefix = str(Path(tmp) / "page")
        res = subprocess.run(
            [pdftoppm, "-png", "-r", "200", str(path), prefix],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            return ""
        pages = sorted(Path(tmp).glob("page-*.png"))
        out: list[str] = []
        for png in pages:
            ocr = subprocess.run(
                [tesseract, str(png), "stdout", "--psm", "6"],
                capture_output=True,
                text=True,
                check=False,
            )
            if ocr.returncode == 0 and ocr.stdout.strip():
                out.append(ocr.stdout.strip())
        return "\n\n".join(out)


def _extract_pdf(path: Path) -> str:
    text = ""
    try:
        from pypdf import PdfReader

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            reader = PdfReader(str(path))
            pages = [(pg.extract_text() or "") for pg in reader.pages]
        text = "\n\n".join(pages)
    except ImportError:
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            res = subprocess.run([pdftotext, "-layout", str(path), "-"], capture_output=True, text=True, check=False)
            if res.returncode != 0:
                raise ValueError(f"pdftotext failed for {path.name}: {res.stderr.strip()}") from None
            text = res.stdout
        else:
            raise ValueError(f"PDF text extraction requires pypdf or pdftotext for {path.name}") from None
    except Exception as exc:
        raise ValueError(f"failed to extract PDF text from {path.name}: {exc}") from exc

    if not text.strip():
        ocr = _ocr_pdf_tesseract(path)
        if ocr.strip():
            text = ocr
    return _clean_newlines(text)


def _extract_doc(path: Path) -> str:
    antiword = shutil.which("antiword")
    if antiword:
        res = subprocess.run([antiword, "-w", "0", str(path)], capture_output=True, check=False)
        if res.returncode == 0:
            return _clean_newlines(res.stdout.decode("utf-8", errors="replace"))
    textutil = shutil.which("textutil")
    if textutil:
        res = subprocess.run(
            [textutil, "-convert", "txt", "-stdout", str(path)],
            capture_output=True,
            check=False,
        )
        if res.returncode == 0:
            return _clean_newlines(res.stdout.decode("utf-8", errors="replace"))
    # Best-effort fallback for legacy binary .doc when neither antiword nor textutil is installed.
    raw = path.read_bytes()
    runs = re.findall(rb"[\x20-\x7e\r\n\t]{16,}", raw)
    return _clean_newlines("\n".join(r.decode("ascii", errors="ignore").strip() for r in runs if r.strip()))


def extract_document_text(path: Path, *, extracted_text_override: str | None = None) -> str:
    """Extract UTF-8 text from plain text, PDF, DOCX, PPTX, XLSX, or legacy DOC files."""
    if isinstance(extracted_text_override, str):
        return _clean_newlines(extracted_text_override)
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".pdf":
        return _extract_pdf(path)
    if ext == ".docx":
        return _clean_newlines(_extract_docx(path))
    if ext == ".pptx":
        return _clean_newlines(_extract_pptx(path))
    if ext == ".xlsx":
        return _clean_newlines(_extract_xlsx(path))
    if ext == ".doc":
        return _extract_doc(path)
    return _clean_newlines(path.read_text(encoding="utf-8", errors="replace"))
