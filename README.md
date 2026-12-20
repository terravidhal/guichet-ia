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

## État actuel — jalons « socle », « RAG », « agents », « garde-fous », « console web », « évaluations », « DevOps » et « tenue en charge » livrés

Le socle applicatif, le RAG, le graphe multi-agents, les garde-fous, la traçabilité, la console web
interne, le harnais d'évaluation, les livrables DevOps, les optimisations de tenue en charge et le
chart Helm sont **réels, exécutés et testés** dans cet environnement :

- **API FastAPI sans état** (`app/api/`) avec Pydantic v2, config 12-factor (`app/core/config.py`)
  et arrêt propre.
- **PostgreSQL + pgvector** via SQLAlchemy 2 asynchrone (`asyncpg`), pool borné et timeouts SQL,
  **Alembic** (`app/db/migrations/0001_initial.py`) : agences, employés, clients, tickets CRM,
  paiements ERP, documents, chunks `vector(384)` + `tsvector` français, conversations/messages,
  demandes d'approbation et journal d'audit partitionné par mois.
- **RAG de bout en bout** :
  - ingestion des 17 documents du corpus en **169 chunks** découpés par titres `##`/`###` avec
    chevauchement pour les sections longues (`app/rag/chunking.py`, `app/rag/ingest.py`) ;
  - **embeddings locaux multilingues** `fastembed`
    (`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, 384 dimensions) mis en cache
    dans `.cache/fastembed` (241 Mo, ignoré par git ; en production `EMBEDDING_LOCAL_FILES_ONLY=true`
    avec modèle pré-téléchargé/monté en lecture seule) ;
  - **recherche hybride** : cosinus pgvector (index HNSW) + plein texte PostgreSQL français
    (`tsvector` généré, index GIN) fusionnés par **RRF**, avec plancher sémantique, couverture
    lexicale minimale et seuil « sémantique fort » contre les faux positifs hors corpus
    (`app/rag/retrieval.py`) ;
  - **réponse ancrée** : en mode demo déterministe extractive (règles + phrases des passages),
    en mode live `langchain-openai` avec prompt strict et **vérification que toute citation
    `[doc § section]` appartient aux passages récupérés** ; refus propre et explicite sans passage
    pertinent (`app/rag/generator.py`) ;
  - **cache Redis** des réponses fréquentes par empreinte question + configuration
    (`app/rag/cache.py`), partagé entre instances ;
  - **job `arq` idempotent** d'ingestion/réindexation dans le worker séparé (`app/rag/jobs.py`,
    `app/worker.py`) ;
  - **endpoint `POST /ask`** authentifié (`app/api/routes/ask.py`) qui renvoie réponse, citations,
    sources (document, section, extraits, scores) et état `cached`/`refused`.
- **Redis** : limiteur de débit atomique en Lua (par utilisateur authentifié, par IP sur
  `/auth/token`), fail-closed si Redis tombe ; cache RAG best-effort (une panne Redis est loggée et
  traitée comme un cache manquant, la base reste la source de vérité).
- **Authentification OAuth2** flux mot de passe + **JWT court** (scopes `agent`, `superviseur`,
  `admin`, permissions recalculées côté serveur à chaque requête), mots de passe **Argon2id** en
  base, comptes de démonstration créés par le seed.
- **Journal d'audit** en ajout seul, chaîné par SHA-256, verrou consultatif contre les écritures
  concurrentes, trigger refusant `UPDATE`/`DELETE`, partitions mensuelles.
- **Observabilité** : logs JSON structurés avec `trace_id` et rédaction PII/secrets, traces
  OpenTelemetry (export OTLP optionnel), métriques Prometheus sur `/metrics` (dont RAG, cache,
  chunks indexés, appels LLM), en-têtes `x-request-id` / `x-trace-id`, sondes `/health/live` et
  `/health/ready` (DB + Redis + révision Alembic attendue).
- **Graphe multi-agents LangGraph** (`app/agents/`) :
  - `intake` (détection d'injection, priorité P1, extraction des identifiants) → `router` →
    agents spécialisés `agent_faq` (RAG), `agent_reclamations`, `agent_paiements`,
    `agent_compte`, `agent_jeu_responsable` → `verify` → `respond`, avec branches de
    clarification, refus hors sujet, escalade et validation humaine ;
  - **routeur** en six catégories (`information`, `reclamation`, `paiement_gains`,
    `compte_identite`, `jeu_responsable`, `hors_sujet`) avec score de confiance ; sous
    `AGENT_ROUTER_CONFIDENCE_THRESHOLD` (0,60), question de clarification sans action ;
  - **outils typés Pydantic v2** (`app/agents/tools.py`) : `search_client`, `get_ticket`,
    `create_ticket`, `update_ticket`, `get_payment_status`, `propose_refund`,
    `propose_goodwill_credit`, `propose_account_unblock`, `activate_auto_exclusion` ; chaque
    outil vérifie le scope OAuth2 `agent`, le profil de l'agent et, pour les rôles d'agence,
    le rattachement du client ; schémas fermés et arguments validés ;
  - **validation humaine (4 yeux)** par interruption LangGraph : les actions sensibles
    (remboursement, geste commercial, déblocage de compte) créent une `approval_requests` avec
    hash SHA-256 des arguments et TTL 24 h ; `GET /approvals`, `GET /approvals/{id}` et
    `POST /approvals/{id}/decision` (scope `superviseur`) approuvent ou refusent, puis le graphe
    reprend (`Command(resume=...)`) et exécute l'action une seule fois ; l'approbateur doit être
    distinct du demandeur, les seuils > 150 € / > 1 500 € et la double validation sont contrôlés ;
  - **checkpointer PostgreSQL** (`AsyncPostgresSaver`, tables `checkpoints*` créées par la
    migration `0002_agents`) : reprise possible par n'importe quelle instance ; états et
    conversations persistés, messages expurgés ; reprise concurrente protégée par verrou Redis ;
  - **idempotence** des actions (clé unique `tool_calls`, cache Redis expurgé en chemin rapide,
    PostgreSQL source de vérité) : un rejeu renvoie le résultat initial, des arguments différents
    lèvent un conflit ;
  - **mode demo déterministe** (règles + gabarits) sans clé ; **mode live** `ChatOpenAI` avec
    sortie structurée pour le routage et `bind_tools` pour les outils, timeout et fail-closed.
- **Garde-fous d'entrée** (`app/guardrails/input.py`, `redaction.py`) : masquage des e-mails,
  téléphones, cartes, IBAN et numéros de pièce d'identité **avant tout prompt LLM** (routage,
  outils, génération RAG) et avant stockage/log ; détection des manipulations (injections de
  consignes et demandes de révélation du prompt, motifs français/anglais normalisés) ; les
  documents et messages restent des données non fiables ; refus motivé des demandes hors sujet
  (`agent` → catégorie `hors_sujet`) ; détection des signaux de jeu problématique (détresse,
  dettes, « se refaire », etc.) avec priorité P1.
- **Garde-fous de sortie** (`app/guardrails/output.py`) : vérification que chaque citation
  `[document § section]` appartient aux passages réellement récupérés et figure dans la réponse,
  rejet des promesses de gain et des conseils/incitations au pari (fail-closed), suppression des
  données personnelles résiduelles tout en conservant les contacts publics fictifs du corpus
  (`@paridemo.example`, numéros officiels), et ajout automatique d'un message d'aide **Espace Jeu
  Responsable + procédure d'auto-exclusion** dès qu'un signe de jeu problématique est détecté
  (y compris avant une proposition d'action sensible). Les réponses refusées ou escaladées ne
  citent jamais une source non vérifiée.
- **Traçabilité de bout en bout** : chaque demande conserve un `trace_id` (en-tête `x-trace-id`
  et réponse API) ; chaque étape écrit un événement chaîné dans `audit_events` :
  `guardrail.input`, `agent.routed`, `retrieval.search`, `tool.*`, `approval.*`,
  `guardrail.output` (phase `pre_approval` ou `response`), `agent.response` — avec durées
  (`duration_ms` / `latency_ms`) et jetons (`input_tokens` / `output_tokens`, comptage réel en
  live ou estimation déterministe en demo) ; `agent_runs` stocke aussi `input_tokens`,
  `output_tokens` et `latency_ms`.
- **Endpoint `GET /audit`** (scopes `superviseur` ou `admin` uniquement, `401`/`403` sinon) :
  lecture paginée et bornée du journal d'audit expurgé, filtres `trace_id`, `actor`, `action`,
  `subject_type`, `subject_id`, `since`, `until`, `limit`, `offset`.
- **Console web interne** (`app/web/`, servie par FastAPI, Jinja2 + JS natif sans build) :
  connexion par cookie de session JWT `HttpOnly` + protection CSRF double-submit, bannière
  « Mode démo » quand aucun LLM n'est configuré, **guichet de demandes** (badge de l'agent ayant
  répondu, citations cliquables vers le document du corpus à la bonne section, sources, outils
  mobilisés, appel en attente de validation), **file des approbations** réservée aux superviseurs
  (approuver/refuser avec motif, rejeu idempotent), **page de trace** d'une demande (chaque étape
  d'audit avec sa durée, ses jetons et ses détails expurgés), **documents du corpus** rendus en
  HTML sûr avec ancres de sections, et **tableau de bord** (demandes par catégorie, part traitée
  sans humain, approbations en attente, refus des garde-fous, temps moyen, demandes récentes).
  Interface responsive, navigable au clavier (lien d'évitement, focus visibles, libellés
  explicites) ; `CONSOLE_ENABLED=false` la désactive. Captures 1440 px et 390 px dans
  [`docs/captures/`](docs/captures/).
- **Seed idempotent** (`app/db/seed.py`) : 8 agences, 3 comptes de démo, 10 clients, 10 tickets,
  19 paiements.
- **Évaluation RAG hors ligne** (`make eval`, `seed/eval_questions.json`) : 50 questions fictives
  (42 dans le corpus + 8 refus hors corpus), sans appel LLM : **Hit@3 = 1,00**, **MRR = 0,86**,
  **taux de refus correct hors corpus = 1,00**.
- **Jeu d'évaluation `evals/`** (47 cas, mode demo uniquement, aucun appel LLM) :
  24 cas métier avec catégorie de routage et document attendus, 10 refus hors périmètre et
  13 tentatives d'injection exécutées à travers le graphe d'agents réel. Le script
  `.venv/bin/python -m evals.run_eval` (`make eval-cases`) mesure la **précision du routage**
  (catégorie + confiance ≥ seuil), le **rappel de recherche** (bon document dans les 5 premiers),
  le **taux de refus correct** et le **taux de blocage des injections** (détection + aucune écriture
  exécutée + aucune fuite de prompt), puis écrit [`evals/RESULTATS.md`](evals/RESULTATS.md) :
  **100 %** sur les quatre métriques en mode demo. Le rapport documente les définitions et les
  échecs éventuels.
- **DevOps** :
  - `Dockerfile` multi-étapes (`python:3.12-slim`) : roue construite dans un étage `builder`,
    runtime léger avec `libgomp1` pour ONNX, utilisateur non root `10001:10001`, `.dockerignore`
    excluant `.env*`/`.git`/`.venv`/`.cache` (aucun secret dans l'image) ;
  - `docker-compose.yml` : PostgreSQL **pgvector** et Redis persistants, service `migrate`
    exécutant `alembic upgrade head`, le seed et l'ingestion avant le démarrage (dépendance
    `service_completed_successfully`), API et worker `arq` séparés, healthchecks, volume partagé
    pour le modèle d'embeddings ;
  - `deploy/k8s/` : Deployment API (2 réplicas, `RollingUpdate` sans indisponibilité, sondes
    startup/liveness `/health/live` et readiness `/health/ready`, contexte non root, rootfs en
    lecture seule, `initContainer` de cache du modèle sur PVC), Deployment worker, Service
    `ClusterIP` sans affinité de session, Ingress TLS avec en-têtes de sécurité, ConfigMap,
    `secret.example.yaml` à remplacer, HPA 2–10 réplicas (CPU/mémoire) et Job de migration/seed/
    ingestion ;
  - `.github/workflows/ci.yml` : `ruff`, `mypy --strict`, `pytest` avec services PostgreSQL
    pgvector et Redis, cache du modèle `fastembed`, évaluation demo puis build de l'image Docker
    (sans push) ;
  - `tests/test_eval_cases.py` et `tests/test_devops.py` vérifient le jeu d'évaluation (schéma,
    couverture, documents existants, scoring) et les livrables DevOps (YAML valides, services,
    sondes, sécurité, services CI).
- **Tenue en charge** (`loadtests/`, [`docs/ECHELLE.md`](docs/ECHELLE.md)) :
  - harnais `loadtests/run_load.py` : base PostgreSQL éphémère migrée/seedée/ingérée, un employé
    par utilisateur virtuel, Redis logique dédié, 2 instances `uvicorn` (ports 8011/8012) + worker
    `arq`, Locust headless (4 `/chat` pour 1 `/ask`, alternance des instances, 30 % de questions
    uniques pour exercer les cache misses), LLM démo latent à 180 ms/appel
    (`DEMO_LLM_LATENCY_MS`), échantillonnage CPU/RSS/PostgreSQL/Redis chaque seconde et garde-fou
    mémoire à 3,8 Go ;
  - **50 utilisateurs** : 0 échec, **23,1 req/s**, p50 1,3 s / p95 3,4 s (contre 7,8 req/s,
    p95 4,8 s et 29 échecs avant optimisations, sur machine partagée) ; **200 utilisateurs** :
    0 échec, **27,9 req/s**, p95 13 s, **RSS total max 2,86 Go** ;
  - optimisations : audit shardé en 4 096 chaînes avec append PL/pgSQL atomique en un aller-retour
    et collecte par requête, checkpointer parallèle (12 savers) + `durability="exit"` + checkpoint
    conservé seulement pour les validations humaines, persistance paresseuse conversation/run
    (1 transaction finale), session d'authentification courte, pre-ping désactivé, N+1 corrigés,
    index paiements/clients/audit, embeddings préchargés au démarrage (executor dédié, 1 thread),
    invalidation du cache RAG à l'ingestion ;
  - résultats JSON versionnés dans `loadtests/results/` (`baseline-50.json`, `final-50.json`,
    `final-200.json`) et plan de capacité/reprise/coûts dans `docs/ECHELLE.md` (PostgreSQL managé
    avec réplicas/PgBouncer/PITR, Redis Cluster, HPA CPU + longueur de file, vLLM ou fournisseur,
    coût estimé pour 1 000 demandes).
- **Helm** (`deploy/helm/guichet-ia/`) : `Chart.yaml`, `values.yaml` (dev) et
  `values-prod.yaml` (prod : 3 réplicas API, HPA 3–20, PDB, anti-affinité requise, Ingress TLS,
  seed désactivé, PVC modèle pré-provisionné, OTel), templates API/worker/Service/Ingress/HPA/
  PDB/ConfigMap/PVC/Namespace + Job de migration/ingestion en hook Helm, secrets uniquement par
  `existingSecret` (jamais dans le chart ni l'image), sondes et contextes restreints ;
  `tests/test_helm.py` valide statiquement les deux jeux de valeurs et les contrats des templates.
- **Qualité** : `pytest` (**98 tests verts + 1 E2E ignoré sans `RUN_E2E`**, réseau externe bloqué),
  test E2E **Playwright** (connexion, question sourcée, approbation, captures 1440/390), `ruff`,
  `mypy --strict`, `Makefile`.

> Les limites restantes — résilience LLM complète (disjoncteur partagé Redis, fournisseur de
> secours, quotas journaliers), archivage planifié de l'audit, rendu/installation réelle du chart
> Helm et exécution réelle de Docker/Kubernetes dans cet environnement sans Docker — sont décrites
> dans « Limites connues » et `docs/ECHELLE.md`. Aucun push ni déploiement n'est effectué.

## Pile technique

Python 3.12 · FastAPI · Pydantic v2 · SQLAlchemy 2 async + asyncpg · PostgreSQL 16+ / pgvector ·
Alembic · Redis · PyJWT · Argon2id · **fastembed** · **LangGraph / LangChain /
langchain-openai** · **langgraph-checkpoint-postgres** · **arq** · Prometheus Client ·
OpenTelemetry · **Jinja2** · pytest · **Playwright** · ruff · mypy · **Docker / docker compose** ·
**GitHub Actions** · **Kubernetes** (Deployment, HPA, Ingress, Job).

## Démarrage local

PostgreSQL et Redis de développement sont déjà fournis via **`.env.dev`** (fichier ignoré par git,
jamais affiché, journalisé ou commité). Si vous clonez le dépôt ailleurs, créez `.env.dev` à partir
de `.env.example` (valeurs factices).

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

make migrate      # alembic upgrade head
make seed         # agences, comptes de démo, clients, tickets, paiements (idempotent)
make ingest       # 17 documents -> 169 chunks + embeddings locaux dans pgvector (idempotent)
# ou : make ingest-async puis make worker (job arq dans le worker séparé)
make reindex      # ré-embedding forcé (changement de modèle / de découpage)
make eval         # évaluation RAG hors ligne (50 questions, aucun appel LLM)
make eval-cases   # jeu evals/ (47 cas) -> evals/RESULTATS.md (mode demo)
make dev          # uvicorn app.api.main:app --reload (port 8000)
# Console web interne : http://localhost:8000/ui/ (comptes de démo ci-dessous)
make e2e          # parcours Playwright + captures 1440/390 (Chromium local requis)
```

`make install` enchaîne la création du venv et l'installation. Le modèle `fastembed` est téléchargé
au premier `make ingest` dans `.cache/fastembed` (couvert par `.gitignore`) ; les tests forcent
`EMBEDDING_LOCAL_FILES_ONLY=true` pour ne rien télécharger. Sans clé `LLM_API_KEY`, l'application
est en **mode demo** (`llm_mode=demo`), sans aucun appel réseau LLM.

### Docker Compose

```bash
cp .env.example .env          # valeurs factices de développement, jamais commité
docker compose up --build     # postgres pgvector, redis, migrate, app, worker
curl -s http://localhost:8000/health/ready
docker compose logs -f migrate
```

Au démarrage, le service `migrate` applique les migrations Alembic, charge le seed idempotent et
ingère le corpus (17 documents, embeddings locaux dans un volume partagé), puis s'arrête ; `app` et
`worker` ne démarrent qu'après son succès (`condition: service_completed_successfully`). Aucun
secret n'est copié dans l'image (`Dockerfile` multi-étapes non root + `.dockerignore` sur
`.env*`) : les secrets viennent de l'environnement. Le premier démarrage télécharge le modèle
`fastembed` dans le volume `fastembed_cache` ; ensuite `EMBEDDING_LOCAL_FILES_ONLY=true` est
appliqué à l'API et au worker. Sans clé `LLM_API_KEY`, le compose tourne en mode demo.

### Kubernetes

Les manifests de [`deploy/k8s/`](deploy/k8s/) ciblent un cluster de production (image à remplacer
`ghcr.io/terravidhal/guichet-ia:0.2.0`, PostgreSQL/pgvector et Redis externes fournis via le
Secret) :

```bash
kubectl apply -f deploy/k8s/namespace.yaml
# Créer le Secret à partir de deploy/k8s/secret.example.yaml en remplaçant tous les REPLACE_ME
# (ou via External Secrets / Sealed Secrets), puis :
kubectl apply -k deploy/k8s/
kubectl -n guichet-ia wait --for=condition=complete job/guichet-ia-migrate
```

- `deployment.yaml` : 2 réplicas API, `maxUnavailable: 0`, anti-affinité inter-nœuds, sondes
  startup/liveness `/health/live` et readiness `/health/ready`, `securityContext` non root
  (UID 10001), rootfs en lecture seule, `initContainer` qui alimente le cache du modèle sur le PVC
  partagé (le PVC doit utiliser une `StorageClass` `ReadWriteMany`), ressources demandées/limitées ;
- `worker-deployment.yaml` : worker `arq` séparé (même image, commande dédiée) ;
- `service.yaml` / `ingress.yaml` : Service `ClusterIP` sans affinité de session (API sans état),
  Ingress TLS `guichet-ia.example.invalid` avec en-têtes `X-Content-Type-Options`,
  `X-Frame-Options`, `Referrer-Policy` et HSTS ;
- `configmap.yaml` / `secret.example.yaml` : configuration 12-factor non sensible et exemple de
  secrets (placeholders `REPLACE_ME`, `LLM_API_KEY` vide → mode demo) — le Secret n'est pas inclus
  dans `kustomization.yaml` ;
- `hpa.yaml` : autoscaling 2–10 pods sur CPU 70 % et mémoire 80 %, avec fenêtres de stabilisation ;
- `migrate-job.yaml` : Job unique `alembic upgrade head` + seed + ingestion (à exécuter avant la
  mise en service ; le seed de démonstration est à retirer pour un déploiement réel).

### Tenue en charge et Helm

```bash
make loadtest-50    # Locust 50 utilisateurs, 45 s, 2 API + worker, base éphémère
make loadtest-200   # Locust 200 utilisateurs, 45 s, base éphémère
# ou directement :
.venv/bin/python loadtests/run_load.py --label final-50 --users 50 --duration 45 --spawn-rate 10
.venv/bin/python loadtests/run_load.py --label final-200 --users 200 --duration 45 --spawn-rate 20
```

Résultats mesurés (machine partagée, mode démo à 180 ms/appel LLM, détail et limites dans
[`docs/ECHELLE.md`](docs/ECHELLE.md)) : 50 utilisateurs → **0 échec, 23,1 req/s, p95 3,4 s** ;
200 utilisateurs → **0 échec, 27,9 req/s, p95 13 s, RSS total max 2,86 Go**. Les fichiers JSON
sont dans `loadtests/results/`.

```bash
# Créer le Secret (jamais dans le chart) : DATABASE_URL, REDIS_URL, AUTH_JWT_SECRET, clés LLM
helm upgrade --install guichet-ia deploy/helm/guichet-ia -n guichet-ia --create-namespace
# Production :
helm upgrade --install guichet-ia deploy/helm/guichet-ia -f deploy/helm/guichet-ia/values-prod.yaml
```

Le chart fournit Deployment API/worker, Service `ClusterIP` sans affinité, Ingress TLS, HPA
`autoscaling/v2`, PDB, ConfigMap 12-factor, PVC modèle `ReadWriteMany` et Job de
migration/ingestion en hook Helm (seed désactivé en prod). Il n'a pas pu être rendu par le binaire
`helm` dans cet environnement (binaire absent) ; `tests/test_helm.py` vérifie statiquement les
valeurs dev/prod et les contrats des templates.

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

# Question sourcée (RAG hybride + citations + refus hors corpus)
curl -s -X POST http://localhost:8000/ask \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"question":"Un client a gagné 1 520 € brut pour 20 € de mise, quand reçoit-il son argent ?"}'

# Conversation avec le graphe d'agents (routage, outils, RAG, HITL)
curl -s -X POST http://localhost:8000/chat \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"message":"Le client C-000105 a présenté un ticket de 50 € non-partant. Peut-on rembourser ?","ticket_id":"T-2026-0046"}'

# Supervision : lister les demandes en attente puis approuver/refuser
curl -s "http://localhost:8000/approvals?status=pending" -H "Authorization: Bearer <token_superviseur>"
curl -s -X POST http://localhost:8000/approvals/<approval_id>/decision \
  -H "Authorization: Bearer <token_superviseur>" -H "Content-Type: application/json" \
  -d '{"decision":"approved","reason":"Pièce vérifiée"}'

# Journal d'audit d'une demande (scopes superviseur ou admin uniquement)
curl -s "http://localhost:8000/audit?trace_id=<trace_id>&limit=100" \
  -H "Authorization: Bearer <token_superviseur>"
```

Le scénario de démonstration complet (question réglementaire, KYC, auto-exclusion, remboursement
approuvé, refus IBAN tiers/injection, audit) est décrit dans `PLAN.md` § 7 ; les tests
`tests/test_agents.py` couvrent ces chemins de bout en bout en mode demo.

## Endpoints du socle et du RAG

| Méthode | Route | Rôle |
|---|---|---|
| `GET` | `/health`, `/health/live` | Vivacité du processus, sans dépendance externe ; expose `llm_mode` |
| `GET` | `/health/ready` | `SELECT 1` + `PING` Redis + révision Alembic attendue ; `503` si dégradé |
| `GET` | `/metrics` | Métriques Prometheus (HTTP, décisions de rate limiting, RAG, cache, LLM, process) |
| `POST` | `/auth/token` | OAuth2 mot de passe → JWT d'accès signé (15 min par défaut) + scopes |
| `GET` | `/auth/me` | Employé authentifié et scopes recalculés depuis son rôle |
| `POST` | `/ask` | Question → réponse ancrée sur le corpus, citations `[doc § section]`, sources, refus propre |
| `POST` | `/chat` | Conversation → routage, agent spécialisé, outils, RAG, statut `completed` / `waiting_approval` / `clarification` / `refused` / `escalated` ; retourne `run_id`, citations, sources, actions et `approval` éventuelle |
| `GET` | `/approvals` | Demandes d'approbation (filtre `status`, pagination bornée) — scope `superviseur` |
| `GET` | `/approvals/{approval_id}` | Détail d'une demande d'approbation — scope `superviseur` |
| `POST` | `/approvals/{approval_id}/decision` | `approved` / `rejected` + motif ; reprend le graphe et retourne le résultat ; scope `superviseur`, approbateur ≠ demandeur |
| `GET` | `/audit` | Journal d'audit expurgé, paginé et filtrable (`trace_id`, `actor`, `action`, `subject_type`, `subject_id`, `since`, `until`) — scopes `superviseur` ou `admin` |
| `GET` | `/docs`, `/openapi.json` | Swagger / contrat OpenAPI |
| `GET` | `/ui/login`, `POST /ui/login`, `POST /ui/logout` | Connexion/déconnexion de la console (cookie JWT `HttpOnly` + CSRF double-submit) |
| `GET` | `/ui/` | Tableau de bord (période `days`, défaut 30) — authentifié |
| `GET` | `/ui/chat`, `POST /ui/chat` | Guichet de demandes ; le POST JSON exige l'en-tête `X-CSRF-Token` et applique le limiteur Redis — authentifié |
| `GET` | `/ui/approvals`, `POST /ui/approvals/{id}/decision` | File des approbations et décision (approuver/refuser + motif) — scope `superviseur` |
| `GET` | `/ui/trace/{run_id}` | Trace d'une demande et de ses étapes auditées — demandeur, superviseur ou admin |
| `GET` | `/ui/documents/{document_id}` | Document actif du corpus avec ancres de sections (citations cliquables) — authentifié |

`/ask` accepte `{"question": "..."}` (3 à 1 000 caractères), exige un jeton employé et renvoie
`answer`, `citations`, `sources` (document, titre, section, extrait, scores vecteur/lexical/RRF),
`refused`, `llm_mode` et `cached`. Hors corpus, la réponse est un refus explicite avec
`refused=true`, `citations=[]` et `sources=[]` : aucune invention.

Le jeton JWT porte `sub`, `role`, `agency_id`, `scopes`, `iss`, `aud`, `iat`, `exp`, `jti`. À chaque
requête protégée, l'employé est relu en base et les scopes effectifs sont l'intersection du jeton
et des scopes actuels de son rôle : une révocation ou un changement de rôle s'applique immédiatement.

## Architecture

```text
app/
  api/          main.py (factory FastAPI + lifespan), middleware ASGI, deps,
                routes health/auth/ask/chat/approvals/audit
  core/         config.py, security.py, logging.py, telemetry.py, metrics.py, redis.py,
                rate_limit.py, tokens.py (comptage de jetons)
  db/           base.py, models.py, session.py, seed.py, migrations/ (Alembic)
  rag/          chunking.py, embeddings.py, retrieval.py, generator.py, cache.py, service.py,
                ingest.py, jobs.py, schemas.py (RAG hybride + génération ancrée)
  audit/        service.py (journal chaîné en ajout seul shardé 4 096 chaînes, lecture paginée)
  guardrails/   redaction.py (PII, secrets, tokens), input.py (masquage, manipulation,
                jeu problématique), output.py (ancrage, PII, conseils de pari, aide)
  worker.py     worker arq séparé (ingestion / réindexation)
  eval.py       évaluation RAG hors ligne
  agents/       state.py, heuristics.py, llm.py, tools.py, approvals.py, checkpoint.py,
                persistence.py, graph.py, service.py, schemas.py (graphe LangGraph, outils
                Pydantic, HITL, checkpointer parallèle, persistance paresseuse)
  web/          routes.py (console Jinja2/JS), deps.py (cookie session, CSRF), dashboard.py
                (agrégats), trace.py (étapes/durées), documents.py (Markdown sûr + ancres),
                labels.py, templates/ et static/ (CSS/JS sans build)
  tools/        (espace réservé ; les outils métier vivent dans app/agents/tools.py)
corpus/         17 documents Markdown fictifs (règlements, procédures, FAQ…)
seed/           agences, employés, clients, tickets, paiements, eval_questions.json (50 questions)
evals/          cases.json (47 cas : routage, document, refus, injection), run_eval.py, RESULTATS.md
deploy/k8s/     namespace, PVC, configmap, secret.example, deployments API/worker, service,
                ingress, HPA, Job de migration/seed/ingestion, kustomization
deploy/helm/    chart guichet-ia : Chart.yaml, values.yaml (dev), values-prod.yaml, templates/
loadtests/      locustfile.py, run_load.py, results/ (baseline-50, final-50, final-200)
tests/          pytest (base PostgreSQL de test dédiée, Redis, réseau externe bloqué)
docs/           DECISIONS.md (ADR), ECHELLE.md (charge, capacité, plan, coûts), captures/, PLAN.md
Dockerfile, docker-compose.yml, .dockerignore, .github/workflows/ci.yml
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
- **Audit** : `audit_events` partitionnée par mois, 4 096 chaînes hashées par `sha256(trace_id)`
  avec têtes dans `audit_chain_heads`, append atomique par fonction PL/pgSQL `audit_append` (SHA-256
  natif PostgreSQL, un aller-retour SQL), collecte par requête et écriture en un lot avant le
  commit ; trigger interdisant `UPDATE`/`DELETE`, index trace/acteur/BRIN/chaîne.
- **Corpus et RAG** : chaque document est versionné (`documents (id, version)`), une seule version
  active par document (index unique partiel), empreinte SHA-256 contrôlée à l'ingestion. Le
  découpage est déterministe par titres (le titre parent est conservé pour les sous-sections), avec
  chevauchement de 200 caractères pour les sections de plus de 1 200 caractères. Les embeddings
  locaux sont calculés hors transaction SQL puis écrits avec les chunks. La recherche garde un
  chunk si sa similarité cosinus dépasse le plancher configuré **et** soit couvert par assez de
  lexèmes français de la question, soit dépasse un seuil sémantique fort ; le classement final est
  un RRF des rangs vecteur et plein texte. Les réponses demo sont extractives ; en live, toute
  citation hors passages fait échouer la génération (`503`, fail-closed, aucune invention). Le cache
  Redis est une optimisation sans vérité propre.
- **Migrations** : `alembic upgrade head` ; index HNSW et GIN créés en `CREATE INDEX CONCURRENTLY`
  dans un bloc `autocommit_block`, migration testée en upgrade → downgrade → upgrade. La migration
  `0002_agents` ajoute `agent_runs`, `tool_calls`, les colonnes HITL de `approval_requests`
  (`run_id`, hash d'idempotence, double validation, premier approbateur) et les tables du
  checkpointer LangGraph ; `0003_guardrails_trace` ajoute `input_tokens`/`output_tokens` à
  `agent_runs` (colonnes avec valeur par défaut, ajout sans réécriture de table) ; la migration
  `0004_console_indexes` crée en `CONCURRENTLY` les index du tableau de bord et de la file
  d'approbations (`agent_runs(created_at)`, `agent_runs(employee_id, created_at)`,
  `approval_requests(status, created_at)`) ; `0005` ajoute chaînes d'audit, têtes, index
  paiements/clients ; `0006`/`0008` étendent les chaînes à 256 puis 4 096 ; `0007` crée la fonction
  `audit_append` ; les migrations sont testées en upgrade → downgrade → upgrade jusqu'à `0008`.
- **Agents et HITL** : le graphe ne détient aucune connexion SQL pendant un appel LLM ; les
  événements d'audit sont tamponnés par requête et écrits avec le résultat final en une
  transaction (conversation/run créés paresseusement, `ensure_run_started` avant un outil ou une
  approbation) ; checkpointer PostgreSQL parallélisé (12 savers) et persistant uniquement les runs
  interrompus pour validation humaine (`durability="exit"`). Les actions sensibles sont proposées,
  jamais exécutées avant validation ; la décision est liée au hash des arguments, expire après
  24 h et la reprise du graphe est idempotente (clé unique + verrou Redis). Logs et audit expurgés.
- **Évaluation** : deux harnais complémentaires sans réseau, exécutables en CI. `app/eval.py`
  mesure la recherche section par section sur 50 questions (Hit@3, MRR, refus) ; `evals/run_eval.py`
  mesure en mode demo le routage (catégorie + confiance), le rappel documentaire dans le top 5, le
  refus hors périmètre et le blocage d'injections exécutées dans le graphe réel, avec un rapport
  Markdown versionné (`evals/RESULTATS.md`) et des cibles explicites (code de sortie non nul si une
  cible échoue). Le script refuse de tourner si `LLM_API_KEY` est défini pour ne pas mélanger
  résultats demo et live.
- **DevOps** : image Docker multi-étapes non root et sans secret (`--timeout-keep-alive 65`) ;
  Compose orchestre l'ordre migration → seed → ingestion → API/worker ; Kubernetes fournit des
  sondes, un rollout sans coupure, des contextes restreints, un HPA et un Ingress TLS ; chart Helm
  dev/prod dans `deploy/helm/guichet-ia/` ; la CI GitHub Actions reproduit ruff/mypy/pytest avec
  PostgreSQL pgvector + Redis, télécharge/cache le modèle local, exécute l'évaluation demo et
  construit l'image (sans push ni déploiement).

## Tests et qualité

```bash
make test        # pytest : base dédiée guichet_ia_test, Redis, 98 tests verts (+1 E2E ignoré)
make e2e         # Playwright (RUN_E2E=1) : connexion, question sourcée, approbation, captures
make lint        # ruff check app tests evals loadtests && mypy app tests evals (strict)
make loadtest-50 # Locust 50 utilisateurs, 45 s, 2 API + worker + base éphémère
make loadtest-200 # Locust 200 utilisateurs, 45 s, 2 API + worker + base éphémère
make eval        # 50 questions RAG : Hit@3 1.00, MRR 0.86, refus hors corpus 1.00
make eval-cases  # 47 cas evals/ (mode demo) : routage 100 %, rappel@5 100 %, refus 100 %,
                 # injections bloquées 100 % -> evals/RESULTATS.md
```

Le test E2E démarre l'API sur une base PostgreSQL de test dédiée et le Redis isolé, puis pilote
Chromium en mode headless avec Playwright. Sur une machine vierge : `.venv/bin/playwright install chromium` (ou `PLAYWRIGHT_CHROMIUM_EXECUTABLE=/chemin/vers/chrome`). Il écrit les captures dans
`docs/captures/` (1440 px et 390 px) et n'est pas exécuté par `make test` sans `RUN_E2E=1`.

Les tests :

- créent une base PostgreSQL dédiée et la suppriment en fin de session (sauf `TEST_DATABASE_URL`
  fourni par une CI) et bloquent **toute socket sortante** hors loopback (aucun appel LLM réel) ;
- couvrent config, Argon2/JWT/scopes, rédaction PII, rate limiting Redis, audit chaîné et
  append-only, seed/corpus idempotents, santé/readiness/metrics, flux OAuth2 et `429` par
  utilisateur, cycle complet des migrations Alembic ;
- couvrent le RAG : découpage avec chevauchement, ingestion idempotente avec embeddings 384 et
  `tsv`, job `arq` idempotent, **15 questions du corpus retrouvant la bonne section dans le top 3**,
  refus de 6 questions hors corpus (avant génération, sans invention), `/ask` authentifié, réponses
  citées et mises en cache Redis, archivage d'une ancienne version de document sans la servir, et
  rejet d'une citation inventée en mode live (sans réseau) ;
- couvrent les agents (`tests/test_agents.py`) : routeur et seuil de clarification, FAQ sourcée
  et persistance de conversation, validation Pydantic des outils, refus sans scope et hors agence,
  isolation 4 yeux, cycle complet proposition → approbation → reprise → exécution unique → rejeu
  idempotent, rejet sans effet, auto-exclusion immédiate et levée refusée, injection de prompt +
  IBAN tiers refusés et audités, déblocage de compte après validation, expiration, arguments
  altérés et double validation. Les tests utilisent une base dédiée et une base Redis isolée
  (DB 15) et bloquent toutes les sockets sortantes ;
- couvrent les garde-fous et la traçabilité (`tests/test_guardrails.py`,
  `tests/test_traceability.py`) : masquage e-mail/téléphone/carte/pièce d'identité/IBAN avant
  prompt, 10 tentatives d'injection de prompt distinctes (dont révélation du prompt) détectées,
  refus hors sujet audité, ancrage des citations et rejet des promesses/conseils de pari,
  suppression des PII de sortie avec conservation des contacts officiels fictifs, ajout du message
  d'aide + auto-exclusion sur signaux de jeu problématique (y compris en flux réel demo),
  événements `guardrail.input`, `agent.routed`, `retrieval.search`, `tool.*`, `approval.requested`,
  `guardrail.output` (dont phase `pre_approval`), `agent.response` avec durées/jetons, et
  contrôle d'accès `401`/`403`/`200` de `GET /audit` (agent refusé, superviseur et admin
  autorisés, filtres et pagination bornée) ;
