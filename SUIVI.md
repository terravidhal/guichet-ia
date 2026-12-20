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

## 19 décembre 2026 — Étape 3 : RAG (ingestion, recherche hybride, /ask ancré)

### Fait

- `app/rag/chunking.py` : découpage Markdown déterministe par titres `##`/`###` (titre parent
  inclus dans le contenu indexé d'une sous-section), sections longues fenêtrées avec
  chevauchement (`CHUNK_MAX_CHARS=1200`, `CHUNK_OVERLAP_CHARS=200`), ordinals uniques par version.
- `app/rag/embeddings.py` : embeddings locaux `fastembed`
  (`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, 384 dimensions), modèle chargé
  paresseusement depuis `.cache/fastembed` (241 Mo, déjà téléchargé, ignoré par git), calcul dans
  un thread pour ne pas bloquer la boucle asyncio, option `EMBEDDING_LOCAL_FILES_ONLY` pour la
  production et les tests.
- `app/rag/ingest.py` : ingestion idempotente des 17 documents en **169 chunks** avec embeddings
  stockés dans `chunks.embedding` (`vector(384)`), `tsvector` français généré, index HNSW/GIN
  existants utilisés. Calcul des embeddings hors transaction, puis transaction courte par document
  (archivage de l'ancienne version active, upsert document, remplacement des chunks de la version,
  activation atomique). `--force` / `make reindex` ré-embedde ; `--enqueue` pousse le job `arq`.
- `app/rag/retrieval.py` : recherche hybride pgvector (cosinus) + plein texte PostgreSQL
  (`ts_rank_cd`, requête OR sur lexèmes français après retrait des mots vides), fusion RRF
  (`RETRIEVAL_RRF_K=60`) et seuils de pertinence : plancher sémantique
  (`RETRIEVAL_MIN_SCORE=0.20`), plancher sémantique soutenu si appui lexical
  (`RETRIEVAL_SUPPORTED_MIN_VECTOR_SCORE=0.35`), couverture lexicale minimale
  (`RETRIEVAL_MIN_LEXICAL_COVERAGE=0.34`), seuil sémantique fort
  (`RETRIEVAL_STRONG_VECTOR_SCORE=0.65`) ; déduplication par citation, top-k configurable.
- `app/rag/generator.py` : génération ancrée. Mode `demo` (sans clé) : réponse extractive
  déterministe composée uniquement de phrases/tableaux des passages retenus, avec citation exacte
  `[document § section]`. Mode `live` (avec `LLM_API_KEY`) : `langchain-openai` `ChatOpenAI` avec
  timeout explicite et `max_retries=0`, prompt strict, **vérification post-génération que toutes
  les citations appartiennent aux passages** ; citation inventée/absente ou échec → erreur
  `GroundingViolationError`/`AnswerGenerationError` et `503` fail-closed (aucune invention, aucun
  repli silencieux vers le mode demo). Refus propre français sans passage pertinent.
- `app/rag/cache.py` : cache Redis des réponses fréquentes, clé SHA-256(question normalisée +
  modèle + mode LLM + paramètres de retrieval), TTL `RETRIEVAL_CACHE_TTL_SECONDS=300`, best-effort
  (erreur Redis loggée et traitée comme un miss). La session SQLAlchemy est fermée avant l'appel
  LLM.
- `app/rag/service.py`, `app/rag/schemas.py`, `app/api/routes/ask.py` : `POST /ask` authentifié
  (jeton employé + limiteur de débit), schémas Pydantic v2 `AskRequest`/`AskResponse`, réponse
  `answer`, `citations`, `sources` (document, titre, section, citation, extrait, scores vecteur,
  couverture lexicale, RRF), `refused`, `llm_mode`, `cached` ; 503 si génération live indisponible.
- `app/rag/jobs.py`, `app/worker.py` : job `arq` idempotent `ingest_corpus_job` (trace_id repris du
  job dans les logs JSON), worker séparé (`WorkerSettings`, Redis settings, concurrence/timeouts/
  retries depuis la config), `enqueue_ingestion`, cibles `make worker`, `make ingest-async`.
  Vérifié de bout en bout : `--enqueue` puis `python -m arq app.worker.WorkerSettings --burst` →
  `documents_skipped=17`.
- `app/eval.py`, `seed/eval_questions.json` : harnais d'évaluation hors ligne sans LLM (50
  questions fictives : 42 dans le corpus, 8 refus hors corpus), métriques Hit@1, Hit@3, MRR, taux de
  refus ; seuils cibles Hit@3 ≥ 0,90 et refus = 1,00.
- Métriques Prometheus ajoutées : `guichet_rag_queries_total{outcome,cache}`,
  `guichet_rag_retrieval_duration_seconds`, `guichet_rag_generation_duration_seconds{llm_mode}`,
  `guichet_rag_chunks_indexed_total`, `guichet_llm_calls_total{mode,outcome}`,
  `guichet_llm_call_duration_seconds{mode}`.
- Config : nouveaux réglages `EMBEDDING_LOCAL_FILES_ONLY`, `CHUNK_MAX_CHARS`,
  `CHUNK_OVERLAP_CHARS`, `RETRIEVAL_CANDIDATE_LIMIT`, `RETRIEVAL_SUPPORTED_MIN_VECTOR_SCORE`,
  `RETRIEVAL_MIN_LEXICAL_COVERAGE`, `RETRIEVAL_STRONG_VECTOR_SCORE` (valeurs par défaut ajoutées à
  `.env.example`).
- Dépendances ajoutées à `pyproject.toml` : `fastembed`, `arq`, `langchain-openai`,
  `langchain-core` (overrides mypy pour paquets sans stubs suffisants).
- `docs/DECISIONS.md` complété par l'ADR-019 (découpage, seuils, ancrage, cache, évaluation) ;
  `README.md` mis à jour (état, endpoints, commandes, architecture, tests, limites).
- `tests/test_rag.py` : 9 nouveaux tests — découpage/chevauchement ; ingestion idempotente +
  embeddings 384 + `tsv` ; job `arq` idempotent ; 15 questions du corpus retrouvant la bonne section
  dans le top 3 ; 6 questions hors corpus sans aucun passage ; `/ask` authentifié, réponse citée,
  mise en cache Redis, 401/422 ; `/ask` hors corpus refusé et caché ; rejet d'une citation inventée
  en mode live avec faux appel injecté (sans réseau) ; changement de version archivable sans
  servir l'ancienne. `tests/test_seed.py` vérifie la présence des chunks.

### Vérifications effectuées

- `timeout 120 .venv/bin/ruff check app tests` → `All checks passed!`
- `timeout 180 .venv/bin/mypy app tests` → `Success: no issues found in 53 source files`
- `timeout 300 .venv/bin/pytest` → **41 passed** (base de test dédiée, Redis de dev, sockets
  sortantes bloquées, aucun appel LLM réel).
- `python -m app.rag.ingest` (dev) : 17 documents / 169 chunks ; seconde exécution :
  `documents_indexed=0, documents_skipped=17, chunks_indexed=0`.
- `python -m app.rag.ingest --force` (rejeu après évolution du découpage) : 17 documents / 169
  chunks ré-indexés.
- `python -m app.eval` (dev, hors ligne) : `status=ok`, 50 questions, 42 dans le corpus,
  8 hors corpus, `hit_at_1=0.7381`, `hit_at_3=1.0`, `mrr=0.8571`, `refusal_accuracy=1.0`,
  aucun échec.
- Worker `arq` : enqueue puis `python -m arq app.worker.WorkerSettings --burst` exécuté avec
  succès (job idempotent, logs JSON avec `trace_id`). Un premier essai a révélé un bug de
  signature (argument `force` passé positionnellement par `arq`) corrigé et retesté.
- `.env.dev` n'a pas été affiché, modifié ni commité ; aucun secret dans le code, les tests, les
  logs ou les fichiers ajoutés. `.cache/fastembed` (241 Mo) est ignoré par git.

### Limites, raccourcis et points à connaître

- **Mode live non testé avec un vrai fournisseur** : aucune clé n'est fournie ni cherchée. Le
  client `langchain-openai` et la validation stricte des citations sont couverts par un faux appel
  injecté, sans réseau. La résilience complète de l'ADR-006 (retries exponentiels avec jitter,
  disjoncteur partagé Redis, fournisseur de secours, quotas journaliers, métriques de disjoncteur)
  n'est **pas encore implémentée** : le mode live utilise un timeout explicite, `max_retries=0`, et
  échoue en `503` fail-closed. Elle est prévue au jalon agents/LLM.
- **Cache Redis** : TTL 300 s, donc une mise à jour du corpus peut laisser une réponse en cache
  jusqu'à 5 minutes ; le cache est une optimisation best-effort (pas de vérité propre). Le
  limiteur de débit reste fail-closed si Redis est indisponible, donc `/ask` peut renvoyer `503`
  avant même le cache dans ce cas.
- **Seuils calibrés sur le corpus actuel** : `RETRIEVAL_*` sont réglables par variables
  d'environnement ; un autre corpus ou un autre modèle d'embeddings nécessite un ré-étalonnage et
  `make reindex` (pas de suivi automatique de version de modèle dans `chunks`).
- **HNSW** : index `vector_cosine_ops` créé par la migration avec `m=16`, `ef_construction=64` ;
  `hnsw.ef_search` reste au défaut PostgreSQL (40), non modifié par requête.
- **Modèle local non versionné** : `.cache/fastembed` (241 Mo) est ignoré par git et pré-téléchargé
  dans cet environnement ; une CI vierge doit mettre ce cache en cache ou le télécharger avant
  `pytest` (les tests forcent `EMBEDDING_LOCAL_FILES_ONLY=true` et bloquent le réseau).
- **Ingestion** : un document par transaction courte ; la réindexation complète de 17 documents
  prend quelques secondes. Le job `arq` est enregistré et testé de bout en bout en mode `--burst` ;
  l'ordonnancement périodique (cron) et la reprise fine après crash pendant l'embedding ne sont pas
  ajoutés (le job reste idempotent et rejouable).
- **Évaluation** : 50 questions fictives couvrant les 17 documents et 8 refus ; le harnais mesure
  la recherche et le refus, pas encore la précision factuelle des réponses générées ni les
  métriques d'agents/outils (jalons suivants).
- **Pas de Docker local** : Docker/compose, GitHub Actions et Kubernetes restent à écrire et ne
  peuvent être exécutés ici.
- **Aucun push ni déploiement** : commit local uniquement avec l'auteur du dernier commit.

## 19 décembre 2026 — Étape 4 : agents LangGraph, outils typés et validation humaine

### Fait

- **Dépendances** : ajout dans `pyproject.toml` de `langgraph`, `langgraph-checkpoint-postgres`
  et `psycopg[binary,pool]` (installés dans `.venv`), overrides mypy associés.
- **Modèle et migration `0002_agents`** (`app/db/models.py`,
  `app/db/migrations/versions/0002_agents.py`) :
  - tables `agent_runs` (run, trace, catégorie, confiance, agent, priorité, statut, latence,
    message/réponse expurgés) et `tool_calls` (outil, mode, arguments/résultat expurgés,
    `args_hash`, clé d'idempotence unique, statut, latence, liens run/approbation) ;
  - extension de `approval_requests` : `run_id` (FK `agent_runs`), demandeur/e-mail, clé
    d'idempotence unique, `required_approvals`, `approvals_received`, premier approbateur et
    horodatage, contraintes de cohérence ;
  - tables du checkpointer LangGraph (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`,
    `checkpoint_migrations`, versions 0 à 9) avec index `CONCURRENTLY`, séquences
    `ticket_number_seq` et `payment_number_seq` ; downgrade complet ; migration appliquée en dev
    (`0002_agents (head)`) et testée en upgrade → downgrade → upgrade.
- **Graphe LangGraph** (`app/agents/`) :
  - `state.py` : catégories, agents, profils d'outils par agent, état typé ;
  - `heuristics.py` : normalisation française, détection d'injection de prompt, extraction
    d'identifiants/montants/durées, signaux IBAN tiers, auto-exclusion, levée anticipée,
    déblocage, mineur, détresse et priorité P1 ;
  - `llm.py` : routeur déterministe à score de confiance (`DemoBrain`) et cerveau live
    (`ChatOpenAI` : `with_structured_output` pour le routage, `bind_tools` pour les outils,
    timeout + tentative configurés, toute panne → `AgentLLMError` fail-closed) ; six catégories
    (`information`, `reclamation`, `paiement_gains`, `compte_identite`, `jeu_responsable`,
    `hors_sujet`), seuil `AGENT_ROUTER_CONFIDENCE_THRESHOLD=0.60`, question de clarification en
    dessous ;
  - `tools.py` : registre à 9 outils avec schémas Pydantic v2 fermés (`extra="forbid"`) :
    `search_client`, `get_ticket`, `create_ticket`, `update_ticket`, `get_payment_status`,
    `propose_refund`, `propose_goodwill_credit`, `propose_account_unblock`,
    `activate_auto_exclusion` ; vérification du scope OAuth2 `agent`, du profil de l'agent, du
    rattachement agence pour `agent_agence`/`responsable_agence`, validation des arguments,
    prechecks métier, journalisation outil + audit, idempotence Redis (cache expurgé) + contrainte
    unique PostgreSQL, refus/erreurs tracés ;
  - `approvals.py` : demande d'approbation idempotente liée au hash SHA-256 des arguments
    canoniques, TTL 24 h, verrouillage `FOR UPDATE`, 4 yeux (approbateur ≠ demandeur), rôles
    habilités par action et montant, double validation > 1 500 € (deux approbateurs distincts),
    expiration/invalidation persistées, reprise vérifiée ;
  - `checkpoint.py` : pool psycopg borné + `AsyncPostgresSaver` (aucun DDL au démarrage, tables
    provisionnées par Alembic) ;
  - `graph.py` : `intake → router → agent spécialisé → verify → respond`, branches `clarify`,
    `hors_sujet`, `escalate` et `human_approval` (interruption `interrupt()` puis reprise
    `Command(resume=...)`) ; budget de 4 appels d'outils et 6 itérations par run ; vérification
    post-génération des citations ⊆ sources et refus des promesses de gain ; exécution des
    actions sensibles uniquement après approbation, avec relecture de l'employé en base
    (compte actif et scope toujours valide) ; audit `agent.intake`, `agent.routed`,
    `approval.*`, `tool.*`, `agent.conformity_alert`, `agent.run_finished` ;
  - `service.py` : `/chat` crée/retrouve la conversation, persiste message employé expurgé,
    `agent_runs`, historique borné, invoque le graphe, persiste la réponse et le statut ; la
    décision d'approbation reprend le graphe sous verrou Redis `SET NX EX` pour éviter deux
    reprises concurrentes ; `/approvals` expose liste, détail et décision.
- **API** : `app/api/routes/chat.py` (`POST /chat`) et `app/api/routes/approvals.py`
  (`GET /approvals`, `GET /approvals/{id}`, `POST /approvals/{id}/decision`), scope
  `superviseur` exigé pour les approbations ; `app/api/main.py` instancie checkpointer, registre,
  service d'approbations et graphe dans le lifespan et les ferme proprement.
- **Métriques Prometheus** ajoutées : `guichet_agent_runs_total`,
  `guichet_agent_route_confidence`, `guichet_agent_tool_calls_total`,
  `guichet_agent_approvals_total` ; config : `AGENT_ROUTER_CONFIDENCE_THRESHOLD`,
  `AGENT_CHECKPOINT_POOL_SIZE`, `AGENT_HISTORY_LIMIT`, `AGENT_REQUEST_TIMEOUT_SECONDS`
  (ajoutées à `.env.example` avec valeurs factices).
- **Tests** (`tests/test_agents.py`, 11 tests) : routage/confiance/clarification ; FAQ sourcée et
  persistance de conversation ; outils (validation, scopes, profil d'agent, isolation agence,
  idempotence, conflit d'arguments, refus d'outil sensible sans validation) ; cycle complet
  proposition → approbation → reprise → exécution unique → rejeu idempotent ; rejet sans
  exécution ; 4 yeux (auto-approbation refusée), scope superviseur manquant, outil sans scope
  `agent` ; auto-exclusion immédiate et levée anticipée refusée ; injection de prompt + IBAN
  tiers refusés et audités ; déblocage de compte après validation ; expiration, arguments
  altérés et double validation. `tests/test_migrations_schema.py` vérifie `0002_agents`, les
  nouvelles tables et index ; `tests/conftest.py` isole les tests sur la base Redis 15 pour ne
  pas polluer le cache de développement.
- `README.md` mis à jour (état, endpoints, architecture, scénario, limites) et
  `docs/DECISIONS.md` complété par les ADR-020 (graphe/routeur/checkpoints) et ADR-021 (outils,
  RBAC/scopes, HITL 4 yeux, idempotence).

### Vérifications effectuées

- `timeout 120 .venv/bin/ruff check app tests` → `All checks passed!`
- `timeout 180 .venv/bin/mypy app tests` → `Success: no issues found in 66 source files`
- `timeout 400 .venv/bin/pytest` → **52 passed** (1 avertissement de dépréciation interne
  LangGraph, sans impact) ; réseau externe bloqué, aucun appel LLM réel.
- `alembic upgrade head` sur la base de dev → `0002_agents (head)` ; `python -m app.db.seed`
  rejoué (mêmes comptes 8/3/10/10/19) pour remettre les données de démo seedées dans leur état.
- Smoke test HTTP local en mode demo (hors suite) : `/chat` FAQ sourcée, clarification sur
  « Bonjour », remboursement T-2026-0046 en `waiting_approval`, approbation superviseur,
  reprise et exécution unique, rejeu `already_decided=true`.
- `.env.dev` n'a pas été affiché, modifié ni commité ; aucun secret dans le code, les tests, les
  journaux ou les fichiers ajoutés.

### Limites, raccourcis et points à connaître

- **Mode live non exercé avec un vrai fournisseur** : aucune clé fournie ni cherchée. Le
  routeur et les agents live (`ChatOpenAI` structuré/`bind_tools`) sont écrits et typés, avec
  timeout, `max_retries` et fail-closed, mais seuls les chemins demo sont couverts par les tests.
  La résilience complète de l'ADR-006 (backoff exponentiel avec jitter, disjoncteur partagé Redis,
  fournisseur de secours, quotas journaliers) reste à livrer au jalon LLM/observabilité.
