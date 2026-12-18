import ast
import re
from pathlib import Path
from typing import NamedTuple

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

# Uppercase keywords are a strong signal on their own.
UPPERCASE_RE = re.compile(r"^\s*(SELECT|WITH)\b.*\bFROM\b", re.DOTALL)
LOOSE_RE = re.compile(r"^\s*(select|with)\b.*\bfrom\b", re.IGNORECASE | re.DOTALL)
# Lowercase needs more evidence than a log message such as "select a thing from the user".
STRUCTURE = (exp.Where, exp.Join, exp.Group, exp.Order, exp.Limit, exp.Parameter)
SKIP_DIRS = {".venv", "venv", ".git", "node_modules", "__pycache__", "site-packages"}


class Source(NamedTuple):
    name: str
    sql: str
    # f-strings with interpolated values cannot be dry-run, only linted
    dynamic: bool = False


def looks_like_sql(text: str) -> bool:
    if UPPERCASE_RE.search(text):
        return True
    if not LOOSE_RE.search(text):
        return False
    try:
        tree = sqlglot.parse_one(text, dialect="bigquery")
    except SqlglotError:
        return False
    qualified = any(t.db for t in tree.find_all(exp.Table))
    return qualified or any(tree.find(kind) for kind in STRUCTURE)


class _Finder(ast.NodeVisitor):
    def __init__(self) -> None:
        self.found: list[tuple[int, str, bool]] = []

    def _add(self, node: ast.expr, sql: str, dynamic: bool) -> None:
        if looks_like_sql(sql):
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