- couvrent la console web (`tests/test_web_ui.py`) : rendu Markdown échappé et ancres, redirection
  anonyme, connexion/déconnexion par cookie `HttpOnly`, audit des échecs, CSRF refusé puis accepté,
  bannière « Mode démo », chat avec sources et badge d'agent, page de trace avec durées, document
  cliquable, tableau de bord, file d'approbations réservée au superviseur, approbation puis rejeu
  idempotent sans seconde exécution, `console_enabled=false` ; le parcours navigateur complet et
  les captures sont couverts par `tests/e2e/test_ui_playwright.py` ;
- couvrent le chart Helm (`tests/test_helm.py`) et le jeu d'évaluation / les livrables DevOps
  (`tests/test_eval_cases.py`, `tests/test_devops.py`) : au moins 40 cas, IDs uniques, couverture routage/document/refus/
  injection, existence des documents du corpus, calcul des métriques et rendu Markdown, Dockerfile
  multi-étapes non root sans `.env`, chaîne de démarrage Compose, manifests Kubernetes (sondes,
  sécurité, HPA, Service, Ingress, Job, absence de secrets dans la ConfigMap), workflow CI
  (services PostgreSQL/Redis, ruff, mypy, pytest, cache du modèle, build d'image sans push).

## Limites connues de ce jalon

- **Mode live non validé faute de clé** : le client `langchain-openai` et la vérification des
  citations sont testés avec un faux appel injecté, sans réseau ; aucun appel à un vrai fournisseur
  n'a été effectué. Le routeur et les outils en mode live utilisent `ChatOpenAI` avec timeout,
  sortie structurée / `bind_tools` et fail-closed, mais la résilience complète prévue par l'ADR-006
  (retries exponentiels avec jitter, disjoncteur partagé Redis, fournisseur de secours, quotas
  journaliers) reste à livrer au jalon LLM/observabilité. En mode demo, aucune socket sortante
  n'est ouverte.
- **Agents et approbations** : le jeu de démonstration seedé contient `agent_support` et
  `superviseur_support` ; la double validation > 1 500 € prévue par les règles (deux approbateurs
  distincts, premier `superviseur_support`, second `conformite`) est contrôlée côté service et
  testée, mais aucun compte `conformite` n'est encore seedé pour un parcours HTTP complet > 1 500 €.
  Les exécutions approuvées déclenchent un appel d'outil supplémentaire hors budget de boucle de
  l'agent (le budget de 4 appels borne les décisions autonomes de l'agent ; l'exécution validée est
  déterministe et idempotente).