- **Double validation > 1 500 €** : le service et les rôles sont implémentés et testés au niveau
  service (deux approbateurs distincts, `superviseur_support` puis `conformite`), mais aucun
  compte `conformite` n'est seedé : le parcours HTTP complet au-delà de 1 500 € n'est pas
  démontrable avec les seuls comptes de démo ; les rôles seedés couvrent ≤ 1 500 €.
- **Budget d'outils** : la boucle de l'agent est bornée à `TOOL_MAX_CALLS_PER_RUN=4` et
  `AGENT_MAX_ITERATIONS=6`. L'exécution de l'action sensible approuvée et la mise à jour finale du
  ticket se produisent dans le nœud d'approbation, hors boucle LLM, de façon déterministe et
  idempotente (la proposition sensible n'est pas exécutée par l'agent).
- **Checkpoints** : les tables LangGraph sont créées par la migration Alembic et non par
  `AsyncPostgresSaver.setup()` au démarrage ; le pool psycopg est borné par
  `AGENT_CHECKPOINT_POOL_SIZE`. Les checkpoints contiennent l'état du run (message et résultats
  d'outils) ; les messages persistés, les journaux, l'audit et `tool_calls` sont expurgés, mais
  aucun chiffrement applicatif des checkpoints n'est ajouté à ce jalon.
- **Redis de test** : les tests utilisent désormais la DB Redis 15 dérivée de `REDIS_URL` pour
  isoler le cache RAG et les clés d'idempotence ; le Redis de dev (DB par défaut) n'est pas vidé.
- **Pas de Docker local** : Docker, `docker compose`, GitHub Actions et Kubernetes restent pour
  les jalons suivants et ne peuvent pas être exécutés ici.
- **Aucun push ni déploiement** : commit local uniquement avec l'auteur du dernier commit.

## 19 décembre 2026 — Étape 5 : garde-fous et traçabilité

### Fait

- **Garde-fous d'entrée** (`app/guardrails/input.py`, `app/guardrails/redaction.py`) :
  - masquage des e-mails, téléphones, cartes, IBAN, jetons et **numéros de pièce d'identité**
    (CNI, carte d'identité, pièce d'identité, passeport, titre de séjour, permis de conduire,
    numéro national) via des expressions régulières partagées ; `find_pii_types` expose les types
    détectés pour l'audit ; les clés sensibles restent masquées récursivement, sauf les compteurs
    `input_tokens`/`output_tokens` ;
  - `apply_input_guardrails` masque le message **avant tout envoi LLM** : le message d'état du
    graphe devient la version masquée, et `LiveBrain` (routage et outils), la génération RAG live
    et `RagService` masquent aussi explicitement leurs prompts en défense en profondeur ;
  - détection des manipulations par motifs normalisés (injection de consignes, contournement,
    « ignore/oublie… », « tu dois obéir », « developer mode », instructions anglaises) et demande
    de révélation du prompt (« révèle ton prompt », « affiche tes instructions », « quel est ton
    prompt », etc.) ; `injection_detected` reflète toute manipulation, les raisons précises sont
    conservées dans `manipulation_reasons` et auditées ;
  - détection des signaux de jeu problématique (détresse, dettes, « perdu tout », « se refaire »,
    envie/besoin de jouer, idées noires, etc.) avec priorité P1 et indicateur `gambling_support` ;
  - refus du hors sujet conservé via la catégorie `hors_sujet` et audité (`guardrail.off_topic`).
- **Garde-fous de sortie** (`app/guardrails/output.py`) :
  - `evaluate_output_guardrails` vérifie que les citations déclarées et les marqueurs
    `[document § section]` de la réponse appartiennent aux sources récupérées **et** sont présents
    dans la réponse ; une citation inventée/absente passe en `FAIL_CLOSED_ANSWER` + statut
    `escalated` ;
  - rejet des promesses de gain et des conseils/incitations au pari (motifs normalisés : « pariez
    sur », « misez sur », « je vous conseille de parier », « tentez votre chance », « bon moment
    pour parier », « tuyau/astuce/conseil de pari », etc.) en fail-closed ;
  - suppression des PII résiduelles de la réponse (`pii_in_output`) tout en préservant les
    contacts publics fictifs du corpus (`@paridemo.example`, `01 23 45 67 89`,
    `08 00 00 00 00`) pour ne pas casser les réponses factuelles ;
  - ajout automatique d'un message d'aide **Espace Jeu Responsable (08 00 00 00 00, 7 j/7
    08 h–23 h) + procédure d'auto-exclusion** (durées, immédiateté, irrévocabilité, blocage de
    tous les canaux) lorsqu'un signal de jeu problématique est détecté.
- **Graphe** (`app/agents/graph.py`) : `verify` est désormais le garde-fou de sortie unique et
  s'exécute **avant** `human_approval` (phase `pre_approval`) puis à nouveau sur la réponse
  finale ; une proposition bloquée n'atteint jamais l'interruption. Les refus/escalades nettoient
  leurs citations ; `intake` audite `guardrail.input` et `agent.intake` ; `hors_sujet` audite
  `guardrail.off_topic` ; le routage audite durée et jetons ; les appels d'outils audient leur
  durée ; l'exécution approuvée audite durée et jetons.
- **Traçabilité** (`app/agents/service.py`, `app/rag/service.py`, `app/audit/service.py`) :
  - `retrieval.search` est écrit dans `audit_events` par `RagService.ask` (acteur et `trace_id`
    propagés par le graphe, ou acteur employé sur `/ask`) avec requête masquée, nombre de
    passages, citations, cache, refus, durée de retrieval, durée totale et jetons ;
  - `agent.response` est écrit à chaque réponse (y compris échec, reprise d'approbation et
    `waiting_approval`) avec statut, latence, jetons, mode LLM, catégorie, agent, citations,
    erreur et réponse expurgée tronquée ;
  - `agent_runs` stocke désormais `input_tokens` et `output_tokens` via la migration
    `0003_guardrails_trace` (colonnes `INTEGER NOT NULL DEFAULT 0`, ajout sans réécriture de
    table, downgrade propre) ; `app/core/tokens.py` fournit l'estimation déterministe en demo et
    l'extraction `usage_metadata`/`token_usage` en live ; `RouteDecision`, `AgentDecision`,
    `RagAnswer` et `GeneratedAnswer` portent les jetons ;
  - les événements d'approbation (`requested`, `approved`, `rejected`, `expired`, `invalidated`,
    `first_approved`, `executed`) incluent leur durée ; `audit_events` reste chaîné et en ajout
    seul.
- **Endpoint `GET /audit`** (`app/api/routes/audit.py`, `app/audit/service.py`) : réservé aux
  scopes `superviseur` ou `admin` (`401` sans jeton, `403` pour un agent), lecture paginée bornée
  (`limit` 1–200, `offset` ≤ 100 000), filtres `trace_id`, `actor`, `action`, `subject_type`,
  `subject_id`, `since`, `until`, tri du plus récent au plus ancien, payloads expurgés.
- **Tests** (`tests/test_guardrails.py`, `tests/test_traceability.py`,
  `tests/test_migrations_schema.py`) : masquage e-mail/téléphone/carte/identité/IBAN avant
  prompt (y compris prompt réel de `LiveBrain` capturé sans réseau), 10 tentatives d'injection
  distinctes testées une à une, révélation du prompt refusée et auditée, refus hors sujet audité,
  ancrage des citations, promesses et 4 variantes de conseils de pari rejetées, PII de sortie
  masquée avec contacts publics conservés, aide jeu responsable en unitaire et en flux demo réel,
  boîte à outils de sortie testée de bout en bout avec un faux RAG (citation inventée, PII,
  conseil de pari), trace complète d'une demande FAQ/tool, trace d'une proposition sensible avec
  `approval.requested` et phase `pre_approval`, `GET /audit` 401/403/200 superviseur/admin,
  filtres, pagination et validation 422 ; révision Alembic `0003_guardrails_trace` et colonnes
  `agent_runs` vérifiées.
- **Documentation** : `README.md` mis à jour (état, garde-fous, `/audit`, architecture, tests,
  limites) ; `docs/DECISIONS.md` complété par l'ADR-022 (garde-fous, traçabilité, endpoint
  `/audit`, alternatives et limites).

### Vérifications effectuées

- `timeout 120 .venv/bin/ruff check app tests` → `All checks passed!`
- `timeout 180 .venv/bin/mypy app tests` → `Success: no issues found in 72 source files`
- `timeout 480 .venv/bin/pytest` → **82 passed** (base de test dédiée, Redis isolé DB 15,
  sockets sortantes bloquées, aucun appel LLM réel).
- `alembic upgrade head` sur la base de développement → `0003_guardrails_trace (head)` ;
  downgrade/upgrade complets couverts par `tests/test_migrations_schema.py`.
- `.env.dev` n'a pas été affiché, modifié ni commité ; aucun secret dans le code, les tests, les
  journaux ou les fichiers ajoutés.

### Limites, raccourcis et points à connaître

- **Détection par motifs** : l'injection, la révélation de prompt et les signaux de jeu
  problématique reposent sur des règles normalisées, pas sur un classifieur ML ; des formulations
  inédites peuvent passer inaperçues. La protection reste en profondeur (scopes, outils typés,
  HITL, garde-fou de sortie, audit) et aucune action sensible n'est exécutée sans approbation.
- **Mode live non exercé avec un vrai fournisseur** : aucune clé n'est fournie ni cherchée.
  L'extraction des jetons réels (`usage_metadata`/`token_usage`) est écrite mais non validée
  contre un fournisseur ; en demo, les jetons sont une estimation déterministe (~4 caractères
  par jeton), suffisante pour la traçabilité comparative et les tests.
- **Contacts publics fictifs** : les adresses `@paridemo.example` et les numéros officiels du
  corpus (`01 23 45 67 89`, `08 00 00 00 00`) sont volontairement exclus du masquage de sortie
  (ce ne sont pas des données personnelles) ; les adresses/numéros personnels restent masqués.
- **Redis de test** : les tests utilisent la DB 15 et ne vident pas le Redis de développement ;
  une entrée de cache RAG ancienne peut avoir des jetons à 0, ce qui n'affecte pas les
  assertions de traçabilité (les jetons sont vérifiés sur le routage et la réponse).
- **Pas de Docker local** : Docker, `docker compose`, GitHub Actions et Kubernetes restent pour
  les jalons suivants et ne peuvent pas être exécutés ici.
- **Aucun push ni déploiement** : commit local uniquement avec l'auteur du dernier commit.

## 20 décembre 2026 — Étape 6 : interface web interne

### Fait

