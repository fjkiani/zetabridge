#!/usr/bin/env python3
"""CI gate: no live assertion of a withdrawn label anywhere in the tree.

AUDIT_2026-08_HEX section 8, acceptance test 4. A test that pins a withdrawn
value must be DELETED, not updated, so the enforcement cannot live only in a
test that someone can edit alongside the value it pins. This runs the same scan
as a standalone build step.

The pattern, the exemptions and the AST-bounded registry carve-out are imported
from backend/routers/test_audit_remediation.py rather than restated here. Two
copies of a rule drift; one copy cannot.

Exit 0 when clean, 1 with the offending file:line printed otherwise.
"""
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "backend"))

_spec = importlib.util.spec_from_file_location(
    "_audit_rules", _REPO / "backend" / "routers" / "test_audit_remediation.py"
)
_rules = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_rules)

EXTS = {".py", ".ts", ".tsx", ".json", ".md", ".yaml", ".yml", ".sql"}
ROOTS = ("backend", "datasets", "scripts", "docs")


def main() -> int:
    pattern = re.compile(_rules.RETIRED_LABEL_PATTERN)
    registry_span = _rules._withdrawal_registry_lines()
    hits: list[str] = []

    for root in ROOTS:
        base = _REPO / root
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix not in EXTS:
                continue
            rel = path.relative_to(_REPO).as_posix()
            if "node_modules" in rel:
                continue
            if rel in _rules.GREP_EXEMPT:
                continue
            if rel.startswith(_rules.GREP_EXCLUDE_PREFIX):
                continue
            try:
                text = path.read_text(errors="ignore")
            except OSError:
                continue
            for lineno, line in enumerate(text.splitlines(), start=1):
                if not pattern.search(line):
                    continue
                if rel == _rules.WITHDRAWAL_REGISTRY_FILE and lineno in registry_span:
                    continue
                hits.append(f"{rel}:{lineno}: {line.strip()[:160]}")

    if hits:
        print(f"FAIL: {len(hits)} live assertion(s) of a withdrawn label:", file=sys.stderr)
        for h in hits:
            print(f"  {h}", file=sys.stderr)
        print(
            "\nA withdrawn value must be deleted, not restated. If this is a "
            "record of the withdrawal, put it in the registry at "
            f"{_rules.WITHDRAWAL_REGISTRY_FILE}::{_rules.WITHDRAWAL_REGISTRY_NAME}.",
            file=sys.stderr,
        )
        return 1

    print(
        f"OK: no live assertion of a withdrawn label. "
        f"Pattern {_rules.RETIRED_LABEL_PATTERN!r}, "
        f"{len(_rules.GREP_EXEMPT)} exempt document(s), "
        f"registry carve-out {len(registry_span)} line(s)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
