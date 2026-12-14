"""CS Coach: dagelijkse supportcheck (alle actieve stores).

Pre-run script van de geplande taak "CS Coach". Rekent uit de read-only agent-API (/support) de reactietijden van
gisteren tegen de week ervoor, de wachtrij (met leeftijd) en hoe vaak AI-concepten worden aangepast. Het model maakt
er een kort Slack-bericht van. Geen klantgegevens: de API geeft die niet.
"""

from __future__ import annotations

import os
import statistics
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from agent_common import NET_ERRORS, call, dashboard, report, stores  # noqa: E402

AGENT = "cs-coach"
SLOW_FACTOR = 1.5  # gisteren trager dan 1,5× de mediaan van de week ervoor
P90_LIMIT_MIN = 24 * 60  # 10% van de klanten wacht langer dan een dag
DRAFT_CHANGE_ALERT, DRAFT_MIN = 0.5, 10  # scenario waarin meer dan de helft van de AI-concepten wordt aangepast


def hm(minutes) -> str:
    if minutes is None:
        return "–"
    m = int(round(float(minutes)))
    return f"{m // 60}u{m % 60:02d}" if m >= 60 else f"{m} min"


def analyse(base: str, token: str, store: dict) -> tuple[list[str], list[dict]]:
    slug = store["slug"]
    data = call(base, token, "support", {"store": slug, "days": 8})
    today = datetime.now(ZoneInfo(store.get("timezone") or "UTC")).date()
    yday = (today - timedelta(days=1)).isoformat()
    days = {d["day"]: d for d in data.get("byDay", [])}
    y = days.get(yday)
    prev = [days[d] for d in sorted(days) if d < yday and days[d].get("median_minutes") is not None]
    base_median = statistics.median(float(d["median_minutes"]) for d in prev) if prev else None

    findings: list[dict] = []
    lines = [f"## Store {store.get('name', slug)} ({slug})"]
    if y:
        lines.append(
            f"Gisteren ({yday}, tijd store): {y['messages']} klantberichten, {y['answered']} beantwoord, "
            f"{y['unanswered']} nog zonder antwoord; eerste reactie mediaan {hm(y['median_minutes'])}, p90 {hm(y['p90_minutes'])}. "
            f"Mediaan van de 7 dagen ervoor: {hm(base_median)}."
        )
        med = float(y["median_minutes"]) if y.get("median_minutes") is not None else None
        if med is not None and base_median and med > SLOW_FACTOR * base_median:
            findings.append({"level": "let_op", "title": "Reactietijd", "flags": [f"mediaan {hm(med)} vs {hm(base_median)} normaal"]})
        if y.get("p90_minutes") is not None and float(y["p90_minutes"]) > P90_LIMIT_MIN:
            findings.append({"level": "let_op", "title": "Trage staart", "flags": [f"p90 {hm(y['p90_minutes'])}"]})
    else:
        lines.append(f"Gisteren ({yday}): geen klantberichten in de data.")

    q = data.get("queue") or {}
    lines.append(
        f"Wachtrij nu: {q.get('waiting', 0)} tickets wachten op ons; {q.get('waiting_over_24h', '?')} langer dan 24 uur, "
        f"{q.get('waiting_over_7d', '?')} langer dan 7 dagen (waarschijnlijk vergeten of af te sluiten); oudste {q.get('oldest_wait_hours', '–')} uur."
    )
    over24 = (q.get("waiting_over_24h") or 0) - (q.get("waiting_over_7d") or 0)
    if over24 > 0:
        findings.append({"level": "let_op", "title": "Wachtrij", "flags": [f"{over24} tickets tussen 1 en 7 dagen zonder antwoord"]})

    lines.append("Per teamlid (8 dagen) | antwoorden | mediaan | p90")
    for a in data.get("byAgent", [])[:8]:
        lines.append(f"{a['agent']} | {a['replies']} | {hm(a['median_minutes'])} | {hm(a['p90_minutes'])}")
    lines.append("Let op: een gedeeld Zoho-account telt als één persoon; vergelijk teamleden daarom voorzichtig.")

    by_scenario: dict[str, dict] = {}
    for d in data.get("drafts", []):
        s = by_scenario.setdefault(d["scenario"], {"ai": 0, "changed": 0, "hand": 0})
        s["ai"] += d["with_ai_draft"]
        s["changed"] += d["draft_changed"]
        s["hand"] += d["written_by_hand"]
    lines.append("AI-concepten per scenario (8 dagen) | met concept | aangepast | zelf geschreven")
    for name, s in sorted(by_scenario.items(), key=lambda kv: -kv[1]["ai"])[:10]:
        rate = s["changed"] / s["ai"] if s["ai"] else None
        lines.append(f"{name} | {s['ai']} | {s['changed']} ({'–' if rate is None else f'{rate:.0%}'}) | {s['hand']}")
        if rate is not None and s["ai"] >= DRAFT_MIN and rate > DRAFT_CHANGE_ALERT:
            findings.append({"level": "let_op", "title": f"Concept {name}", "flags": [f"{rate:.0%} van {s['ai']} AI-concepten aangepast"]})
    for f in findings:
        f["store"] = slug
    return lines, findings


def main() -> None:
    base, token = dashboard()
    print("# CS Coach — invoer (berekend door script, niet aanpassen)")
    print("Reactietijd = van het eerste klantbericht van een reeks tot ons eerste antwoord. Tijden per dag in de tijdzone van de store.")
    print()
    all_findings: list[dict] = []
    for s in stores(base, token):
        try:
            lines, findings = analyse(base, token, s)
        except (*NET_ERRORS, KeyError) as e:
            lines, findings = [f"## Store {s.get('slug')}: FOUT bij ophalen ({e})"], []
        print("\n".join(lines))
        print()
        all_findings += findings
    summary = f"{len(all_findings)} let op" if all_findings else "geen signalen"
    report(base, token, AGENT, "warn" if all_findings else "info", f"Dagelijkse supportcheck: {summary}", {"findings": all_findings[:50]})


if __name__ == "__main__":
    main()
