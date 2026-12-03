"""World regions by country, for the interest boost of alerts (docs/DECISIONS.md 73).

Asia, Africa, Latin America, Eastern Europe and the Middle East get a bonus; every other country is neutral.
Eastern Europe here includes the Balkans, the Baltic states and the Caucasus. Turkey and Iran count as Middle East,
Egypt and the Maghreb as Africa. Overseas parts of European countries count where they lie (Réunion: Africa,
Martinique: Latin America), the Canary Islands, Madeira and the Azores stay with their country.
"""

from __future__ import annotations

REGIONS = ("asia", "africa", "latin_america", "eastern_europe", "middle_east")

_COUNTRIES = {
    "asia": "AF BD BN BT CN HK ID IN JP KG KH KP KR KZ LA LK MM MN MO MV MY NP PH PK SG TH TJ TL TM TW UZ VN",
    "africa": (
        "AO BF BI BJ BW CD CF CG CI CM CV DJ DZ EG EH ER ET GA GH GM GN GQ GW KE KM LR LS LY MA MG ML MR MU MW MZ NA NE NG RE RW SC SD SH "
        "SL SN SO SS ST SZ TD TG TN TZ UG YT ZA ZM ZW"
    ),
    "latin_america": (
        "AG AI AR AW BB BL BO BQ BR BS BZ CL CO CR CU CW DM DO EC FK GD GF GP GT GY HN HT JM KN KY LC MF MQ MS MX NI PA PE PR PY SR SV SX "
        "TC TT UY VC VE VG VI"
    ),
    "eastern_europe": "AL AM AZ BA BG BY CZ EE GE HR HU LT LV MD ME MK PL RO RS RU SI SK UA XK",
    "middle_east": "AE BH IL IQ IR JO KW LB OM PS QA SA SY TR YE",
}
REGION_OF = {cc: region for region, codes in _COUNTRIES.items() for cc in codes.split()}

DEFAULT_BOOST = {region: 10.0 for region in REGIONS}


def region(country_code: str) -> str:
    """One of REGIONS, or "" for neutral."""
    return REGION_OF.get(country_code.upper(), "")


def boost(country_code: str, weights: dict[str, float]) -> float:
    """Points added to the deal score in % (10 = as if 10 % cheaper)."""
    return float(weights.get(region(country_code), 0.0))
