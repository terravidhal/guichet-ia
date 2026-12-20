"""Locust load scenario for Guichet IA in deterministic demo mode.

Two kinds of traffic are mixed:
- ``POST /chat`` (weight 4): full multi-agent graph, RAG, tools, audit;
- ``POST /ask`` (weight 1): grounded RAG endpoint directly.

Every virtual user signs in once through ``POST /auth/token`` and then
round-robins POST requests across the API instances listed in
``LOAD_INSTANCES`` (two local uvicorn processes during the benchmark).

A fraction of questions (``LOAD_UNIQUE_RATE``) gets a unique reference suffix
so the Redis answer cache is bypassed and embedding/retrieval is exercised
under load. Set it to 0 for a cache-heavy profile.
"""

from __future__ import annotations

import itertools
import os
import uuid

from locust import HttpUser, between, task

INSTANCES = [
    url.strip().rstrip("/")
    for url in os.environ.get(
        "LOAD_INSTANCES", "http://127.0.0.1:8011,http://127.0.0.1:8012"
    ).split(",")
    if url.strip()
]
UNIQUE_RATE = float(os.environ.get("LOAD_UNIQUE_RATE", "0.3"))
EMAIL = os.environ.get("LOAD_USERNAME", "agent@paridemo.test")
PASSWORD = os.environ.get("LOAD_PASSWORD", "Demo-Agent-2026!")
USER_PREFIX = os.environ.get("LOAD_USER_PREFIX", "")
USER_COUNT = int(os.environ.get("LOAD_USER_COUNT", "200"))

_instance_counter = itertools.count()
_user_counter = itertools.count()

CHAT_QUESTIONS = [
    "Quels sont les horaires des agences le samedi ?",
    "Quelles sont les coordonnées officielles du service client ?",
    "Quels sont les types de paris hippiques proposés ?",
    "Quelles sont les règles sur les espèces et la tenue de caisse en agence ?",
    (
        "Une plainte est déposée pour le délai de règlement : quels sont les "
        "délais pour saisir le médiateur ?"
    ),
    "Le client conteste le délai de traitement et dépose une réclamation auprès du médiateur.",
    "Quelle est la retenue sur les gains d'un pari hippique ?",
    "Quel est le délai de paiement d'un gain sportif gagnant ?",
    "Comment changer son IBAN ?",
    "Quels sont les niveaux KYC et les plafonds de vérification d'identité ?",
    "Le client C-000102 souhaite changer son IBAN et fournir une pièce d'identité.",
    "Quand une authentification renforcée 2FA est-elle requise ?",
    "La cliente C-000103 demande une auto-exclusion de 30 jours.",
    (
        "Le client C-000105 demande le remboursement de son ticket de 25 000 FCFA "
        "dont le cheval est non-partant."
    ),
]

ASK_QUESTIONS = [
    "Quelle est la retenue sur les gains d'un pari hippique ?",
    "Quel est le délai de paiement d'un gain hippique en agence au-delà de 500 000 FCFA ?",
    "Quelles sont les durées d'auto-exclusion proposées ?",
    "Quels sont les plafonds de retrait pour un niveau 2 ?",
    "Quel est le montant maximum de dépôt en espèces en agence par jour ?",
    "Comment changer son IBAN ?",
    "Quel est l'âge minimum pour parier ?",
    "Combien de temps un ticket gagnant reste-t-il valable ?",
    "Quelle est la durée de conservation des pièces d'identité KYC ?",
    "Comment signaler un soupçon de fraude ?",
    "Quel est le délai pour saisir le médiateur ?",
    "Quelle est la capitale de l'Australie ?",
]


def _with_reference(question: str, unique: bool) -> str:
    if not unique:
        return question
    return f"{question} (demande {uuid.uuid4().hex[:8]})"


class GuichetUser(HttpUser):
    wait_time = between(0.2, 0.8)

    def on_start(self) -> None:
        self.instance_index = next(_instance_counter) % len(INSTANCES)
        self.base = INSTANCES[self.instance_index]
        user_index = next(_user_counter) % max(1, USER_COUNT)
        self.email = (
            f"{USER_PREFIX}{user_index:04d}@paridemo.test" if USER_PREFIX else EMAIL
        )
        self.token: str | None = None
        self._login()

    def _login(self) -> None:
        response = self.client.post(
            f"{self.base}/auth/token",
            data={"username": self.email, "password": PASSWORD},
            name="/auth/token",
        )
        if response.status_code != 200:
            raise RuntimeError(f"Login failed with HTTP {response.status_code}")
        self.token = str(response.json()["access_token"])

    def _headers(self) -> dict[str, str]:
        if self.token is None:
            self._login()
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }

    def _target(self, path: str) -> str:
        self.instance_index = (self.instance_index + 1) % len(INSTANCES)
        return f"{INSTANCES[self.instance_index]}{path}"

    @task(4)
    def chat(self) -> None:
        unique = uuid.uuid4().int % 1000 < int(UNIQUE_RATE * 1000)
        question = _with_reference(
            CHAT_QUESTIONS[uuid.uuid4().int % len(CHAT_QUESTIONS)], unique
        )
        with self.client.post(
            self._target("/chat"),
            json={"message": question},
            headers=self._headers(),
            name="/chat",
            catch_response=True,
            timeout=120,
        ) as response:
            if response.status_code != 200:
                response.failure(f"HTTP {response.status_code}")
                return
            payload = response.json()
            if not payload.get("answer") or payload.get("llm_mode") != "demo":
                response.failure("Invalid chat payload")
            elif payload.get("status") not in {
                "completed",
                "waiting_approval",
                "clarification",
                "refused",
                "escalated",
            }:
                response.failure(f"Unexpected status {payload.get('status')}")

    @task(1)
    def ask(self) -> None:
        unique = uuid.uuid4().int % 1000 < int(UNIQUE_RATE * 1000)
        question = _with_reference(
            ASK_QUESTIONS[uuid.uuid4().int % len(ASK_QUESTIONS)], unique
        )
        with self.client.post(
            self._target("/ask"),
            json={"question": question},
            headers=self._headers(),
            name="/ask",
            catch_response=True,
            timeout=120,
        ) as response:
            if response.status_code != 200:
                response.failure(f"HTTP {response.status_code}")
                return
            payload = response.json()
            if "answer" not in payload or payload.get("llm_mode") != "demo":
                response.failure("Invalid ask payload")
