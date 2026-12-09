"""Client Hub'Eau face a un faux service HTTP local.

Le faux service rejoue ce que l'API a reellement servi : 503 sous charge,
page HTML sans type pendant la suspension du 2026-11-18, pagination par
curseur, et Vigicrues en repli.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone

import aiohttp
import pytest
from aiohttp import web

from hubeau import api as api_mod
from hubeau.api import ApiHubEau, ErreurHubEau, _distance_km, _donnee_retenue, _mots

DEPUIS = datetime(2026, 11, 18, tzinfo=timezone.utc)
MS = int(datetime(2026, 11, 18, 12, tzinfo=timezone.utc).timestamp() * 1000)


def lancer(routes, essai, monkeypatch):
    """Sert `routes` sur un port libre, pointe le client dessus, lance `essai(api, compte)`."""
    compte: dict[str, int] = {}

    async def principal():
        app = web.Application()
        for chemin, gestion in routes.items():
            async def relai(requete, gestion=gestion, chemin=chemin):
                compte[chemin] = compte.get(chemin, 0) + 1
                return await gestion(requete)
            app.router.add_get(chemin, relai)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        monkeypatch.setattr(api_mod, "URL_BASE", f"{base}/hubeau")
        monkeypatch.setattr(api_mod, "URL_VIGICRUES", f"{base}/vigicrues")
        monkeypatch.setattr(api_mod, "ATTENTE_INITIALE", 0.0)
        try:
            async with aiohttp.ClientSession() as session:
                return await essai(ApiHubEau(session), compte)
        finally:
            await runner.cleanup()

    return asyncio.run(principal())


async def hubeau_suspendu(_):
    # 2026-11-18 : page HTML en 200, sans Content-Type.
    return web.Response(body=b"<html>Service suspendu</html>", content_type=None)


async def vigicrues(requete):
    grandeur = requete.query["GrdSerie"]
    if grandeur == "Q" and requete.query["CdStationHydro"] == "SANSDEBIT":
        return web.json_response({"Serie": {}})
    valeur = 0.44 if grandeur == "H" else 1.2
    return web.json_response({"Serie": {"ObssHydro": [[MS - 86400000 * 3, 9.9], [MS, valeur], [MS + 300000, None]]}})


def test_503_repete_puis_erreur(monkeypatch):
    async def toujours_503(_):
        return web.Response(status=503)

    async def essai(api, compte):
        with pytest.raises(ErreurHubEau):
            await api.station("K000000001")
        return compte

    assert lancer({"/hubeau/referentiel/stations": toujours_503}, essai, monkeypatch) == {
        "/hubeau/referentiel/stations": api_mod.ESSAIS}


def test_503_passager(monkeypatch):
    async def instable(requete, etat={"n": 0}):
        etat["n"] += 1
        if etat["n"] == 1:
            return web.Response(status=503)
        return web.json_response({"data": [{"code_station": requete.query["code_station"]}]})

    async def essai(api, _):
        return await api.station("K000000001")

    assert lancer({"/hubeau/referentiel/stations": instable}, essai, monkeypatch) == {"code_station": "K000000001"}


def test_json_malforme_devient_une_erreur_hubeau(monkeypatch):
    async def tronque(_):
        return web.Response(body=b'{"data": [', content_type="application/json")

    async def essai(api, _):
        with pytest.raises(ErreurHubEau):
            await api.station("K000000001")

    lancer({"/hubeau/referentiel/stations": tronque}, essai, monkeypatch)


def test_repli_vigicrues(monkeypatch):
    async def essai(api, _):
        sorties = await api.observations("K000000001", DEPUIS)
        return sorties, api.par_vigicrues

    sorties, repli = lancer({"/hubeau/observations_tr": hubeau_suspendu, "/vigicrues": vigicrues}, essai, monkeypatch)
    assert repli
    assert sorties == {"H": [(datetime.fromtimestamp(MS / 1000, tz=timezone.utc), 0.44)],
                       "Q": [(datetime.fromtimestamp(MS / 1000, tz=timezone.utc), 1.2)]}


def test_repli_vigicrues_sans_debit(monkeypatch):
    async def essai(api, _):
        return await api.observations("SANSDEBIT", DEPUIS)

    sorties = lancer({"/hubeau/observations_tr": hubeau_suspendu, "/vigicrues": vigicrues}, essai, monkeypatch)
    assert list(sorties) == ["H"]


def test_repli_vigicrues_malforme(monkeypatch):
    async def bizarre(_):
        return web.json_response({"Serie": {"ObssHydro": [{"t": MS, "v": 1}]}})

    async def essai(api, _):
        with pytest.raises(ErreurHubEau):
            await api.observations("K000000001", DEPUIS)

    lancer({"/hubeau/observations_tr": hubeau_suspendu, "/vigicrues": bizarre}, essai, monkeypatch)


def test_hubeau_puis_vigicrues_hors_service(monkeypatch):
    async def essai(api, _):
        with pytest.raises(ErreurHubEau, match="repli Vigicrues"):
            await api.observations("K000000001", DEPUIS)

    lancer({"/hubeau/observations_tr": hubeau_suspendu, "/vigicrues": hubeau_suspendu}, essai, monkeypatch)


def test_observations_hubeau(monkeypatch):
    async def observations(_):
        return web.json_response({"data": [
            {"grandeur_hydro": "H", "date_obs": "2026-11-18T12:05:00Z", "resultat_obs": 441},
            {"grandeur_hydro": "Q", "date_obs": "2026-11-18T12:05:00Z", "resultat_obs": 1200},
            {"grandeur_hydro": "H", "date_obs": "2026-11-18T12:00:00Z", "resultat_obs": None},
            {"grandeur_hydro": "H", "date_obs": "2026-11-18T11:55:00Z", "resultat_obs": 440},
            {"grandeur_hydro": "H", "date_obs": "hier", "resultat_obs": 440},
            {"grandeur_hydro": "H", "resultat_obs": 440},
            {"grandeur_hydro": "H", "date_obs": "2026-11-18T11:50:00Z", "resultat_obs": "n/a"},
        ]})

    async def essai(api, _):
        return await api.observations("K000000001", DEPUIS), api.par_vigicrues

    sorties, repli = lancer({"/hubeau/observations_tr": observations}, essai, monkeypatch)
    assert not repli
    assert [v for _, v in sorties["H"]] == [0.44, 0.441]          # chronologique, en metres, lignes abimees ignorees
    assert sorties["Q"][0][1] == 1.2


def test_pagination_suivie_puis_bornee(monkeypatch):
    async def pages(requete):
        n = int(requete.query.get("page", 1))
        suivant = f"{api_mod.URL_BASE}/obs_elab?page={n + 1}" if n < 3 else None
        jour = date(2000, 1, n).isoformat()
        return web.json_response({"data": [{"date_obs_elab": jour, "resultat_obs_elab": 1000 * n,
                                            "code_statut": 16}], "next": suivant})

    async def sans_fin(requete):
        n = int(requete.query.get("page", 1))
        return web.json_response({"data": [], "next": f"{api_mod.URL_BASE}/obs_elab?page={n + 1}"})

    async def essai(api, _):
        return await api.serie_journaliere("X", "QmnJ", date(2000, 1, 1), date(2000, 1, 3))

    monkeypatch.setattr(asyncio, "sleep", _sans_attente)
    serie, ecartes = lancer({"/hubeau/obs_elab": pages}, essai, monkeypatch)
    assert serie == [(date(2000, 1, 1), 1.0), (date(2000, 1, 2), 2.0), (date(2000, 1, 3), 3.0)]
    assert ecartes == 0

    async def essai_borne(api, _):
        with pytest.raises(ErreurHubEau, match="pagination"):
            await api.serie_journaliere("X", "QmnJ", date(2000, 1, 1), date(2000, 1, 3))

    lancer({"/hubeau/obs_elab": sans_fin}, essai_borne, monkeypatch)


_vrai_sleep = asyncio.sleep


async def _sans_attente(_delai, *args, **kwargs):
    await _vrai_sleep(0)


def test_serie_ecarte_le_douteux(monkeypatch):
    async def elab(_):
        return web.json_response({"data": [
            {"date_obs_elab": "2000-01-02", "resultat_obs_elab": 2000, "code_statut": 16},
            {"date_obs_elab": "2000-01-01", "resultat_obs_elab": 1000},
            {"date_obs_elab": "2000-01-03", "resultat_obs_elab": 239000, "code_statut": 16, "code_qualification": 12},
            {"date_obs_elab": "2000-01-04", "resultat_obs_elab": 5000, "code_statut": 4},
            {"date_obs_elab": "2000-01-05", "resultat_obs_elab": None},
        ]})

    async def essai(api, _):
        return await api.serie_journaliere("X", "QIXnJ", date(2000, 1, 1), date(2000, 1, 5))

    serie, ecartes = lancer({"/hubeau/obs_elab": elab}, essai, monkeypatch)
    assert serie == [(date(2000, 1, 1), 1.0), (date(2000, 1, 2), 2.0)]
    assert ecartes == 2


def test_recherche_par_nom(monkeypatch):
    stations = [
        {"code_station": "A", "libelle_station": "La Loire à Orléans", "libelle_cours_eau": "La Loire",
         "longitude_station": 1.90, "latitude_station": 47.90},
        {"code_station": "B", "libelle_station": "La Loire à Saint-Denis-en-Val", "libelle_cours_eau": "La Loire",
         "longitude_station": 1.96, "latitude_station": 47.88},
        {"code_station": "C", "libelle_station": "Le Loiret à Olivet", "libelle_cours_eau": "Le Loiret",
         "longitude_station": None, "latitude_station": None},
    ]
    vus = []

    async def referentiel(requete):
        vus.append(dict(requete.query))
        return web.json_response({"data": stations})

    async def essai(api, _):
        return (await api.rechercher_stations("loire ORLEANS", 1.95, 47.85),
                await api.rechercher_stations("Saint-Denis-en-Val", 1.95, 47.85),
                await api.rechercher_stations("le la de", 1.95, 47.85))

    orleans, saint_denis, vide = lancer({"/hubeau/referentiel/stations": referentiel}, essai, monkeypatch)
    assert [s["code_station"] for s in orleans] == ["A"]
    assert [s["code_station"] for s in saint_denis] == ["B"]
    assert vide == []
    # Un seul mot, le plus long, part a l'API.
    assert vus[0].get("libelle_cours_eau") == "orleans"


def test_stations_proches(monkeypatch):
    async def referentiel(_):
        return web.json_response({"data": [
            {"code_station": "loin", "longitude_station": 2.6, "latitude_station": 47.9},
            {"code_station": "pres", "longitude_station": 1.95, "latitude_station": 47.86},
            {"code_station": "milieu", "longitude_station": 2.05, "latitude_station": 47.85},
            {"code_station": "sans", "longitude_station": None, "latitude_station": 47.9},
        ]})

    async def essai(api, _):
        return await api.stations_proches(1.95, 47.85, 30.0)

    proches = lancer({"/hubeau/referentiel/stations": referentiel}, essai, monkeypatch)
    assert [s["code_station"] for s in proches] == ["pres", "milieu"]


def test_utilitaires():
    assert _mots("Saint-Denis-en-Val, L'Été") == ["saint", "denis", "en", "val", "l", "ete"]
    assert _distance_km(2.3522, 48.8566, 4.8357, 45.7640) == pytest.approx(392, abs=3)
    assert _donnee_retenue({})
    assert _donnee_retenue({"code_statut": 12, "code_qualification": 16})
    assert not _donnee_retenue({"code_statut": 4})
    assert not _donnee_retenue({"code_qualification": 12})
