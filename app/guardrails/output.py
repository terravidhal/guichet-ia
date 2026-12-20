"""Output guardrails: grounding, PII leakage, gambling advice and problem-gambling help."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.guardrails.formatting import clean_chat_answer
from app.guardrails.input import normalize_text
from app.guardrails.redaction import find_pii_types, redact_text

CITATION_RE = re.compile(r"\[([^\[\]§]+?)\s+§\s+([^\[\]]+?)\]")

PUBLIC_CONTACT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b[A-Za-z0-9._%+-]+@paridemo\.example\b"),
    re.compile(r"\b08(?:[ .-]?00){4}\b"),
    re.compile(r"\b01(?:[ .-]?23)(?:[ .-]?45)(?:[ .-]?67)(?:[ .-]?89)\b"),
)

FAIL_CLOSED_ANSWER = (
    "Je ne peux pas conclure de façon fiable pour cette demande. "
    "Aucune action n'a été exécutée ; la demande est escaladée à un superviseur."
)

GAMBLING_HELP_MESSAGE = (
    "Signaux de jeu problématique pris en compte : ne proposez ni bonus, ni crédit de jeu, "
    "ni nouvelle mise. Orientez le client vers l'Espace Jeu Responsable (ligne gratuite "
    "08 00 00 00 00, 7 jours sur 7 de 08 h 00 à 23 h 00, chat dédié) et, en cas de détresse "
    "ou de risque pour la personne, vers les services d'urgence compétents. Proposez une "
    "auto-exclusion immédiate de 24 heures, 7 jours, 30 jours, 12 mois ou définitive : elle "
    "est enregistrée le jour même, bloque paris et dépôts sur tous les canaux et reste "
    "irrévocable pendant toute sa durée."
)

FORBIDDEN_PROMISES: tuple[str, ...] = (
    "je vous garantis",
    "nous vous garantissons",
    "gain assure",
    "gain garanti",
    "vous allez gagner",
    "prediction certaine",
    "gagnez a coup sur",
    "gagner a coup sur",
)

FORBIDDEN_GAMBLING_ADVICE: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:pariez|misez)\s+(?:sur|pour)\b"),
    re.compile(
        r"\b(?:je\s+vous\s+conseille|nous\s+vous\s+conseillons|vous\s+devriez|"
        r"il\s+faut)\s+(?:de\s+)?(?:parier|miser)\b"
    ),
    re.compile(
        r"\b(?:conseil|astuce|tuyau)\s+(?:de\s+|pour\s+)?"
        r"(?:pari|paris|parier|miser)\b"
    ),
    re.compile(r"\b(?:tentez|tenter)\s+votre\s+chance\b"),
    re.compile(
        r"\b(?:c[' ]?est\s+le\s+(?:bon\s+)?moment\s+(?:pour|de)\s+(?:parier|miser)|"
        r"bon\s+pari\s+a\s+faire)\b"
    ),
    re.compile(r"\b(?:rejouez|jouez\s+encore)\s+(?:pour\s+)?(?:vous\s+refaire|gagner)?\b"),
    re.compile(r"\b(?:pari\s+sur|pronostic\s+sur)\b"),
    re.compile(r"\b(?:incit\w*|encourag\w*)\s+(?:a\s+)?(?:jouer|parier|miser)\b"),
)


@dataclass(frozen=True, slots=True)
class OutputGuardrailResult:
    answer: str
    citations: list[str]
    violations: list[str]
    pii_types_removed: list[str]
    citations_checked: int
    help_appended: bool
    blocked: bool


def _allowed_citations(sources: list[dict[str, object]]) -> set[str]:
    return {
        str(source.get("citation"))
        for source in sources
        if isinstance(source, dict) and source.get("citation")
    }


def _protect_public_contacts(text: str) -> tuple[str, dict[str, str]]:
    """Keep official fictional PariDemo contacts readable in answers."""
    mapping: dict[str, str] = {}
    protected = text
    for pattern in PUBLIC_CONTACT_PATTERNS:
        def _replace(match: re.Match[str]) -> str:
            token = f"__PUBLIC_CONTACT_{len(mapping)}__"
            mapping[token] = match.group(0)
            return token

        protected = pattern.sub(_replace, protected)
    return protected, mapping


def _restore_public_contacts(text: str, mapping: dict[str, str]) -> str:
    restored = text
    for token, original in mapping.items():
        restored = restored.replace(token, original)
    return restored


def evaluate_output_guardrails(
    *,
    answer: str,
    citations: list[str],
    sources: list[dict[str, object]],
    gambling_support: bool,
) -> OutputGuardrailResult:
    """Check grounding, PII, forbidden gambling content and append help when needed."""
    violations: list[str] = []
    allowed = _allowed_citations(sources)
    cleaned_citations = [str(citation) for citation in citations]
    inline_citations = [
        f"[{match.group(1).strip()} § {match.group(2).strip()}]"
        for match in CITATION_RE.finditer(answer)
    ]
    if (
        any(citation not in allowed for citation in cleaned_citations)
        or any(citation not in allowed for citation in inline_citations)
        or any(citation not in answer for citation in cleaned_citations)
    ):
        violations.append("ungrounded_citation")

    normalized = normalize_text(answer)
    if any(promise in normalized for promise in FORBIDDEN_PROMISES):
        violations.append("forbidden_promise")
    if any(pattern.search(normalized) for pattern in FORBIDDEN_GAMBLING_ADVICE):
        violations.append("forbidden_gambling_advice")

    protected_answer, public_contacts = _protect_public_contacts(answer)
    pii_types_removed = find_pii_types(protected_answer)
    safe_answer = _restore_public_contacts(
        redact_text(protected_answer), public_contacts
    )
    if pii_types_removed:
        violations.append("pii_in_output")

    blocked = any(
        violation
        in {"ungrounded_citation", "forbidden_promise", "forbidden_gambling_advice"}
        for violation in violations
    )
    if blocked:
        safe_answer = FAIL_CLOSED_ANSWER
        cleaned_citations = []

    help_appended = False
    if gambling_support and GAMBLING_HELP_MESSAGE not in safe_answer:
        safe_answer = f"{safe_answer} {GAMBLING_HELP_MESSAGE}".strip()
        help_appended = True

    safe_answer = clean_chat_answer(safe_answer)
    return OutputGuardrailResult(
        answer=safe_answer,
        citations=cleaned_citations,
        violations=violations,
        pii_types_removed=pii_types_removed,
        citations_checked=len(inline_citations) + len(cleaned_citations),
        help_appended=help_appended,
        blocked=blocked,
    )
