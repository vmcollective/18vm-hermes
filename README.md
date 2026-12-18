# Hermes voor 18VM

Hermes Agent (Nous Research) als meekijkende analist van 18VM, op Railway. Hermes leest de vault
(`vmcollective/18vm-brain`) en de read-only agent-API van het dashboard, en praat alleen in Slack #agents.
Hij voert niets uit: wijzigingen aan de vault komen als pull request.

## Wat er in deze repo staat

| Pad | Wat |
| --- | --- |
| `Dockerfile` | Bouwt op `nousresearch/hermes-agent:stable` en voegt onze bestanden toe |
| `docker/03-18vm-setup` | Opstartstap: vault ophalen, SOUL.md en skills plaatsen, model en tijdzone zetten |
| `managed/SOUL.md` | Wie Hermes is en zijn harde regels |
| `managed/skills/18vm/` | Eigen skills: `vault`, `dashboard`, `observer`, `profit-guard`, `cs-coach`, `chief-of-staff` |
| `managed/scripts/` | Scripts die vóór een geplande taak draaien en de cijfers uitrekenen (zoals `profit_guard.py`) |
| `slack-manifest.json` | Manifest voor de Slack-app |
| `railway.json` | Railway-instellingen (Dockerfile, één instantie) |

Deze repo is de bron van waarheid voor Hermes' instellingen. Wijzig je iets en push je naar `main`,
dan zet Railway het automatisch live. Geheugen, sessies en geplande taken staan op het volume en blijven.

## Installatie (eenmalig)

### 1. GitHub-token voor de vault
GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** →
*Generate new token*.
- Repository access: **Only select repositories** → `18vm-brain`
- Permissions: **Contents** en **Pull requests** op *Read and write*

### 2. Anthropic-sleutel
In de Anthropic Console een nieuwe API-sleutel **hermes**, los van die van het dashboard, met een
maandlimiet.

### 3. Slack-app
1. api.slack.com/apps → *Create New App* → *From a manifest* → werkruimte 18VM → plak
   `slack-manifest.json` → *Create*.
2. *Settings → Basic Information → App-Level Tokens* → *Generate Token and Scopes*, naam
   `hermes-socket`, scope `connections:write` → kopieer de **xapp-** token.
3. *Install App* → *Install to Workspace* → kopieer de **Bot User OAuth Token** (xoxb-).
4. Maak in Slack het kanaal **#agents** en typ daar `/invite @Hermes`. Nodig hem nergens anders uit.
5. Kopieer de Member ID van jezelf en van Nick (profiel → ⋮ → *Copy member ID*) en het kanaal-ID van
   #agents (kanaalnaam → onderaan).

### 4. Railway
In het 18VM-project: *New* → *GitHub Repo* → `vmcollective/18vm-hermes`.
- *Settings → Volumes*: volume toevoegen op **`/opt/data`**.
- *Variables*:

| Variabele | Waarde |
| --- | --- |
| `ANTHROPIC_API_KEY` | sleutel uit stap 2 |
| `SLACK_BOT_TOKEN` | xoxb- uit stap 3 |
| `SLACK_APP_TOKEN` | xapp- uit stap 3 |
| `SLACK_ALLOWED_USERS` | Member IDs van Rami en Nick, met komma |
| `SLACK_HOME_CHANNEL` | kanaal-ID van #agents |
| `SLACK_HOME_CHANNEL_NAME` | `agents` |
| `VAULT_GITHUB_TOKEN` | token uit stap 1 (heette eerst `GITHUB_TOKEN`; die naam houdt Hermes bewust buiten zijn commando's) |
| `DASHBOARD_API_URL` | `https://dashboard.18vm.com/api/agent` |
| `DASHBOARD_API_TOKEN` | uit het dashboard, zodra de agent-API live is |
| `HERMES_MODEL` | optioneel, standaard `claude-sonnet-5-5` |
| `HERMES_TIMEZONE` | optioneel, standaard `Europe/Amsterdam` |
| `HERMES_CRON_APPROVE` | `1` = geplande taken mogen code uitvoeren zonder klik (nodig voor de maandag-rapportage); leeg = geblokkeerd |

Geen publiek domein nodig: Slack loopt via Socket Mode.

### 5. Testen
In #agents: `@Hermes wat staat er in de vault over chargebacks?` In de Railway-logs zie je regels die met
`[18vm]` beginnen: vault opgehaald, skills geplaatst, instellingen gezet.

## Agents toevoegen, weghalen of aanpassen

- **Gedrag aanpassen:** `managed/SOUL.md` of een skill in `managed/skills/18vm/` wijzigen en pushen.
- **Nieuwe skill:** map in `managed/skills/18vm/<naam>/` met een `SKILL.md`.
- **Nieuwe agent:** een rol in Hermes met een eigen skill (`managed/skills/18vm/<rol>/`), zo nodig een
  script in `managed/scripts/` en een geplande taak in stap 5 van `docker/03-18vm-setup`. Zet hem ook in de
  tabel in `managed/SOUL.md` en op de Agents-pagina van het dashboard (`src/lib/agents-roster.ts`).
- **Agent pauzeren:** in Slack `/cron` → taak pauzeren. Gepauzeerd blijft gepauzeerd na een herstart.
- **Agent weghalen:** eerst de regel `ensure_job` in `docker/03-18vm-setup` weghalen en pushen, daarna de
  taak verwijderen met `/cron`. Anders maakt de opstartstap hem opnieuw aan.

### Huidige geplande taken

| Taak | Wanneer | Wat |
| --- | --- | --- |
| Profit Guard | dagelijks 08:45 (Amsterdam) | Script rekent risico per product uit; Hermes post een kort bericht in #agents |
| CS Coach | dagelijks 09:15 (Amsterdam) | Script rekent reactietijden, wachtrij en aangepaste AI-concepten uit; kort bericht in #agents |
| Supply Chain | werkdagen 09:30 (Amsterdam) | Script leest Slack met Ida (`/ida-slack`), Order Issues-werklijst, QC en quotes, en zet schalers zonder harde kostprijs of QC bovenaan (*Eerst bij WinWin*, `/product-pnl` + `/campaigns`); eerste run = nulmeting 30 dagen; kort bericht in #agents |
| Chief of Staff | vrijdag 15:45 (Amsterdam) | Script verzamelt meldingen van alle agents, vault-wijzigingen en open PR's; weekoverzicht met top 3 |
| Observer (bottleneck-lijst) | maandag 09:00 (Amsterdam) | Door Hermes zelf aangemaakt met `/cron`; de opstartstap maakt hem alleen aan als er nog geen taak met 18vm-observer of "bottleneck" bestaat |

## Let op

- Draai nooit twee Hermes-services op hetzelfde volume.
- `stable` volgt de stabiele releases van Hermes. Wil je een vaste versie, zet dan in de Dockerfile een
  versie-tag of digest.
