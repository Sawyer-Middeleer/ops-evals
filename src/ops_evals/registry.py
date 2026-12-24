"""Entry-point discovery and isolated registries for suites and interface packs."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import metadata
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .suite import EvaluationSuite

SUITE_ENTRY_POINT_GROUP = "ops_evals.suites"
INTERFACE_ENTRY_POINT_GROUP = "ops_evals.interfaces"


@dataclass(frozen=True)
class SuiteRegistration:
    workflow: str
    suite_cls: type[EvaluationSuite]
    distribution: str | None = None


@dataclass(frozen=True)
class InterfaceRegistration:
    id: str
    pack_cls: type[Any]
    distribution: str | None = None


class SuiteRegistry:
    """Isolated registry mapping workflow IDs to EvaluationSuite classes."""

    def __init__(self) -> None:
        self._items: dict[str, SuiteRegistration] = {}

    def register(self, suite_cls: type[EvaluationSuite], *, distribution: str | None = None) -> None:
        workflow = getattr(suite_cls, "workflow", None)
        if not isinstance(workflow, str) or not workflow.strip():
            raise ValueError(f"Suite class {suite_cls!r} must declare a nonempty workflow string")
        if workflow in self._items:
            existing = self._items[workflow]
            raise ValueError(f"Duplicate suite registration for {workflow!r}: {existing.suite_cls!r} vs {suite_cls!r}")
        self._items[workflow] = SuiteRegistration(workflow=workflow, suite_cls=suite_cls, distribution=distribution)

    def get(self, workflow: str) -> EvaluationSuite:
        if workflow not in self._items:
            available = ", ".join(sorted(self._items)) or "(none)"
            raise ValueError(f"Unknown workflow suite: {workflow!r} (available: {available})")
        return self._items[workflow].suite_cls()

    def list(self) -> tuple[SuiteRegistration, ...]:
        return tuple(self._items[key] for key in sorted(self._items))

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._items))


class InterfaceRegistry:
    """Isolated registry mapping interface pack IDs to InterfacePack classes."""

    def __init__(self) -> None:
        self._items: dict[str, InterfaceRegistration] = {}

    def register(self, pack_cls: type[Any], *, distribution: str | None = None) -> None:
        pack_id = getattr(pack_cls, "id", None)
        if not isinstance(pack_id, str) or not pack_id.strip():
            raise ValueError(f"InterfacePack class {pack_cls!r} must declare a nonempty id string")
        if pack_id in self._items:
            existing = self._items[pack_id]
            raise ValueError(f"Duplicate interface registration for {pack_id!r}: {existing.pack_cls!r} vs {pack_cls!r}")
        self._items[pack_id] = InterfaceRegistration(id=pack_id, pack_cls=pack_cls, distribution=distribution)

    def get(self, pack_id: str) -> Any:
        if pack_id not in self._items:
            available = ", ".join(sorted(self._items)) or "(none)"
            raise ValueError(f"Unknown interface pack: {pack_id!r} (available: {available})")
        return self._items[pack_id].pack_cls()

    def list(self) -> tuple[InterfaceRegistration, ...]:
        return tuple(self._items[key] for key in sorted(self._items))

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._items))


def discover_suites(*, entry_points_fn=metadata.entry_points) -> SuiteRegistry:
    """Load installed `ops_evals.suites` entry points; fail fast on collisions or name mismatches."""
    registry = SuiteRegistry()
    for ep in entry_points_fn(group=SUITE_ENTRY_POINT_GROUP):
        suite_cls = ep.load()
        workflow = getattr(suite_cls, "workflow", None)
        if workflow != ep.name:
            raise ValueError(f"Entry point {ep.name!r} loaded {suite_cls!r} with mismatched workflow={workflow!r}")
        dist = ep.dist.name if getattr(ep, "dist", None) is not None else None
        registry.register(suite_cls, distribution=dist)
    return registry


def discover_interfaces(*, entry_points_fn=metadata.entry_points) -> InterfaceRegistry:
    """Load installed `ops_evals.interfaces` entry points; fail fast on collisions or name mismatches."""
    registry = InterfaceRegistry()
    for ep in entry_points_fn(group=INTERFACE_ENTRY_POINT_GROUP):
        pack_cls = ep.load()
        pack_id = getattr(pack_cls, "id", None)
        if pack_id != ep.name:
            raise ValueError(f"Entry point {ep.name!r} loaded {pack_cls!r} with mismatched id={pack_id!r}")
        dist = ep.dist.name if getattr(ep, "dist", None) is not None else None
        registry.register(pack_cls, distribution=dist)
    return registry
