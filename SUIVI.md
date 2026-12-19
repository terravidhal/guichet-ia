# Suivi — Guichet IA

## 19 décembre 2026 — Étape 1 : cadrage, plan, corpus et seed

### Fait

- Reprise du travail interrompu (`4fc23d0`) : relecture de `PLAN.md`, des 12 documents existants et
  des consignes. Conservation de la bonne base, corrections et compléments.
- `PLAN.md` mis à jour (version 1.1) pour couvrir les exigences de production à grande échelle :
  - API FastAPI sans état, plusieurs instances derrière un répartiteur, jetons courts et permissions
    recalculées côté serveur, checkpoints LangGraph dans PostgreSQL, SSE via Redis Pub/Sub.
  - SQLAlchemy 2 asynchrone + `asyncpg` avec pool borné et timeouts ; aucune connexion tenue pendant
    un appel LLM.
  - Worker `arq` séparé pour l'ingestion, la réindexation, la rétention de l'audit et les exports,
    jobs idempotents et reprise.
  - Résilience LLM : timeout, retries exponentiels avec jitter, disjoncteur partagé Redis,
    fournisseur de secours, mode démo déterministe sans clé, quotas, fail-closed.
  - Clés d'idempotence sur les actions d'outils (Redis en chemin rapide, contrainte unique
    PostgreSQL en source de vérité), approbations liées au hash des arguments.
  - Limite de débit et quotas métier atomiques dans Redis.
  - Logs JSON structurés avec `trace_id`, OpenTelemetry (OTLP), métriques Prometheus sur `/metrics`,
    sondes `/health/live` et `/health/ready`.
  - Migrations Alembic sans coupure (expand/contract, index `CONCURRENTLY`, Job dédié), liste
    d'index (HNSW, GIN, index partiels, audit), rétention du journal d'audit 5 ans par partitions
    mensuelles avec archivage/purge tracée par le worker.
  - Configuration 12-factor, secrets hors image, `.env.dev` jamais affiché/loggé/commité,
    `.env.example` factice.
  - Diagramme mermaid du graphe d'agents, modèle de données, matrice des rôles, garde-fous G1–G18,
    plan de tests et d'évaluations, scénario de démo sur 10 minutes, risques et limites.
- `docs/DECISIONS.md` créé : 15 ADR couvrant l'architecture, la base asynchrone, le RAG hybride et
  pgvector, les embeddings locaux, Redis/`arq`, la résilience LLM, les permissions/4 yeux,
  l'idempotence, le rate limiting, l'observabilité, les migrations, l'audit et sa rétention, la
  configuration/secrets, la console interne et le corpus/seed.
- `corpus/` complété à **17 documents Markdown** en français, cohérents entre eux :
  - `13-glossaire.md` — définitions opérationnelles et chiffres de référence.
  - `14-protection-donnees-conservation.md` — finalités, durées de conservation (KYC 5 ans, audit
    5 ans, logs techniques 90 jours, sauvegardes 35 jours), droits, incidents, usage de Guichet IA.
  - `15-securite-comptes-acces.md` — sécurité des comptes clients et internes, 2FA, sessions, IBAN,
    rôles, 4 yeux, sécurité spécifique du Guichet IA, incidents.
  - `16-service-client-contacts.md` — coordonnées officielles fictives, horaires des agences et
    services, canaux, priorités P1–P4, escalade et recours.
  - `17-actions-sensibles-validation-humaine.md` — outils de lecture, écriture directe, actions
    sensibles, seuils d'approbation, double validation, 4 yeux, idempotence, cas particuliers.
- Corrections apportées aux documents existants :
  - `02-reglement-paris-sportifs.md` : coquille « se réalisé » corrigée.
  - `04-procedure-reclamation.md` et `08-fonctionnement-agences.md` : renvois vers le document 17
    et le plan de garde-fous clarifiés.
  - `05-verification-identite-kyc.md` : `doc_id` aligné sur le nom de fichier.
  - `07-limites-de-mise.md` : paiement en espèces aligné sur les documents 03/08 (999 € nets par
    ticket, par client et par jour, puis virement ou chèque).
  - Nouveaux documents ajoutés pour couvrir les renvois déjà présents dans le corpus (14, 15, 16)
    et le glossaire/la procédure d'approbation (13, 17).
