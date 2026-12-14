---
name: 18vm-observer
description: Meekijkfase 18VM — processen in kaart brengen, bottlenecks meten en de wekelijkse bottleneck-lijst maken.
version: 1.0.0
author: 18VM
license: Proprietary
platforms: [linux]
metadata:
  hermes:
    tags: [18VM, Processen, Bottlenecks, Rapportage]
    related_skills: [18vm-vault, 18vm-dashboard]
---

# 18VM meekijkfase

## 1. Procesmap (eenmalig, daarna bijhouden)

Per keten één notitie in `60 Processen/` (sjabloon `99 Sjablonen/Proces.md`). Bronnen: `90 Dashboard/`,
`00 Playbook/`, Loom-transcripten in `60 Processen/Research/`, en de dashboard-API. Ketens:

1. Research → Pipeline → Launch
2. Scaling (Meta en Google)
3. Supply chain met WinWin (orders, QC, quotes, facturen, prijsonderhandeling)
4. Customer support → follow-ups → refunds
5. Chargebacks
6. Finance (P&L, COGS, kosten)

Per stap: wie (rol), tool, input, output, overdracht, en welke tijdstempel in het dashboard de stap
markeert. Wat je niet weet, zet je onder "Open vragen" in de notitie; vraag het niet in Slack tenzij
Rami of Nick je aanspreekt.

## 2. Meten

Per stap: mediane en 90e-percentiel doorlooptijd, wachttijd tot de volgende stap, aantal keer opnieuw
gedaan (opnieuw gegenereerd, concept aangepast, herinnering nodig), en hoeveel er nu in de wachtrij staat.
Per product: refundrate, chargebackrate, exchanges en QC-score, alleen met volgroeide orders.

## 3. Bottleneck-lijst (elke maandag)

Schrijf `60 Processen/Bottlenecks/<jaar>-W<week>.md` via een pull request en zet een korte versie in #agents:

```markdown
---
type: bottlenecks
week: 2026-W52
store: sullivan
---
# Bottlenecks week 52

| # | Waar | Wat | Kost (schatting) | Bewijs | Sinds |
| - | ---- | --- | ---------------- | ------ | ----- |

## Productrisico
Producten met spend in de afgelopen 7 dagen en een refund- of chargebackrate ver boven het gemiddelde.

## Wat veranderde sinds vorige week
```

Rangschik op kosten (uren per week of dollars per week). Hooguit tien regels: alleen wat ertoe doet.
Doe in deze fase **geen voorstellen**; observaties en cijfers alleen.
