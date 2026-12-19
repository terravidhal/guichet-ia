# Guichet IA — assistant interne multi-agents pour **PariDemo** (fictif)

> **PariDemo est un opérateur de paris hippiques et sportifs entièrement fictif.** Aucune marque,
> couleur, donnée client ou règle réelle n'est utilisée. Les règlements, montants, agences et
> numéros cités dans le corpus et le seed sont inventés pour la démonstration.

**Guichet IA** est le guichet interne des conseillers service client et agences : ils déposent une
question ou une demande client, le guichet la classe, l'envoie au bon agent IA, répond avec ses
sources, exécute uniquement les actions autorisées et fait valider par un humain les actions
sensibles.

Ce dépôt est un projet vitrine destiné à une candidature **Développeur IA**. Il est construit par
jalons ; l'état exact de chaque jalon est tenu dans [`SUIVI.md`](SUIVI.md) et les choix techniques
sont expliqués dans [`docs/DECISIONS.md`](docs/DECISIONS.md).

## État actuel — jalon « socle » livré

Le socle applicatif est **réel, exécuté et testé** dans cet environnement :

- **API FastAPI sans état** (`app/api/`) avec Pydantic v2, config 12-factor (`app/core/config.py`)
  et arrêt propre.
- **PostgreSQL + pgvector** via SQLAlchemy 2 asynchrone (`asyncpg`), pool borné et timeouts SQL,
  **Alembic** (`app/db/migrations/0001_initial.py`) : agences, employés, clients, tickets CRM,
  paiements ERP, documents, chunks `vector(384)` + `tsvector` français, conversations/messages,
  demandes d'approbation et journal d'audit partitionné par mois.
- **Redis** : limiteur de débit atomique en Lua (par utilisateur authentifié, par IP sur
  `/auth/token`), fail-closed si Redis tombe.
- **Authentification OAuth2** flux mot de passe + **JWT court** (scopes `agent`, `superviseur`,
  `admin`, permissions recalculées côté serveur à chaque requête), mots de passe **Argon2id** en
  base, comptes de démonstration créés par le seed.
- **Journal d'audit** en ajout seul, chaîné par SHA-256, verrou consultatif contre les écritures
  concurrentes, trigger refusant `UPDATE`/`DELETE`, partitions mensuelles.
- **Observabilité** : logs JSON structurés avec `trace_id` et rédaction PII/secrets, traces
  OpenTelemetry (export OTLP optionnel), métriques Prometheus sur `/metrics`, en-têtes
  `x-request-id` / `x-trace-id`, sondes `/health/live` et `/health/ready` (DB + Redis + révision
  Alembic attendue).
- **Seed idempotent** (`app/db/seed.py`) : 8 agences, 3 comptes de démo, 10 clients, 10 tickets,
  19 paiements ; **ingestion des métadonnées du corpus** (`app/rag/ingest.py`) : 17 documents
  enregistrés avec SHA-256 et version active.
- **Qualité** : `pytest` (32 tests verts, réseau externe bloqué), `ruff`, `mypy --strict`, `Makefile`.

> Les briques RAG (chunks + embeddings locaux + recherche hybride), le graphe LangGraph
> multi-agents, le registre d'outils avec approbations 4 yeux, la console interne, le worker `arq`,
> Docker/compose, GitHub Actions et Kubernetes sont les jalons suivants. Ils ne sont pas encore
> livrés et ne sont pas annoncés comme tels. Voir « Limites connues » ci-dessous.

## Pile technique

Python 3.12 · FastAPI · Pydantic v2 · SQLAlchemy 2 async + asyncpg · PostgreSQL 16+ / pgvector ·
Alembic · Redis · PyJWT · Argon2id · Prometheus Client · OpenTelemetry · pytest · ruff · mypy.
Les jalons suivants ajoutent LangGraph/LangChain (`langchain-openai`), `fastembed` (embeddings
locaux multilingues), `arq`, Docker, Kubernetes et GitHub Actions (déjà décrits dans
[`PLAN.md`](PLAN.md) et [`docs/DECISIONS.md`](docs/DECISIONS.md)).

## Démarrage local

PostgreSQL et Redis de développement sont déjà fournis via **`.env.dev`** (fichier ignoré par git,
jamais affiché, journalisé ou commité). Si vous clonez le dépôt ailleurs, créez `.env.dev` à partir
de `.env.example` (valeurs factices).

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

make migrate     # alembic upgrade head
make seed        # agences, comptes de démo, clients, tickets, paiements (idempotent)
make ingest      # enregistre les 17 documents du corpus (métadonnées + SHA-256)
make dev         # uvicorn app.api.main:app --reload (port 8000)
```

`make install` enchaîne la création du venv et l'installation. Sans clé `LLM_API_KEY`,
l'application est en **mode demo** (`llm_mode=demo`), sans aucun appel réseau LLM.

### Comptes de démonstration

Créés par `make seed`, mots de passe de démonstration uniquement (hashes Argon2id en base, jamais
de mot de passe en clair dans la base). Les valeurs sont aussi dans `.env.example` :

| Compte | Rôle | Scopes accordés | Mot de passe (démo) |
|---|---|---|---|
| `agent@paridemo.test` | `agent_support` | `agent` | `Demo-Agent-2026!` |
| `superviseur@paridemo.test` | `superviseur_support` | `agent superviseur` | `Demo-Superviseur-2026!` |
| `admin@paridemo.test` | `admin` | `admin` | `Demo-Admin-2026!` |

```bash
# Obtenir un jeton OAuth2 (flux mot de passe)
curl -s -X POST http://localhost:8000/auth/token \
  -d 'username=agent@paridemo.test&password=Demo-Agent-2026!'

