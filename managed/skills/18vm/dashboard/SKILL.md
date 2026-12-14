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
staat: verzin geen endpoints. Antwoordt de API met 401 of 404, meld dat dan in #agents en ga verder met
wat wel kan.

## Afspraken

- Bedragen zijn in centen in de valuta van de store, tenzij het endpoint iets anders zegt.
- Tijden zijn UTC; "per dag" reken je in de tijdzone van de store.
- Refunds en chargebacks staan op orderdatum. Weken jonger dan ~3 weken zijn nog niet volgroeid:
  vermeld dat bij elke uitspraak erover.
- Haal niet meer op dan nodig. Bewaar tussenresultaten in `/opt/data/home/cache/` als je ze dezelfde
  dag opnieuw nodig hebt.
