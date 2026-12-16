"""Small, dependency-free YAML editor for Hermes ``config.yaml``.

PyYAML is not available in the host Python and a round-trip would strip every
comment in the operator's config. This module edits the handful of shapes the
config service needs — nested scalars, block scalars and block lists — in
place, preserving ordering and surrounding comments.
"""

from __future__ import annotations

import re

STEP = "  "


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _is_ignorable(line: str) -> bool:
    stripped = line.strip()
    return not stripped or stripped.startswith("#")


def _find_key(lines: list[str], key: str, start: int, end: int, indent: int) -> int:
    want = key + ":"
    for i in range(start, end):
        line = lines[i]
        if _is_ignorable(line) or _indent(line) != indent:
            continue
        if line.strip().startswith(want):
            return i
    return -1


def _block_end(lines: list[str], idx: int) -> int:
    """Index of the first line closing the block opened at ``idx``."""
    key_indent = _indent(lines[idx])
    for j in range(idx + 1, len(lines)):
        line = lines[j]
        if not line.strip():
            continue
        if _indent(line) <= key_indent:
            return j
    return len(lines)


def _find_path(lines: list[str], path: list[str]) -> int | None:
    start, end = 0, len(lines)
    indent = 0
    idx: int | None = None
    for segment in path:
        if not segment:
            return None
        idx = _find_key(lines, segment, start, end, indent)
        if idx == -1:
            return None
        start, end = idx + 1, _block_end(lines, idx)
        indent += len(STEP)
    return idx


def _insert_line_in_parent(lines: list[str], parent: int | None, line: str) -> None:
    if parent is None:
        pos = len(lines)
        while pos > 0 and not lines[pos - 1].strip():
            pos -= 1
        lines.insert(pos, line)
        if pos == len(lines) - 1 and lines[pos + 1 :]:
            lines.insert(pos + 1, "")
        return
    end = _block_end(lines, parent)
    pos = end
    while pos > parent + 1 and not lines[pos - 1].strip():
        pos -= 1
    lines.insert(pos, line)


def _ensure_path(lines: list[str], path: list[str]) -> int:
    start, end = 0, len(lines)
    indent = 0
    parent: int | None = None
    for segment in path:
        idx = _find_key(lines, segment, start, end, indent)
        if idx == -1:
            _insert_line_in_parent(lines, parent, f"{' ' * indent}{segment}:")
            # Recompute the path from scratch after the insertion moved indices.
            return _ensure_path(lines, path)
        parent = idx
        start, end = idx + 1, _block_end(lines, idx)
        indent += len(STEP)
    assert parent is not None
    return parent


