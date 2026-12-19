"""Immutable KB directory snapshots using shared path_safety policy."""

from __future__ import annotations

from pathlib import Path

from ...path_safety import copy_permitted_tree, file_manifest, linked
from ...primitives import digest, read_json, save_json


def export_kb_snapshot(source: Path, out: Path) -> dict:
    """Copy permitted KB files into a fresh snapshot directory with SHA-256 manifest."""
    raw_source = Path(source)
    if linked(raw_source) or not raw_source.is_dir():
        raise ValueError("KB source must be a real directory")
    source, out = raw_source.resolve(), Path(out).resolve()
    if out == source or out.is_relative_to(source) or source.is_relative_to(out):
        raise ValueError("KB snapshot output must be separate from source directory")
    if out.exists() and any(out.iterdir()):
        raise ValueError("KB snapshot output must be empty")

    corpus_dir = out / "corpus"
    copy_permitted_tree(source, corpus_dir)

    hashes = file_manifest(corpus_dir)
    manifest = {"files": hashes, "digest": digest(hashes)}
    save_json(out / "manifest.json", manifest)
    save_json(out / "files.json", hashes)
    return {"files": len(hashes), "digest": manifest["digest"], "snapshot": str(out)}


def kb_corpus_dir(snapshot: Path) -> Path:
    corpus = snapshot / "corpus"
    return corpus if corpus.is_dir() else snapshot


def prepare_kb_manifest(snapshot: Path) -> dict:
    if (snapshot / "manifest.json").is_file() and (snapshot / "files.json").is_file():
        manifest = read_json(snapshot / "manifest.json")
        if not isinstance(manifest, dict) or not isinstance(manifest.get("digest"), str):
            raise ValueError("Invalid KB snapshot manifest")
        return manifest
    hashes = file_manifest(kb_corpus_dir(snapshot))
    return {"files": hashes, "digest": digest(hashes)}


def verify_kb_snapshot(snapshot: Path, manifest: dict, expected: str | None = None) -> str:
    corpus = kb_corpus_dir(snapshot)
    actual_hashes = file_manifest(corpus)
    actual_digest = digest(actual_hashes)
    if manifest.get("digest") != actual_digest or expected not in (None, actual_digest):
        raise ValueError("Frozen KB snapshot bytes changed after export")
    if (snapshot / "files.json").is_file() and read_json(snapshot / "files.json") != actual_hashes:
        raise ValueError("Frozen KB files.json mismatch")
    return actual_digest
