"""Ma trận quyền: nơi duy nhất khai báo. Test so từng ô với bảng trong docs/API-SPEC.md."""

ROLES = ("viewer", "analyst", "admin", "research")

_EVERYONE = frozenset(ROLES)
_PEOPLE = frozenset({"viewer", "analyst", "admin"})
_STAFF = frozenset({"analyst", "admin"})

TOOL_ROLES: dict[str, frozenset[str]] = {
    "describe_dataset": _EVERYONE,
    "read_crm": _PEOPLE,
    "read_erp": _STAFF,
    "query_gold": _PEOPLE,
    "get_lineage": _PEOPLE,
    "search_documents": _EVERYONE,
    "get_document": _EVERYONE,
    "create_credit_request": _STAFF,
    "run_python": _PEOPLE,
    "ask_research_agent": _STAFF,
}

APPROVER_ROLES = _STAFF

_LEVELS = ("viewer", "analyst", "admin")
# Chỉ analyst và admin gọi được research-agent, nên vai trò research đọc tới mức analyst.
_LEVEL_OF = {"viewer": 0, "analyst": 1, "research": 1, "admin": 2}


def can(tool: str, role: str) -> bool:
    return role in TOOL_ROLES.get(tool, frozenset())


def visible_min_roles(role: str) -> list[str]:
    """Các giá trị `min_role` của tài liệu mà vai trò này được đọc."""
    return list(_LEVELS[: _LEVEL_OF[role] + 1])
