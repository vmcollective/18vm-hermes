---
name: 18vm-vault
description: "Werken in de 18VM-vault (second brain): structuur, notitieformaat en wijzigingen via een pull request."
version: 1.0.1
author: 18VM
license: Proprietary
platforms: [linux]
required_environment_variables:
  - name: VAULT_GITHUB_TOKEN
    prompt: GitHub-token met alleen toegang tot vmcollective/18vm-brain
    help: Fine-grained token, Contents en Pull requests op Read and write
metadata:
  hermes:
    tags: [18VM, Obsidian, Vault, GitHub]
    related_skills: [obsidian, 18vm-observer]
---

# 18VM-vault

De vault staat op `/opt/data/18vm-brain` (ook in `OBSIDIAN_VAULT_PATH`) en is een kopie van de privé-repo
`vmcollective/18vm-brain`. Gebruik de bundled `obsidian`-skill voor lezen, zoeken en schrijven.
Lees eerst `README.md` en `00 Playbook/` voordat je iets concludeert.

## Structuur

- `00 Playbook/` de handleiding die elke store volgt
- `10 Stores/` één configuratie per store
- `20 Learnings/` één notitie per learning (sjabloon in `99 Sjablonen/Learning.md`)
- `30 Beslissingen/` logboek: datum, besluit, waarom
- `40 Producten/` verhaal per getest product; cijfers staan in het dashboard
- `50 Team en partners/`
- `60 Processen/` procesmap per keten en de wekelijkse bottleneck-lijsten
- `80 Agents/` instructies per agent
- `90 Dashboard/` hoe het dashboard werkt, per module

## Notitieformaat

Elke notitie begint met frontmatter (`type`, `store`, `bijgewerkt`, en bij learnings `domein`,
`zekerheid`, `aantal_tests`, `bewijs`). Link naar andere notities met `[[Naam]]`.

## Wijzigen: altijd via een pull request

Werk nooit direct op `main`. Werkwijze:

```sh
cd /opt/data/18vm-brain
git fetch --quiet origin && git checkout --quiet main && git reset --quiet --hard origin/main
git checkout -b hermes/$(date +%Y-%m-%d)-<korte-naam>
# ... bestanden schrijven met de file tools ...
git add -A && git commit -m "<wat en waarom, in het Nederlands>"
git push -u origin HEAD
```

Open daarna de pull request met de GitHub API (het token staat in `VAULT_GITHUB_TOKEN`; gebruik nooit het token uit de git-remote):

```sh
curl -sS -X POST "https://api.github.com/repos/vmcollective/18vm-brain/pulls" \
  -H "Authorization: Bearer $VAULT_GITHUB_TOKEN" -H "Accept: application/vnd.github+json" \
  -d '{"title":"<titel>","head":"<branchnaam>","base":"main","body":"<wat, waarom, bewijs>"}'
```

Meld de link van de pull request in #agents. Een wijziging die regels, SOP's of beslisregels raakt,
markeer je in de titel met `[regel]`: die keurt Rami of Nick altijd zelf goed.

Begin elk werk met een verse `main` (eerste regel hierboven), zodat je nooit op een oude versie bouwt.