- `seed/` créé avec trois fichiers JSON valides et cohérents avec le corpus :
  - `seed/clients.json` : 10 clients fictifs (`C-000101` à `C-000110`), e-mails en `@example.test`,
    aucun IBAN complet (4 derniers chiffres + empreinte factice).
  - `seed/tickets.json` : 10 demandes (`T-2026-0041` à `T-2026-0050`) couvrant tous les scénarios
    de la démo et les cas de garde-fous.
  - `seed/payments.json` : 19 opérations (`P-2026-000101` à `P-2026-000119`) avec montants en
    centimes, retenues cohérentes et liens vers les demandes concernées.
- `.env.example` créé avec des valeurs factices couvrant toutes les variables de la pile (DB, Redis,
  `arq`, embeddings, retrieval, LLM principal/secours, disjoncteur, auth, rate limit, approbations,
  audit, observabilité, console).
- `SUIVI.md` créé (ce fichier).

### Vérifications effectuées

- Validation JSON des trois fichiers `seed/*.json` (chargement Python réussi).
- Présence des 17 fichiers `corpus/*.md` ; `doc_id` alignés sur les noms de fichiers.
- Relecture des renvois documentaires et des chiffres clés (retenue 10 % au-delà de 1 000 € de gain
  net par ticket, plafonds KYC, 999 € espèces, 500 € dépôt espèces/jour, 48 h ouvrées, 15 jours
  calendaires, 5 ans de conservation, 2FA > 1 000 €, 24 h après changement d'IBAN).
- `.env.dev` n'a pas été affiché ni modifié ; il reste couvert par `.gitignore`. Aucun secret dans
  les fichiers ajoutés.

### Limites, raccourcis et points à connaître

- **Code applicatif non encore écrit à cette étape** : ce jalon livre le plan, les décisions, le
  corpus, le seed et la configuration d'exemple. Les migrations Alembic, l'API, le graphe LangGraph,
  les outils, les tests, le Dockerfile, `docker compose`, le workflow GitHub Actions et les
  manifests Kubernetes seront ajoutés aux étapes suivantes. Il est donc normal qu'aucun `pytest`,
  `ruff` ou `mypy` ne soit exécutable ici.
- **Pas de Docker local** : PostgreSQL et Redis de développement sont fournis via `.env.dev`, mais
  l'image Docker, `docker compose` et Kubernetes ne pourront pas être exécutés dans cet
  environnement. Ils seront écrits puis validés statiquement (et signalés comme non exécutés
  localement).
- **Aucune clé LLM fournie** : aucune clé n'a été cherchée sur le serveur. Le mode `demo`
  déterministe est le chemin par défaut et testé ; le mode `live` reste à valider lorsqu'une clé
  compatible OpenAI sera fournie.
- **Règles et références fictives** : PariDemo, l'ARJH, le médiateur, les numéros, adresses et
  obligations citées sont fictifs et destinés à la démonstration. Ils ne constituent pas un avis
  juridique ou fiscal.
- **Aucun push ni déploiement** : commit local uniquement, avec l'auteur du dernier commit.

### Prochaines étapes (jalons suivants)

1. Squelette Python 3.12 (`pyproject.toml`, `src/guichet_ia/`), configuration `pydantic-settings`,
   logs JSON et rédaction PII.
2. Modèle SQLAlchemy 2 async + Alembic + migrations sans coupure + chargeur de seed idempotent.
3. Ingestion corpus et recherche hybride pgvector/plein texte via worker `arq`.
4. Graphe LangGraph (intake, triage, agents, verify, approbation, réponse), faux LLM déterministe,
   client LLM résilient (timeout, retries, disjoncteur, secours), registre d'outils typés,
   politique RBAC/4 yeux, idempotence.
5. API FastAPI (demandes, approbations, audit, santé, métriques), authentification, rate limiting,
   SSE, console interne.
6. Batterie pytest (sans LLM réel, sockets bloquées), jeu d'évaluation de 50 questions, `ruff`,
   `mypy` strict.
7. Dockerfile multi-étapes non-root, `docker compose`, workflow GitHub Actions, manifests
   Kubernetes, `README.md` orienté recruteur et scénario de démo final.

## 19 décembre 2026 — Étape 2 : socle applicatif

### Fait

- Squelette Python 3.12 : `pyproject.toml` (dépendances socle + dev, pytest asyncio, ruff, mypy
  strict), `.venv/` créé avec `python3 -m venv .venv` et installations via `.venv/bin/pip`.
- `app/core/config.py` : `Settings` Pydantic v2 chargé depuis l'environnement et `.env.dev` (ou
  `.env`), secrets en `SecretStr`, `llm_mode` (`demo` sans `LLM_API_KEY`, `live` sinon), refus d'un
  `AUTH_JWT_SECRET` factice en production, normalisation d'une URL PostgreSQL `+psycopg` vers
  `postgresql+asyncpg` sans modifier `.env.dev`.