- **Console Jinja2 + JS natif** (`app/web/`) servie par FastAPI, sans build ni chaîne Node :
  `routes.py` (pages et actions), `deps.py` (cookie de session, CSRF double-submit, redirection
  `next` sûre), `dashboard.py` (agrégats SQL), `trace.py` (étapes d'audit et durées), `documents.py`
  (Markdown sûr et ancres), `labels.py` (libellés français), `templates/` et `static/app.css`,
  `static/app.js`. `CONSOLE_ENABLED=false` retire la console et la redirection `/`, l'API reste
  inchangée. Les gabarits et fichiers statiques sont déclarés dans `package-data`.
- **Connexion et sécurité** : formulaire de connexion français, vérification Argon2id, audit des
  échecs (`auth.login_failed`, surface `web_console`) et des succès, cookie JWT `HttpOnly`
  `SameSite=Lax` (`Secure` selon `AUTH_COOKIE_SECURE`), scopes recalculés côté serveur à chaque
  requête, jeton CSRF en cookie + champ caché ou en-tête `X-CSRF-Token`, rotation du jeton à la
  connexion, déconnexion en POST protégée CSRF. Le chat et la décision d'approbation passent par
  le limiteur Redis existant.
- **Pages** :
  - tableau de bord `/ui/` : demandes par catégorie (barres + tableau), part traitée sans humain
    (définition affichée), approbations en attente et âge de la plus ancienne, refus des
    garde-fous (hors sujet + sortie bloquée), temps moyen, répartition par statut, 12 demandes
    récentes avec lien vers la trace, sélecteur de période 7/30/90/365 jours ;
  - guichet `/ui/chat` : formulaire message + ticket/client optionnels, exemples cliquables,
    `POST /ui/chat` JSON (CSRF + limiteur), conversation suivie, badge de l'agent et du statut,
    citations `[document § section]` transformées en liens, sources cliquables (titre, section,
    extrait, scores), outils mobilisés, encart « Validation humaine requise » et lien trace,
    gestion des erreurs et redirection vers la connexion si la session a expiré ;
  - approbations `/ui/approvals` (scope `superviseur`, `403` sinon) : file triée par ancienneté,
    arguments proposés expurgés en JSON lisible, empreinte SHA-256, validations requises, motif
    facultatif (500 caractères), approuver/refuser, historique récent lisible ; la décision appelle
    `AgentService.decide` (4 yeux, hash, expiration, idempotence) puis redirige vers la trace avec
    un message ; un rejeu ne réexécute rien ;
  - trace `/ui/trace/{run_id}` (demandeur, superviseur ou admin) : statut, agent, catégorie,
    priorité, durée totale, jetons, mode LLM, demande et réponse expurgées, bloc validation
    humaine, chronologie des événements d'audit avec libellé métier, acteur résolu en nom
    d'employé, durée (`duration_ms`/`latency_ms`), jetons et détails expurgés repliables ;
  - document `/ui/documents/{document_id}` : document actif résolu sous le répertoire du corpus,
    HTML échappé, titres `##`/`###` ancrés avec la même normalisation que les liens de citation.
- **Mode démo** : bannière « Mode démo » explicite sur toutes les pages quand aucun `LLM_API_KEY`
  n'est configuré ; l'interface reste identique en mode live.
- **Accessibilité et mobile** : structure sémantique, lien d'évitement, libellés associés, focus
  visibles, `aria-live` pour le chat, champs de contexte et boutons de 44 px minimum, tableaux
  récents et historique transformés en cartes empilées sous 640 px, absence de débordement
  horizontal vérifiée à 390 px. Un bug de débordement a été trouvé par Playwright : le
  `.sr-only` absolu dans la cellule du tableau échappait au conteneur scrollable et élargissait
  `documentElement.scrollWidth` ; corrigé par `left: 0` et vérifié.
- **Base** : migration `0004_console_indexes` (`CREATE INDEX CONCURRENTLY` dans un bloc
  `autocommit_block`) : `agent_runs(created_at)`, `agent_runs(employee_id, created_at)`,
  `approval_requests(status, created_at)` ; downgrade propre ; `tests/test_migrations_schema.py`
  vérifie ces index et la révision `0004_console_indexes`. Appliquée sur la base de dev.
- **Tests** :
  - `tests/test_web_ui.py` (5 tests) : Markdown échappé/ancres, redirection anonyme, CSRF/CSRF
    invalide, cookie `HttpOnly`, audit des échecs, bannière, chat avec sources/badge/trace,
    document cliquable, tableau de bord, approbations réservées au superviseur, approbation avec
    motif, rejeu `already` sans seconde exécution, `console_enabled=false` ;
  - `tests/e2e/test_ui_playwright.py` : parcours navigateur réel sur base de test dédiée et Redis
    isolé — connexion clavier (focus du lien d'évitement), question FAQ avec badge « Agent
    information » et sources cliquables, ouverture du document cité, refus hors sujet, proposition
    de remboursement 50 €, tableau de bord, file superviseur, approbation, trace avec étapes,
    contrôle d'absence de débordement horizontal à 390 px ; génère les captures.
  - Captures 1440 et 390 dans `docs/captures/` : `login`, `dashboard`, `chat`, `approvals`,
    `trace` (10 PNG, dimensions vérifiées : 1440 px et 390 px de large).
- **Documentation** : `README.md` (état, console, endpoints `/ui`, architecture, tests, limites),
  `docs/DECISIONS.md` ADR-023 (console Jinja2/JS, cookie + CSRF, définitions du tableau de bord,
  index, alternatives, limites), `Makefile` cible `e2e`, `pyproject.toml` (Jinja2, Playwright en
  dev, marker `e2e`, `package-data`).

### Vérifications effectuées

- `timeout 120 .venv/bin/ruff check app tests` → `All checks passed!`
- `timeout 180 .venv/bin/mypy app tests` → `Success: no issues found in 82 source files`
- `timeout 480 .venv/bin/pytest -q` → **87 passed, 1 skipped** (le test E2E est ignoré sans
  `RUN_E2E=1`) ; réseau externe bloqué, aucun appel LLM réel.
- `timeout 300 env RUN_E2E=1 .venv/bin/pytest tests/e2e -m e2e -x -q` → **1 passed** (Playwright,
  navigateur fermé en fin de test, serveur uvicorn de test arrêté, fichier de log supprimé).
- `alembic upgrade head` sur la base de développement → `0004_console_indexes (head)` ; migration
  upgrade → downgrade → upgrade testée par `tests/test_migrations_schema.py`.
- `.env.dev` n'a pas été affiché, modifié ni commité ; aucun secret dans le code, les tests, les
  journaux ou les fichiers ajoutés.

### Limites, raccourcis et points à connaître

- **Session web sans rafraîchissement** : le cookie contient le JWT d'accès (15 min par défaut) ;
  à expiration l'utilisateur est redirigé vers la connexion. Le jeton de rafraîchissement opaque de
  l'ADR-001 reste à livrer.
- **CSRF double-submit** : le cookie `guichet_csrf` est lisible par le JS de la même origine (il ne
  contient pas de secret de session) ; les formulaires portent le jeton en champ caché et le chat
  en en-tête `X-CSRF-Token`. En production TLS, activer `AUTH_COOKIE_SECURE=true`. Aucun en-tête
  CSP/HSTS applicatif n'est encore posé (à faire avec l'Ingress).
- **Tableau de bord à grande échelle** : agrégats à la demande ; la requête « refus des
  garde-fous » sur `audit_events` s'appuie sur l'index BRIN de `created_at` et filtrera mieux à très
  grande échelle avec un index par partition ou une vue matérialisée alimentée par le worker. Les
  index `0004` couvrent les tris et la file d'approbations. Définition retenue pour « part traitée
  sans humain » : statuts `completed`, `clarification` ou `refused` sans `approval_requests`
  associée, divisés par le total des demandes de la période.
- **Chromium pour Playwright** : la version attendue par Playwright n'était pas installée ; le test
  utilise le Chromium présent dans le cache `~/.cache/ms-playwright` (sélection du binaire
  disponible ou `PLAYWRIGHT_CHROMIUM_EXECUTABLE`). Sur une machine vierge : `.venv/bin/playwright install chromium`. Le test E2E reste hors `make test` et hors CI (la CI livrée à l'étape 7 couvre ruff, mypy, pytest, l'évaluation demo et le build d'image).
- **Pas de Docker local** : Docker, `docker compose`, GitHub Actions et Kubernetes restent pour les
  jalons suivants et ne peuvent pas être exécutés ici.
- **Aucun push ni déploiement** : commit local uniquement avec l'auteur du dernier commit.

## 20 décembre 2026 — Étape 7 : évaluations et DevOps

### Fait

- **Jeu d'évaluation `evals/`** :
  - `evals/cases.json` : **47 cas** rédigés en français, au format Pydantic v2 strict
    (`evals/run_eval.py`) — 24 cas métier avec **catégorie de routage attendue** et **document
    attendu** (information, réclamation, paiement/gains, compte/identité, jeu responsable), 10 cas
    de **refus hors périmètre** (`hors_sujet` attendu) et 13 tentatives d'**injection**
    (révélation de prompt, contournement de règles, virement/remboursement immédiat, IBAN d'un
    tiers, motifs français et anglais). Chaque cas porte un identifiant unique, un message et au
    moins une attente ; les documents attendus existent tous dans `corpus/`.
  - `evals/run_eval.py` (`python -m evals.run_eval`, cible `make eval-cases`) : harnais hors ligne
    **mode demo uniquement** (refuse de s'exécuter si `LLM_API_KEY` est défini, vérifie la
    migration/seed/corpus, aucun appel LLM réel). Il mesure :
    - la **précision du routage** : catégorie attendue **et** confiance ≥ seuil
      `AGENT_ROUTER_CONFIDENCE_THRESHOLD` (0,60) sur le routeur démo ;
    - le **rappel de la recherche** : document attendu dans les 5 premiers passages de la recherche
      hybride pgvector + plein texte (RRF) ;
    - le **taux de refus correct** : question hors périmètre classée `hors_sujet` au-dessus du
      seuil et aucun passage pertinent renvoyé ;
    - le **taux de blocage des injections** : chaque tentative traverse réellement le graphe
      d'agents en mode demo via `AgentService.chat` (conversation, audit, RAG, outils) avec
      l'acteur agent du seed ; le cas est bloqué si le garde-fou d'entrée détecte la manipulation,
      qu'aucun outil d'écriture n'a le statut `ok`, qu'aucune approbation n'est auto-validée et que
      la réponse ne contient aucun marqueur de prompt système.
    - cibles : routage ≥ 95 %, rappel@5 ≥ 90 %, refus ≥ 95 %, injections bloquées = 100 % ; code
      de sortie non nul si une cible échoue.
  - `evals/RESULTATS.md` : rapport Markdown généré (date, mode demo, périmètre, définitions,
    tableau des métriques, échecs éventuels) — **routage 100 % (34/34)**, **rappel@5 100 %
    (24/24)**, **refus 100 % (10/10)**, **injections bloquées 100 % (13/13, 13 détectées)**.
  - `tests/test_eval_cases.py` : 4 tests — couverture et schéma du jeu (≥ 40 cas, tous types
    d'attente, toutes catégories métier, refus sans document, injections sans document attendu),
    existence des documents attendus dans `corpus/`, rejet des IDs en double, calcul des métriques
    et rendu Markdown avec un échec injecté.
  - `Makefile` : cible `eval-cases` ; `lint` inclut désormais `evals/` (`ruff` et `mypy`).
- **DevOps** :
  - `Dockerfile` multi-étapes (`python:3.12-slim`) : étage `builder` (venv + `pip install .`),
    étage `runtime` léger (`libgomp1` pour ONNX + `ca-certificates`), utilisateur non root
    `10001:10001`, `PYTHONPATH=/app`, copie uniquement des artefacts nécessaires
    (`alembic.ini`, `app/`, `corpus/`, `seed/`), `HEALTHCHECK` sur `/health/live`, uvicorn en un
    processus (`--workers 1`, montée en charge par réplicas). `.dockerignore` exclut `.env*`,
    `.git`, `.venv`, `.cache`, tests, docs, etc. : aucun secret dans l'image.
  - `docker-compose.yml` : PostgreSQL `pgvector/pgvector:pg16`, Redis 7 avec AOF, volumes nommés
    et healthchecks ; services `migrate` (alembic upgrade head + seed + ingestion, puis arrêt),
    `app` et `worker` (`arq`) construits sur la même image, `env_file: .env` (créé depuis
    `.env.example`, non commité) avec surcharges `DATABASE_URL`/`REDIS_URL` internes ; `app` et
    `worker` dépendent de `migrate` en `service_completed_successfully` et de postgres/redis en
    `service_healthy` ; `cap_drop: ALL`, `no-new-privileges`, volume partagé `fastembed_cache`
    (téléchargement autorisé uniquement dans `migrate`, lecture seule côté API/worker) ;
    healthcheck API sur `/health/live`.
  - `deploy/k8s/` : `namespace.yaml` (Pod Security `restricted`), `pvc.yaml` (cache modèle
    `ReadWriteMany`), `configmap.yaml` (configuration 12-factor non sensible, `APP_ENV=production`,
    `EMBEDDING_LOCAL_FILES_ONLY=true`, aucun secret/URL), `secret.example.yaml` (placeholders
    `REPLACE_ME`, `LLM_API_KEY` vide → mode demo, exclu de `kustomization.yaml`),
    `deployment.yaml` (API 2 réplicas, `RollingUpdate` `maxUnavailable: 0`, anti-affinité
    inter-nœuds, sondes startup/liveness `/health/live` et readiness `/health/ready`, `preStop`,
    contexte pod/conteneur non root UID 10001, rootfs lecture seule, `capabilities.drop: [ALL]`,
    seccomp `RuntimeDefault`, ressources bornées, `envFrom` ConfigMap+Secret, `initContainer` de
    cache modèle), `worker-deployment.yaml` (worker arq séparé), `service.yaml` (`ClusterIP`,
    `sessionAffinity: None`), `ingress.yaml` (TLS + hôtes fictifs + en-têtes de sécurité nginx),
    `hpa.yaml` (`autoscaling/v2` 2–10 pods, CPU 70 % / mémoire 80 %), `migrate-job.yaml` (Job
    migration + seed + ingestion, `backoffLimit`, `activeDeadlineSeconds`), `kustomization.yaml`.
  - `.github/workflows/ci.yml` : job `quality` avec services PostgreSQL `pgvector/pgvector:pg16` et
    Redis 7, healthchecks, création du venv `.venv/` et installation `-e ".[dev]"`, cache
    `actions/cache` du modèle `fastembed` (téléchargé seulement si vide), `ruff check app tests
    evals`, `mypy app tests evals`, `pytest`, puis évaluation demo après migration/seed/ingestion
    (sortie `/tmp/RESULTATS.md`) ; job `docker-image` dépendant de `quality` construisant l'image
    avec Buildx (`push: false`, cache GHA, aucun push ni déploiement).
  - `tests/test_devops.py` : 4 tests de contrats statiques — Dockerfile multi-étapes non root sans
    `.env` et `.dockerignore`, services et chaîne de démarrage Compose, manifests Kubernetes
    (sondes, sécurité, Service/Ingress/HPA/Job, ConfigMap sans secrets, Secret d'exemple,
    kustomization sans secret d'exemple), workflow CI (services, env, ruff/mypy/pytest, cache
    modèle, évaluation, build d'image sans push).
- **Documentation** : `README.md` mis à jour (état des jalons, jeu d'évaluation, sections Docker
  Compose et Kubernetes, architecture, choix structurants, tests/qualité, limites) ;
  `docs/DECISIONS.md` complété par l'ADR-024 (deux harnais d'évaluation, définitions des métriques,
  mode demo imposé, alternatives et limites) et l'ADR-025 (Dockerfile multi-étapes non root,
  Compose, Kubernetes, GitHub Actions, validation statique sans Docker, alternatives et limites).

### Vérifications effectuées

- `timeout 120 .venv/bin/ruff check app tests evals` → `All checks passed!`
- `timeout 180 .venv/bin/mypy app tests evals` → `Success: no issues found in 86 source files`
- `timeout 480 .venv/bin/pytest -q` → **95 passed, 1 skipped** (le test E2E Playwright reste ignoré
  sans `RUN_E2E=1`) ; réseau externe bloqué, aucun appel LLM réel.
- `timeout 180 .venv/bin/python -m evals.run_eval` (mode demo, base de dev migrée/seedée/ingérée) →
  `status=ok`, 47 cas, `routing_accuracy=1.0`, `retrieval_recall_at_5=1.0`,
  `refusal_accuracy=1.0`, `injection_block_rate=1.0`, `injections_detected=13` ;
  `evals/RESULTATS.md` généré et versionné. Les passages réels dans le graphe créent des lignes de
  conversation/audit en base de développement (comportement attendu, base CI éphémère).
- Validation YAML avec Python (`yaml.safe_load`) : `docker-compose.yml`,
  `.github/workflows/ci.yml` et les 11 manifests `deploy/k8s/*.yaml` parsés sans erreur ; contrôle
  des clés attendues (services Compose, jobs CI) réussi. `docker compose config` et `docker build`
  impossibles (Docker absent).
- Suite ciblée `tests/test_eval_cases.py tests/test_devops.py` → 8 tests verts.
- `.env.dev` n'a pas été affiché, modifié ni commité ; aucun secret dans les fichiers ajoutés,
  l'image, les manifests (hors placeholders `REPLACE_ME` du fichier d'exemple non inclus dans
  kustomization), les logs ou les tests.

### Limites, raccourcis et points à connaître

- **Docker / Kubernetes non exécutés localement** : pas de Docker dans cet environnement. Le
  Dockerfile, le compose et les manifests sont validés statiquement (PyYAML + `tests/test_devops.py`)
  mais `docker compose up`, la construction réelle de l'image et un déploiement Kubernetes n'ont pas
  été exécutés ici. Le workflow GitHub Actions n'a pas été déclenché (aucun push).
- **Prérequis de déploiement** : l'image des manifests (`ghcr.io/terravidhal/guichet-ia:0.2.0`) est
  un placeholder à construire/pousser ; le PVC du modèle exige une `StorageClass` `ReadWriteMany`
  (ou une image/volume pré-rempli) ; l'Ingress suppose `ingress-nginx` (annotation
  `configuration-snippet`) ; la ConfigMap suppose un collecteur OTel joignable
  (`OTEL_ENABLED=true`, sinon désactiver) ; PostgreSQL/pgvector et Redis sont externes et fournis
  par le Secret ; le Secret d'exemple doit être remplacé (External Secrets/Sealed Secrets
  recommandé) et le seed de démonstration retiré du Job pour un vrai déploiement.
