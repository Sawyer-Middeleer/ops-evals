"""Immutable KB directory snapshots using shared path_safety policy (excluding drive_metadata.json)."""

from __future__ import annotations

import shutil
from pathlib import Path

from ...interfaces.base import KB_CORPUS_POLICY as KB_PATH_POLICY
from ...interfaces.drive.pack import resolve_drive_metadata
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
    copy_permitted_tree(source, corpus_dir, policy=KB_PATH_POLICY)

    metadata_src = resolve_drive_metadata(source)
    has_drive_metadata = False
    if metadata_src is not None:
        shutil.copyfile(metadata_src, out / "drive_metadata.json")
        has_drive_metadata = True

    hashes = file_manifest(corpus_dir, policy=KB_PATH_POLICY)
    manifest = {"files": hashes, "digest": digest(hashes)}
    save_json(out / "manifest.json", manifest)
    save_json(out / "files.json", hashes)
    return {
        "files": len(hashes),
        "digest": manifest["digest"],
        "snapshot": str(out),
        "drive_metadata": has_drive_metadata,
    }


def kb_corpus_dir(snapshot: Path) -> Path:
    snapshot = Path(snapshot)
    if linked(snapshot):
        raise ValueError(f"KB snapshot path must not be a symlink: {snapshot}")
    for sidecar in ("manifest.json", "files.json", "drive_metadata.json"):
        if linked(snapshot / sidecar):
            raise ValueError(f"KB {sidecar} must not be a symlink: {snapshot / sidecar}")
    corpus = snapshot / "corpus"
    if linked(corpus):
        raise ValueError(f"KB corpus directory must not be a symlink: {corpus}")
    return corpus if corpus.is_dir() else snapshot


def prepare_kb_manifest(snapshot: Path) -> dict:
    snapshot = Path(snapshot)
    if linked(snapshot):
        raise ValueError(f"KB snapshot path must not be a symlink: {snapshot}")
    manifest_path = snapshot / "manifest.json"
    files_path = snapshot / "files.json"
    if linked(manifest_path):
        raise ValueError(f"KB manifest.json must not be a symlink: {manifest_path}")
    if linked(files_path):
        raise ValueError(f"KB files.json must not be a symlink: {files_path}")
    corpus = kb_corpus_dir(snapshot)
    hashes = file_manifest(corpus, policy=KB_PATH_POLICY)
    if manifest_path.is_file() and files_path.is_file():
        manifest = read_json(manifest_path)
        if not isinstance(manifest, dict) or not isinstance(manifest.get("digest"), str):
            raise ValueError("Invalid KB snapshot manifest")
        if read_json(files_path) != hashes or manifest.get("digest") != digest(hashes):
            raise ValueError("Frozen KB snapshot manifest mismatch")
        return manifest
    return {"files": hashes, "digest": digest(hashes)}


def verify_kb_snapshot(snapshot: Path, manifest: dict, expected: str | None = None) -> str:
    snapshot = Path(snapshot)
    if linked(snapshot):
        raise ValueError(f"KB snapshot path must not be a symlink: {snapshot}")
    manifest_path = snapshot / "manifest.json"
    files_path = snapshot / "files.json"
    if linked(manifest_path):
        raise ValueError(f"KB manifest.json must not be a symlink: {manifest_path}")
    if linked(files_path):
        raise ValueError(f"KB files.json must not be a symlink: {files_path}")
    corpus = kb_corpus_dir(snapshot)
    actual_hashes = file_manifest(corpus, policy=KB_PATH_POLICY)
    actual_digest = digest(actual_hashes)
    if manifest.get("digest") != actual_digest or expected not in (None, actual_digest):
        raise ValueError("Frozen KB snapshot bytes changed after export")
    if files_path.is_file() and read_json(files_path) != actual_hashes:
        raise ValueError("Frozen KB files.json mismatch")
    return actual_digest
