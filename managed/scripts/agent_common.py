"""Gedeelde hulpjes voor de scripts van de 18VM-agents (alleen standaardbibliotheek)."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HOME = Path(os.environ.get("HERMES_HOME", "/opt/data"))
SECRETS = HOME / "18vm-secrets" / "dashboard.env"
NET_ERRORS = (urllib.error.URLError, TimeoutError, ValueError)


def secret(name: str) -> str:
    """Uit de omgeving, anders uit het bestand dat de opstartstap schrijft (Hermes houdt geheimen buiten subprocessen)."""
    val = os.environ.get(name, "").strip()
    if val or not SECRETS.exists():
        return val
    for line in SECRETS.read_text().splitlines():
        key, _, v = line.partition("=")
        if key == name:
            return v.strip()
    return ""


def dashboard() -> tuple[str, str]:
    url, token = secret("DASHBOARD_API_URL"), secret("DASHBOARD_API_TOKEN")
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


def report(base: str, token: str, agent: str, severity: str, title: str, data: dict | None = None) -> None:
    """Activiteitsbericht voor de Agents-pagina. Mislukt het, dan gaat de rest gewoon door."""
    try:
        call(base, token, "report", body={"agent": agent, "kind": "run", "severity": severity, "title": title[:300], "data": data or {}})
    except NET_ERRORS:
        pass


def stores(base: str, token: str) -> list[dict]:
    try:
        return call(base, token, "stores").get("stores", [])
    except NET_ERRORS as e:
        print(f"FOUT: dashboard niet bereikbaar ({e}). Geen analyse vandaag.")
        sys.exit(0)
