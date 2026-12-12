from types import SimpleNamespace

from app.ui import unchanged_orders_reason


def test_unchanged_orders_explanation_uses_line_and_loss_facts():
    rule = SimpleNamespace(kind="lost_sales_max", params=SimpleNamespace(value=0, units=None))
    comparison = {
        "lines": {"added": 0, "removed": 0, "changed": 0},
        "products": [{"in_scope": True, "lost_before": 0}, {"in_scope": True, "lost_before": 0}],
        "all_products": False,
        "focus_products": 2,
        "cost_delta": 0,
    }
    added = [SimpleNamespace(rule=rule)]
    assert "zero lost sales" in unchanged_orders_reason(comparison, added)
    comparison["lines"]["changed"] = 1
    assert unchanged_orders_reason(comparison, added) is None

    comparison["lines"]["changed"] = 0
    comparison["focus_products"] = 3
    assert unchanged_orders_reason(comparison, added) == (
        "The current orders already satisfy these rules, so no orders need to change."
    )
    comparison["focus_products"] = 2
    comparison["products"][0]["lost_before"] = 1
    assert "zero lost sales" not in unchanged_orders_reason(comparison, added)