- `app/core/` : Argon2id + JWT HS256 (`security.py`, scopes `agent`/`superviseur`/`admin` dérivés
  du rôle), logs JSON structurés avec `trace_id`/`span_id`/`request_id` et rédaction PII
  (`logging.py`), OpenTelemetry + export OTLP optionnel (`telemetry.py`), métriques Prometheus
  (`metrics.py`), client Redis async (`redis.py`), limiteur token bucket Lua atomique
  (`rate_limit.py`), client Redis et `observability`.
- `app/guardrails/redaction.py` : masquage e-mails, IBAN, cartes, téléphones, jetons et clés
  sensibles récursives ; utilisé par les logs, l'audit et l'endpoint d'audit.
- `app/db/` : `base.py`, `models.py` (agences, employés, clients, tickets CRM, paiements ERP,
  documents, chunks `vector(384)` + `tsvector` généré, conversations/messages, demandes
  d'approbation, `audit_events` partitionnée), `session.py` (moteur asyncpg + pool borné +
  timeouts `statement_timeout`/`lock_timeout`), `seed.py` (upsert idempotent agences/employés/
  clients/tickets/paiements, hashes Argon2id, UUID déterministes pour les employés).
- `seed/agencies.json` et `seed/employees.json` ajoutés (aucun mot de passe en clair) ; les
  mots de passe de démo sont dans `.env.example`, `.env.example` complété avec les variables
  `SEED_*`, et repris dans le `README.md`.
- `app/db/migrations/0001_initial.py` : schéma complet, extension `vector`, index HNSW et GIN par
  `CREATE INDEX CONCURRENTLY` en `autocommit_block`, index uniques partiels (document actif,
  approbations en attente), `audit_events` partitionnée par mois + partition par défaut + trigger
  append-only, downgrade complet. `alembic.ini` et `app/db/migrations/env.py` (moteur async).
- `app/audit/service.py` : chaînage SHA-256 sous `pg_advisory_xact_lock`, payload expurgé,
  `verify_audit_chain`.
- `app/api/` : `main.py` (factory FastAPI, lifespan moteur/session/Redis/limiteur, révision Alembic
  attendue), middleware ASGI (traceparent OTel, `x-request-id`/`x-trace-id`, logs d'accès JSON,
  métriques HTTP), `deps.py` (JWT + employé relu en base + scopes recalculés + rate limiting par
  utilisateur), routes `/health`, `/health/live`, `/health/ready` (DB + Redis + révision Alembic,
  `503` si dégradé), `/metrics`, `/auth/token` (OAuth2 mot de passe, audit succès/échec, rate
  limiting par IP), `/auth/me`.