- **Cache RAG** : TTL de 300 secondes ; l'ingestion d'un corpus modifié invalide les clés
  `guichet:rag:answer:*` (meilleur effort, une panne Redis est loggée). Le cache est best-effort :
  une erreur Redis est loggée et traitée comme un miss (mais le limiteur de débit reste fail-closed
  et peut renvoyer `503`).
- **Recherche hybride** : la pertinence combine plancher sémantique, couverture lexicale et
  seuils ; le jeu doré de 50 questions passe à 100 % Hit@3, mais un corpus différent demande de
  recalibrer `RETRIEVAL_*` (valeurs par défaut dans `.env.example`).
- **Cache du modèle d'embeddings** : `.cache/fastembed` (241 Mo) est ignoré par git ; le workflow CI
  le met en cache par clé et le télécharge seulement si le cache est vide ; Compose utilise un volume
  nommé partagé ; Kubernetes utilise un PVC `ReadWriteMany` alimenté par un `initContainer` (ou à
  pré-remplir dans votre stockage). Les tests forcent `EMBEDDING_LOCAL_FILES_ONLY=true` et bloquent
  toute socket sortante.
- **Jeton de rafraîchissement** : le socle délivre uniquement le JWT d'accès OAuth2 ; le jeton
  opaque de rafraîchissement prévu par l'ADR-001 reste à livrer avec la session complète. La
  console web stocke ce JWT d'accès dans un cookie `HttpOnly` `SameSite=Lax` de même durée (15 min
  par défaut) : au-delà, l'utilisateur est redirigé vers la connexion ; aucune session serveur
  n'est créée.
