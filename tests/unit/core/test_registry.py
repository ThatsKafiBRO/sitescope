import sys
from pathlib import Path

import pytest

import sitescope.core.rules as rules_package
from sitescope.core.models import Category, RuleResult
from sitescope.core.rules import registry
from sitescope.core.rules.base import Need, RuleContext, Scope


@pytest.fixture(autouse=True)
def empty_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    registry.load_rules()  # real rules import now, not into the patched dict
    monkeypatch.setattr(registry, "_rules", {})


def _rule(
    rule_id: str,
    category: Category = "A",
    scope: Scope = "page",
    needs: frozenset[Need] = frozenset(),
) -> type:
    class Fake:
        id = rule_id
        title = "Fake"

        async def evaluate(self, ctx: RuleContext) -> RuleResult:
            raise NotImplementedError

    Fake.category = category  # type: ignore[attr-defined]
    Fake.scope = scope  # type: ignore[attr-defined]
    Fake.needs = needs  # type: ignore[attr-defined]
    return Fake


def test_register_returns_the_class_and_stores_one_instance() -> None:
    cls = _rule("X1")

    assert registry.register(cls) is cls
    assert [type(r) for r in registry.select()] == [cls]


def test_registering_the_same_id_twice_is_rejected() -> None:
    registry.register(_rule("X1"))

    with pytest.raises(ValueError, match="X1"):
        registry.register(_rule("X1"))


def test_select_filters_by_category_and_scope_in_registration_order() -> None:
    registry.register(_rule("X1", "A", "page"))
    registry.register(_rule("X2", "B", "site"))
    registry.register(_rule("X3", "B", "page"))

    assert [r.id for r in registry.select()] == ["X1", "X2", "X3"]
    assert [r.id for r in registry.select(categories=["B"])] == ["X2", "X3"]
    assert [r.id for r in registry.select(scope="page")] == ["X1", "X3"]
    assert [r.id for r in registry.select(categories=["B"], scope="site")] == ["X2"]
    assert registry.select(categories=[]) == []


def test_needs_for_is_the_union_over_the_selected_categories() -> None:
    registry.register(_rule("X1", "A", needs=frozenset({Need.DOM, Need.AXE})))
    registry.register(_rule("X2", "A", needs=frozenset({Need.DOM, Need.HEADERS})))
    registry.register(_rule("X3", "C", needs=frozenset({Need.PERF})))

    assert registry.needs_for(["A"]) == {Need.DOM, Need.AXE, Need.HEADERS}
    assert registry.needs_for(["A", "C"]) == {
        Need.DOM,
        Need.AXE,
        Need.HEADERS,
        Need.PERF,
    }
    assert registry.needs_for(["E"]) == frozenset()


def test_a_rule_module_dropped_into_the_package_registers_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "zz_dropped.py").write_text(
        "from sitescope.core.rules.registry import register\n"
        "@register\n"
        "class Dropped:\n"
        "    id = 'Z9'\n"
        "    title = 'Dropped'\n"
        "    category = 'E'\n"
        "    scope = 'site'\n"
        "    needs = frozenset()\n"
        "    async def evaluate(self, ctx):\n"
        "        raise NotImplementedError\n"
    )
    monkeypatch.setattr(
        rules_package, "__path__", [*rules_package.__path__, str(tmp_path)]
    )

    try:
        registry.load_rules()
    finally:
        sys.modules.pop("sitescope.core.rules.zz_dropped", None)

    assert [r.id for r in registry.select()] == ["Z9"]
