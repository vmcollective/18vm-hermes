"""Profit Guard: dagelijkse risicocheck per product (alle actieve stores).

Draait vóór het model als pre-run script van de geplande taak "Profit Guard". Haalt via de read-only
agent-API van het dashboard de refund- en chargebackrate per product en de Meta-cijfers van de laatste
7 dagen op, rekent de signalen uit en print een compacte tabel. Het model maakt daar het Slack-bericht van.

De berekening staat hier (en niet bij het model), zodat de cijfers altijd hetzelfde en controleerbaar zijn.
Daarna meldt het script zijn bevindingen bij het dashboard (agentpagina). Lukt dat niet, dan gaat de rest door.

Alleen standaardbibliotheek. Geen schrijfacties behalve dat ene activiteitsbericht aan het dashboard.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

AGENT = "profit-guard"

# Grenzen: dezelfde als het dashboard (chargeback-rate.ts, quality-check.ts) voor "alarm",
# lager voor "let op". Rates tellen orders (niet bedragen), per orderdatum.
CB_ALARM, CB_WATCH, CB_MIN = 0.02, 0.015, 3
REFUND_ALARM, REFUND_WATCH, REFUND_MIN = 0.15, 0.10, 3
BASE_BE = 1.4  # norm 18VM: break-even ROAS 1.35–1.4 zonder transactiekosten (bovenkant)
MARGIN = float(os.environ.get("PROFIT_GUARD_MARGIN", "0.62"))  # marge vóór ads incl. gemiddelde refunds/CB (ROAS-onderzoek 13-12)
MIN_SPEND_SHARE = 0.03  # producten onder 3% van de spend van 7 dagen alleen bij alarm tonen
MAX_ROWS = 15


def config() -> tuple[str, str]:
    url = os.environ.get("DASHBOARD_API_URL", "").strip()
    token = os.environ.get("DASHBOARD_API_TOKEN", "").strip()
    if not (url and token):
        # Hermes houdt eigen geheimen buiten subprocessen; de opstartstap zet ze daarom ook in dit bestand.
        home = Path(os.environ.get("HERMES_HOME", "/opt/data"))
        f = home / "18vm-secrets" / "dashboard.env"
        if f.exists():
            for line in f.read_text().splitlines():
                key, _, val = line.partition("=")
                if key == "DASHBOARD_API_URL" and not url:
                    url = val.strip()
                if key == "DASHBOARD_API_TOKEN" and not token:
                    token = val.strip()
    if not (url and token):
        print("FOUT: DASHBOARD_API_URL of DASHBOARD_API_TOKEN ontbreekt. Meld dit aan Rami (Railway-variabelen).")
        sys.exit(0)
    return url.rstrip("/"), token


def call(base: str, token: str, path: str, params: dict | None = None, body: dict | None = None):
    q = ("?" + urllib.parse.urlencode(params)) if params else ""
    req = urllib.request.Request(
        f"{base}/{path}{q}",
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST" if body is not None else "GET",
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def money(cents: float, cur: str) -> str:
    sign = {"USD": "$", "EUR": "€", "GBP": "£"}.get(cur, "")
    v = round((cents or 0) / 100)
    neg = "-" if v < 0 else ""
    return f"{neg}{sign}{abs(v):,}" if sign else f"{v:,} {cur}"


def pct(x) -> str:
    return "–" if x is None else f"{x * 100:.1f}%"


def analyse(base: str, token: str, store: dict) -> tuple[list[str], list[dict]]:
    slug, cur = store["slug"], store["currency"]
    risk = call(base, token, "product-risk", {"store": slug, "days": 180})
    camps = call(base, token, "campaigns", {"store": slug, "days": 7})
    # Echte winst per product (/product-pnl, dashboard 15-12-2026): 30 dagen voor de winst, en break-even uit orders van
    # minstens 30 dagen oud (refunds volgroeid). Ontbreekt het endpoint nog, dan blijft de schatting met MARGIN.
    pnl30, pnl_be = {}, {}
    try:
        pnl30 = {r["productId"]: r for r in call(base, token, "product-pnl", {"store": slug, "days": 30}).get("products", [])}
        pnl_be = {r["productId"]: r for r in call(base, token, "product-pnl", {"store": slug, "days": 120, "minAgeDays": 30}).get("products", [])}
    except (urllib.error.URLError, TimeoutError, ValueError):
        pass

    # Meta van 7 dagen per product (platform-claimed omzet; zelfde koppeling als het dashboard).
    meta: dict[str, dict] = {}
    for c in camps.get("campaigns", []):
        pid = c.get("productId")
        if not pid:
            continue
        m = meta.setdefault(pid, {"spend": 0.0, "value": 0.0, "title": c.get("productTitle")})
        m["spend"] += c.get("spend") or 0
        m["value"] += c.get("purchaseValue") or 0
    total_spend = sum(m["spend"] for m in meta.values())

    products = risk.get("products", [])
    orders_all = sum(p.get("orders") or 0 for p in products)
    ref_all = sum(p.get("refundedOrders") or 0 for p in products)
    cb_all = sum(p.get("chargebackOrders") or 0 for p in products)
    store_loss = (ref_all + cb_all) / orders_all if orders_all else 0.0

    rows, findings = [], []
    for p in products:
        pid = p["productId"]
        m = meta.get(pid, {"spend": 0.0, "value": 0.0})
        spend7 = m["spend"]
        if spend7 <= 0:
            continue  # alleen producten die nu geld krijgen
        share = spend7 / total_spend if total_spend else 0
        rr, cr = p.get("refundRate"), p.get("chargebackRate")
        n_ref, n_cb = p.get("refundedOrders") or 0, p.get("chargebackOrders") or 0
        roas = (m["value"] / spend7) if spend7 else None

        loss = (rr or 0) + (cr or 0)
        extra = max(0.0, loss - store_loss)
        be = BASE_BE * MARGIN / (MARGIN - extra) if MARGIN - extra > 0.1 else None
        be_src = "schatting"
        mature = pnl_be.get(pid) or {}
        if mature.get("breakEvenMetaRoas") and (mature.get("orders") or 0) >= 20:
            be, be_src = mature["breakEvenMetaRoas"], "echt"  # alle kosten, volgroeide refunds, in Meta-ROAS
        p30 = pnl30.get(pid) or {}
        profit30 = p30.get("contribution")

        flags, level = [], None
        if cr is not None and n_cb >= CB_MIN and cr >= CB_ALARM:
            flags.append(f"chargebacks {pct(cr)} ({n_cb})"); level = "alarm"
        elif cr is not None and n_cb >= CB_MIN and cr >= CB_WATCH:
            flags.append(f"chargebacks {pct(cr)} ({n_cb})"); level = level or "let_op"
        if rr is not None and n_ref >= REFUND_MIN and rr >= REFUND_ALARM:
            flags.append(f"refunds {pct(rr)} ({n_ref})"); level = "alarm"
        elif rr is not None and n_ref >= REFUND_MIN and rr >= REFUND_WATCH:
            flags.append(f"refunds {pct(rr)} ({n_ref})"); level = level or "let_op"
        if roas is not None and be is not None and roas < be and share >= MIN_SPEND_SHARE:
            flags.append(f"Meta-ROAS 7d {roas:.2f} onder {'BE' if be_src == 'echt' else 'geschatte BE'} {be:.2f}"); level = level or "let_op"
        if profit30 is not None and profit30 < 0 and share >= MIN_SPEND_SHARE:
            flags.append(f"winst 30d negatief ({money(profit30, cur)})"); level = level or "let_op"
        if (p.get("openDisputes") or 0) >= 5:
            flags.append(f"{p['openDisputes']} open disputes")
            level = level or "let_op"

        if not flags and share < 0.10:
            continue
        if level is None and share < MIN_SPEND_SHARE:
            continue
        title = p.get("title") or m.get("title") or pid
        rows.append({
            "title": title, "level": level or "ok", "share": share, "spend7": spend7, "roas": roas, "be": be,
            "rr": rr, "cr": cr, "n_ref": n_ref, "n_cb": n_cb, "orders": p.get("orders") or 0,
            "open": p.get("openDisputes") or 0, "flags": flags, "be_src": be_src, "profit30": profit30,
            "cogs_missing": (p30.get("cogsSource") or {}).get("missing") or 0,
        })
        if level:
            findings.append({
                "store": slug, "productId": pid, "title": title, "level": level, "flags": flags,
                "spend7d": round(spend7), "spendShare7d": round(share, 3),
                "roas7d": round(roas, 2) if roas is not None else None, "breakEven": round(be, 2) if be else None,
                "breakEvenSource": be_src, "profit30d": profit30,
                "refundRate": rr, "chargebackRate": cr,
            })

    order = {"alarm": 0, "let_op": 1, "ok": 2}
    rows.sort(key=lambda r: (order[r["level"]], -r["spend7"]))
    lines = [
        f"## Store {store.get('name', slug)} ({slug}, {cur})",
        f"Meta-spend 7 dagen: {money(total_spend, cur)}. Gemiddeld refund+chargeback per order (180 d): {pct(store_loss)}.",
        "niveau | product | aandeel spend 7d | spend 7d | Meta-ROAS 7d | BE (echt/schatting) | winst 30d | refunds | chargebacks | open disputes | orders 180d",
    ]
    for r in rows[:MAX_ROWS]:
        lines.append(" | ".join([
            r["level"], r["title"], f"{r['share'] * 100:.0f}%", money(r["spend7"], cur),
            "–" if r["roas"] is None else f"{r['roas']:.2f}", "–" if r["be"] is None else f"{r['be']:.2f} ({r['be_src']})",
            "–" if r["profit30"] is None else money(r["profit30"], cur) + (f" ({r['cogs_missing']} orders zonder kostprijs)" if r["cogs_missing"] else ""),
            f"{pct(r['rr'])} ({r['n_ref']})", f"{pct(r['cr'])} ({r['n_cb']})", str(r["open"]), str(r["orders"]),
        ]))
    if len(rows) > MAX_ROWS:
        lines.append(f"(+{len(rows) - MAX_ROWS} producten zonder signaal weggelaten)")
    if not rows:
        lines.append("Geen producten met spend in de laatste 7 dagen.")
    return lines, findings


def main() -> None:
    base, token = config()
    try:
        stores = call(base, token, "stores").get("stores", [])
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        print(f"FOUT: dashboard niet bereikbaar ({e}). Geen analyse vandaag.")
        return
    print("# Profit Guard — invoer (berekend door script, niet aanpassen)")
    print(f"Norm break-even {BASE_BE} (bovenkant 1.35–1.4). Geschatte BE per product = {BASE_BE} × {MARGIN} / "
          f"({MARGIN} − (refund+CB-rate product − gemiddelde store)). Alarm: chargebacks ≥ {CB_ALARM:.0%} of refunds ≥ "
          f"{REFUND_ALARM:.0%} (min. {CB_MIN} gevallen). Let op: ≥ {CB_WATCH:.1%} / ≥ {REFUND_WATCH:.0%}, of Meta-ROAS 7d onder de geschatte BE.")
    print("BE 'echt' = /product-pnl: alle kosten (echte COGS, fees, refunds, chargebacks) uit orders van 30–120 dagen oud, uitgedrukt in "
          "Meta-ROAS; 'schatting' = formule hierboven (te weinig volgroeide orders of endpoint niet beschikbaar). Let op: de norm 1.35–1.4 "
          "is alleen COGS; een BE met alle kosten ligt dus hoger, dat is geen tegenspraak.")
    print("Winst 30d = /product-pnl contribution: Shopify-omzet − COGS − refunds − fees − chargebacks − Meta-spend van het product, "
          "orders van de laatste 30 dagen (refunds/chargebacks lopen nog op). Google-spend zit er niet in.")
    print("Rates per orderdatum: orders < 30 dagen (refunds) en < 60 dagen (chargebacks) zijn nog niet volgroeid, de echte rate wordt meestal hoger.")
    print()
    all_findings = []
    for s in stores:
        try:
            lines, findings = analyse(base, token, s)
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as e:
            lines, findings = [f"## Store {s.get('slug')}: FOUT bij ophalen ({e})"], []
        print("\n".join(lines))
        print()
        all_findings += findings

    alarms = [f for f in all_findings if f["level"] == "alarm"]
    summary = (f"{len(alarms)} alarm, {len(all_findings) - len(alarms)} let op" if all_findings else "geen signalen")
    try:
        call(base, token, "report", body={
            "agent": AGENT, "kind": "run", "severity": "alarm" if alarms else ("warn" if all_findings else "info"),
            "title": f"Dagelijkse risicocheck: {summary}", "data": {"findings": all_findings[:50]},
        })
    except (urllib.error.URLError, TimeoutError, ValueError):
        pass  # agentpagina nog niet live of tijdelijk onbereikbaar: niet erg


if __name__ == "__main__":
    main()
