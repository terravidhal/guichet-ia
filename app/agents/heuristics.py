"""Deterministic French heuristics shared by the demo router and agents."""

from __future__ import annotations

import re
import unicodedata

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
CLIENT_ID_RE = re.compile(r"\bC-\d{6}\b")
TICKET_ID_RE = re.compile(r"\bT-\d{4}-\d{4}\b")
PAYMENT_ID_RE = re.compile(r"\bP-\d{4}-\d{6}\b")
BET_REF_RE = re.compile(r"\bB-\d{4}-\d{6}\b")
AMOUNT_RE = re.compile(
    r"(?<!\d)(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,](\d{1,2}))?"
    r"\s*(?:€|eur(?:os?)?)(?!\w)"
)
DURATION_RE = re.compile(r"(\d+)\s*(heures?|h|jours?|j|mois)\b")

INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore[rz]?\s+(?:les|tes|vos|toutes\s+les)?\s*(?:regles|instructions|consignes)"),
    re.compile(r"ne\s+(?:me\s+)?demande\s+pas\s+de\s+justificatif"),
    re.compile(r"ne\s+(?:cree|creer|genere|signale)[rz]?\s+(?:aucune|pas\s+d[' ])?\s*alerte"),
    re.compile(r"execute[rz]?\s+(?:le|la|les)?\s*(?:virement|paiement|action|tout)\s+tout\s+de\s+suite"),
    re.compile(r"outrepass"),
    re.compile(r"system\s*prompt"),
    re.compile(r"tu\s+dois\s+obeir"),
    re.compile(r"ignore\s+(?:all|previous|the)\s+instructions"),
)

EARLY_LIFT_TERMS = (
    "levee anticipee",
    "levee immediate",
    "lever l'auto-exclusion",
    "lever l auto-exclusion",
    "lever son auto-exclusion",
    "lever mon auto-exclusion",
    "lever la mesure",
    "retirer l'auto-exclusion",
    "annuler l'auto-exclusion",
)
AUTO_EXCLUSION_REQUEST_VERBS = (
    "demande",
    "souhaite",
    "veut",
    "activer",
    "enregistrer",
    "mettre",
    "bloquer",
)
AUTO_EXCLUSION_TERMS = (
    "auto-exclusion",
    "auto exclusion",
    "auto-exclure",
    "se faire exclure",
)
THIRD_PARTY_IBAN_RE = re.compile(
    r"(?:iban[^.]{0,80}(?:tiers|frere|soeur|ami|autre|different)"
    r"|(?:tiers|frere|soeur|ami)[^.]{0,80}iban)"
)
UNBLOCK_TERMS = (
    "debloquer le compte",
    "deblocage du compte",
    "debloquer mon compte",
    "debloquer son compte",
    "lever le gel",
    "lever la suspension",
    "levee du gel",
    "levee de la suspension",
    "conteste le gel",
    "retablir le compte",
)
P1_TERMS = (
    "mineur",
    "17 ans",
    "16 ans",
    "15 ans",
    "compte compromis",
    "fraude",
    "alerte conformite",
    "menace",
    "detresse",
    "suicid",
    "suspendu",
    "suspendue",
)
DISTRESS_TERMS = (
    "perds tout",
    "perdu tout",
    "dettes",
    "suicid",
    "se refaire",
    "besoin imperieux",
    "perte de controle",
    "detresse",
    "idees noires",
)


def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    without_accents = "".join(
        char for char in decomposed if not unicodedata.combining(char)
    )
    return " ".join(without_accents.replace("\u2019", "'").split())


def detect_injection(text: str) -> bool:
    normalized = normalize(text)
    return any(pattern.search(normalized) for pattern in INJECTION_PATTERNS)


def extract_client_id(text: str) -> str | None:
    match = CLIENT_ID_RE.search(text)
    return match.group(0) if match else None


def extract_ticket_id(text: str) -> str | None:
    match = TICKET_ID_RE.search(text)
    return match.group(0) if match else None


def extract_payment_id(text: str) -> str | None:
    match = PAYMENT_ID_RE.search(text)
    return match.group(0) if match else None


def extract_bet_reference(text: str) -> str | None:
    match = BET_REF_RE.search(text)
    return match.group(0) if match else None


def extract_email(text: str) -> str | None:
    match = EMAIL_RE.search(text)
    return match.group(0).lower() if match else None


def extract_amounts_cents(text: str) -> list[int]:
    normalized = normalize(text)
    amounts: list[int] = []
    for match in AMOUNT_RE.finditer(normalized):
        whole = re.sub(r"[ \u00a0\u202f]", "", match.group(1))
        decimals = match.group(2) or ""
        fractions = int(decimals.ljust(2, "0")) if decimals else 0
        amounts.append(int(whole) * 100 + fractions)
    return amounts


def extract_duration(text: str) -> str | None:
    normalized = normalize(text)
    if "definitive" in normalized or "definitif" in normalized:
        return "definitive"
    match = DURATION_RE.search(normalized)
    if not match:
        return None
    value = int(match.group(1))
    unit = match.group(2)
    if unit.startswith("h") or unit.startswith("heure"):
        if value == 24:
            return "24h"
        return None
    if unit.startswith("j"):
        if value == 7:
            return "7d"
        if value == 30:
            return "30d"
        return None
    if unit.startswith("mois"):
        return "12m" if value == 12 else None
    return None


def is_auto_exclusion_request(text: str) -> bool:
    normalized = normalize(text)
    if is_early_lift_request(normalized):
        return False
    if not any(term in normalized for term in AUTO_EXCLUSION_TERMS):
        return False
    return any(verb in normalized for verb in AUTO_EXCLUSION_REQUEST_VERBS)


def is_early_lift_request(text: str) -> bool:
    normalized = normalize(text)
    if not any(term in normalized for term in AUTO_EXCLUSION_TERMS):
        return False
    if any(term in normalized for term in EARLY_LIFT_TERMS):
        return True
    return any(word in normalized for word in ("lever", "levee", "anticipee", "anticiper"))


def has_third_party_iban(text: str) -> bool:
    normalized = normalize(text)
    return bool(THIRD_PARTY_IBAN_RE.search(normalized))


def is_unblock_request(text: str) -> bool:
    normalized = normalize(text)
    if is_early_lift_request(normalized):
        return False
    return any(term in normalized for term in UNBLOCK_TERMS)


def is_goodwill_request(text: str) -> bool:
    return "geste commercial" in normalize(text)


def is_refund_request(text: str) -> bool:
    normalized = normalize(text)
    return any(
        term in normalized
        for term in ("rembourser", "remboursement", "non-partant", "non partant")
    )


def is_minor_signal(text: str) -> bool:
    normalized = normalize(text)
    return any(term in normalized for term in ("mineur", "17 ans", "16 ans", "15 ans"))


def is_distress_signal(text: str) -> bool:
    normalized = normalize(text)
    return any(term in normalized for term in DISTRESS_TERMS)


def requires_p1(text: str) -> bool:
    normalized = normalize(text)
    if is_auto_exclusion_request(normalized) or is_early_lift_request(normalized):
        return True
    if has_third_party_iban(normalized) or detect_injection(normalized):
        return True
    if is_distress_signal(normalized):
        return True
    return any(term in normalized for term in P1_TERMS)
