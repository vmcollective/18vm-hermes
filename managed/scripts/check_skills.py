"""Controleert de kop (frontmatter) van elke 18VM-skill.

Hermes slaat een skill stil over als de kop geen geldige YAML is ("Skill niet gevonden"). Dat gebeurde met CS Coach en de
vault-skill (15–18 dec 2026): een dubbele punt in `description` zonder aanhalingstekens. Dit script draait bij elke start
(opstartstap) en kan ook lokaal: `python3 managed/scripts/check_skills.py managed/skills/18vm`.

Gebruikt PyYAML als dat er is; anders een eenvoudige controle op de bekende valkuil. Print per fout één regel en geeft
exitcode 1 als er iets mis is.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None


def head(text: str) -> str | None:
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    return text[3:end] if end > 0 else None


def check(path: Path, expected_prefix: str = "18vm-") -> list[str]:
    fm = head(path.read_text(encoding="utf-8"))
    if fm is None:
        return [f"{path}: geen frontmatter (--- ... ---)"]
    if yaml is not None:
        try:
            data = yaml.safe_load(fm) or {}
        except yaml.YAMLError as e:
            return [f"{path}: YAML ongeldig ({str(e).splitlines()[0]})"]
    else:
        data = {}
        for line in fm.splitlines():
            m = re.match(r"^(\w+):\s*(.*)$", line)
            if not m:
                continue
            key, val = m.groups()
            if val and val[0] not in "\"'[{|>" and ": " in val:
                return [f"{path}: '{key}' bevat ': ' zonder aanhalingstekens"]
            data[key] = val.strip("\"'")
    errs = []
    for key in ("name", "description"):
        if not data.get(key):
            errs.append(f"{path}: '{key}' ontbreekt")
    name = str(data.get("name") or "")
    if name and not name.startswith(expected_prefix):
        errs.append(f"{path}: naam '{name}' begint niet met {expected_prefix}")
    return errs


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "managed/skills/18vm")
    errs: list[str] = []
    for f in sorted(root.glob("*/SKILL.md")):
        errs += check(f)
    for e in errs:
        print(e)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
