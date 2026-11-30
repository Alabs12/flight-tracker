"""Bag policy as a label only (PLAN §2): tracked prices are always the raw cheapest fare."""

_PERSONAL = "personal item only"
_CABIN = "cabin bag included"

LABELS = {
    "FR": _PERSONAL, "RK": _PERSONAL, "RR": _PERSONAL,  # Ryanair group
    "W6": _PERSONAL, "W4": _PERSONAL, "W9": _PERSONAL, "5W": _PERSONAL,  # Wizz group
    "U2": _PERSONAL, "EC": _PERSONAL, "DS": _PERSONAL,  # easyJet group
    "VY": _PERSONAL, "V7": _PERSONAL, "EW": _PERSONAL, "TO": _PERSONAL, "HV": _PERSONAL,
    "PC": _PERSONAL, "DY": _PERSONAL, "XC": _PERSONAL, "LS": _CABIN,
    "TU": _CABIN, "BJ": _CABIN, "LH": _CABIN, "EN": _CABIN, "LX": _CABIN, "AF": _CABIN, "KL": _CABIN,
    "IB": _CABIN, "BA": _CABIN, "A3": _CABIN, "AT": _CABIN, "TK": _CABIN, "LO": _CABIN, "OS": _CABIN,
    "AZ": _CABIN, "AH": _CABIN, "RO": _CABIN, "SK": _CABIN, "TP": _CABIN,
}  # fmt: skip


def bag_label(carrier: str) -> str:
    return LABELS.get(carrier, "check bag rules")
