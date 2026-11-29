"""Aviso a los servidores multimedia tras scrapear (varias instancias)."""
from __future__ import annotations

from . import servers


def notify() -> dict:
    return servers.notify_all()