- `app/rag/ingest.py` : parsing du frontmatter YAML, SHA-256, versionnement actif des 17 documents
  du corpus (idempotent). `app/eval.py` : point d'entrée explicite indiquant que le jeu doré et les
  métriques d'évaluation arrivent au jalon RAG.
- `Makefile` : `install`, `dev`, `migrate`, `seed`, `ingest`, `eval`, `test`, `lint`.
- `tests/` : 32 tests — configuration, sécurité (Argon2/JWT/scopes), rédaction, rate limiting
  Redis (burst/refus/fail-closed), audit chaîné/append-only/partitionnement, seed et corpus
  idempotents, santé/readiness/metrics, flux OAuth2 complet, 401/400, 429 par utilisateur,
  readiness `503` Redis coupé, schéma/index/partition et cycle migration upgrade → downgrade →
  upgrade. Base de test dédiée `guichet_ia_test` créée/migrée/supprimée par session ; sockets
  sortantes hors loopback bloquées.
- `README.md` rédigé (présentation honnête du jalon, démarrage, comptes de démo, endpoints,
  architecture, tests, limites) et `docs/DECISIONS.md` complété par les ADR-016 (auth/scopes),
  ADR-017 (rate limiting Redis) et ADR-018 (audit/migrations/base de test).

### Vérifications effectuées

- `timeout 120 .venv/bin/ruff check app tests` → `All checks passed!`
- `timeout 180 .venv/bin/mypy app tests` → `Success: no issues found in 42 source files`
- `timeout 240 .venv/bin/pytest` → `32 passed` (réseau externe bloqué, aucun appel LLM)
- `alembic upgrade head` exécuté sur la base de dev ; `app.db.seed` exécuté deux fois de suite
  (mêmes comptes 8/3/10/10/19, aucun doublon) ; `app.rag.ingest` exécuté deux fois (17 documents
  enregistrés puis 17 ignorés).
- Migration testée par pytest en upgrade → downgrade base → upgrade sur une base temporaire.
- `.env.dev` n'a jamais été affiché ni modifié ; seuls ses noms de variables, schéma, hôte, port et
  nom de base ont été inspectés pour diagnostiquer la normalisation `+psycopg` → `+asyncpg` et la
  disponibilité de `vector`/Redis. Aucun secret dans les fichiers ajoutés ou les logs.

### Limites, raccourcis et points à connaître

- **Ingestion partielle** : `make ingest` enregistre les métadonnées et SHA-256 des 17 documents
  dans `documents` (version active) ; le découpage en chunks, les embeddings `fastembed` locaux et
  la recherche hybride ne sont pas encore implémentés (jalon RAG suivant). Les tables `chunks`
  (vecteur 384, `tsvector`, index HNSW/GIN) sont déjà en place.
- **Évaluation non disponible** : `make eval` l'indique explicitement ; le jeu doré de 50 questions
  et le harnais de mesure arrivent avec le jalon RAG/agents.
- **Jeton de rafraîchissement** : le socle délivre uniquement le JWT d'accès OAuth2 ; le jeton
  opaque de rafraîchissement prévu par l'ADR-001 reste à livrer avec la session complète.
- **Pas de Docker local** : Docker, `docker compose`, GitHub Actions et Kubernetes restent pour les
  jalons suivants ; ils ne peuvent pas être exécutés ici.
- **Aucune clé LLM** : le mode `demo` est le seul chemin testé ; aucun appel réseau LLM n'est
  effectué, aucune clé n'a été cherchée sur le serveur.
- **Base de test** : `pytest` crée la base `guichet_ia_test` (l'utilisateur de dev a le droit
  `CREATEDB`), l'utilise et la supprime ; en CI, `TEST_DATABASE_URL` peut pointer vers une base
  dédiée existante (migrations appliquées par la fixture).
- **Redis de test** : les tests utilisent le Redis de `.env.dev` avec des clés uniques ou nettoyées
  (`guichet:rate:...`) ; aucun vidage global n'est fait.
- **Aucun push ni déploiement** : commit local uniquement avec l'auteur du dernier commit.
