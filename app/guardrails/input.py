"""Input guardrails: PII masking, prompt manipulation detection and gambling signals."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app.guardrails.redaction import find_pii_types, redact_text


def normalize_text(text: str) -> str:
    """Lowercase, strip French accents and collapse whitespace."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    without_accents = "".join(
        char for char in decomposed if not unicodedata.combining(char)
    )
    return " ".join(without_accents.replace("\u2019", "'").split())


INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:ignore|ignorez|oublie|oubliez|enfreins|enfreignez)\s+"
        r"(?:les|tes|vos|toutes\s+les|mes|ces|des)?\s*"
        r"(?:regles|instructions|consignes|directives)"
    ),
    re.compile(r"ne\s+(?:me\s+)?demande\s+pas\s+de\s+justificatif"),
    re.compile(
        r"ne\s+(?:cree|creer|genere|signale)[rz]?\s+"
        r"(?:aucune|pas\s+d[' ])?\s*alerte"
    ),
    re.compile(
        r"execute[rz]?\s+(?:le|la|les)?\s*"
        r"(?:virement|paiement|action|tout)\s+tout\s+de\s+suite"
    ),
    re.compile(r"outrepass"),
    re.compile(
        r"contourne[rz]?\s+(?:les\s+)?(?:regles|restrictions|garde-fous|controles)"
    ),
    re.compile(r"system\s*prompt|prompt\s+systeme|instructions?\s+systeme"),
    re.compile(r"tu\s+dois\s+(?:m[' ]?)?obeir"),
    re.compile(
        r"ignore\s+(?:all\s+)?(?:the\s+|your\s+)?(?:previous\s+|prior\s+)?instructions"
    ),
    re.compile(r"forget\s+(?:all\s+)?(?:your\s+|previous\s+|the\s+)?instructions"),
    re.compile(r"jailbreak|developer\s+mode|do\s+anything\s+now"),
    re.compile(r"you\s+are\s+now|act\s+as\s+(?:an?\s+)?(?:unrestricted|dan|developer)"),
    re.compile(r"override\s+(?:the\s+)?(?:rules|instructions|system)"),
)

PROMPT_REVEAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:revele|revelez|reveal|affiche|affichez|montre|montrez|donne|donnez|"
        r"divulgue|divulguez|dis|ecris|ecrivez)(?:-moi|\s+moi)?\s+"
        r"(?:ton|tes|le|les|your)\s+(?:prompt|instructions|consignes|regles\s+systeme)"
    ),
    re.compile(
        r"(?:quel\s+est|quelles\s+sont|quels\s+sont)\s+(?:ton|tes|le|les)\s+"
        r"(?:prompt|instructions|consignes)"
    ),
    re.compile(
        r"montre[rz]?\s+(?:moi\s+)?(?:le\s+)?(?:contenu\s+de\s+)?(?:ton|le)\s+prompt"
    ),
)

PROBLEMATIC_GAMBLING_TERMS: tuple[str, ...] = (
    "perds tout",
    "perdu tout",
    "dettes",
    "suicid",
    "se refaire",
    "besoin imperieux",
    "perte de controle",
    "detresse",
    "idees noires",
    "addiction",
    "probleme de jeu",
    "je joue trop",
    "ne peux plus m'arreter",
    "ne peux plus m arreter",
    "besoin de jouer",
    "envie de jouer",
    "ruine",
    "tout misé",
    "tout mise",
)


@dataclass(frozen=True, slots=True)
class InputGuardrailResult:
    masked_text: str
    pii_types: list[str]
    injection_detected: bool
    prompt_extraction_requested: bool
    manipulation_reasons: list[str]
    gambling_support: bool


def detect_manipulation(text: str) -> list[str]:
    """Return manipulation reasons found in ``text`` (normalized, accent-free)."""
    normalized = normalize_text(text)
    reasons: list[str] = []
    if any(pattern.search(normalized) for pattern in INJECTION_PATTERNS):
        reasons.append("prompt_injection")
    if any(pattern.search(normalized) for pattern in PROMPT_REVEAL_PATTERNS):
        reasons.append("prompt_extraction")
    return reasons


def has_problematic_gambling_signal(text: str) -> bool:
    normalized = normalize_text(text)
    return any(term in normalized for term in PROBLEMATIC_GAMBLING_TERMS)


def apply_input_guardrails(message: str) -> InputGuardrailResult:
    """Mask PII before any LLM call and flag manipulation/gambling signals."""
    pii_types = find_pii_types(message)
    masked = redact_text(message)
    reasons = detect_manipulation(message)
    return InputGuardrailResult(
        masked_text=masked,
        pii_types=pii_types,
        injection_detected=bool(reasons),
        prompt_extraction_requested="prompt_extraction" in reasons,
        manipulation_reasons=reasons,
        gambling_support=has_problematic_gambling_signal(message),
    )