# Sondes
curl -s http://localhost:8000/health/live
curl -s http://localhost:8000/health/ready

# Profil courant (limité par utilisateur dans Redis)
curl -s http://localhost:8000/auth/me -H "Authorization: Bearer <token>"
```

## Endpoints du socle

| Méthode | Route | Rôle |
|---|---|---|
| `GET` | `/health`, `/health/live` | Vivacité du processus, sans dépendance externe ; expose `llm_mode` |
| `GET` | `/health/ready` | `SELECT 1` + `PING` Redis + révision Alembic attendue ; `503` si dégradé |
| `GET` | `/metrics` | Métriques Prometheus (HTTP, décisions de rate limiting, process) |
| `POST` | `/auth/token` | OAuth2 mot de passe → JWT d'accès signé (15 min par défaut) + scopes |
| `GET` | `/auth/me` | Employé authentifié et scopes recalculés depuis son rôle |
| `GET` | `/docs`, `/openapi.json` | Swagger / contrat OpenAPI |

Le jeton JWT porte `sub`, `role`, `agency_id`, `scopes`, `iss`, `aud`, `iat`, `exp`, `jti`. À chaque
requête protégée, l'employé est relu en base et les scopes effectifs sont l'intersection du jeton
et des scopes actuels de son rôle : une révocation ou un changement de rôle s'applique immédiatement.

## Architecture du socle

```text
app/
  api/          main.py (factory FastAPI + lifespan), middleware ASGI, deps, routes health/auth
  core/         config.py, security.py, logging.py, telemetry.py, metrics.py, redis.py, rate_limit.py
  db/           base.py, models.py, session.py, seed.py, migrations/ (Alembic)
  rag/          ingest.py (métadonnées corpus ; chunks/embeddings au jalon RAG)
  audit/        service.py (journal chaîné en ajout seul)
  guardrails/   redaction.py (PII, secrets, tokens)
  agents/       (jalon graphe multi-agents)
  tools/        (jalon outils typés + approbations)
corpus/         17 documents Markdown fictifs (règlements, procédures, FAQ…)
seed/           agences, employés, clients, tickets, paiements (JSON versionnés)
tests/          pytest (base PostgreSQL de test dédiée, Redis, réseau externe bloqué)
docs/           DECISIONS.md (ADR), plan détaillé dans PLAN.md
```

Choix structurants (détaillés dans `docs/DECISIONS.md`) :

- **Sans état** : aucune session, file ou compteur en mémoire d'instance ; tout partage passe par
  PostgreSQL ou Redis, ce qui permet plusieurs instances derrière un répartiteur.
- **Requêtes courtes** : pool `asyncpg` borné, `statement_timeout`/`lock_timeout` par défaut ; le
  pool est injecté via le `lifespan` et libéré à l'arrêt.
- **Sécurité** : Argon2id, JWT HS256 avec `iss`/`aud`/`jti`/`exp`, secrets en `SecretStr`, rédaction
  PII/tokens dans les logs JSON et les payloads d'audit, refus des secrets factices en production
  (`APP_ENV=production`).
- **Limite de débit** : script Lua atomique (token bucket, capacité `RATE_LIMIT_BURST`, recharge
  `RATE_LIMIT_REQUESTS_PER_MINUTE`/60) avec l'heure Redis ; en cas d'indisponibilité Redis, la
  requête protégée est refusée en `503` (fail-closed) et `/health/ready` échoue.
- **Audit** : `audit_events` partitionnée par mois, `prev_hash`/`event_hash` SHA-256 calculés sous
  verrou consultatif PostgreSQL, trigger interdisant `UPDATE`/`DELETE`, index trace/acteur/BRIN.
- **Corpus** : chaque document est versionné (`documents (id, version)`), une seule version active
  par document (index unique partiel), empreinte SHA-256 contrôlée à l'ingestion ; les chunks
  `vector(384)` + `tsvector` et les index HNSW/GIN sont déjà créés par la migration.
- **Migrations** : `alembic upgrade head` ; index HNSW et GIN créés en `CREATE INDEX CONCURRENTLY`
  dans un bloc `autocommit_block`, migration testée en upgrade → downgrade → upgrade.

## Tests et qualité

```bash
make test        # pytest : crée une base dédiée guichet_ia_test, migre, seed, puis 32 tests
make lint        # ruff check app tests && mypy app tests (strict)
```

Les tests :

- créent une base PostgreSQL dédiée et la suppriment en fin de session (sauf `TEST_DATABASE_URL`
  fourni par une CI) ;
- **bloquent toute socket sortante** hors loopback (aucun appel LLM réel possible) ;
- couvrent config, Argon2/JWT/scopes, rédaction PII, rate limiting Redis, audit chaîné et
  append-only, seed/corpus idempotents, santé/readiness/metrics, flux OAuth2 et `429` par
  utilisateur, et le cycle complet des migrations Alembic.

## Limites connues de ce jalon

- `make ingest` enregistre pour l'instant les documents et leurs métadonnées/SHA-256 ; le découpage
  en chunks, les embeddings `fastembed` locaux et la recherche hybride sont livrés au jalon RAG.
  `make eval` signale explicitement qu'aucun jeu doré n'est encore disponible.
- Le flux OAuth2 du socle délivre un jeton d'accès JWT ; le jeton de rafraîchissement opaque prévu
  par l'ADR-001 sera ajouté avec la gestion de session complète.
- Les agents, outils, approbations humaines, console interne, worker `arq`, Docker/compose,
  GitHub Actions et Kubernetes arrivent aux jalons suivants. Aucun push ni déploiement n'est
  effectué depuis cet environnement.
