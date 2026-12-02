import json
import re
from collections import Counter
from pathlib import Path

from .reporters import FileResult

VERSION = 1


def _file_key(path: str) -> str:
    """`app.py:42` and `app.py:57` count together: line numbers shift too easily to be an identity."""
    return re.sub(r":\d+$", "", path)


def count_issues(results: list[FileResult]) -> dict[str, dict[str, int]]:
    counts: dict[str, Counter[str]] = {}
    for r in results:
        for issue in r.issues:
            counts.setdefault(_file_key(r.path), Counter())[issue.rule] += 1
    return {path: dict(sorted(rules.items())) for path, rules in sorted(counts.items())}


def write(results: list[FileResult], file: Path) -> int:
    """Record the current issues as accepted. Returns the number of recorded issues."""
    counts = count_issues(results)
    file.write_text(json.dumps({"version": VERSION, "issues": counts}, indent=2) + "\n")
    return sum(n for rules in counts.values() for n in rules.values())


def load(file: Path) -> dict[str, dict[str, int]]:
    data = json.loads(file.read_text())
    if data.get("version") != VERSION:
        raise ValueError(f"Unsupported baseline version in {file}")
    return data["issues"]


def apply(results: list[FileResult], accepted: dict[str, dict[str, int]]) -> int:
    """Drop the issues covered by the baseline (per file and rule, up to the recorded count).

    Returns the number of hidden issues. A file that gets worse, with more issues of a rule than recorded, still
    reports the extra ones.
    """
    remaining = {path: Counter(rules) for path, rules in accepted.items()}
    hidden = 0
    for r in results:
        allowed = remaining.get(_file_key(r.path), Counter())
        kept = []
        for issue in r.issues:
            if allowed[issue.rule] > 0:
                allowed[issue.rule] -= 1
                hidden += 1
            else:
                kept.append(issue)
        r.issues = kept
    return hidden