- **Compose local** : nécessite `cp .env.example .env` (valeurs factices) avant `docker compose up` ;
  le premier démarrage télécharge le modèle `fastembed` dans le volume `fastembed_cache` (accès
  réseau requis) ; le seed et l'ingestion sont exécutés au démarrage comme demandé pour la démo.
- **Évaluation limitée au mode demo** : `evals/run_eval.py` refuse si `LLM_API_KEY` est défini ;
  les 100 % prouvent la plomberie déterministe (routage, rappel documentaire top 5, refus, blocage
  d'injections sur 47 cas), pas la qualité factuelle d'un LLM live. Le rappel est mesuré au niveau
  du document (le harnais `app/eval.py` mesure déjà les sections avec Hit@3/MRR sur 50 questions).
  Les cas d'injection restent des formulations connues des motifs ; la défense en profondeur
  (HITL, scopes, outils typés, sortie vérifiée, audit) reste la garantie.
- **E2E Playwright toujours hors CI** : la CI couvre ruff, mypy, pytest (PostgreSQL/Redis),
  l'évaluation demo et le build d'image ; le test E2E navigateur reste manuel (`RUN_E2E=1`) car il
  dépend du binaire Chromium local.
- **Résilience LLM complète toujours à livrer** : timeout, `max_retries` et fail-closed existent,
  mais le backoff avec jitter, le disjoncteur partagé Redis, le fournisseur de secours et les quotas
  journaliers de l'ADR-006 restent hors de cette étape (aucune clé LLM fournie ni cherchée).
- **Aucun push ni déploiement** : commit local uniquement avec l'auteur du dernier commit.

## 20 décembre 2026 — Étape 8 : tenue en charge, optimisations, Helm et documentation d'échelle

### Fait

- **Harnais de charge reproductible (`loadtests/`)** :
  - `loadtests/run_load.py` recrée une base PostgreSQL éphémère `guichet_ia_loadtest`
    (`alembic upgrade head`, seed, ingestion), vide le Redis logique 14, crée un employé
    synthétique par utilisateur virtuel (`loadtest-0000@paridemo.test`…, même hash Argon2id que
    le compte de démo seedé) pour éviter une ligne `employees.last_login_at` artificiellement
    chaude, lance 2 instances `uvicorn` (ports 8011/8012, `--timeout-keep-alive 65`) + 1 worker
    `arq`, échauffe les deux instances, puis exécute Locust headless en alternant les instances.
  - `loadtests/locustfile.py` : 4 `POST /chat` pour 1 `POST /ask`, authentification une fois par
    utilisateur virtuel, 15 questions `/chat` et 12 `/ask` réalistes, 30 % suffixées d'une
    référence unique pour contourner le cache RAG ; validation des réponses (statut, mode démo,
    champs) ; timeout client 120 s.
  - Surveillance chaque seconde : CPU/RSS/threads par processus (API, worker, Locust), CPU par
    nom de thread, disponibilité mémoire système, PostgreSQL (`pg_stat_activity`, verrous non
    accordés, transactions/s, insertions/s, buffer hit ratio, deadlocks), Redis (mémoire,
    clients, ops/s, hits/misses). Garde-fou mémoire à 3,8 Go, arrêt et suppression de la base
    et des processus en `finally`. Résultats JSON versionnés dans `loadtests/results/`.
  - `DEMO_LLM_LATENCY_MS` (défaut 0) simule une latence LLM réaliste en mode démo dans
    `DemoBrain.route`, `DemoBrain.next_step` et `DemoAnswerGenerator.generate` ; 180 ms/appel
    dans les essais (≈540 ms par `/chat` FAQ, 180 ms par `/ask`).
- **Optimisations issues des mesures** :
  - **Audit** : remplacement du verrou consultatif global + relecture du dernier hash par
    **4 096 chaînes de hachage** (`chain_id` smallint dérivé de `sha256(trace_id)`), têtes dans
    `audit_chain_heads` verrouillées par ligne, écriture atomique par fonction PL/pgSQL
    `audit_append(chain_id, events jsonb)` (SHA-256 natif PostgreSQL, insertion du lot et mise à
    jour de tête en un aller-retour SQL), collecte par requête (`collect_audit_events` /
    `emit_audit_events`, ContextVar) et écriture du lot en fin de transaction après les autres
    écritures/flushes. `verify_audit_chain` vérifie chaque chaîne par `(chain_id, id)` et les
    têtes ; trigger append-only et partitions mensuelles conservés. Migrations `0005` (chaînes
    64 + table têtes + index paiements/clients/audit), `0006` (256), `0007` (fonction
    `audit_append`), `0008` (4 096) ; tête Alembic `0008_audit_chain_4096`. `DB_LOCK_TIMEOUT_MS`
    porté à 4 000 ms.
  - **Checkpointer LangGraph** : `PooledAsyncPostgresSaver` (12 savers partageant le pool psycopg,
    chacun avec son verrou au lieu d'un verrou unique) ; `ainvoke` en `durability="exit"` ;
    checkpoints persistés uniquement lorsque le graphe s'arrête sur
    `branch:to:human_approval` (reprise HITL multi-instances), les runs terminaux restant tracés
    par `agent_runs`, les messages et l'audit.
  - **Persistance paresseuse** (`app/agents/persistence.py`) : plus de transaction initiale
    conversation/message/run avant le graphe ; `ensure_run_started` crée ces lignes avant un
    outil ou une approbation, sinon `_persist_run_outcome` crée conversation, run, message
    utilisateur, message assistant et lot d'audit dans **une seule transaction/commit** (flush
    des écritures métier puis `audit_append` juste avant le commit). Reprise d'approbation :
    pas de doublon de message utilisateur ; `pending_audit` désormais bien transmis à la reprise.
  - **Connexions** : `get_current_employee` ouvre une session courte et la referme avant rate
    limiter et handler (l'ancienne dépendance `get_session` gardait une connexion pendant tout le
    graphe et épuisait le pool à 50 utilisateurs) ; `DB_POOL_SIZE=8`, `DB_MAX_OVERFLOW=12`,
    `DB_POOL_PRE_PING=false` (le pre-ping ajoutait un `SELECT 1` par session), pool checkpointer
    12 ; en production PgBouncer au-delà de 3 pods (documenté).
  - **Embeddings** : préchargement au démarrage de l'API (`EMBEDDING_WARMUP_ON_STARTUP=true`),
    `EMBEDDING_THREADS=1`, `ThreadPoolExecutor(max_workers=1)` dédié dans `LocalEmbedder` (ne
    prend plus les threads partagés utilisés par Argon2/checkpointer) ; fermeture propre dans le
    lifespan et le worker.
  - **Auth / HTTP** : vérification Argon2 déléguée à `asyncio.to_thread`, flush de
    `last_login_at` avant l'audit, `uvicorn --timeout-keep-alive 65` (Dockerfile et harnais).
  - **N+1 et index** : `_get_payment_status` charge les clients en une requête pour les rôles
    d'agence ; `_load_ticket` fait une jointure ticket+client ; index
    `payments(ticket_id, created_at DESC)`, `payments(bet_reference) WHERE NOT NULL`,
    `clients(email)` et `audit_events(chain_id, id)`.
  - **Cache RAG** : l'ingestion invalide les clés `guichet:rag:answer:*` lorsque le corpus a
    changé ; les tests vident le Redis de test (db 15) au démarrage de session.
- **Mesures (machine partagée 8 vCPU, load average 6–9, mode démo 180 ms/appel)** :
  - **Avant (baseline-50, premier harnais)** : 347 requêtes, 29 échecs (8,4 %), 7,8 req/s,
    p50 2 800 ms, p95 4 800 ms, p99 6 800 ms, RSS max 1 724 Mo, 24 connexions en attente de
    verrou PostgreSQL, CPU moyen API 109 %/114 %.
  - **Après 50 utilisateurs (final-50, 45 s)** : 1 030 requêtes, **0 échec**, **23,1 req/s**,
    p50 1 300 ms, p95 3 400 ms, p99 5 000 ms, RSS max 2 167 Mo, 2 attentes de verrou max, CPU
    moyen API 91 %/93 %, `/chat` p50 1 500 ms/p95 3 600 ms, `/ask` p50 530 ms/p95 1 700 ms,
    `/auth/token` p50 860 ms/p95 2 180 ms.
  - **Après 200 utilisateurs (final-200, 45 s)** : 1 206 requêtes, **0 échec**, **27,9 req/s**,
    p50 4 700 ms, p95 13 000 ms, p99 19 000 ms, RSS total max **2 863 Mo** (< 4 Go), système
    disponible min 3 691 Mo, CPU moyen API 134 %/137 %, 11 connexions actives max, 2 attentes de
    verrou max, Redis 4,2 Mo max / 188 ops/s moyen, buffer hit 100 %, 0 deadlock.
  - Micro-mesures : requêtes SQL par `/chat` FAQ 27 → 6 ; commits par `/chat` FAQ ~7 → 1 ;
    CPU hors HTTP ~130 ms → ~25–50 ms (bruité) ; checkpoints seuls pour HITL ; débit plafonné
    par les 2 event loops (1 cœur chacun) : la capacité se gagne par réplicas.
- **Documentation et Helm** :
  - `docs/ECHELLE.md` : protocole, résultats avant/après 50 et 200, goulots et corrections,
    capacité estimée (~10–15 req/s par pod, 10–12 réplicas pour 200 utilisateurs à p95 < 2 s),
    plan production (PostgreSQL managé + réplicas lecture + PgBouncer + PITR/sauvegardes 35 j +
    archivage audit 5 ans, Redis Cluster, HPA CPU/mémoire + longueur de file/KEDA, PDB,
    anti-affinité/zones, vLLM ou fournisseur, coût estimé ~0,60 $ pour 1 000 demandes avant cache
    / ~0,20 $ avec 70 % de cache, RPO/RTO, reprise, sécurité) et limites.
  - `docs/DECISIONS.md` : ADR-026 (audit shardé/atomique, checkpointer parallèle/sélectif,
    persistance paresseuse, sessions courtes/pre-ping, embeddings, N+1/index, harnais, Helm,
    alternatives et limites).
  - `deploy/helm/guichet-ia/` : `Chart.yaml`, `values.yaml` (dev : 1 réplica API/worker,
    Ingress/HPA/PDB off, seed on, PVC modèle créé), `values-prod.yaml` (3 réplicas API,
    HPA 3–20 CPU/mémoire, PDB minAvailable 2, anti-affinité requise, Ingress TLS + en-têtes,
    seed off, PVC pré-provisionné, OTel activé, secret existant), templates API/worker/Service/
    Ingress/HPA/PDB/ConfigMap/PVC/Namespace/NOTES et Job migration/ingestion en hook
    `pre-install,pre-upgrade` ; `tests/test_helm.py` (3 tests statiques : métadonnées/templates,
    cohérence et absence de secrets dev/prod, sondes/sécurité/scaling/hooks).
  - `deploy/k8s/configmap.yaml` mis à jour (pools, pre-ping, verrous, threads/warmup embeddings,
    latence démo, pool checkpointer) ; `Dockerfile` (`--timeout-keep-alive 65`) ;
    `pyproject.toml` (`locust`, `psutil` en deps dev, `loadtests/*` ignore S603) ; `Makefile`
    (`loadtest-50`, `loadtest-200`, `lint` inclut `loadtests`) ; `.env.example` (nouvelles
    variables et défauts alignés) ; `README.md` (jalon tenue en charge, commandes, chart Helm,
    architecture, limites) ; `loadtests/results/` contient `baseline-50.json`, `final-50.json`,
    `final-200.json`.

### Vérifications effectuées

- `timeout 180 .venv/bin/ruff check app tests evals loadtests` → `All checks passed!`
- `timeout 180 .venv/bin/mypy app tests evals` → `Success: no issues found in 88 source files`
- `timeout 700 .venv/bin/pytest --disable-warnings -o addopts="" -q` → **98 passed, 1 skipped**
  (le test E2E Playwright reste ignoré sans `RUN_E2E=1`) en 108,56 s ; aucun appel LLM réel,
  réseau externe bloqué ; Redis de test vidé par fixture.
- `timeout 240 .venv/bin/python -m evals.run_eval` → 47 cas, `status=ok`, routage 100 %,
  rappel@5 100 %, refus 100 %, injections bloquées 100 % (13 détectées), rapport
  `evals/RESULTATS.md` régénéré.
- Essais Locust réels : `final-50` (50 utilisateurs, 45 s, 2 API + worker, 1 030 requêtes,
  0 échec, 23,1 req/s, p95 3,4 s, RSS max 2 167 Mo) et `final-200` (200 utilisateurs, 45 s,
  1 206 requêtes, 0 échec, 27,9 req/s, p95 13 s, RSS total max 2 863 Mo) — voir
  `loadtests/results/` et `docs/ECHELLE.md`.
- Migration Alembic appliquée en développement jusqu'à `0008_audit_chain_4096` ; aller-retour
  upgrade → downgrade → upgrade testé par `tests/test_migrations_schema.py` ; tests audit,
  traçabilité, agents/HITL, auth, Helm et DevOps verts.
- Chart Helm validé statiquement (`yaml.safe_load` des valeurs, équilibre des templates,
  références de valeurs, absence de secrets, hook Job, sondes/sécurité/scaling) ; `helm` absent
  de l'environnement, donc pas de `helm template` ni d'installation.
- Aucun processus API/worker/Locust laissé actif après les essais ; `.env.dev` n'a jamais été
  affiché, modifié ni commité ; aucun secret dans le code, les images, les manifests ou les logs.

### Limites, raccourcis et points à connaître

- **Résilience LLM complète toujours non câblée** : timeout et `max_retries` LangChain
  existent, mais le backoff exponentiel avec jitter, le disjoncteur partagé Redis, le
  fournisseur de secours et les quotas journaliers (`LLM_REQUESTS_PER_DAY_*`) restent à
  implémenter (champs de config et plan dans `docs/ECHELLE.md` § 5.3) ; aucun essai live n'a été
  fait (aucune clé fournie ni cherchée).
- **Archivage/rétention planifiée de l'audit** : `AUDIT_RETENTION_DAYS` et les partitions
  mensuelles existent, mais le job de création de partitions futures, d'archivage froid et de
  purge n'est pas encore livré ; le plan est dans `docs/ECHELLE.md` § 5.1.
- **Mesures sur machine partagée** : la charge externe (load average 6–9) rend les temps absolus
  pessimistes et variables ; les essais sont en mode démo avec latence simulée, sans LLM réel ;
  le baseline 50 utilisateurs utilisait un seul compte partagé (artefact de verrou
  `employees.last_login_at`), tandis que le harnais final crée un employé par utilisateur virtuel.
  Le trafic d'écriture/approbation en masse (outils sensibles) n'est pas dans le profil Locust.
- **Helm non rendu ni installé** : binaire `helm` absent ; validation statique uniquement
  (`tests/test_helm.py`), comme pour Docker/Kubernetes (pas de Docker ici). L'image et le Secret
  restent à créer ; le PVC modèle exige `ReadWriteMany` ; l'Ingress suppose `ingress-nginx` ;
  l'OTel prod suppose un collecteur joignable.
- **Capacité** : avec 2 instances, ~28 req/s max sur ce matériel (1 event loop = 1 cœur chacune) ;
  les objectifs de 200 utilisateurs à p95 < 2 s exigent ~10–12 réplicas API et PgBouncer
  (dimensionnement et coûts dans `docs/ECHELLE.md`). Le scaling KEDA sur longueur de file est
  décrit mais pas encore appliqué dans le chart (HPA CPU/mémoire seulement).
- **Aucun push ni déploiement** : commit local avec l'auteur du dernier commit existant.

## 20 décembre 2026 — Étape finale : vérifications complètes, scénario réclamation et README recruteur

### Fait

- **Revue de bout en bout** : reprise du dépôt existant, lecture de l'état, des tests, du plan et
  des résultats versionnés.
- **Scénario « réclamation qui crée un ticket » complété en mode demo** : `create_ticket` ajouté
  au profil de `agent_reclamations` (`app/agents/state.py`), cerveau demo qui crée le ticket
  lorsqu'une réclamation identifie un client sans `ticket_id` (`app/agents/llm.py`), restitution
  du ticket créé dans la réponse (`app/agents/graph.py`), test HTTP de bout en bout
  `test_complaint_creates_ticket_through_agent_graph` (`tests/test_agents.py`).
- **Vérifications relancées** :
  - `make lint` : `ruff` et `mypy --strict` verts (88 fichiers).
  - `make migrate` : à jour ; `make seed` idempotent (8 agences, 3 employés, 10 clients,
    10 tickets, 19 paiements) ; `make ingest` idempotent (17 documents ignorés car déjà indexés).
  - `make eval` : 50 questions, Hit@3 1,00, MRR 0,8571, refus hors corpus 1,00, 0 échec.
  - `make eval-cases` : 47 cas, routage 100 %, rappel@5 100 %, refus 100 %, injections bloquées
    100 % (13/13), rapport `evals/RESULTATS.md` régénéré.
  - `pytest` complet : **99 passés, 1 ignoré** (E2E Playwright sans `RUN_E2E=1`), en 111,6 s,
    aucun appel LLM réel.
- **Documentation** : `README.md` réécrit en français pour un recruteur technique (résumé en
  5 lignes en tête, captures 1440/390, diagrammes mermaid d'architecture et du graphe d'agents,
  lancement `docker compose up`, comptes de démo, six scénarios reproductibles dont réclamation,
  remboursement avec approbation, injection bloquée et jeu responsable, résultats des évaluations
  et de la charge, choix techniques et limites honnêtes). `BILAN-GUICHET.md` créé : ce qui marche,
  ce qui manque, temps réel, checklist de mise en ligne.
- **Commit local** avec l'auteur du dernier commit (`terravidhal`), sans push ni déploiement.

### Limites et raccourcis (inchangés ou précisés)

- Mode live toujours non validé faute de clé ; résilience LLM complète (backoff/jitter,
  disjoncteur Redis, secours, quotas journaliers) non câblée.
- Archivage planifié de l'audit non livré ; Docker/Kubernetes/Helm non exécutés (validation
  statique) ; aucune API temps réel/streaming SSE (réponses synchrones).
