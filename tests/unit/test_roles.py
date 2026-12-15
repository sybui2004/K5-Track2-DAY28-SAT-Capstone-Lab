import re
from pathlib import Path

from day28.roles import ROLES, TOOL_ROLES, can, visible_min_roles

SPEC = Path(__file__).parents[2] / "docs" / "API-SPEC.md"


def matrix_from_spec():
    rows = [line for line in SPEC.read_text(encoding="utf-8").splitlines() if line.startswith("|")]
    start = next(i for i, r in enumerate(rows) if r.startswith("| Công cụ | viewer"))
    roles = [c.strip() for c in rows[start].strip("|").split("|")][1:]
    matrix = {}
    for row in rows[start + 2:]:
        cells = [c.strip() for c in row.strip("|").split("|")]
        if len(cells) != len(roles) + 1 or not re.match(r"^[a-z_ /]+$", cells[0]):
            break
        for tool in cells[0].split(" / "):
            for role, mark in zip(roles, cells[1:]):
                matrix[(tool, role)] = mark == "✓"
    return matrix


def test_matrix_matches_api_spec():
    expected = matrix_from_spec()
    assert len(expected) == 10 * 4
    assert expected == {(t, r): can(t, r) for t in TOOL_ROLES for r in ROLES}


def test_unknown_tool_or_role_is_denied():
    assert not can("xoa_het", "admin")
    assert not can("read_crm", "root")


def test_visible_min_roles():
    assert visible_min_roles("viewer") == ["viewer"]
    assert visible_min_roles("research") == visible_min_roles("analyst") == ["viewer", "analyst"]
    assert visible_min_roles("admin") == ["viewer", "analyst", "admin"]