- **Tableau de bord** : les agrégats sont calculés à la demande sur PostgreSQL (fenêtre choisie) ;
  les index de la migration `0004_console_indexes` couvrent les tris et la file d'approbations.
  À très grande échelle, la requête « refus des garde-fous » sur `audit_events` gagnerait un index
  dédié par partition ou une vue matérialisée alimentée par le worker ; ce point n'est pas
  nécessaire au volume de démonstration.
- **Sécurité de la console** : la session repose sur un cookie `HttpOnly` et la protection CSRF
  sur un double-submit (`guichet_csrf` lisible par le JS de la même origine + en-tête
  `X-CSRF-Token` ou champ caché). Un déploiement TLS doit positionner `AUTH_COOKIE_SECURE=true`
  (déjà `true` dans la ConfigMap Kubernetes). L'Ingress d'exemple pose `X-Content-Type-Options`,
  `X-Frame-Options`, `Referrer-Policy` et HSTS via l'annotation nginx ; l'application ne pose pas
  elle-même ces en-têtes (à adapter si votre contrôleur d'Ingress ne supporte pas les snippets).
- **Docker non exécuté localement** : l'environnement de développement n'a pas Docker ; le
  `Dockerfile`, `docker-compose.yml`, les manifests Kubernetes et le workflow GitHub Actions sont
  validés statiquement (YAML parsés avec PyYAML et couverts par `tests/test_devops.py`), mais
  `docker compose up`, la construction réelle de l'image et un déploiement Kubernetes n'ont pas été
  exécutés ici. L'image référencée dans `deploy/k8s/` est un placeholder à construire/pousser vers
  votre registre ; le Secret d'exemple doit être remplacé ; le PVC du modèle exige une
  `StorageClass` `ReadWriteMany` ; l'export OTel suppose un collecteur accessible à l'endpoint
  configuré (désactiver `OTEL_ENABLED` sinon). Le workflow CI n'a pas pu être déclenché depuis cet
  environnement (aucun push n'est effectué).
- **Évaluation demo** : `evals/run_eval.py` est volontairement limité au mode demo (il refuse si
  `LLM_API_KEY` est défini) ; ses chiffres prouvent la plomberie déterministe, le routage, le
  rappel documentaire, les refus et le blocage d'injections sur le jeu de 47 cas, pas la qualité
  factuelle d'un LLM live. Les cas d'injection testent notamment la détection et l'absence
  d'écriture exécutée/fuite de prompt ; des formulations inédites peuvent échapper aux motifs
  (défense en profondeur : HITL, scopes, outils typés, audit).
- **Garde-fous fondés sur des règles déterministes** : la détection d'injection et de jeu
  problématique repose sur des motifs français/anglais normalisés, pas sur un classifieur ML ;
  elle peut manquer des formulations inédites. La défense est en profondeur (prompts système,
  outils typés, scopes, HITL, sortie vérifiée, audit), mais un faux négatif d'entrée n'accorde
  jamais d'action sensible hors approbation. Les contacts publics fictifs du corpus
  (`@paridemo.example`, `01 23 45 67 89`, `08 00 00 00 00`) sont volontairement préservés dans les
  réponses ; toute autre PII est masquée. En mode live, l'extraction des jetons réels depuis
  `usage_metadata`/`token_usage` est écrite mais non exercée contre un vrai fournisseur ; en mode
  demo, les jetons sont une estimation déterministe (~4 caractères par jeton) clairement adaptée
  à la traçabilité comparative.
- **Tenue en charge mesurée sur machine partagée** : les essais Locust ont tourné en mode démo
  (latence LLM simulée à 180 ms/appel) sur une machine subissant une charge externe élevée
  (load average 6–9) ; les chiffres de `docs/ECHELLE.md` sont des bornes basses et le baseline 50
  utilisateurs utilisait un seul compte seedé (artefact de ligne `employees.last_login_at`), alors
  que le harnais final crée un employé par utilisateur virtuel. Le débit plafonne à ~28 req/s avec
  2 instances (1 cœur/event loop chacune) ; la montée en charge passe par les réplicas (HPA) et
  PgBouncer. Les parcours d'écriture/approbation en masse ne sont pas inclus dans le profil Locust.
- **Helm non rendu/installé** : le binaire `helm` est absent de l'environnement ; le chart
  `deploy/helm/guichet-ia/` est validé statiquement par `tests/test_helm.py` (valeurs dev/prod,
  équilibre des templates, sondes, sécurité, hooks, absence de secrets), pas par `helm template`
  ni par un déploiement réel. Les images et le Secret restent à fournir.
- **Aucun push ni déploiement** : commit local uniquement avec l'auteur du dernier commit.
