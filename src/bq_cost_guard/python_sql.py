import ast
import re
from pathlib import Path
from typing import NamedTuple

# Uppercase only: lowercase prose such as log messages ("select a user from ...") would be false positives.
SQL_RE = re.compile(r"^\s*(SELECT|WITH)\b.*\bFROM\b", re.DOTALL)
SKIP_DIRS = {".venv", "venv", ".git", "node_modules", "__pycache__", "site-packages"}


class Source(NamedTuple):
    name: str
    sql: str
    # f-strings with interpolated values cannot be dry-run, only linted
    dynamic: bool = False


class _Finder(ast.NodeVisitor):
    def __init__(self) -> None:
        self.found: list[tuple[int, str, bool]] = []

    def _add(self, node: ast.expr, sql: str, dynamic: bool) -> None:
        if SQL_RE.search(sql):
            self.found.append((node.lineno, sql, dynamic))

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str):
            self._add(node, node.value, False)

    def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
        parts = [v.value if isinstance(v, ast.Constant) else "placeholder" for v in node.values]
        dynamic = any(isinstance(v, ast.FormattedValue) for v in node.values)
        self._add(node, "".join(parts), dynamic)


def python_sources(path: Path, name: str) -> list[Source]:
    """SQL-looking string literals and f-strings of a Python file, named `<name>:<line>`."""
    try:
        tree = ast.parse(path.read_text())
    except (SyntaxError, UnicodeDecodeError):
        return []
    finder = _Finder()
    finder.visit(tree)
    return [Source(f"{name}:{line}", sql, dynamic) for line, sql, dynamic in finder.found]
