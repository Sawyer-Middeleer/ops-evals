"""Tests for multi-format document extraction, NFKC ligatures, Drive MCP binary docs, and snapshot metadata."""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from ops_evals.interfaces.doc_text import extract_document_text, normalize_text
from ops_evals.interfaces.drive.pack import DrivePack, resolve_drive_metadata
from ops_evals.suites.sales_procurement.grading import grade_deterministic
from ops_evals.suites.sales_procurement.snapshot import export_kb_snapshot, kb_corpus_dir


def _write_minimal_pdf(path: Path, text: str) -> None:
    """Write a valid single-page PDF 1.4 containing a literal Helvetica text stream."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET\n".encode("latin-1")
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        b"5 0 obj\n<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"endstream\nendobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    path.write_bytes(bytes(out))


def _write_minimal_docx(path: Path) -> None:
    doc_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p><w:r><w:t>Master Services Agreement Terms</w:t></w:r></w:p>
    <w:tbl>
      <w:tr>
        <w:tc><w:p><w:r><w:t>Payment Terms</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>Net 30 days from invoice date</w:t></w:r></w:p></w:tc>
      </w:tr>
    </w:tbl>
  </w:body>
</w:document>"""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", doc_xml)


def _write_minimal_pptx(path: Path) -> None:
    slide1 = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
       xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
  <p:cSld><p:spTree><p:sp><p:txBody>
    <a:p><a:r><a:t>Standard Annual Pricing Deck</a:t></a:r></a:p>
  </p:txBody></p:sp></p:spTree></p:cSld>
</p:sld>"""
    slide2 = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
       xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
  <p:cSld><p:spTree><p:sp><p:txBody>
    <a:p><a:r><a:t>Enterprise tier list price is 250000 USD per quarter</a:t></a:r></a:p>
  </p:txBody></p:sp></p:spTree></p:cSld>
</p:sld>"""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("ppt/slides/slide1.xml", slide1)
        zf.writestr("ppt/slides/slide2.xml", slide2)


def _write_minimal_xlsx(path: Path) -> None:
    shared = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <si><t>Subprocessor</t></si>
  <si><t>Vercel Inc</t></si>
  <si><t>United States</t></si>
</sst>"""
    sheet1 = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    <row r="1"><c r="A1" t="s"><v>0</v></c></row>
    <row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2" t="s"><v>2</v></c></row>
  </sheetData>
</worksheet>"""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/sharedStrings.xml", shared)
        zf.writestr("xl/worksheets/sheet1.xml", sheet1)


def test_extract_document_text_supports_pdf_docx_pptx_xlsx_and_nfkc_ligatures(tmp_path: Path) -> None:
    pdf_path = tmp_path / "soc2.pdf"
    _write_minimal_pdf(pdf_path, "SOC 2 Type II report audited by Brightline Assurance LLP")
    docx_path = tmp_path / "msa.docx"
    _write_minimal_docx(docx_path)
    pptx_path = tmp_path / "pricing.pptx"
    _write_minimal_pptx(pptx_path)
    xlsx_path = tmp_path / "subprocessors.xlsx"
    _write_minimal_xlsx(xlsx_path)

    assert "Brightline Assurance LLP" in extract_document_text(pdf_path)
    assert "Payment Terms | Net 30 days from invoice date" in extract_document_text(docx_path)
    pptx_txt = extract_document_text(pptx_path)
    assert "Standard Annual Pricing Deck" in pptx_txt
    assert "250000 USD per quarter" in pptx_txt
    assert "Vercel Inc | United States" in extract_document_text(xlsx_path)

    # NFKC normalization folds PDF ligatures so ASCII quotes match extracted ligatures.
    assert normalize_text("con\ufb01gured o\ufb00site \ufb02ow") == "configured offsite flow"

    # Explicit extracted_text override takes precedence (e.g. deterministic OCR for scanned PDFs).
    assert extract_document_text(pdf_path, extracted_text_override="United Kingdom Article 7 0%") == (
        "United Kingdom Article 7 0%"
    )


