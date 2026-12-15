"""Supply Chain: check op WinWin en de gesprekken met Ida in Slack (alle actieve stores).

Pre-run script van de geplande taak "Supply Chain" (werkdagen 09:30 Amsterdam). Leest uit de read-only agent-API:
- /ida-slack: de Slack-gesprekken met WinWin, met per vraag van het team of en wanneer Ida antwoordde (Chinese werkuren),
  wat Ida zelf meldde en of het team reageerde. Klantgegevens zijn daar al gemaskeerd.
- /order-issues: de werklijst (vastgelopen pakketten, wachten op Ida, klantmails, meldingen van Ida).
- /supplier: quality checks en quotes.
De eerste run kijkt 30 dagen terug (meekijken: baseline), daarna 14 dagen. Het model maakt er een kort bericht van.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from agent_common import HOME, NET_ERRORS, call, dashboard, report, stores  # noqa: E402

AGENT = "supply-chain"
STATE = HOME / "18vm-state" / "supply-chain-baseline-done"
NO_ANSWER_WH = 24  # vraag aan Ida zonder antwoord na zoveel Chinese werkuren
IN_BETWEEN_WH = 48  # alleen "checking / inquired" en na zoveel werkuren nog geen echt antwoord
REPORT_OPEN_H = 12  # melding van Ida waar het team na zoveel uur nog niet op reageerde
QC_OPEN_DAYS = 7
QUOTE_OPEN_H = 72


def age_h(iso: str | None) -> float | None:
    if not iso:
        return None
    t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return (datetime.now(timezone.utc) - t).total_seconds() / 3600


def short(t: str | None, n: int = 140) -> str:
    t = (t or "").replace("\n", " ")
    return t if len(t) <= n else t[: n - 1] + "…"


def analyse(base: str, token: str, store: dict, days: int) -> tuple[list[str], list[dict]]:
    slug = store["slug"]
    lines = [f"## Store {store.get('name', slug)} ({slug})"]
    findings: list[dict] = []

    # 1. Slack met Ida
    s = call(base, token, "ida-slack", {"store": slug, "days": days})
    t = s.get("totals", {})
    lines.append(
        f"Slack met WinWin ({days} dagen): {t.get('messages', 0)} berichten ({t.get('fromWinwin', 0)} van WinWin). "
        f"{t.get('asks', 0)} vragen van het team: {t.get('answered', 0)} beantwoord, {t.get('onlyInBetween', 0)} alleen een "
        f"tussenbericht, {t.get('noAnswer', 0)} geen antwoord. Antwoordtijd mediaan {t.get('answerWorkHoursMedian', '–')} werkuren "
        f"(eerste reactie {t.get('firstReplyWorkHoursMedian', '–')}). Ida meldde zelf {t.get('idaReports', 0)} problemen, "
        f"{t.get('idaReportsWithoutTeamReaction', 0)} zonder reactie van het team."
    )
    lines.append("Per kanaal | vragen | beantwoord | tussenbericht | geen | mediaan werkuren | p90 | meldingen Ida")
    for c in s.get("channels", [])[:8]:
        if not (c.get("asks") or c.get("idaReports")):
            continue
        lines.append(
            f"#ww-{c['channel']} | {c['asks']} | {c['answered']} | {c['onlyInBetween']} | {c['noAnswer']} | "
            f"{c.get('answerWorkHoursMedian', '–')} | {c.get('answerWorkHoursP90', '–')} | {c.get('idaReports', 0)}"
        )
    stale = [
        a
        for a in s.get("openAsks", [])
        if (a["status"] == "no_answer" and (a.get("waitingWorkHours") or 0) >= NO_ANSWER_WH)
        or (a["status"] == "only_in_between" and (a.get("waitingWorkHours") or 0) >= IN_BETWEEN_WH)
    ]
    if stale:
        lines.append(f"Vragen aan Ida die blijven liggen ({len(stale)}), oudste eerst:")
        for a in stale[:10]:
            what = "geen antwoord" if a["status"] == "no_answer" else f"alleen tussenbericht: \"{short(a.get('idaFirst'), 80)}\""
            lines.append(f"- {', '.join(a['orders'][:4]) or '(geen ordernr)'} · #ww-{a['channel']} · {a['waitingWorkHours']} werkuren · {what} · vraag: \"{short(a['text'], 100)}\"")
        n_none = sum(1 for a in stale if a["status"] == "no_answer")
        n_between = len(stale) - n_none
        if n_none:
            findings.append({"level": "let_op", "title": "Ida antwoordt niet", "flags": [f"{n_none} vragen > {NO_ANSWER_WH} werkuren zonder antwoord"]})
        if n_between:
            findings.append({"level": "let_op", "title": "Ida blijft bij 'checking'", "flags": [f"{n_between} vragen > {IN_BETWEEN_WH} werkuren alleen een tussenbericht"]})
    reports = [r for r in s.get("idaReportsOpen", []) if (r.get("waitingHours") or 0) >= REPORT_OPEN_H]
    if reports:
        lines.append(f"Meldingen van Ida zonder reactie van het team ({len(reports)}):")
        for r in reports[:8]:
            lines.append(f"- {', '.join(r['orders'][:5])} · {r['kind']} · {r['waitingHours']} uur · \"{short(r['text'], 100)}\"")
        findings.append({"level": "let_op", "title": "Melding van Ida ligt stil", "flags": [f"{len(reports)} meldingen > {REPORT_OPEN_H} uur zonder reactie"]})

    # 2. Order Issues-werklijst
    oi = call(base, token, "order-issues", {"store": slug, "days": 14, "limit": 1})
    w = oi.get("work") or {}
    if w:
        lines.append(
            f"Order Issues nu: {w.get('stuck', 0)} vastgelopen (oudste {w.get('stuckOldestNoScanDays', 0)} dagen zonder scan), "
            f"{w.get('waitingForIda', 0)} wachten op Ida ({w.get('reminderDue', 0)} herinnering nodig), {w.get('customerEmailsToSend', 0)} "
            f"klantmails te versturen, {w.get('idaReportsOpen', 0)} meldingen van Ida open, {w.get('movingNothingToDo', 0)} traag maar onderweg."
        )
        if (w.get("reminderDue") or 0) >= 5:
            findings.append({"level": "let_op", "title": "Herinneringen aan Ida", "flags": [f"{w['reminderDue']} vragen > 24 werkuren"]})

    # 3. Quality checks en quotes
    sup = call(base, token, "supplier", {"store": slug, "days": 60})
    qc_open = [q for q in sup.get("qualityChecks", []) if q.get("status") != "done"]
    qc_old = [q for q in qc_open if (age_h(q.get("requested_at")) or 0) >= QC_OPEN_DAYS * 24]
    qc_wh = sum(1 for q in qc_open if q.get("ida_waiting_warehouse"))
    lines.append(
        f"Quality checks open: {len(qc_open)} ({len(qc_old)} langer dan {QC_OPEN_DAYS} dagen, {qc_wh} wachten op het warehouse)."
    )
    if qc_old:
        oldest = max(age_h(q.get("requested_at")) or 0 for q in qc_old) / 24
        findings.append({"level": "let_op", "title": "Quality checks", "flags": [f"{len(qc_old)} open > {QC_OPEN_DAYS} dagen, oudste {oldest:.0f} dagen"]})
    quotes = [q for q in sup.get("quotes", []) if q.get("status") == "asked"]
    q_old = [q for q in quotes if (age_h(q.get("asked_at")) or 0) >= QUOTE_OPEN_H]
    lines.append(f"Quotes open: {len(quotes)} ({len(q_old)} langer dan {QUOTE_OPEN_H} uur).")
    if q_old:
        findings.append({"level": "let_op", "title": "Quotes", "flags": [f"{len(q_old)} gevraagd > {QUOTE_OPEN_H} uur zonder prijs"]})

    for f in findings:
        f["store"] = slug
    return lines, findings


def main() -> None:
    base, token = dashboard()
    first = not STATE.exists()
    days = 30 if first else 14
    print("# Supply Chain — invoer (berekend door script, niet aanpassen)")
    if first:
        print(
            "EERSTE RUN (meekijken): 30 dagen terug als nulmeting. Zet de nulmeting via een pull request in de vault "
            "(`60 Processen/Supply chain met WinWin.md`, sectie 'Gemeten'), en post in #agents een korte samenvatting."
        )
    print("Werkuren = Chinese werkuren (weekend en Chinese feestdagen tellen niet), zoals bij de herinneringen aan Ida.")
    print()
    all_findings: list[dict] = []
    ok = True
    for s in stores(base, token):
        try:
            lines, findings = analyse(base, token, s, days)
        except (*NET_ERRORS, KeyError) as e:
            ok = False
            lines, findings = [f"## Store {s.get('slug')}: FOUT bij ophalen ({e})"], []
        print("\n".join(lines))
        print()
        all_findings += findings
    if first and ok:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(datetime.now(timezone.utc).isoformat())
    summary = f"{len(all_findings)} let op" if all_findings else "geen signalen"
    report(base, token, AGENT, "warn" if all_findings else "info", f"Supply chain check{' (nulmeting)' if first else ''}: {summary}", {"findings": all_findings[:50]})


if __name__ == "__main__":
    main()
