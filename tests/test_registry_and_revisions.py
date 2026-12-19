"""Tests for entry-point discovery registries and cross-package EvaluationSuite.revisions()."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from ops_evals.registry import InterfaceRegistry, SuiteRegistry, discover_interfaces, discover_suites
from ops_evals.suite import EvaluationSuite


def _make_external_suite_cls(suite_root: Path, workflow_name: str = "external-ops"):
    prompts = suite_root / "prompts"
    prompts.mkdir(parents=True, exist_ok=True)
    (prompts / "candidate.md").write_text("Do work: {{payload}}\n", encoding="utf-8")
    (suite_root / "logic.py").write_text("VALUE = 1\n", encoding="utf-8")

    class ExternalSuite(EvaluationSuite):
        workflow = workflow_name
        source_dir = suite_root
        prompt_dir = prompts

    return ExternalSuite


def test_suite_and_interface_registries_and_entry_points(tmp_path: Path):
    ext_cls = _make_external_suite_cls(tmp_path / "ext_suite", "external-ops")

    reg = SuiteRegistry()
    reg.register(ext_cls, distribution="external-pkg")
    assert reg.names() == ("external-ops",)
    assert isinstance(reg.get("external-ops"), ext_cls)
    with pytest.raises(ValueError, match="Duplicate suite registration"):
        reg.register(ext_cls)
    with pytest.raises(ValueError, match="Unknown workflow suite"):
        reg.get("missing")

    class _FakePack:
        id = "custom-mcp"
        source_dir = tmp_path / "ext_pack"

    ep_suite = SimpleNamespace(name="external-ops", load=lambda: ext_cls, dist=SimpleNamespace(name="ext-dist"))
    discovered = discover_suites(entry_points_fn=lambda *, group: [ep_suite])
    assert discovered.names() == ("external-ops",)

    bad_ep = SimpleNamespace(name="wrong-name", load=lambda: ext_cls, dist=None)
    with pytest.raises(ValueError, match="mismatched workflow"):
        discover_suites(entry_points_fn=lambda *, group: [bad_ep])

    ep_iface = SimpleNamespace(name="custom-mcp", load=lambda: _FakePack, dist=SimpleNamespace(name="ext-dist"))
    ifaces = discover_interfaces(entry_points_fn=lambda *, group: [ep_iface])
    assert ifaces.names() == ("custom-mcp",)
    assert isinstance(ifaces.get("custom-mcp"), _FakePack)

    ireg = InterfaceRegistry()
    ireg.register(_FakePack)
    with pytest.raises(ValueError, match="Duplicate interface registration"):
        ireg.register(_FakePack)


def test_revisions_hashes_external_suite_and_interface_across_package_roots(tmp_path: Path):
    suite_root = tmp_path / "external_suite"
    iface_root = tmp_path / "external_iface"
    iface_root.mkdir(parents=True)
    (iface_root / "server.py").write_text("X = 1\n", encoding="utf-8")

    ext_cls = _make_external_suite_cls(suite_root, "external-ops")
    suite = ext_cls()
    iface = SimpleNamespace(id="custom-mcp", source_dir=iface_root)

    rev1 = suite.revisions(harbor_version="0.28.0", interface=iface)
    assert rev1["runner"] == "harbor"
    assert rev1["harbor_version"] == "0.28.0"

    # Mutating either suite code or interface code must change the revision digest.
    (suite_root / "logic.py").write_text("VALUE = 2\n", encoding="utf-8")
    rev2 = suite.revisions(harbor_version="0.28.0", interface=iface)
    assert rev2["workflow_revision"] != rev1["workflow_revision"]

    (iface_root / "server.py").write_text("X = 2\n", encoding="utf-8")
    rev3 = suite.revisions(harbor_version="0.28.0", interface=iface)
    assert rev3["workflow_revision"] != rev2["workflow_revision"]