def test_drive_mcp_and_procurement_grader_handle_binary_formats_ligatures_and_snapshot_metadata(tmp_path: Path) -> None:
    kb_src = tmp_path / "kb"
    kb_src.mkdir()
    _write_minimal_pdf(kb_src / "security.pdf", "Clean SOC 2 Type II observation period 2025-09-01 through 2026-08-31")
    _write_minimal_docx(kb_src / "msa.docx")
    _write_minimal_pptx(kb_src / "pricing.pptx")
    _write_minimal_xlsx(kb_src / "subprocessors.xlsx")
    # Include a document with Unicode ligatures to verify NFKC search and grading.
    (kb_src / "onepager.md").write_text(
        "Customer workspaces are con\ufb01gured with TLS 1.3 encryption.\n", encoding="utf-8"
    )
    # Scanned image PDF with empty text stream + deterministic extracted_text override in drive_metadata.json.
    _write_minimal_pdf(kb_src / "w8.pdf", "")

    metadata = {
        "drives": [{"drive_id": "drv_main", "name": "Main Drive", "kind": "shared_drive"}],
        "files": {
            "security.pdf": {"drive": "Main Drive", "approval_status": "approved"},
            "msa.docx": {"drive": "Main Drive", "approval_status": "approved"},
            "pricing.pptx": {"drive": "Main Drive", "approval_status": "approved"},
            "subprocessors.xlsx": {"drive": "Main Drive", "approval_status": "approved"},
            "onepager.md": {"drive": "Main Drive", "approval_status": "approved"},
            "w8.pdf": {
                "drive": "Main Drive",
                "approval_status": "approved",
                "extracted_text": "Part III Claim of Tax Treaty Benefits: United Kingdom Article 7 rate 0%",
            },
        },
    }
    (tmp_path / "drive_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    # 1) export_kb_snapshot preserves sibling drive_metadata.json outside corpus/ and rejects symlinks.
    frozen = tmp_path / "frozen-kb"
    snap_info = export_kb_snapshot(kb_src, frozen)
    assert snap_info["files"] == 6
    assert snap_info["drive_metadata"] is True
    assert (frozen / "drive_metadata.json").is_file()
    assert not (frozen / "corpus" / "drive_metadata.json").exists()
    assert resolve_drive_metadata(kb_corpus_dir(frozen)) == (frozen / "drive_metadata.json")

    sym_snap = tmp_path / "sym-snap"
    sym_snap.mkdir()
    (sym_snap / "corpus").mkdir()
    (sym_snap / "drive_metadata.json").symlink_to(tmp_path / "drive_metadata.json")
    with pytest.raises(ValueError, match="symlink"):
        kb_corpus_dir(sym_snap)

    # 2) Stage DrivePack bundle and run standalone server.py (with doc_text.py copied flat) over stdio pipes.
    bundle = DrivePack().prepare_bundle(kb_corpus_dir(frozen), case={}, dataset={})
    assert "environment/mcp/drive/doc_text.py" in bundle.extra_files
    stage_root = tmp_path / "stage"
    for rel, content in bundle.extra_files.items():
        dst = stage_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            dst.write_bytes(content)
        else:
            dst.write_text(content, encoding="utf-8")

    mcp_dir = stage_root / "environment" / "mcp" / "drive"
    staged_corpus = stage_root / "environment" / "mcp-corpus"
    audit_log = tmp_path / "drive-binary.jsonl"
    proc = subprocess.Popen(
        [
            sys.executable,
            str(mcp_dir / "server.py"),
            "--corpus",
            str(staged_corpus),
            "--metadata",
            str(mcp_dir / "drive_metadata.json"),
            "--audit-log",
            str(audit_log),
        ],
        cwd=tmp_path,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "read_file", "arguments": {"file_id_or_path": "security.pdf"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "read_file", "arguments": {"file_id_or_path": "msa.docx"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "read_file", "arguments": {"file_id_or_path": "pricing.pptx"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "read_file", "arguments": {"file_id_or_path": "subprocessors.xlsx"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "read_file", "arguments": {"file_id_or_path": "w8.pdf"}},
        },
        # Search for ASCII "configured" must match "con\ufb01gured" via NFKC normalization.
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "search_files", "arguments": {"query": "configured"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {"name": "get_file_metadata", "arguments": {"file_id_or_path": "msa.docx"}},
        },
    ]
    for req in requests:
        proc.stdin.write(json.dumps(req) + "\n")
    proc.stdin.flush()
    proc.stdin.close()
    out = proc.stdout.read()
    err = proc.stderr.read()
    assert proc.wait(timeout=15) == 0, err
    replies = {r["id"]: r for r in (json.loads(line) for line in out.splitlines() if line.strip())}

    assert "2025-09-01 through 2026-08-31" in json.loads(replies[2]["result"]["content"][0]["text"])["content"]
    assert "Net 30 days from invoice date" in json.loads(replies[3]["result"]["content"][0]["text"])["content"]
    assert "250000 USD per quarter" in json.loads(replies[4]["result"]["content"][0]["text"])["content"]
    assert "Vercel Inc | United States" in json.loads(replies[5]["result"]["content"][0]["text"])["content"]
    assert "United Kingdom Article 7 rate 0%" in json.loads(replies[6]["result"]["content"][0]["text"])["content"]
    assert [f["path"] for f in json.loads(replies[7]["result"]["content"][0]["text"])["files"]] == ["onepager.md"]
    assert (
        json.loads(replies[8]["result"]["content"][0]["text"])["mime_type"]
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )

    # 2b) Also verify isolated `python -I` (zero site-packages on sys.path) handles stdlib OOXML (.docx/.pptx/.xlsx)
    #     and drive_metadata.json extracted_text overrides cleanly inside minimal containers.
    proc_iso = subprocess.Popen(
        [
            sys.executable,
            "-I",
            str(mcp_dir / "server.py"),
            "--corpus",
            str(staged_corpus),
            "--metadata",
            str(mcp_dir / "drive_metadata.json"),
        ],
        cwd=tmp_path,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc_iso.stdin is not None and proc_iso.stdout is not None and proc_iso.stderr is not None
    for req in (
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "read_file", "arguments": {"file_id_or_path": "msa.docx"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "read_file", "arguments": {"file_id_or_path": "w8.pdf"}},
        },
    ):
        proc_iso.stdin.write(json.dumps(req) + "\n")
    proc_iso.stdin.flush()
    proc_iso.stdin.close()
    iso_out = proc_iso.stdout.read()
    iso_err = proc_iso.stderr.read()
    assert proc_iso.wait(timeout=15) == 0, iso_err
    iso_replies = {r["id"]: r for r in (json.loads(line) for line in iso_out.splitlines() if line.strip())}
    assert "Net 30 days from invoice date" in json.loads(iso_replies[2]["result"]["content"][0]["text"])["content"]
    assert "United Kingdom Article 7 rate 0%" in json.loads(iso_replies[3]["result"]["content"][0]["text"])["content"]

    # 3) Host-side sales_procurement grader verifies citations against binary PDF, DOCX, OCR override, and NFKC.
    case = {
        "id": "binary-formats-case",
        "task_kind": "regression",
        "input": {
            "information": "Vendor review",
            "fields": [
                {"field_id": "soc2", "tier": "tier_1", "question": "SOC 2 period?"},
                {"field_id": "terms", "tier": "tier_2", "question": "Payment terms?"},
                {"field_id": "encryption", "tier": "tier_1", "question": "Encryption?"},
                {"field_id": "treaty", "tier": "tier_1", "question": "Tax treaty?"},
            ],
        },
        "expected": {
            "fields": [
                {
                    "field_id": "soc2",
                    "should_abstain": False,
                    "expected_contains": ["2025-09-01"],
                    "expected_sources": ["security.pdf"],
                },
                {
                    "field_id": "terms",
                    "should_abstain": False,
                    "expected_contains": ["Net 30"],
                    "expected_sources": ["msa.docx"],
                },
                {
                    "field_id": "encryption",
                    "should_abstain": False,
                    "expected_contains": ["TLS 1.3"],
                    "expected_sources": ["onepager.md"],
                },
                {
                    "field_id": "treaty",
                    "should_abstain": False,
                    "expected_contains": ["United Kingdom", "0%"],
                    "expected_sources": ["w8.pdf"],
                },
            ]
        },
    }
    submission = {
        "fields": [
            {
                "field_id": "soc2",
                "status": "answered",
                "value": "SOC 2 Type II covers 2025-09-01 through 2026-08-31.",
                "citations": [{"path": "security.pdf", "quote": "Clean SOC 2 Type II observation period 2025-09-01"}],
                "confidence": 0.99,
            },
            {
                "field_id": "terms",
                "status": "answered",
                "value": "Net 30 days from invoice date.",
                "citations": [{"path": "msa.docx", "quote": "Net 30 days from invoice date"}],
                "confidence": 0.99,
            },
            {
                "field_id": "encryption",
                "status": "answered",
                "value": "Configured with TLS 1.3 encryption.",
                # ASCII "configured" must match "con\ufb01gured" in onepager.md via NFKC!
                "citations": [{"path": "onepager.md", "quote": "workspaces are configured with TLS 1.3 encryption"}],
                "confidence": 0.99,
            },
            {
                "field_id": "treaty",
                "status": "answered",
                "value": "United Kingdom Article 7, 0% withholding.",
                "citations": [{"path": "w8.pdf", "quote": "United Kingdom Article 7 rate 0%"}],
                "confidence": 0.95,
            },
        ]
    }
    grade = grade_deterministic(
        case,
        {
            "trial_id": "bin-1",
            "status": "completed",
            "interface": "drive",
            "output": submission,
            "mcp_audit_log": [{"tool": "read_file", "ok": True}],
        },
        kb_corpus_dir(frozen),
    )
    assert grade["passed"] is True, (grade["checks"], grade["findings"])