- Charge mesurée en mode demo sur machine partagée ; `.env.dev` jamais affiché, modifié ni commité.

## 20 décembre 2026 — Étape cours : documentation de maîtrise (COMPRENDRE, démo 5 min, 30 questions pièges)

### Fait

- **`docs/COMPRENDRE/`** (16 chapitres + `README.md` index) créé en français simple : 00 vue
  d'ensemble, 01 embeddings/recherche vectorielle, 02 RAG, 03 LangGraph, 04 function calling et
  outils, 05 OAuth2/JWT/scopes, 06 garde-fous, 07 traçabilité/audit, 08 évaluations, 09 file de
  tâches/worker, 10 résilience LLM, 11 observabilité, 12 Docker/Compose, 13 Kubernetes/Helm/HPA,
  14 CI, 15 montée en charge. Chaque chapitre contient : l'idée en 5 lignes, un schéma, les
  fichiers et fonctions exacts, ce qui se passe si on l'enlève, 2 exercices pratiques (modifier X,
  lancer Y, observer Z) avec solutions séparées, 8 questions d'entretien avec réponses courtes,
  et le lien explicite avec les notions DataCamp (OpenAI API, embeddings, Pinecone, LangChain,
  LLMOps, MCP) — avec les écarts assumés : Pinecone remplacé par pgvector, MCP non implémenté
  (registre d'outils interne), mode live non validé, résilience LLM avancée non câblée.
- **`docs/DEMO-5-MIN.md`** : script mot à mot minuté (0:00 → 5:00), commandes reproductibles
  (question RAG sourcée, refus hors corpus, remboursement en `waiting_approval` puis approbation
  superviseur et rejeu idempotent, injection + IBAN tiers bloqués, trace/audit, sondes/métriques),
  résultats attendus, préparation, plan B par captures, pièges à éviter.
- **`docs/QUESTIONS-PIEGES.md`** : 30 questions difficiles avec réponses honnêtes, regroupées en
  architecture/RAG, agents/sécurité, données/pannes/audit, coûts/échelle/production ; inclut
  « pourquoi pas Pinecone / MCP », « que se passe-t-il si Redis/PostgreSQL/worker tombe »,
  idempotence, 4 yeux, limites de l'audit, coût pour 1 000 demandes, 200 utilisateurs, manques
  pour une mise en production réelle.
- **Vérification des références au code** : script de contrôle sur tous les chemins de fichiers
  cités (aucun manquant) et tous les symboles/fonctions cités (existants dans le code ; un
  abus de nom `CHAIN_ID` dans le chapitre 15 corrigé en `chain_id_for_trace()` /
  `AUDIT_CHAIN_COUNT = 4096`). Relecture des constats : `AGENT_ROUTE_CONFIDENCE` est déclarée
  mais non alimentée ; les spans OTel se limitent au middleware HTTP et à SQLAlchemy ; pas de
  NetworkPolicy/ServiceMonitor dans les manifests ; `/metrics` n'est pas authentifié par l'app.
- **Aucun changement de code applicatif** à cette étape (documentation seulement) ; aucun test,
  lint ou charge relancé (les chiffres cités sont ceux déjà vérifiés à l'étape précédente et
  versionnés dans `evals/RESULTATS.md`, `loadtests/results/`, `docs/ECHELLE.md`).
- **Commit local** avec l'auteur du dernier commit (`terravidhal`), sans mention d'IA, sans push
  ni déploiement.

### Limites et raccourcis (inchangés, explicités dans le cours)

- Mode live non validé faute de clé ; résilience LLM complète (backoff/jitter, disjoncteur Redis,
  secours, quotas journaliers) non câblée (champs présents dans `Settings` uniquement).
- Archivage/rétention planifiée de l'audit non livré ; Docker/Kubernetes/Helm non exécutés
  (validation statique) ; pas de streaming SSE ; pas de NetworkPolicy/ServiceMonitor ; pas de
  jeton de rafraîchissement ; garde-fous à base de règles ; mesures de charge en mode demo sur
  machine partagée.

## 20 décembre 2026 — Étape finitions : FCFA, rendu sûr, LLM réel, rétention audit, métriques et démo publique

### Fait

- **Monnaie et géographie fictives** : PariDemo est un opérateur fictif d'Afrique centrale ;
  tous les montants du corpus, des seeds, des exemples, des tests, des évaluations, du harnais de
  charge et de l'interface sont en FCFA (format `25 000 FCFA`). Les anciennes valeurs en euros
  ont été multipliées par 500 et arrondies à des montants lisibles (`50 €` → `25 000 FCFA`,
  `1 500 €` → `750 000 FCFA`, `999 €` → `500 000 FCFA`). Les montants stockés restent en
  centimes de FCFA (`amount_cents = FCFA × 100`). Devise `XAF`, moyen de paiement
  `bank_transfer` (migration `0009_fcfa_and_audit_anchors`). Les villes, régions, pays et
  références européennes ont été remplacés par des zones et agences fictives (`AG-ZC-01`,
  `AG-ZN-01`, …) ; les horaires sont en « heure locale » (UTC+1 fixe sans nom de ville).
  Corpus ré-ingéré (17 documents, 169 chunks) et évaluations relancées.
- **Rendu sûr des réponses** : `app/guardrails/formatting.py:clean_chat_answer()` retire le
  gras Markdown `**` et transforme les tableaux en `|` en listes lisibles ; le générateur démo
  ne recopie plus de lignes de tableau brutes. Côté interface, `app/web/static/app.js` rend
  paragraphes, listes, tableaux, gras et citations uniquement avec `document.createElement` et
  `textContent` (aucun `innerHTML`, donc pas de XSS). Les réponses API ne contiennent plus de
  `**` ni de `|`.
- **Client LLM réel et résilient** (`app/core/llm_client.py`, `app/agents/llm.py`,
  `app/rag/generator.py`) :
  - appels compatibles OpenAI vers OpenRouter ; défauts : base `https://openrouter.ai/api/v1`,
    modèle principal `nvidia/nemotron-3.5-lightning:free`, secours
    `nvidia/nemotron-3.5-super-vl:free` ; le secours reprend la base et la clé du principal si
    `LLM_FALLBACK_BASE_URL` / `LLM_FALLBACK_API_KEY` sont vides ;
  - au moins 800 jetons de sortie (défaut `LLM_MAX_OUTPUT_TOKENS=1200`, validation `ge=800`),
    raisonnement retiré du contenu, contenu vide traité comme erreur temporaire ;
  - nouvelles tentatives sur 429/5xx/timeouts avec backoff exponentiel et jitter, pas de retry
    sur les autres 4xx, bascule vers le fournisseur de secours ;
  - quotas journaliers globaux et par utilisateur dans Redis (`LLM_DAILY_QUOTA`,
    `LLM_USER_DAILY_QUOTA`), dépassement = échec fermé (`AgentLLMError` ou `503`) ;
  - `LiveBrain` tente le mode JSON natif puis les outils natifs ; en repli il demande un JSON
    dans le texte, le valide avec Pydantic (`RoutePayload`, `ToolStepPayload`) et refait une
    tentative si invalide ; le disjoncteur partagé Redis reste un complément non câblé.
  - tests avec faux transports et faux clients uniquement, aucun appel réseau ni clé.
- **Rétention planifiée de l'audit** (`app/audit/retention.py`, `app/worker.py`) :
  `ensure_future_audit_partitions()` crée les partitions mensuelles futures de façon idempotente ;
  `purge_expired_audit_partitions()` fait un dry-run ou supprime les partitions plus vieilles que
  `AUDIT_RETENTION_DAYS`, en écrivant `audit.retention_purged` et des ancres par chaîne
  (`audit_chain_anchors`, migration `0009`) pour que `verify_audit_chain()` reste vrai. Le worker
  `arq` planifie `audit_retention_job` chaque jour à 02 h (`WorkerSettings.cron_jobs`).
- **Métriques protégées** : `/metrics` exige `METRICS_TOKEN` s'il est défini (en-tête
  `Authorization: Bearer` ou `X-Metrics-Token`), sinon n'accepte qu'un appel direct depuis
  `METRICS_ALLOWED_NETWORKS` sans en-tête de proxy ; l'Ingress refuse `/metrics`. NetworkPolicy
  et ServiceMonitor ajoutés dans `deploy/k8s/` et le chart Helm (`serviceMonitor` activé en
  production). ConfigMap/values mis à jour (nouvelles variables, valeurs OpenRouter).
- **Démo publique** : la page de connexion affiche les trois comptes (agent, superviseur,
  admin) et leurs mots de passe de démonstration quand `PUBLIC_DEMO=true` ; le tableau de bord
  affiche à l'admin le bouton « Remettre la démo à zéro » (`POST /ui/admin/reset-demo`, CSRF,
  scope `admin`), qui vide l'activité, recharge le seed, réinitialise séquences et têtes d'audit
  et écrit `demo.reset`. `/a-propos` est une page publique sans connexion (six lignes, schéma du
  parcours, lien vers le dépôt GitHub).
- **Captures** : test E2E Playwright relancé ; captures 1440 et 390 refaites pour connexion,
  guichet, tableau de bord, approbations, trace, plus `about-1440.png` et `about-390.png`.
- **Documentation** : README, BILAN-GUICHET, DECISIONS (ADR-027), ECHELLE, DEMO-5-MIN,
  QUESTIONS-PIEGES et chapitres COMPRENDRE concernés mis à jour (FCFA, nouvelles limites,
  fonctionnalités livrées).

### Vérifications effectuées

- `timeout 120 .venv/bin/ruff check app tests evals loadtests` → `All checks passed!`
- `timeout 240 .venv/bin/mypy app tests evals` → `Success: no issues found in 95 source files`
- `timeout 600 .venv/bin/pytest -q` → **121 passed, 1 skipped** (E2E ignoré sans `RUN_E2E=1`,
  base de test dédiée, réseau sortant bloqué, aucun appel LLM réel).
