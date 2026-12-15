---
name: 18vm-dashboard
description: Cijfers en procesgebeurtenissen ophalen uit het 18VM-dashboard via de read-only agent-API.
version: 0.1.0
author: 18VM
license: Proprietary
platforms: [linux]
required_environment_variables:
  - name: DASHBOARD_API_URL
    prompt: Basis-URL van de agent-API
    help: Standaard https://dashboard.18vm.com/api/agent
  - name: DASHBOARD_API_TOKEN
    prompt: Read-only token van het 18VM-dashboard
    help: Staat in het dashboard onder Settings, koppeling Hermes
metadata:
  hermes:
    tags: [18VM, Dashboard, API, Data]
    related_skills: [18vm-observer]
---

# 18VM-dashboard (read-only)

Het dashboard is de bron van alle cijfers. Je leest via een eigen agent-API die alleen kan lezen.

- Basis-URL: `$DASHBOARD_API_URL` (standaard `https://dashboard.18vm.com/api/agent`)
- Token: `$DASHBOARD_API_TOKEN`, als header `Authorization: Bearer $DASHBOARD_API_TOKEN`

```sh
curl -sS "$DASHBOARD_API_URL/index" -H "Authorization: Bearer $DASHBOARD_API_TOKEN"
```

`/index` geeft de lijst van beschikbare endpoints met uitleg en parameters. Gebruik alleen wat daar
staat: verzin geen endpoints. Op het moment van schrijven:

| Endpoint | Waarvoor |
| --- | --- |
| `/stores` | actieve stores (slug, valuta, tijdzone) |
| `/pipeline?days=60` | testproducten met de tijdstempel van elke stap, pogingen per job, laatste 40 history-events |
| `/order-issues?days=60` | Order Issues: `work` (werklijst: vastgelopen, wachten op Ida, klantmails, meldingen van Ida), `summary` per tab/trigger/status + regels met `limit`/`offset` |
| `/support?days=30` | antwoordtijden per dag en per agent, wachtrij, hoe vaak AI-concepten werden aangepast |
| `/product-pnl?days=30&minAgeDays=0` | winst per product op Shopify-omzet: echte COGS (WinWin-factuur → laatste factuurprijs → prijslijst), refunds, fees, chargebacks, Meta-spend/-omzet, contribution, break-even ROAS (alle kosten en alleen COGS), volgroeide orders; `unallocated` = wat niet per product kan (o.a. Google) |
| `/product-risk?days=180` | per product: refundrate, chargebackrate, exchanges, laatste QC-score, spend 7 en 30 dagen |
| `/pnl?days=30` | dagelijkse P&L zoals Daily Profit |
| `/campaigns?days=14` | Meta-campagnes met hun product, spend/omzet/aankopen per dag (storevaluta) |
| `/scaling-log?days=30` | logboek van de ROAS Sheet en budgetwijzigingen |
| `/advice?days=30` | het Schaaladvies per campagne per dag (vanaf 15-12-2026); vergelijk met `/scaling-log` voor "advies gevolgd" |
| `/supplier?days=60` | wachttijden WinWin: eerste antwoord op posts, QC-doorlooptijd, quotes |
| `/ida-slack?days=14` | Slack-gesprekken met WinWin: vragen van het team en of/hoe snel Ida antwoordde (werkuren), alleen tussenbericht, meldingen van Ida, threads (klantgegevens gemaskeerd) |
| `/activity?days=7&agent=` | wat de agents meldden (Profit Guard, CS Coach, …), voor het weekoverzicht |
| `POST /report` | de enige schrijfactie: een activiteitsbericht voor de Agents-pagina (zie `/index`) |

Bij meerdere actieve stores is `?store=<slug>` verplicht. Antwoordt de API met 401 of 404, meld dat dan in #agents en ga verder met
wat wel kan.

## Afspraken

- Bedragen zijn in centen in de valuta van de store, tenzij het endpoint iets anders zegt.
- Tijden zijn UTC; "per dag" reken je in de tijdzone van de store.
- Refunds en chargebacks staan op orderdatum. Weken jonger dan ~3 weken zijn nog niet volgroeid:
  vermeld dat bij elke uitspraak erover.
- Haal niet meer op dan nodig. Bewaar tussenresultaten in `/opt/data/home/cache/` als je ze dezelfde
  dag opnieuw nodig hebt.

## Velden goed lezen

- **Order Issues `ask_ida`** = klaargezet om aan Ida te vragen, **nog niet verstuurd**. Pas na versturen wordt het `waiting_ida`
  en is `ida_asked_at` gevuld. Een lege `ida_asked_at` bij `ask_ida` is dus geen ontbrekende registratie, maar werk dat nog
  wacht op versturen.
- **Pipeline `creatives_attempts`** = aantal beeldgeneraties. 3 = de normale set van 3 beelden; herwerk is meer dan 3, of
  history-events met "Regenerate".
- **Pipeline `launch_source = auto`** = de campagne werd achteraf gevonden (met de hand gemaakt). `created_at → launched_at` is
  dan geen doorlooptijd van de pipeline; reken die alleen over items met `launch_source = dashboard`.
- **WinWin-antwoorden** worden alleen gekoppeld als ze in de thread van de post staan. Ontbreekt een antwoord, dan kan het elders
  staan: noem dat een meetgat, niet "WinWin reageert niet".
- **COGS `estimated`** betekent dat de WinWin-factuur er nog niet is (facturen komen 1–2× per week). Veel geschatte orders over
  meerdere dagen = vraag of er een factuur gemist is, geen fout in de berekening.
