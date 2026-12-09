"""Lecture d'une mesure dans la chronique de sa station."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from hubeau import statistiques as st

DEBUT = date(1996, 1, 1)


def chronique(valeurs):
    return [(DEBUT + timedelta(days=i), v) for i, v in enumerate(valeurs)]


@pytest.fixture
def uniforme():
    """Dix ans de valeurs de 0,001 a 3,652 : le percentile p vaut p % du max."""
    return st.calculer(chronique([(i + 1) / 1000 for i in range(3652)]), "HIXnJ")


def test_chronique_trop_courte():
    assert st.calculer(chronique([1.0] * (st.JOURS_MINIMUM - 1))) is None


def test_percentiles_et_bornes(uniforme):
    assert uniforme.jours == 3652
    assert uniforme.annees == 10.0
    assert uniforme.source == "HIXnJ"
    assert uniforme.percentiles["50"] == pytest.approx(1.826, abs=0.002)
    assert uniforme.percentiles["99"] == pytest.approx(3.615, abs=0.002)
    assert uniforme.minimum == 0.001
    assert uniforme.maximum == 3.652
    assert uniforme.maximum_date == (DEBUT + timedelta(days=3651)).isoformat()
    valeurs = [uniforme.percentiles[k] for k in
               ("1", "5", "10", "25", "50", "75", "90", "95", "99", "99.5", "99.9")]
    assert valeurs == sorted(valeurs)


def test_aller_retour_dict(uniforme):
    assert st.Statistiques.depuis_dict(uniforme.vers_dict()) == uniforme


def test_rang_interpole_et_monotone(uniforme):
    assert uniforme.rang(uniforme.percentiles["50"]) == pytest.approx(50.0)
    assert 50.0 < uniforme.rang(2.2) < 75.0
    rangs = [uniforme.rang(v / 100) for v in range(0, 400)]
    assert rangs == sorted(rangs)
    assert uniforme.rang(-1.0) == 1.0
    assert uniforme.rang(100.0) == 100.0


def test_le_maximum_separe_les_tres_hautes_eaux():
    # Le percentile 99,9 est loin sous le maximum : trois et cinq metres ne
    # doivent pas recevoir le meme rang.
    valeurs = [0.5] * 3600 + [1.0] * 40 + [3.0] * 7 + [5.0]
    s = st.calculer(chronique(valeurs))
    assert s.rang(3.0) < s.rang(4.0) < s.rang(5.0) == 100.0


def test_niveau_borne_incluse(uniforme):
    assert uniforme.niveau(uniforme.percentiles["90"]) == "soutenu"
    assert uniforme.niveau(uniforme.percentiles["5"]) == "etiage_severe"
    assert uniforme.niveau(uniforme.percentiles["50"]) == "normal"
    assert uniforme.niveau(uniforme.maximum) == "crue_majeure"


def test_commentaires(uniforme):
    assert uniforme.commentaire(10.0).startswith("au-dela du maximum connu")
    assert uniforme.commentaire(uniforme.maximum) == "egale le maximum de 10 ans"
    assert uniforme.commentaire(0.05) == "parmi les 5 % les plus bas de 10 ans"
    assert uniforme.commentaire(0.6) == "dans le quart le plus bas"
    assert uniforme.commentaire(1.5) == "sous la mediane"
    assert uniforme.commentaire(2.2) == "au-dessus de la mediane"
    assert uniforme.commentaire(uniforme.percentiles["99"]) == "depasse environ un jour sur 100"


def test_frequence_sans_objet_sous_la_mediane(uniforme):
    assert uniforme.frequence_depassement_jours(1.0) is None
    assert uniforme.frequence_depassement_jours(uniforme.maximum) is None
    assert uniforme.frequence_depassement_jours(
        uniforme.percentiles["90"]) == pytest.approx(10.0, rel=0.01)


def test_percentile_fiable_selon_la_longueur():
    trois_ans = st.calculer(chronique([float(i) for i in range(1100)]))
    trente_ans = st.calculer(chronique([float(i) for i in range(10958)]))
    assert trois_ans.percentile_fiable_max == 99.0
    assert trente_ans.percentile_fiable_max == 99.9


T0 = datetime(2026, 9, 30, 12, tzinfo=timezone.utc)


def serie(valeurs, pas_minutes=5):
    return [(T0 + timedelta(minutes=pas_minutes * i), v) for i, v in enumerate(valeurs)]


def test_tendance_lineaire_et_robuste():
    assert st.tendance(serie([0.0, 0.1, 0.2, 0.3, 0.4], pas_minutes=60)) == pytest.approx(0.1)
    assert st.tendance(serie([1.0, 1.0, 1.0])) is None
    # Une mesure aberrante isolee ne retourne pas la pente.
    montee = [0.5 + 0.01 * i for i in range(12)]
    montee[5] = 0.0
    assert st.tendance(serie(montee)) > 0


def test_fenetre_tendance():
    assert st.fenetre_tendance([]) == []
    cinq_minutes = serie([float(i) for i in range(30)])
    assert len(st.fenetre_tendance(cinq_minutes)) == 13           # la derniere heure
    horaire = serie([float(i) for i in range(10)], pas_minutes=60)
    assert len(st.fenetre_tendance(horaire)) == 4                 # quatre dernieres, en 3 h
    espacee = serie([float(i) for i in range(10)], pas_minutes=180)
    assert len(st.fenetre_tendance(espacee)) == 1                 # au-dela de six heures


def test_capteur_fige():
    # Le Lirou au Triadou : deux valeurs sur cent quarante-deux mesures.
    lirou = serie([2.65 if i % 7 else 2.651 for i in range(142)])
    assert st.est_figee(lirou)
    vivante = serie([0.40 + 0.001 * (i % 6) for i in range(142)])
    assert not st.est_figee(vivante)
    assert st.est_figee(serie([1.0] * 5))                         # constante, meme courte
    assert not st.est_figee(serie([1.0] * 3))                     # trop peu de points
    assert not st.est_figee(serie([1.0, 1.1] * 5))                # deux valeurs mais peu de points
    # Repli sur Vigicrues : arrondi au centimetre, seule la constance compte.
    decrue = serie([0.45] * 50 + [0.44] * 50 + [0.43] * 42)
    assert st.est_figee(decrue)
    assert not st.est_figee(decrue, valeurs_distinctes_max=0)


def test_hauteur_incoherente():
    assert st.hauteur_incoherente(0.0, 2.65)
    assert not st.hauteur_incoherente(0.0, 0.01)
    assert not st.hauteur_incoherente(0.3, 2.65)
    assert not st.hauteur_incoherente(None, 2.65)


def test_resume_sept_jours():
    maintenant = T0 + timedelta(days=10)
    points = [(T0, 9.0), (maintenant - timedelta(days=1), 1.0),
              (maintenant - timedelta(hours=1), 3.0), (maintenant + timedelta(hours=1), 9.0)]
    r = st.resume_sept_jours(points, maintenant)
    assert (r["minimum_7_jours"], r["moyenne_7_jours"], r["maximum_7_jours"], r["mesures_7_jours"]) == (1.0, 2.0, 3.0, 2)
    assert st.resume_sept_jours([(T0, 1.0)], maintenant) == {}