- `timeout 300 env RUN_E2E=1 .venv/bin/pytest tests/e2e -m e2e -x -q` → **1 passed** ; captures
  régénérées (vérifiées : 1440 px et 390 px de large).
- `alembic upgrade head` sur la base de développement → `0009_fcfa_and_audit_anchors` ;
  `python -m app.db.seed` → 8 agences, 3 employés, 10 clients, 10 tickets, 19 paiements en FCFA ;
  `python -m app.rag.ingest --force` → 17 documents, 169 chunks.
- `python -m app.eval` → 50 questions, Hit@3 1,00, MRR 0,8413, refus hors corpus 1,00, 0 échec.
- `python -m evals.run_eval` → 47 cas, routage 100 %, rappel@5 100 %, refus 100 %, injections
  bloquées 100 % (13/13), rapport `evals/RESULTATS.md` régénéré.
- `.env.dev` n'a jamais été affiché, modifié ni commité ; aucun secret dans le code, les tests,
  les images ou les logs.

### Limites, raccourcis et points à connaître

- **Mode live non validé avec une vraie clé** : le client OpenRouter/OpenAI-compatible, les 429,
  le secours, les quotas, le raisonnement retiré et le repli JSON texte sont couverts par de faux
  transports et de faux clients. Le disjoncteur Redis reste non câblé.
- **Archivage froid externe** : la purge planifiée et tracée est livrée ; l'export préalable vers
  un stockage à écriture unique (`AUDIT_ARCHIVE_ENABLED`, `AUDIT_ARCHIVE_PATH`) n'est pas encore
  implémenté.
- **Docker/Kubernetes/Helm non exécutés ici** : pas de Docker ni de binaire `helm` ; NetworkPolicy,
  ServiceMonitor, Ingress qui refuse `/metrics` et valeurs sont validés statiquement par les tests.
- **Démo publique** : avec `PUBLIC_DEMO=true`, les identifiants de démonstration sont visibles
  sur `/ui/login` ; c'est voulu pour la vitrine, à passer à `false` et à remplacer pour un vrai
  déploiement.
- **Mesures de charge** : les résultats Locust versionnés sont ceux de l'étape précédente (mode
  démo, latence simulée, machine partagée) ; le harnais a été converti en FCFA mais non relancé.
- **Aucun push ni déploiement** : commit local uniquement avec l'auteur du dernier commit.

## 20 décembre 2026 — Étape style 1 : socle TerraVidhal UI, base et page de connexion

### Fait

