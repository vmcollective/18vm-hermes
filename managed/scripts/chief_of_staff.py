"""Chief of Staff: weekinvoer (vrijdag).

Pre-run script van de geplande taak "Chief of Staff". Verzamelt wat de andere agents deze week vonden:
- hun meldingen via de agent-API (/activity, 7 dagen);
- wat er deze week in de vault (main) veranderde: bottleneck-lijsten, learnings, beslissingen, processen;
- de open pull requests op de vault die op goedkeuring wachten.
Het model maakt er één weekoverzicht van. Het script leest alleen; de werkmap van de vault blijft ongemoeid
(alleen `git fetch`, lezen met `git show origin/main:<pad>`).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from agent_common import HOME, NET_ERRORS, call, dashboard, report, secret  # noqa: E402

AGENT = "chief-of-staff"
VAULT = HOME / "18vm-brain"
WATCH_DIRS = ("60 Processen", "20 Learnings", "30 Beslissingen", "00 Playbook")
MAX_FILES, MAX_CHARS = 8, 3500


def git(*args: str) -> str:
    r = subprocess.run(["git", "-C", str(VAULT), *args], capture_output=True, text=True, timeout=90)
    return r.stdout if r.returncode == 0 else ""


def vault_week() -> list[str]:
    if not (VAULT / ".git").exists():
        return ["Vault niet gevonden op de server."]
    git("fetch", "--quiet", "origin", "main")
    log = git("log", "origin/main", "--since=7 days ago", "--name-only", "--pretty=format:@@%h %ad %s", "--date=short")
    commits, changed = [], []
    for line in log.splitlines():
        if line.startswith("@@"):
            commits.append(line[2:])
        elif line.strip() and line.endswith(".md") and line.startswith(WATCH_DIRS) and line not in changed:
            changed.append(line)
    out = [f"Commits op main deze week: {len(commits)}"] + [f"- {c}" for c in commits[:25]]
    out.append("")
    out.append(f"Gewijzigde notities in {', '.join(WATCH_DIRS)}: {len(changed)}")
    for path in changed[:MAX_FILES]:
        text = git("show", f"origin/main:{path}")
        if not text:
            continue  # intussen verwijderd
        cut = text[:MAX_CHARS] + ("\n[... ingekort]" if len(text) > MAX_CHARS else "")
        out += ["", f"### {path}", cut]
    if len(changed) > MAX_FILES:
        out.append(f"(+{len(changed) - MAX_FILES} andere gewijzigde notities: {', '.join(changed[MAX_FILES:MAX_FILES + 10])})")
    return out


def open_prs() -> list[str]:
    token = secret("VAULT_GITHUB_TOKEN")
    repo = secret("VAULT_REPO") or "vmcollective/18vm-brain"
    if not token:
        return ["Open pull requests: onbekend (geen vault-token)."]
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/pulls?state=open&per_page=30",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            prs = json.loads(r.read().decode())
    except NET_ERRORS as e:
        return [f"Open pull requests: ophalen mislukt ({e})."]
    out = [f"Open pull requests op de vault (wachten op Rami of Nick): {len(prs)}"]
    for p in prs:
        out.append(f"- #{p['number']} {p['title']} (sinds {p['created_at'][:10]}) {p['html_url']}")
    return out


def main() -> None:
    base, token = dashboard()
    print("# Chief of Staff — weekinvoer (verzameld door script)")
    print()
    print("## Meldingen van de agents (7 dagen, via het dashboard)")
    try:
        act = call(base, token, "activity", {"days": 7}).get("activity", [])
    except NET_ERRORS as e:
        act = []
        print(f"FOUT bij ophalen van de meldingen ({e}).")
    per_agent = Counter(a["agent"] for a in act)
    print("Aantal per agent: " + (", ".join(f"{k} {v}" for k, v in per_agent.items()) or "geen"))
    for a in act:
        if a.get("severity") == "info" and not (a.get("data") or {}).get("findings"):
            continue
        print(f"- {a['created_at'][:16]} {a['agent']} [{a['severity']}] {a['title']}")
        for f in ((a.get("data") or {}).get("findings") or [])[:6]:
            if isinstance(f, dict):
                print(f"    · {f.get('level')} {f.get('title')}: {'; '.join(map(str, f.get('flags') or []))}")
    print()
    print("## Vault deze week")
    print("\n".join(vault_week()))
    print()
    print("## Wacht op goedkeuring")
    print("\n".join(open_prs()))
    report(base, token, AGENT, "info", f"Weekinvoer verzameld: {len(act)} meldingen van {len(per_agent)} agents",
           {"perAgent": dict(per_agent)})


if __name__ == "__main__":
    main()