def _yaml_unquote(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return (
            value[1:-1]
            .replace('\\"', '"')
            .replace("\\n", "\n")
            .replace("\\\\", "\\")
        )
    return value


def render_scalar(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if text == "":
        return "''"
    lowered = text.lower()
    if (
        re.fullmatch(r"[A-Za-z0-9_./:@+\-]+", text)
        and ": " not in text
        and " #" not in text
        and not text.startswith(("-", ":", "?", "#"))
        and lowered not in {"true", "false", "null", "yes", "no", "on", "off", "~"}
    ):
        return text
    return "'" + text.replace("'", "''") + "'"


def get_scalar(text: str, path: list[str] | str) -> str:
    if isinstance(path, str):
        path = path.split(".")
    lines = text.splitlines()
    idx = _find_path(lines, path)
    if idx is None:
        return ""
    raw = lines[idx].split(":", 1)[1].strip()
    if raw in ("|", ">", "|-", ">-", "|+", ">+"):
        key_indent = _indent(lines[idx])
        content: list[str] = []
        for line in lines[idx + 1 : _block_end(lines, idx)]:
            if line.strip():
                content.append(line[key_indent + 2 :] if len(line) > key_indent + 2 else "")
            else:
                content.append("")
        return "\n".join(content).strip("\n")
    # Strip a trailing inline comment only when it is clearly separated.
    if raw and not (raw.startswith("'") or raw.startswith('"')):
        raw = raw.split(" #", 1)[0].strip()
    return _yaml_unquote(raw)


def get_bool(text: str, path: list[str] | str, default: bool = False) -> bool:
    raw = get_scalar(text, path).strip().lower()
    if raw in ("true", "yes", "on", "1"):
        return True
    if raw in ("false", "no", "off", "0"):
        return False
    return default


def get_list(text: str, path: list[str] | str) -> list[str]:
    if isinstance(path, str):
        path = path.split(".")
    lines = text.splitlines()
    idx = _find_path(lines, path)
    if idx is None:
        return []
    raw = lines[idx].split(":", 1)[1].strip()
    if raw.startswith("["):
        inner = raw[1 : raw.rfind("]")] if "]" in raw else raw[1:]
        return [
            _yaml_unquote(part)
            for part in inner.split(",")
            if part.strip()
        ]
    items: list[str] = []
    for line in lines[idx + 1 : _block_end(lines, idx)]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("- "):
            items.append(_yaml_unquote(stripped[2:]))
        elif stripped == "-":
            items.append("")
    return items


def _replace_children(lines: list[str], idx: int, child_lines: list[str]) -> None:
    key_indent = _indent(lines[idx])
    end = idx + 1
    while end < len(lines):
        line = lines[end]
        if not line.strip():
            end += 1
            continue
        if _indent(line) <= key_indent:
            break
        end += 1
    replacement = child_lines + ([""] if end < len(lines) else [])
    lines[idx + 1 : end] = replacement


def set_scalar(text: str, path: list[str] | str, value: object) -> str:
    if isinstance(path, str):
        path = path.split(".")
    lines = text.splitlines()
    parent_path, key = path[:-1], path[-1]
    idx = _find_path(lines, path)
    if idx is None:
        parent_idx = _ensure_path(lines, parent_path) if parent_path else None
        indent = (_indent(lines[parent_idx]) + len(STEP)) if parent_idx is not None else 0
        _insert_line_in_parent(lines, parent_idx, f"{' ' * indent}{key}: {render_scalar(value)}")
    else:
        indent = _indent(lines[idx])
        lines[idx] = f"{' ' * indent}{key}: {render_scalar(value)}"
    return "\n".join(lines).rstrip("\n") + "\n"


def set_block_scalar(text: str, path: list[str] | str, content: str) -> str:
    if isinstance(path, str):
        path = path.split(".")
    lines = text.splitlines()
    parent_path, key = path[:-1], path[-1]
    idx = _find_path(lines, path)
    if idx is None:
        parent_idx = _ensure_path(lines, parent_path) if parent_path else None
        indent = (_indent(lines[parent_idx]) + len(STEP)) if parent_idx is not None else 0
        _insert_line_in_parent(lines, parent_idx, f"{' ' * indent}{key}: ''")
        idx = _find_path(lines, path)
        assert idx is not None
    key_indent = _indent(lines[idx])
    clean = content.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    child_lines: list[str] = []
    for line in clean.split("\n") if clean else []:
        if line.strip():
            child_lines.append(" " * (key_indent + len(STEP)) + line)
        else:
            child_lines.append("")
    lines[idx] = f"{' ' * key_indent}{key}: |"
    _replace_children(lines, idx, child_lines)
    return "\n".join(lines).rstrip("\n") + "\n"


def set_list(text: str, path: list[str] | str, items: list[str]) -> str:
    if isinstance(path, str):
        path = path.split(".")
    lines = text.splitlines()
    parent_path, key = path[:-1], path[-1]
    idx = _find_path(lines, path)
    if idx is None:
        parent_idx = _ensure_path(lines, parent_path) if parent_path else None
        indent = (_indent(lines[parent_idx]) + len(STEP)) if parent_idx is not None else 0
        _insert_line_in_parent(lines, parent_idx, f"{' ' * indent}{key}: []")
        idx = _find_path(lines, path)
        assert idx is not None
    key_indent = _indent(lines[idx])
    if not items:
        lines[idx] = f"{' ' * key_indent}{key}: []"
        _replace_children(lines, idx, [])
    else:
        lines[idx] = f"{' ' * key_indent}{key}:"
        child_lines = [
            f"{' ' * (key_indent + len(STEP))}- {render_scalar(item)}" for item in items
        ]
        _replace_children(lines, idx, child_lines)
    return "\n".join(lines).rstrip("\n") + "\n"
