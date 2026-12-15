"""Supply Chain: check op WinWin en de gesprekken met Ida in Slack (alle actieve stores).

Pre-run script van de geplande taak "Supply Chain" (werkdagen 09:30 Amsterdam). Leest uit de read-only agent-API:
- /ida-slack: de Slack-gesprekken met WinWin, met per vraag van het team of en wanneer Ida antwoordde (Chinese werkuren),
  wat Ida zelf meldde en of het team reageerde. Klantgegevens zijn daar al gemaskeerd.
- /order-issues: de werklijst (vastgelopen pakketten, wachten op Ida, klantmails, meldingen van Ida).
- /supplier: quality checks en quotes.
- /product-pnl + /campaigns: welke producten al langer live staan en echt verkopen, en of hun kostprijs (COGS) en quality
  check al hard zijn. Die "schalers" komen bovenaan een prioriteitenlijst voor WinWin (Rami, 15-12-2026: niet schalen op
  gebakken lucht).
De eerste run kijkt 30 dagen terug (meekijken: baseline), daarna 14 dagen. Het model maakt er een kort bericht van.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from agent_common import HOME, NET_ERRORS, call, dashboard, report, stores  # noqa: E402

AGENT = "supply-chain"
STATE = HOME / "18vm-state" / "supply-chain-baseline-done"
NO_ANSWER_WH = 24  # vraag aan Ida zonder antwoord na zoveel Chinese werkuren
IN_BETWEEN_WH = 48  # alleen "checking / inquired" en na zoveel werkuren nog geen echt antwoord
REPORT_OPEN_H = 12  # melding van Ida waar het team na zoveel uur nog niet op reageerde
QC_OPEN_DAYS = 7
QUOTE_OPEN_H = 72

# Prioriteit voor WinWin (Rami 15-12-2026): producten die langer live staan en duidelijk meer verkopen dan de rest
# moeten als eerste een harde kostprijs en een quality check hebben.
PRIO_STATE = HOME / "18vm-state" / "supply-chain-priority.json"
LIVE_MIN_DAYS = 7  # eerste Meta-spend minstens zoveel dagen geleden
SCALER_MIN_UNITS = 10  # verkochte stuks in 14 dagen, minimaal ...
SCALER_X_MEDIAN = 2  # ... en minstens 2x de mediaan van de verkopende producten
SCALER_TOP_SPEND = 5  # of bij de top 5 Meta-spend van de laatste 7 dagen
QC_FROM_UNITS = 5  # het dashboard vraagt een QC vanaf 5 verkochte stuks
INVOICE_LAG_MIN = 3  # orders van 7+ dagen oud zonder WinWin-factuur, minimaal ...
INVOICE_LAG_SHARE = 0.3  # ... en minstens 30% van die orders


def age_h(iso: str | None) -> float | None:
    if not iso:
        return None
    t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return (datetime.now(timezone.utc) - t).total_seconds() / 3600


def short(t: str | None, n: int = 140) -> str:
    t = (t or "").replace("\n", " ")
    return t if len(t) <= n else t[: n - 1] + "…"


def first_name(title: str | None) -> str:
    return (title or "?").split("|")[0].strip()


def priority(base: str, token: str, slug: str, currency: str) -> tuple[list[str], list[dict], dict]:
    """Schalers (langer live, duidelijk meer verkopen) waarvan de kostprijs of de quality check nog niet hard is."""
    pnl14 = call(base, token, "product-pnl", {"store": slug, "days": 14}).get("products", [])
    # Orders van 7 tot 60 dagen oud: wat daarvan nog niet op een WinWin-factuur staat, loopt achter.
    pnl_old = {r["productId"]: r for r in call(base, token, "product-pnl", {"store": slug, "days": 60, "minAgeDays": 7}).get("products", [])}
    camps = call(base, token, "campaigns", {"store": slug, "days": 90}).get("campaigns", [])
    sup = call(base, token, "supplier", {"store": slug, "days": 365})

    today = date.today()
    first_spend: dict[str, str] = {}
    spend7: dict[str, float] = {}
    active: set[str] = set()
    for c in camps:
        pid = c.get("productId")
        if not pid:
            continue
        if c.get("status") == "ACTIVE":
            active.add(pid)
        for d in c.get("days", []):
            if not d.get("spend"):
                continue
            day = str(d["date"])[:10]
            if pid not in first_spend or day < first_spend[pid]:
                first_spend[pid] = day
            if (today - date.fromisoformat(day)).days <= 7:
                spend7[pid] = spend7.get(pid, 0) + float(d["spend"])

    def live_days(pid: str) -> int | None:
        return (today - date.fromisoformat(first_spend[pid])).days if pid in first_spend else None

    selling = [r for r in pnl14 if (r.get("units") or 0) > 0]
    med = statistics.median([r["units"] for r in selling]) if selling else 0
    unit_bar = max(SCALER_MIN_UNITS, SCALER_X_MEDIAN * med)
    top_spend = {pid for pid, _ in sorted(spend7.items(), key=lambda kv: -kv[1])[:SCALER_TOP_SPEND] if spend7[pid] > 0}

    qcs: dict[str, list[dict]] = {}
    for q in sup.get("qualityChecks", []):
        qcs.setdefault(q["product_id"], []).append(q)
    quotes: dict[str, dict] = {}
    for q in sup.get("quotes", []):
        quotes.setdefault(q["product_id"], q)  # nieuwste eerst

    rows = []
    for r in pnl14:
        pid = r["productId"]
        live = live_days(pid)
        units = r.get("units") or 0
        if live is None or live < LIVE_MIN_DAYS or (r.get("status") or "").lower() == "archived":
            continue
        if not (units >= unit_bar or pid in top_spend):
            continue
        gaps: list[tuple[int, str, str]] = []  # (gewicht, sleutel, tekst)
        src = r.get("cogsSource") or {}
        old = (pnl_old.get(pid) or {}).get("cogsSource") or {}
        old_orders = sum(old.values()) if old else 0
        q = quotes.get(pid)
        if src.get("missing"):
            gaps.append((3, "cogs_missing", f"geen kostprijs bij {src['missing']} van {r.get('orders', 0)} orders"))
        elif not src.get("invoiced") and not old.get("invoiced") and not src.get("estimated"):
            extra = ""
            if q and q.get("status") == "asked":
                extra = f", quote gevraagd {(age_h(q.get('asked_at')) or 0) / 24:.0f} dagen geleden"
            elif q and q.get("status") == "quoted":
                extra = ", alleen een quote"
            gaps.append((2, "never_invoiced", "nog nooit op een WinWin-factuur, kostprijs is een schatting" + extra))
        if old.get("estimated", 0) >= INVOICE_LAG_MIN and old_orders and old["estimated"] / old_orders >= INVOICE_LAG_SHARE:
            gaps.append((1, "invoice_lag", f"{old['estimated']} van {old_orders} orders (7+ dagen oud) nog niet gefactureerd"))
        hist = sorted(qcs.get(pid, []), key=lambda x: x.get("requested_at") or "", reverse=True)
        done = [x for x in hist if x.get("status") == "done"]
        open_qc = [x for x in hist if x.get("status") != "done"]
        if open_qc:
            w = (age_h(open_qc[0].get("requested_at")) or 0) / 24
            note = " (Ida: nog niet in het warehouse)" if open_qc[0].get("ida_waiting_warehouse") else ""
            gaps.append((2 if w >= QC_OPEN_DAYS else 1, "qc_open", f"quality check {w:.0f} dagen open{note}"))
        elif not done and units >= QC_FROM_UNITS:
            gaps.append((3, "qc_none", "geen quality check aangevraagd"))
        if not gaps:
            continue
        # Eerst wat het meeste geld en de meeste verkopen raakt, gewogen naar hoe zwaar het gat is.
        impact = spend7.get(pid, 0) + units * 100  # Meta-spend 7 d (centen) + 1 dollar/euro per verkocht stuk als vangnet
        score = (max(g[0] for g in gaps) * impact, units)
        rows.append({
            "pid": pid, "name": first_name(r.get("title")), "title": r.get("title"), "live": live, "units": units,
            "orders": r.get("orders", 0), "spend7": spend7.get(pid, 0), "active": pid in active,
            "qcScore": done[0].get("score") if done else None, "gaps": gaps, "score": score,
        })
    rows.sort(key=lambda x: x["score"], reverse=True)

    # Hoe lang staat elk gat al op de lijst? (meer druk naarmate het langer duurt)
    try:
        state = json.loads(PRIO_STATE.read_text()) if PRIO_STATE.exists() else {}
    except ValueError:
        state = {}
    seen = state.get(slug, {})
    new_seen: dict[str, str] = {}
    for x in rows:
        for _, key, _ in x["gaps"]:
            k = f"{x['pid']}:{key}"
            new_seen[k] = seen.get(k, today.isoformat())
    state[slug] = new_seen

    money = lambda c: f"{round((c or 0) / 100):,} {currency}"
    lines = [
        f"Prioriteit voor WinWin: schalers (live ≥ {LIVE_MIN_DAYS} dagen en ≥ {unit_bar:g} stuks in 14 dagen = max({SCALER_MIN_UNITS}, "
        f"{SCALER_X_MEDIAN}× mediaan {med:g}), of top {SCALER_TOP_SPEND} Meta-spend 7 dagen) zonder harde kostprijs of quality check: {len(rows)}."
    ]
    if not rows:
        lines.append("- Alle schalers hebben een gefactureerde kostprijs en een quality check.")
    findings = []
    for i, x in enumerate(rows[:8], 1):
        since = min(new_seen[f"{x['pid']}:{g[1]}"] for g in x["gaps"])
        on_list = (today - date.fromisoformat(since)).days
        qc = f", QC-score {x['qcScore']}" if x["qcScore"] else ""
        lines.append(
            f"{i}. {x['name']} · live {x['live']} d · {x['units']} stuks / {x['orders']} orders in 14 d · Meta 7 d {money(x['spend7'])}"
            f"{' · campagne actief' if x['active'] else ''}{qc} · op deze lijst sinds {since} ({on_list} d) · "
            + "; ".join(g[2] for g in x["gaps"])
        )
        level = "alarm" if any(g[1] in ("cogs_missing", "qc_none") for g in x["gaps"]) and x["spend7"] > 0 else "let_op"
        findings.append({"level": level, "title": f"Schaler zonder harde COGS/QC: {x['name']}", "flags": [g[2] for g in x["gaps"]], "daysOnList": on_list})
    if rows:
        top = rows[:5]
        need = lambda keys: [x["name"] for x in top if {g[1] for g in x["gaps"]} & keys]
        msgs = [
            ("#ww-quality-check (liefst via Quality Check in het dashboard → Post to Slack, dan telt hij mee)",
             need({"qc_none", "qc_open"}), "could you please prioritize the QC photos + size chart measured in inches for these best sellers?"),
            ("#ww-quotes (founders)", need({"cogs_missing", "never_invoiced"}),
             "could you please send the all-in price per piece (sourcing + fee) for these best sellers first?"),
            ("#ww-invoices (founders)", need({"invoice_lag"}),
             "several shipped orders of these best sellers are not on an invoice yet. Could you please send those invoices?"),
        ]
        lines.append("Kant-en-klaar voor Slack, per kanaal (het team plakt het zelf; Hermes stuurt niets naar WinWin):")
        for channel, names, ask in msgs:
            if names:
                listed = " ".join(f"{i}. {n}" for i, n in enumerate(names, 1))
                lines.append(f"  - {channel}: Hi @Ida, {ask} {listed}. Thank you!")
    return lines, findings, state


PRIO_STATE_NEW: dict = {}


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

    # 4. Prioriteit: schalers eerst
    prio_lines, prio_findings, prio_state = priority(base, token, slug, store.get("currency", ""))
    lines += prio_lines
    findings += prio_findings
    PRIO_STATE_NEW.update(prio_state)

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
    if ok and PRIO_STATE_NEW:
        PRIO_STATE.parent.mkdir(parents=True, exist_ok=True)
        PRIO_STATE.write_text(json.dumps(PRIO_STATE_NEW))
    if first and ok:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(datetime.now(timezone.utc).isoformat())
    summary = f"{len(all_findings)} let op" if all_findings else "geen signalen"
    report(base, token, AGENT, "warn" if all_findings else "info", f"Supply chain check{' (nulmeting)' if first else ''}: {summary}", {"findings": all_findings[:50]})


if __name__ == "__main__":
    main()
