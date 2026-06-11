"""cli_style smoke tests — value rendering, table assembly."""

from __future__ import annotations

import io

from rich.console import Console
from rich.table import Table

from apps.cli_style import (
    THEME,
    _format_value,
    _humanize_key,
    kv_table,
    list_table,
    print_result,
)


def _render(renderable) -> str:
    buf = io.StringIO()
    Console(
        file=buf, force_terminal=False, color_system=None, width=120, theme=THEME
    ).print(renderable)
    return buf.getvalue()


def test_humanize_key_replaces_underscores() -> None:
    assert _humanize_key("apps_metrics") == "apps metrics"


def test_format_value_handles_none() -> None:
    assert "—" in _format_value(None)


def test_format_value_bool() -> None:
    assert "✔" in _format_value(True)
    assert "✘" in _format_value(False)


def test_format_value_formats_int_with_thousands_sep() -> None:
    assert _format_value(21603) == "21,603"


def test_format_value_treats_unit_floats_as_scores() -> None:
    assert _format_value(0.4321) == "0.4321"


def test_format_value_formats_large_floats() -> None:
    out = _format_value(2250.0)
    assert "2,250" in out


def test_format_value_lists_short_summary() -> None:
    assert _format_value([1, 2, 3]) == "1, 2, 3"
    assert "3 items" in _format_value([{"a": 1}, {"a": 2}, {"a": 3}])


def test_kv_table_renders_with_humanized_keys() -> None:
    table = kv_table("Phase-2", {"apps_metrics": 21603, "tier_1": 11})
    assert isinstance(table, Table)
    out = _render(table)
    assert "apps metrics" in out
    assert "21,603" in out
    assert "Phase-2" in out


def test_list_table_renders_columns_and_rows() -> None:
    table = list_table("Top apps", ["handle", "score"], [["loop-returns", 0.91]])
    out = _render(table)
    assert "handle" in out
    assert "loop-returns" in out
    assert "0.9100" in out  # score column formatted with 4 decimals


def test_print_result_handles_mixed_payload(capsys) -> None:
    payload = {
        "apps": 5,
        "topN": [
            {"rank": 1, "handle": "loop-returns", "score": 0.91},
            {"rank": 2, "handle": "smart-seo", "score": 0.85},
        ],
    }
    print_result("Result", payload)
    out = capsys.readouterr().out
    assert "apps" in out
    assert "rank" in out
    assert "loop-returns" in out
