import re

ANNOTATION = re.compile(r"^\s*@([A-Za-z_][\w.]*)")


def owner_index(methods: list[dict]) -> dict[tuple[str, int], str]:
    return {(m.get("method"), m.get("start_line")): m.get("class") for m in methods or [] if m.get("class")}


def owner_of(name: str | None, start_line: int | None, owners: dict[tuple[str, int], str]) -> str | None:
    return owners.get((name, start_line))


def qualified_name(name: str | None, owner: str | None) -> str:
    if not name:
        return ""
    return f"{owner}.{name}" if owner and "." not in name else name


def annotations(code: str | None, name: str | None) -> list[str]:
    found: list[str] = []
    for line in (code or "").splitlines():
        if name and re.search(rf"\b{re.escape(name)}\s*\(", line):
            break
        match = ANNOTATION.match(line)
        if match and match.group(1) not in found:
            found.append(match.group(1))
    return found