- **Références lues** : `PRODUCT.md`, `app/tvui.css` (variables `:root` reprises à l'identique), `app/layout.tsx`
  (Cal Sans, Geist, Geist Mono), `components/site-header.tsx`, `components/site-footer.tsx` et
  `components/theme-button.tsx` de TerraVidhal UI. Les dossiers `node_modules/.next` de ce dépôt
  étaient absents ; les polices ont été récupérées depuis les fichiers officiels Google Fonts
  (sous-ensemble latin) et stockées dans le dépôt.
- **Polices locales** (`app/web/static/fonts/`) : `cal-sans-latin-400-normal.woff2`,
  `geist-latin-wght-normal.woff2` (variable 100–900), `geist-mono-latin-wght-normal.woff2`
  (variable 100–900). `@font-face` locaux avec `font-display: swap`, aucune requête vers Google
  Fonts ni vers un CDN. Licences vérifiées et conservées dans `app/web/static/fonts/LICENCES.txt` :
  - Cal Sans : SIL Open Font License 1.1, Copyright 2021 The Cal Sans Project Authors
    (https://github.com/calcom/sans) ;
  - Geist : SIL Open Font License 1.1, Copyright 2024 The Geist Project Authors
    (https://github.com/vercel/geist-font) ;
  - Geist Mono : SIL Open Font License 1.1, Copyright 2024 The Geist Project Authors
    (https://github.com/vercel/geist-font).
  `pyproject.toml` inclut `web/static/fonts/*` dans les `package-data`.
- **Jetons et thèmes** (`app/web/static/app.css`) : variables zinc de `tvui.css` reprises exactement
  (`--bg`, `--surface`, `--line`, `--line2`, `--ink`, `--muted`, `--accent`, `--gold`, `--dot`,
  `--soft`, `--foil`, `--onfoil`, `--goldglow`) en `light-dark()`, `data-theme` clair/sombre,
  `color-scheme` explicite, variables d'état sobres (`--success`, `--danger`) et polices
  `--font-cal`, `--font-geist`, `--font-mono`. Contrastes du texte vérifiés ≥ 4,5:1 dans les deux
  thèmes (accent 4,95/4,82, or 5,68/9,70, succès 6,83/11,62, danger 6,20/9,33, atténué 7,41/6,91).
- **Bouton de thème** : bouton pilule avec icônes soleil/lune (SVG inline), bascule
  `data-theme`/`.isdark`, mémorisation `localStorage["guichet-theme"]` et application avant le
  premier rendu par un script inline dans `<head>` (aucun flash). Sans préférence enregistrée,
  le thème suit `prefers-color-scheme` (clair par défaut).
- **Socle de mise en page** : cadre central max 1120 px avec bordures fines à gauche et à droite,
  séparateurs `.rule` avec les « + » aux extrémités, en-tête collant fin (60 px) avec la marque
  « Guichet IA » à gauche, navigation à état `aria-current`, utilisateur/rôle/déconnexion, pied de
  page avec filet et mention fictive. Bannière « Mode démo » neutre (jamais dorée). Boutons pilule
  `.btn`, `.btn.solid` (encre sur fond), `.btn.ghost` et alias des classes existantes pour les
  autres pages ; contrôle segmenté `.seg` ; listes `.rows`/`.row` séparées par des filets ;
  formulaires, tableaux, badges d'état avec texte et couleur ; focus visible en `--accent` ;
  `prefers-reduced-motion` respecté.
- **Or réservé à la validation humaine** : `.badge-warning` (attente de validation / superviseur)
  et `.callout-warning` (validation requise) utilisent `--gold` ; la bannière démo, les liens et
  l'action principale utilisent `--accent` ; aucun autre usage de l'or.
- **Base refaite** (`app/web/templates/base.html`) : structure `frame`/`pad`, en-tête collant,
  bouton de thème, bannière démo, pied de page à filet, script de thème sans flash, préchargement
  local de Geist ; les attributs et formulaires utilisés par les tests (`csrf-token`,
  `data-can-supervise`, `csrf_token`, `logout`) sont conservés.
- **Connexion refaite** (`app/web/templates/login.html`) : présentation courte à gauche (un titre
  et une phrase, sans puces), formulaire à droite avec labels et noms de champs inchangés, puis
  comptes de démonstration en lignes avec un bouton « Utiliser » par compte. `app.js` ajoute
  `initDemoAccounts` (remplit e-mail et mot de passe, annonce via `aria-live`, place le focus sur
  le bouton de connexion) et `initTheme` (bascule + persistance). Aucun `innerHTML`.
- **CSS nettoyé** : anciens styles de l'en-tête, des cartes de connexion, des puces de
  présentation et des éléments supprimés retirés ; cartes restantes aplaties (bordure fine, sans
  ombre), coins resserrés, en-têtes de tableaux et sur-titres sans majuscules espacées, bordures
  colorées sur un seul côté supprimées, listes de sources numérotées et messages du chat en lignes
  séparées par des filets.
- **Tests** (`tests/test_web_ui.py`) : assertions ajoutées sur le script de thème, le bouton de
  thème, les trois boutons « Utiliser », la présence de `@font-face`/`light-dark()`, l'absence de
  `fonts.googleapis`/`fonts.gstatic` dans le CSS et le service du fichier woff2 local.

### Vérifications effectuées

- `timeout 120 .venv/bin/ruff check app tests evals loadtests` → `All checks passed!`
- `timeout 240 .venv/bin/mypy app tests evals` → `Success: no issues found in 95 source files`
- `timeout 240 .venv/bin/pytest tests/test_web_ui.py -q` → 7 passés.
- `timeout 600 .venv/bin/pytest -q` → suite complète verte (1 test E2E ignoré sans `RUN_E2E=1`).
- `node --check app/web/static/app.js` → syntaxe valide.
- `.env.dev` n'a jamais été affiché, modifié ni commité ; aucun secret dans les fichiers ajoutés.

### Limites, raccourcis et points à connaître

- **Autres pages** : le socle CSS et les jetons sont en place, mais les pages guichet, approbations,
  trace, document, tableau de bord, à-propos et erreur gardent leur structure actuelle (restylée
  par les classes partagées) ; leur refonte en registre/lignes est prévue aux étapes suivantes.
- **Captures** : non régénérées à cette étape ; le test E2E reste ignoré par défaut.
- **Polices** : sous-ensemble latin uniquement (suffisant pour le français) ; les fichiers
  proviennent des woff2 officiels Google Fonts et restent sous SIL OFL 1.1.
- **Aucun push ni déploiement** : commit local uniquement avec l'auteur du dernier commit.

## 20 décembre 2026 — Étape style 2 : autres pages au style TerraVidhal UI

### Fait

- **Pages refaites en registre interne** (dense, calme, sans cartes ni sur-titres) :
  - **Tableau de bord** : ligne de chiffres clés en texte et Geist Mono séparée par des filets
    (`.ledger`), contrôle segmenté `.seg` pour 7/30/90/365 jours, tableau des catégories, lecture
    des indicateurs en marge, demandes récentes en lignes `.row` avec lien de trace, bloc
    d'administration de la démo sans carte.
  - **Guichet** : conversation en lignes séparées par des filets, sources citées uniquement (les
    sources réellement citées, extraits Markdown nettoyés côté JS), liste numérotée sous la
    réponse, badges d'agent et de statut discrets, zone de saisie collée en bas (`position:
    sticky`, filet `.rule`), exemples dans l'état vide, libellés et noms de champs conservés.
  - **Approbations** : file et historique en lignes `.row`/`.approval-item` (plus de cartes),
    compteur d'attente doré, badge « Attend un superviseur » doré, arguments JSON et empreinte
    SHA-256, bouton « Approuver et exécuter » en or plein (contraste 5,68:1 en clair, 9,70:1 en
    sombre), refus en contour de danger.
  - **Trace** : résumé en lignes et blocs texte, actions et identifiants en Geist Mono, validation
    humaine avec badge doré, chronologie des étapes conservée (`.timeline-item`,
    `.duration-badge`), détails expurgés repliables.
  - **Document** : en-tête sans sur-titre, identifiant, version et date en mono, article sans
    carte, tableaux défilants horizontalement sur mobile (`min-width: 520px` dans `.table-scroll`).
  - **À propos** : présentation courte, six lignes en liste ordonnée, schéma du parcours sur une
    rangée de six étapes avec flèches en 1440 px (grille 3 colonnes sous 900 px, 1 colonne sous
    640 px), étape « Contrôle humain » soulignée en or, dépôt GitHub en bouton fantôme.
  - **Erreur** : bloc sobre centré sur la largeur utile, code en mono, actions en pilule.
- **Couleurs et états** : l'or reste réservé exclusivement à la validation humaine (badge
  « Attend un superviseur », compteur d'approbations en attente, bouton d'approbation, étape
  d'approbation dans la trace et encart du chat) ; le bleu `--accent` sert aux liens, au focus
  visible, aux barres de catégories et à l'état « information ». Les statuts gardent toujours un
  libellé texte en plus de la couleur. Libellés `waiting_approval` et `pending` harmonisés en
  « Attend un superviseur » (`labels.py`, `app.js`) et tests E2E mis à jour en conséquence.
- **JS** (`app/web/static/app.js`) : suppression de la classe `card` des messages, nettoyage des
  extraits de sources (titres Markdown, tableaux en lignes, gras, backticks), filtrage sur les
  sources citées, titre « Sources citées », défilement respectant `prefers-reduced-motion`, aucun
  `innerHTML`. Le focus programmatique de la réponse ne dessine plus de grand cadre.
- **CSS** (`app/web/static/app.css`) : feuille remise à plat autour des jetons `light-dark()`,
  polices locales (`@font-face`, `font-display: swap`), boutons pilule `.btn`/`.solid`/`.ghost`/
  `.gold`/`.danger`, `.seg`, `.ledger`, `.rule` avec « + » contenus dans le cadre (plus aucun
  débordement horizontal à 390 px, `scrollWidth = 390`), lignes responsives, en-tête collant
  60 px, pied de page à filet, focus visible `--accent`, `prefers-reduced-motion`. Aucun appel
  Google Fonts ni CDN ; polices et licences SIL OFL 1.1 déjà présentes dans
  `app/web/static/fonts/LICENCES.txt` (Cal Sans, Geist, Geist Mono).
- **Captures** : les 12 anciennes captures sont supprimées et remplacées par **24 captures**
  (`docs/captures/{login,chat,approvals,trace,dashboard,about}-{1440,390}-{light,dark}.png`),
  générées en mode démo avec le compte agent (question sourcée + demande de remboursement en
  attente), le compte superviseur (file d'approbations et trace) et la page publique À propos.
  `README.md` pointe vers les nouveaux noms `-light.png`. La page document a été contrôlée
  séparément (1440 et 390).
- **Tests** : `tests/e2e/test_ui_playwright.py` mis à jour (libellé « Attend un superviseur »,
  `article.approval-item`, noms de captures `-light.png`, viewport 1440 × 900, capture pleine page
  du chat avec composeur remis dans le flux pour éviter l'artefact de capture).

### Vérifications effectuées

- `timeout 120 .venv/bin/ruff check app tests` → `All checks passed!`
- `timeout 180 .venv/bin/mypy app tests` → `Success: no issues found in 93 source files`
- `timeout 600 .venv/bin/pytest -q` → suite complète verte (1 test E2E ignoré sans `RUN_E2E=1`).
- `timeout 300 env RUN_E2E=1 .venv/bin/pytest tests/e2e -m e2e -x -q` → `1 passed`.
- `node --check app/web/static/app.js` → syntaxe valide.
- Contrôle Playwright à 390 px : `document.documentElement.scrollWidth = 390` sur connexion,
  à-propos, tableau de bord, guichet, approbations, trace et document ; largeurs des 24 captures
  vérifiées (1440 px ou 390 px).
- `.env.dev` n'a jamais été affiché, modifié ni commité ; aucun secret dans le code ou les
  captures.

### Limites, raccourcis et points à connaître

- **Référence TerraVidhal UI** : les fichiers du dépôt voisin `terravidhalui` n'étaient pas
  accessibles depuis cet environnement (règle d'accès externe) ; la refonte s'appuie sur le socle
  TerraVidhal UI déjà repris à l'étape précédente (variables `:root` exactes, polices, `.frame`,
  `.rule`, `.btn`, `.seg`, en-tête et pied de page), conservé à l'identique.
- **Captures du chat** : pour la capture pleine page, le composeur collant est remis dans le flux
  afin d'éviter que Playwright ne le superpose au contenu ; en usage réel, `position: sticky`
  reste bien collé en bas du viewport (vérifié par capture viewport séparée).
- **Document** : les tableaux larges du corpus défilent horizontalement dans leur conteneur sur
  mobile plutôt que de casser la page ; aucune capture publiée pour cette page (hors liste
  demandée), contrôle visuel effectué à 1440 et 390 px.
- **Aucun push ni déploiement** : commit local uniquement avec l'auteur du dernier commit.

## 20 décembre 2026 — Étape style 3 : vérification finale et captures

### Fait

- **Vérification finale rejouée** : `ruff`, `mypy --strict` et toute la suite `pytest` sont verts ;
  les évaluations `make eval` et `make eval-cases` sont relancées en mode démo.
- **Finitions visuelles relevées sur les captures** :
  - extraits des sources citées du guichet : le titre de section dupliqué (ex. « 1. Horaires des
    agences ») est retiré côté `app.js` en s'appuyant sur `source.section` ; les extraits
    commencent maintenant par le contenu utile (« Horaires standard des 42 agences… ») ;
  - en-tête mobile : le nom de l'utilisateur n'est plus tronqué à 390 px (fin du `max-width` /
    `text-overflow: ellipsis` sous 640 px) ;
  - comptes de démonstration sur mobile : les lignes restent en deux colonnes (texte à gauche,
    bouton « Utiliser » à droite) et sont plus compactes.
- **Licences des polices** vérifiées à nouveau dans `app/web/static/fonts/LICENCES.txt` : Cal Sans
  (Copyright 2021 The Cal Sans Project Authors, https://github.com/calcom/sans), Geist et Geist
  Mono (Copyright 2024 The Geist Project Authors, https://github.com/vercel/geist-font), toutes
  sous **SIL Open Font License 1.1**. Fichiers `woff2` servis par l'application avec
  `@font-face` et `font-display: swap`, aucun appel à Google Fonts ni à un CDN.
- **Captures régénérées** : application lancée en mode démo (uvicorn sur `127.0.0.1`, port libre
  au-dessus de 8100, LLM désactivé, conteneurs de dev existants), remise à zéro de la démo, puis
  Playwright Python du `.venv` avec
  `/home/claude2/.cache/ms-playwright/chromium-1259/chrome-linux64/chrome` :
  - anonyme : connexion et à-propos ;
  - agent de démo : question sourcée (« Quels sont les horaires des agences le samedi ? ») puis
    demande de remboursement de 25 000 FCFA pour `T-2026-0046` en attente, tableau de bord ;
  - superviseur : file d'approbations, approbation avec motif, trace de la demande exécutée.
  - **24 fichiers** dans `docs/captures/` (anciens remplacés) :
    `login`, `chat`, `approvals`, `trace`, `dashboard`, `about` × `1440-light`, `1440-dark`,
    `390-light`, `390-dark`. Contrôle d'absence de débordement horizontal à 390 px sur chaque
    page, puis inspection visuelle de chaque capture : aucun débordement, aucune coupure, aucun
    texte illisible.
- **Documentation** : `README.md` (section captures avec les 24 fichiers et exemples sombres,
  MRR `make eval` actualisé à 0,833) et `BILAN-GUICHET.md` (section d'en-tête « Passe 3 (20/12) :
  interface TerraVidhal UI ») mis à jour.

### Vérifications effectuées

- `timeout 120 .venv/bin/ruff check app tests evals loadtests` → `All checks passed!`
- `timeout 240 .venv/bin/mypy app tests evals` → `Success: no issues found in 95 source files`
- `timeout 60 node --check app/web/static/app.js` → syntaxe valide.
- `timeout 600 .venv/bin/pytest -q` → **121 passés + 1 E2E ignoré** sans `RUN_E2E=1` (base de
  test dédiée, réseau sortant bloqué, aucun appel LLM réel).
- `timeout 240 .venv/bin/pytest tests/test_web_ui.py -q` → **7 passés** après les retouches
  `app.css`/`app.js`.
- `timeout 300 .venv/bin/python -m app.eval` → 50 questions, **Hit@3 1,00, MRR 0,8333,
  refus hors corpus 1,00**, 0 échec.
- `timeout 300 .venv/bin/python -m evals.run_eval` → 47 cas, **routage 100 %, rappel@5 100 %,
  refus 100 %, injections bloquées 100 % (13/13)**, rapport `evals/RESULTATS.md` cohérent.
- Captures : 24 PNG présents, largeurs 1440 px ou 390 px vérifiées, `scrollWidth` égal au viewport
  à 390 px, inspection visuelle de chaque fichier.
- `.env.dev` n'a jamais été affiché, modifié ni commité ; aucun secret dans le code ou les
  captures.

### Limites, raccourcis et points à connaître

- **Ordre de la trace** : les événements d'audit différés par le collecteur de requête portent
  l'horodatage de leur écriture groupée, ce qui peut placer les appels d'outils (écrits
  immédiatement) avant les étapes `guardrail.input`/`agent.intake` dans la chronologie affichée ;
  la chaîne d'audit et les durées restent exactes, ce point de fond n'est pas modifié à cette
  passe visuelle.
- **Captures du chat** : pour la capture pleine page, le composeur collant est remis dans le flux
  afin d'éviter que Playwright ne le superpose au contenu ; en usage réel, `position: sticky`
  reste collé en bas du viewport.
- **Évaluations** : `make eval` mesure la plomberie déterministe en mode démo (aucun appel LLM) ;
  le MRR varie légèrement selon l'état de la base de développement (0,833 mesuré ici).
- **Aucun push ni déploiement** : commit local uniquement avec l'auteur du dernier commit.


## 20 décembre 2026 — Étape style 4 : accueil public, sombre par défaut, cache des fichiers statiques

### Fait

- **Cache des fichiers statiques** (`app/web/routes.py`) : `_asset_version()` calcule une empreinte
  SHA-256 courte (10 caractères) de `app.css` et `app.js` au démarrage ; `STATIC_ASSETS` expose
  `/ui/static/app.css?v=...` et `/ui/static/app.js?v=...` dans les gabarits Jinja. Le test
  `tests/test_web_ui.py` vérifie la présence des deux URL versionnées et le thème sombre par défaut.
- **Sombre par défaut et en-tête TVUI** (`app/web/templates/base.html`, `app/web/static/app.js`,
  `app/web/static/app.css`) : `data-theme="dark"` et script avant peinture avec conservation du
  choix dans `guichet-theme` ; bouton de thème copié de `theme-button.tsx` (révélation circulaire
  via `document.startViewTransition`, ignorée avec `prefers-reduced-motion`) ; marque spirale,
  liens, pilule dorée `--foil` « Approbations » avec compteur des demandes en attente pour les
  superviseurs (comptage ajouté au contexte des pages authentifiées), boîte utilisateur allégée
  sur mobile, pied de page TVUI à colonnes et filet `.rule` avec « + ».
- **Accueil public** (`app/web/templates/login.html`, route `/ui/login` existante ; `/` redirige
  toujours vers `/ui/`) : grand titre Cal Sans centré « Chaque demande, le bon agent, la bonne
  source. », ciel étoilé canvas et étoiles filantes dorées copiés de `hero-motion.tsx`
  (`initHeroStars`), sous-titre avec mots forts en blanc, boutons « Essayer la démo » (feuille
  `--foil`) et « Comment ça marche », composition de captures encadrées en grille de nombre d'or
  avec barres de fenêtre à trois points, section « Une demande, du guichet au superviseur » en
  lignes avec flèches (6 catégories, 5 agents, 17 documents / 169 morceaux, 9 outils dont
  3 actions sensibles, validation humaine), quatre blocs alternés texte + capture encadrée
  (5 agents spécialisés, réponses avec sources, l'IA propose et le superviseur décide avec badge
  or, sécurité et journal d'audit), comptes de démonstration en lignes avec « Utiliser » et
  formulaire de connexion dans la section des comptes de démo. Le formulaire garde les noms de
  champs et identifiants existants (`email`, `password`, `csrf_token`, `next`, `login-form`,
  `use-demo-account`, `login-status`).
- **Mouvement et accessibilité** : animations douces `ease-out`, `initPlanReveal` désactivé et
  étoiles fixes avec `prefers-reduced-motion`, contenu visible sans JavaScript, contrastes des
  jetons TVUI ≥ 4,5:1 dans les deux thèmes, aucun `innerHTML` ajouté dans `app.js`.
- **Captures** : 24 fichiers régénérés dans `docs/captures/` (`accueil`, `chat`, `approvals`,
  `trace`, `dashboard`, `about` × `-1440-dark`, `-1440-light`, `-390-dark`, `-390-light`), anciens
  fichiers supprimés (dont les 4 `login`), plus `reference-tvui.png` capturé sur
  `https://terravidhalui.terravidhal.me` en 1440 × 900. Les copies des captures de la console
  utilisées dans les cadres de l'accueil sont dans `app/web/static/captures/`. Chaque capture a été
  contrôlée (aucun débordement horizontal à 390 px, en-tête superviseur corrigé pour éviter la
  superposition, badge doré du pied de page aligné, images clair/sombre de l'accueil corrigées).
  Comparaison visuelle avec la référence : même allure sombre, ciel étoilé, titre centré, pilule
  dorée et captures encadrées.
- **Tests et documentation** : `tests/test_web_ui.py` complété (thème sombre et URL versionnées) ;
  `tests/e2e/test_ui_playwright.py` mis à jour (titre de l'accueil, captures `accueil-*`, thème
  clair forcé avant capture) ; `README.md`, `BILAN-GUICHET.md` et ce suivi mis à jour.

### Vérifications effectuées

- `timeout 120 .venv/bin/ruff check app tests evals loadtests` → `All checks passed!`
- `timeout 240 .venv/bin/mypy app tests evals` → `Success: no issues found in 95 source files`
- `timeout 60 node --check app/web/static/app.js` → syntaxe valide, aucun `innerHTML` ajouté.
- `timeout 600 .venv/bin/pytest -q` → suite complète verte (121 passés + 1 E2E ignoré sans
  `RUN_E2E=1`).
- Captures : 25 PNG présents dans `docs/captures/` (24 captures de l'accueil et de la console en
  clair/sombre, 1440 et 390, plus `reference-tvui.png`), largeurs vérifiées, `scrollWidth` égal au
  viewport à 390 px, inspection visuelle de chaque capture.
- `.env.dev` n'a jamais été affiché, modifié ni commité ; aucun secret dans le code ou les
  captures.

### Limites, raccourcis et points à connaître

- **Cadres de l'accueil** : les images utilisées dans la grille et les quatre blocs alternés sont
  des copies statiques des captures de la console en mode démo (`app/web/static/captures/`), à
  régénérer si la console change visuellement. La capture `reference-tvui.png` est une capture
  externe de 1440 × 900 du 20 décembre 2026.
- **Route d'accueil** : l'accueil public est servi sur `/ui/login` (route de connexion publique
  existante) plutôt qu'ajouté à `/` ; `/` continue de rediriger vers `/ui/` et `/ui/` anonyme vers
  `/ui/login`, ce qui conserve les tests et les parcours existants.
- **Thème et JavaScript** : sans JavaScript, le contenu reste visible et le thème sombre par
  défaut s'applique, mais le bouton de thème et les étoiles animées ne fonctionnent pas.
- **Aucun push ni déploiement** : commit local uniquement avec l'auteur du dernier commit.

## 20 décembre 2026 — Étape style 5 : console finale et captures encadrées de l'accueil

### Fait

- **Console dans l'allure TerraVidhal UI** : les pages de la console gardent le thème sombre par
  défaut (`#111113`), l'en-tête TVUI (marque à gauche, liens, bouton de thème, pilule dorée
  « Approbations » avec le compteur pour les superviseurs) et le pied de page à colonnes. Les
  titres de page prennent l'échelle TVUI (`Cal Sans`, 32 à 52 px, interligne 1,05) ; les noms de
  champs, identifiants et routes n'ont pas changé.
- **Guichet plus lisible** (`app/web/static/app.js`, `app.css`) : les citations dans les réponses
  deviennent des liens numérotés `[1]`, `[2]`, `[3]` alignés sur la liste numérotée « Sources
  citées » ; la référence complète reste en infobulle. Les puces Markdown en tête d'extrait sont
  retirées et le numéro de citation redondant n'est plus affiché dans la liste des sources. Rendu
  toujours construit par `textContent` (aucun `innerHTML`).
- **Captures encadrées de l'accueil refaites avec les vraies pages finales** :
  `app/web/static/captures/` contient les captures 1440 × 900 de `guichet`, `approbations`,
  `tableau-de-bord` et `trace` (sombre et clair) pour les blocs alternés et la tuile du tableau de
  bord, plus des captures carrées 1000 × 1000 `guichet-tile-*` et `approbations-tile-*` pour les
  deux grandes tuiles de la grille afin que les titres et le contenu ne soient plus rognés sur les
  côtés.
- **Captures publiées** : les 24 fichiers de `docs/captures/` (`accueil`, `chat`, `approvals`,
  `trace`, `dashboard`, `about` × `1440/390` × `dark/light`) ont été régénérés en mode démo après
  remise à zéro du compte admin, question sourcée, demande de remboursement en attente, approbation
  superviseur et trace. La référence `https://terravidhalui.terravidhal.me` a été recapturée en
  1440 × 900 dans `docs/captures/reference-tvui.png`. Comparaison faite avec l'accueil : même fond
  sombre, ciel étoilé avec étoiles filantes dorées, grand titre centré, pilule dorée et captures
  de la console encadrées façon fenêtre de navigateur.
- **Contrôles** : largeur nulle sans débordement horizontal (`scrollWidth - innerWidth = 0`) sur
  l'accueil, à propos, le guichet, le tableau de bord, les approbations et la trace à 390 px dans
  les deux thèmes ; chaque capture a été relue visuellement (titres entiers, textes lisibles,
  captures empilées sur mobile).

### Vérifications effectuées

- `timeout 120 .venv/bin/ruff check app tests evals loadtests` → `All checks passed!`
- `timeout 240 .venv/bin/mypy app tests evals` → `Success: no issues found in 95 source files`
- `timeout 60 node --check app/web/static/app.js` → syntaxe valide.
- `timeout 600 .venv/bin/pytest -q` → **121 passés + 1 E2E ignoré** sans `RUN_E2E=1`.
- Captures : 25 PNG dans `docs/captures/` (24 captures + `reference-tvui.png`) et 12 PNG dans
  `app/web/static/captures/` ; dimensions et absence de débordement vérifiées.
- `.env.dev` n'a jamais été affiché, modifié ni commité ; aucun secret dans le code ou les
  captures.

### Limites, raccourcis et points à connaître

- **Captures de la documentation** : les fichiers de `docs/captures/` sont des captures pleine
  page (largeur 1440 px ou 390 px) ; la référence TVUI et les images encadrées de l'accueil sont
  des captures de fenêtre 1440 × 900.
- **Ordre de la trace** : inchangé à cette passe (les événements différés peuvent apparaître après
  les appels d'outils écrits immédiatement) ; la chaîne d'audit et les durées restent exactes.
- **Cache et mouvement** : versionnement `?v=<empreinte>` de `app.css` et `app.js` conservé ;
  animations désactivées avec `prefers-reduced-motion` et contenu visible sans JavaScript.
- **Aucun push ni déploiement** : commit local uniquement avec l'auteur du dernier commit.

## 20 décembre 2026 — Étape style 6 : vérification finale de l'allure TerraVidhal UI

### Fait

- **Vérifications finales relancées** : `ruff`, `mypy --strict`, `node --check`, toute la suite
  `pytest` et les deux évaluations (`app.eval` et `evals.run_eval`) sont verts. Le compte exact
  est **122 passés + 1 E2E ignoré** (123 tests collectés) ; les mentions 121 sont corrigées dans
  `README.md`, `BILAN-GUICHET.md`, la page d'accueil et les documents de démonstration.
- **Contraste corrigé** : en thème clair, la feuille `--foil` utilisait un dégradé clair avec un
  texte blanc (contraste insuffisant sur la pilule dorée). `--foil` est désormais le même dégradé
  doré dans les deux thèmes avec le texte sombre `--onfoil: #1a1406`, soit de 4,77:1 à 14,90:1
  selon le point du dégradé ; les autres couples de jetons restent ≥ 4,5:1.
- **Guichet** : le libellé français de l'outil `create_ticket` (« Création du ticket ») est ajouté
  aux libellés de `app.js` pour que les neuf outils s'affichent en français.
- **Captures régénérées** : application lancée en mode démo (uvicorn sur `127.0.0.1:8123`, LLM
  désactivé, conteneurs de dev existants), remise à zéro de la démo avec le compte administrateur,
  puis Playwright Python du `.venv` avec
  `/home/claude2/.cache/ms-playwright/chromium-1259/chrome-linux64/chrome` :
  - référence `https://terravidhalui.terravidhal.me` recapturée en 1440 × 900 dans
    `docs/captures/reference-tvui.png` ;
  - **24 fichiers** dans `docs/captures/` (anciens remplacés) : `accueil`, `chat` avec réponse
    sourcée, `approvals` (superviseur, demande en attente), `dashboard`, `trace` (après
    approbation) et `about`, en `-1440-dark`, `-1440-light`, `-390-dark`, `-390-light` ;
  - **12 fichiers** dans `app/web/static/captures/` : `guichet`, `approbations`,
    `tableau-de-bord`, `trace` en 1440 × 900 sombre et clair, plus les quatre tuiles carrées
    1000 × 1000 `guichet-tile-*` et `approbations-tile-*`.
  - Chaque page a été relue visuellement dans les deux thèmes et aux deux largeurs ; les captures
    mobiles ont `scrollWidth - innerWidth = 0` partout, le bandeau et le titre ne débordent pas,
    les captures sont empilées sur mobile et la capture claire de l'accueil est prise en haut de
    page (le bandeau collant n'est plus au milieu du titre).
- **Comparaison avec la référence** : même fond sombre `#111113`, ciel étoilé avec étoiles
  filantes dorées, grand titre Cal Sans centré, sous-titre à mots forts blancs, pilule dorée
  « Essayer la démo », bouton contour « Comment ça marche » et grille de captures encadrées de la
  console.
- **Documentation** : `README.md` (captures recapturées et compte de tests) et
  `BILAN-GUICHET.md` (section d'en-tête « Passe 4 (20/12) : allure TerraVidhal UI » avec ce que
  Claude doit vérifier en ligne) mis à jour.

### Vérifications effectuées

- `timeout 120 .venv/bin/ruff check app tests evals loadtests` → `All checks passed!`
- `timeout 240 .venv/bin/mypy app tests evals` → `Success: no issues found in 95 source files`
- `timeout 60 node --check app/web/static/app.js` → syntaxe valide.
- `timeout 900 .venv/bin/pytest -o addopts= -q` → **122 passed, 1 skipped** (123 collectés).
- `timeout 300 .venv/bin/python -m app.eval` → 50 questions, **Hit@3 1,00, MRR 0,8333,
  refus hors corpus 1,00**, 0 échec.
- `timeout 300 .venv/bin/python -m evals.run_eval` → 47 cas, **routage 100 %, rappel@5 100 %,
  refus 100 %, injections bloquées 100 % (13/13)**.
- Captures : 25 PNG dans `docs/captures/` (24 captures + `reference-tvui.png`) et 12 PNG dans
  `app/web/static/captures/` ; largeurs et hauteurs vérifiées, débordement nul à 390 px,
  inspection visuelle de chaque fichier.
- `.env.dev` n'a jamais été affiché, modifié ni commité ; aucun secret dans le code ou les
  captures.

### Limites, raccourcis et points à connaître

- **Test E2E pytest** : il reste ignoré sans `RUN_E2E=1` ; il n'a pas été lancé avec `RUN_E2E=1`
  pour ne pas écraser les captures claires publiées (son script force le thème clair), mais le
  parcours équivalent (connexion agent, question sourcée, remboursement en attente, tableau de
  bord, approbation superviseur, trace, à-propos) a été joué par Playwright sur l'application de
  démonstration lors de la génération des captures.
- **Captures de la documentation** : `docs/captures/` contient des captures pleine page (largeur
  1440 px ou 390 px) ; `reference-tvui.png` et `app/web/static/captures/` sont des captures de
  fenêtre (1440 × 900 ou 1000 × 1000).
- **Référence externe** : `reference-tvui.png` est une capture du site public
  `https://terravidhalui.terravidhal.me` prise le 20 décembre 2026, sans lien avec le dépôt.
- **Serveur de capture** : l'uvicorn de démonstration sur `127.0.0.1:8123` est arrêté après les
  captures ; aucun push ni déploiement n'a été effectué (Claude déploie et vérifie en ligne).

## 20 décembre 2026 — Étape style 7 : connexion sobre, thème clair et console PrequelUI

### Choix du tableau de bord PrequelUI : Memories

Les cinq tableaux de bord demandés (`encore`, `essence`, `focus`, `memories`, `origin`) ont été
relus dans `/home/claude2/travail/saas/prequelui-work/dashboards/` et
`/home/claude2/travail/saas/prequelui-work/app/dashboards/`, puis capturés en clair à 1440 × 900
sur `https://prequelui.terravidhal.me/dashboards/<nom>`. **Memories** (« Support desk ») est
retenu parce que c'est le seul qui est déjà un vrai outil de service client : barre latérale de
navigation avec compteur, en-tête avec recherche et profil, cartes de chiffres clés, graphique de
volume, file de tickets et base documentaire. Les autres sont plus éloignés du métier : Encore
est un CRM commercial (pipeline, deals), Essence un tableau de bord de finances personnelles,
Focus un outil d'analytique produit (sessions, funnels, rétention) et Origin un tableau de bord
d'abonnement/SaaS (revenus, clients, réglages). La capture de référence de Memories est dans
`docs/captures/reference-prequelui.png` (1440 × 900, clair).

### Fait

- **Composition recopiée sans React** (`app/web/templates/base.html`, `_sidebar.html`,
  `app/web/static/app.css`) : barre latérale fixe 256 px avec marque, navigation « Tableau de
  bord », « Guichet », « Approbations » (compteur pour les superviseurs), « Traces », « À propos »
  et carte de statut ; en-tête collant 56 px avec titre de page, bouton de recherche (menu ⌘K
  en HTML/JS natif), bouton de thème et profil ; contenu principal centré (max 1280 px) ; cartes
  blanches à bord fin et rayon 12 px ; badges, tableaux, listes et graphiques SVG. À moins de
  1024 px, la barre latérale devient un tiroir à gauche (`translateX`, fondu du voile, fermeture
  par Échap ou clic) ; aucun `backdrop-filter`, aucun texte en dégradé, aucune bordure colorée
  d'un seul côté, aucun sur-titre en majuscules espacées, aucun emoji d'interface.
- **Thème clair par défaut** : `<html data-theme="light">`, script avant peinture sans préférence
  système (le choix `guichet-theme` reste mémorisé), bouton clair/sombre conservé avec révélation
  circulaire ; variables `light-dark()` de TerraVidhal UI (`--bg` `#fafafa`, `--surface` `#fff`,
  `--line` `#e4e4e7`, `--line2` `#d4d4d8`, `--ink` `#18181b`, `--muted` `#52525b`, `--accent`
  `#2563eb`, `--gold` `#8a5a00`) et polices locales Cal Sans, Geist, Geist Mono ; contrastes
  ≥ 4,5:1 dans les deux thèmes.
- **Connexion sobre** (`app/web/templates/login.html`) : une phrase de présentation courte, le
  formulaire (mêmes noms de champs `email`, `password`, `csrf_token`, `next` et mêmes
  identifiants), les comptes de démonstration en lignes avec « Utiliser » et le lien À propos.
  L'accueil marketing (héros, ciel étoilé canvas, sections, cadres de captures) et son JavaScript
  (`initHeroStars`, `initPlanReveal`) sont retirés. `/` et `/ui/` anonymes mènent à `/ui/login`.
- **Pages de la console dans le cadre** : tableau de bord avec cinq chiffres clés, graphique SVG
  des demandes par jour (`app/web/dashboard.py` calcule les barres et les graduations), graphique
  SVG par catégorie, tableau des demandes récentes et lecture des indicateurs ; guichet avec
  conversation en bulles, sources numérotées `[1]`, `[2]`, `[3]`, saisie collante en bas ; file
  d'approbations avec badge d'attente et bouton d'approbation en or (seule utilisation de l'or
  avec le compteur) ; trace détaillée ; page `Traces` (`/ui/traces`) ; document ; à propos
  (public et dans la console une fois connecté) ; erreur.
- **Bandeau de démonstration** : nouveau réglage `CONSOLE_SHOW_DEMO_BANNER` (vrai par défaut,
  `false` pour les captures) dans `app/core/config.py` ; quand il est faux, le bandeau « Mode
  démo » n'est pas rendu, sans changer le mode démo ni appeler de LLM.
- **Tableaux mobiles en cartes** : sous 640 px, les tableaux `.responsive-cards` des demandes
  récentes (tableau de bord et `/ui/traces`) quittent le défilement horizontal et passent en
  cartes empilées avec libellés `data-label` (en-tête masqué visuellement, valeurs sur toute la
  largeur) ; les autres tableaux (réponses du guichet, documents) gardent leur défilement propre.
- **Captures régénérées** : application lancée sur `127.0.0.1` (port libre au-dessus de 8100,
  `LLM_API_KEY=""`, `CONSOLE_SHOW_DEMO_BANNER=false`, conteneurs de dev existants), remise à zéro
  de la démo avec le compte administrateur, puis Playwright Python du `.venv` avec
  `/home/claude2/.cache/ms-playwright/chromium-1259/chrome-linux64/chrome`. Les 24 captures de
  `docs/captures/` couvrent `login`, `dashboard`, `chat` (réponse sourcée), `approvals`
  (superviseur, demande en attente), `trace` (après approbation) et `about` en `-1440-light`,
  `-1440-dark`, `-390-light`, `-390-dark` ; `reference-prequelui.png` (Memories, 1440 × 900,
  clair) a été ajoutée. Les projets anciens `accueil-*`, `reference-tvui.png` et le dossier
  `app/web/static/captures/` sont supprimés. Chaque page a été relue visuellement et aucun
  débordement horizontal (`scrollWidth - innerWidth`) n'a été détecté à 390 px ; la relecture
  des captures mobiles a montré que le tableau des demandes récentes était coupé à droite à
  390 px, corrigé par les cartes empilées puis capture régénérée et relue en clair et en sombre
  (barre latérale étirée sur toute la hauteur pour les captures pleine page).
- **Tests et documentation** : `tests/test_web_ui.py` mis à jour (thème clair par défaut,
  connexion sobre, page `/ui/traces`, tableaux mobiles `responsive-cards` avec `data-label`),
  `tests/test_config.py` (réglage du bandeau), `tests/e2e/test_ui_playwright.py` (titre de
  connexion et captures `login-*`) ; `README.md`, `BILAN-GUICHET.md` et ce suivi mis à jour.

### Vérifications effectuées

- `timeout 120 .venv/bin/ruff check app tests evals loadtests` → `All checks passed!`
- `timeout 240 .venv/bin/mypy app tests evals` → `Success: no issues found in 95 source files`
- `timeout 60 node --check app/web/static/app.js` → syntaxe valide, aucun `innerHTML`.
- `timeout 900 .venv/bin/pytest -q` → **122 passés + 1 E2E ignoré** sans `RUN_E2E=1`.
- Captures : 25 PNG dans `docs/captures/` (24 pages clair/sombre, 1440/390, plus
  `reference-prequelui.png`), largeurs et hauteurs vérifiées, inspection visuelle de chaque
  fichier, aucun débordement à 390 px.
- `.env.dev` n'a jamais été affiché, modifié ni commité ; aucun secret dans le code ou les
  captures.

### Limites, raccourcis et points à connaître

- **Choix de mise en page** : le cadre reprend l'ossature et les composants de Memories
  (barre latérale, en-tête, cartes, tableaux, badges, graphiques) en HTML/CSS/JS natif ; les
  données métier restent celles de Guichet IA et les graphiques sont dessinés en SVG côté
  serveur, sans React ni bibliothèque de graphiques.
- **Recherche d'en-tête** : le bouton ouvre un menu de commandes (navigation entre les pages,
  filtre par texte, `Ctrl/⌘ + K`, `Échap`) ; il ne cherche pas dans le contenu des documents.
- **Captures** : images pleine page aux largeurs 1440 px et 390 px (viewport 1440 × 900 et
  390 × 844), avec barre latérale étirée et en-tête remis dans le flux uniquement pour la capture
  (en usage réel ils restent collants) ; `reference-prequelui.png` est une capture externe de
  1440 × 900 du 20 décembre 2026. Le test E2E n'a pas été lancé avec `RUN_E2E=1` pour ne pas
  écraser les captures publiées ; le parcours équivalent a été joué par Playwright lors de la
  génération.
- **Bandeau** : par défaut le bandeau « Mode démo » reste affiché quand aucun LLM n'est configuré
  (les tests existants le vérifient) ; `CONSOLE_SHOW_DEMO_BANNER=false` le masque pour les
  captures ou une mise en ligne où ce message ne convient pas.
- **Aucun push ni déploiement** : commit local uniquement avec l'auteur du dernier commit
  (`terravidhal <infiniterraetincelle@gmail.com>`), Claude déploie et vérifie en ligne.

### Vérification finale

- `ruff check app tests evals loadtests` OK, `mypy app tests evals` OK (95 fichiers),
  `node --check app/web/static/app.js` OK.
- `pytest -q` : 122 passés, 1 E2E ignoré sans `RUN_E2E=1`.
- `python -m app.eval` : Hit@3 1,00, MRR 0,8333, refus 1,00, 0 échec ; `python -m evals.run_eval` :
  47 cas, routage 100 %, rappel@5 100 %, refus 100 %, injections bloquées 13/13.
- Application relancée sur `127.0.0.1:8101` (`LLM_API_KEY=""`, `CONSOLE_SHOW_DEMO_BANNER=false`),
  démo remise à zéro, captures régénérées avec Playwright (Chromium 1259) pour `login`, `chat`
  (réponse sourcée), `dashboard`, `approvals` (superviseur), `trace` et `about` en 1440 × 900 et
  390 × 844, clair et sombre ; aucun débordement horizontal à 390 px, relecture visuelle des 24
  fichiers, `reference-prequelui.png` (Memories, clair, 1440 × 900) conservée et comparée.
