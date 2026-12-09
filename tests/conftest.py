"""Charge les modules de l'integration sans Home Assistant.

`statistiques.py` et `api.py` ne dependent pas de Home Assistant, a une
fonction pres (`_en_datetime`). Le paquet est expose sous le nom `hubeau`
sans executer son `__init__.py`, qui, lui, importe Home Assistant. Quand
Home Assistant est installe, le vrai `homeassistant.util.dt` est utilise ;
sinon un equivalent minimal le remplace.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

PAQUET = Path(__file__).resolve().parent.parent / "custom_components" / "hubeau"

if "hubeau" not in sys.modules:
    module = types.ModuleType("hubeau")
    module.__path__ = [str(PAQUET)]
    sys.modules["hubeau"] = module

if importlib.util.find_spec("homeassistant") is None:
    ha = types.ModuleType("homeassistant")
    util = types.ModuleType("homeassistant.util")
    dt = types.ModuleType("homeassistant.util.dt")

    def parse_datetime(texte: str) -> datetime | None:
        try:
            return datetime.fromisoformat(texte.replace("Z", "+00:00"))
        except ValueError:
            return None

    def as_utc(valeur: datetime) -> datetime:
        if valeur.tzinfo is None:
            valeur = valeur.replace(tzinfo=timezone.utc)
        return valeur.astimezone(timezone.utc)

    dt.parse_datetime = parse_datetime
    dt.as_utc = as_utc
    util.dt = dt
    ha.util = util
    sys.modules.update({"homeassistant": ha, "homeassistant.util": util,
                        "homeassistant.util.dt": dt})
