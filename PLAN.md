# Plan — Guichet IA (PariDemo, opérateur fictif)

> Version 1.1 — 19 décembre 2026. Document de conception destiné à être lu par un recruteur technique.
> Debrief des choix d'architecture, alternatives et conséquences : `docs/DECISIONS.md`.
> PariDemo est un opérateur **fictif** de paris hippiques et sportifs. Toute ressemblance avec un
> opérateur réel, son nom, son logo ou ses couleurs serait fortuite. Les références réglementaires
> (ARJH, médiateur, obligations de déclaration) sont fictives et servent uniquement la démonstration.

## 1. Objectif et périmètre

**Guichet IA** est l'assistant interne des conseillers (service client et réseau d'agences) de
PariDemo. Un conseiller y dépose une question ou la demande d'un client. Le guichet :

1. classe la demande (catégorie, priorité, risque) et l'oriente vers le bon agent IA ;
2. répond en s'appuyant **uniquement** sur le corpus documentaire interne, avec des citations
   vérifiables (document + section) ;
3. interroge les outils métier en lecture (dossier client, paiements, limites, auto-exclusion) ;
4. propose ou exécute **uniquement** les actions autorisées par le rôle de l'utilisateur et par le
   profil de l'agent ;
5. place toute action sensible (mouvement d'argent, KYC, déblocage, clôture) en attente d'une
   **validation humaine** (principe des 4 yeux, approbateur ≠ demandeur) ;
6. trace chaque étape (routage, sources, appels d'outils, args/résultats expurgés, approbation,
   latence) dans un journal d'audit chaîné et consultable.

**Hors périmètre** : interface client finale, intégration à un vrai PSP, conseil juridique, casino
ou paris à crédit (PariDemo n'en propose pas), entraînement d'un LLM.

**Contrainte de démonstration** : sans clé `LLM_API_KEY`, l'application bascule automatiquement en
mode `demo` (faux LLM déterministe à base de règles et gabarits) ; tous les tests tournent dans ce
mode et n'appellent jamais de LLM réel. Avec une clé, `langchain-openai` appelle l'API compatible
OpenAI configurée par `LLM_BASE_URL` / `LLM_MODEL`.

## 2. Architecture

### 2.1 Vue d'ensemble

```mermaid
flowchart LR
  subgraph Clients["Postes internes"]
    U1["Conseiller service client"]
    U2["Conseiller / responsable agence"]
    U3["Superviseur, conformité, auditeur"]
  end

  subgraph App["Guichet IA (FastAPI, Python 3.12)"]
    API["API REST + console web interne"]
    AUTH["Auth & RBAC<br/>rôle humain"]
    GRAPH["Graphe LangGraph<br/>orchestration multi-agents"]
    POLICY["Moteur de politique<br/>garde-fous + approbations"]
    TOOLS["Registre d'outils typés<br/>Pydantic"]
    RAG["RAG hybride<br/>pgvector + plein texte FR"]
    AUDIT["Trace & audit<br/>hash chaîné"]
    FAKE["LLM factice déterministe<br/>(mode demo)"]
    WORKER["Worker arq (processus séparé)<br/>ingestion, réindexation,<br/>rétention audit, exports"]
    OBS["Observabilité<br/>logs JSON + trace_id,<br/>OpenTelemetry, Prometheus /metrics"]
  end

  subgraph Data["Données"]
    PG[("PostgreSQL 16<br/>+ pgvector<br/>source de vérité")]
    REDIS[("Redis 7<br/>cache, quotas, file arq,<br/>verrous, disjoncteur, SSE")]
    CORPUS[("corpus/ Markdown<br/>17 documents")]
    EMB["fastembed local<br/>multilingue 384 dims<br/>(.cache/ lecture seule en prod)"]
  end

  subgraph Ext["Externe optionnel"]
    LLM["API compatible OpenAI<br/>principal + secours (failover)<br/>LLM_BASE_URL / LLM_MODEL"]
  end

  U1 --> API
  U2 --> API
  U3 --> API
  API --> AUTH --> GRAPH
  GRAPH --> RAG
  GRAPH --> TOOLS
  GRAPH --> POLICY
  GRAPH -. "sans clé" .-> FAKE
  GRAPH -. "avec clé" .-> LLM
  TOOLS --> POLICY
  POLICY --> AUDIT
  GRAPH --> AUDIT
  CORPUS --> WORKER
  WORKER --> EMB
  WORKER --> PG
  WORKER --> REDIS
  WORKER --> OBS
  CORPUS --> RAG
  EMB --> RAG
  RAG --> PG
  TOOLS --> PG
  AUDIT --> PG
  API --> REDIS
  API --> OBS
  GRAPH --> OBS
  U3 -. "valide / refuse" .-> POLICY
```

### 2.2 Choix techniques

| Couche | Choix | Justification |
|---|---|---|
| API | Python 3.12, FastAPI, Pydantic v2, **sans état** | Typage de bout en bout, OpenAPI, validation stricte des entrées d'outils, montée en charge horizontale derrière un répartiteur |
| Persistance | PostgreSQL 16 + pgvector, **SQLAlchemy 2 asynchrone + asyncpg**, pool de connexions borné, Alembic | Source de vérité relationnelle + recherche vectorielle dans le même SGBD ; pas de session tenue pendant un appel LLM |
| Cache / coordination / file | Redis 7 : cache de retrieval, rate limiting et quotas atomiques (Lua), verrous et clés d'idempotence, état du disjoncteur, Pub/Sub SSE, **file de tâches arq** | Aucun état critique uniquement en mémoire d'instance ; travail long sorti du cycle HTTP |
| Travaux longs | **Worker arq séparé** (ingestion corpus, réindexation, vérification/archivage/rétention de l'audit, exports) | Le redémarrage d'une API n'interrompt pas une ingestion ; scaling indépendant ; jobs idempotents |
| Orchestration | LangGraph + LangChain (`langchain-openai`), checkpoints PostgreSQL | Graphe explicite avec états typés, interruptions humaines et reprise après redémarrage |
| Embeddings | `fastembed` local, modèle multilingue `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384 dimensions), téléchargé dans `.cache/` du projet | Français correct, pas de dépendance réseau à l'exécution, pas de coût ; modèle pré-téléchargé dans l'image ou monté en lecture seule |
| Recherche | Hybride : cosinus pgvector (HNSW) + `tsvector` français (GIN), fusion RRF, seuil de pertinence | Meilleur rappel que le vectoriel seul sur les chiffres et références ; filtrage par version active |
| Résilience LLM | Délai maximal (timeout), nouvelles tentatives avec attente exponentielle et jitter, **disjoncteur partagé Redis**, **fournisseur de secours**, budget de tokens, mode demo déterministe sans clé | Panne lente ou fournisseur indisponible ne bloque pas l'API ; **fail-closed** : aucune action en cas de doute |
| Interface de démo | Console web interne légère servie par FastAPI (HTML/JS sans build) + Swagger | Un seul processus front, zéro chaîne Node, lisible en démo |
| Sécurité / actions | RBAC humain ∩ profil agent ∩ profil outil, schémas Pydantic fermés, approbations 4 yeux, **clés d'idempotence** sur les actions d'outils | Pas de double paiement, pas d'action sensible exécutée par le LLM seul |
| Config | **12-factor** via variables d'environnement et `pydantic-settings` ; `.env.dev` chargé uniquement en dev (jamais affiché, jamais loggé, jamais commité), `.env.example` factice, secrets hors image | Images identiques entre environnements, secrets fournis par la plateforme |
| Observabilité | Logs **JSON structurés** avec `trace_id`, traces **OpenTelemetry** (OTLP), métriques **Prometheus** sur `/metrics`, sondes `/health/live` et `/health/ready` | Diagnostic et exploitation en production à plusieurs instances |
| Qualité | pytest, ruff, mypy strict, couverture ciblée ; tests sans LLM réel (sockets sortantes bloquées) | CI reproductible |
| Conteneurs | Docker multi-étapes non-root, utilisateur dédié, système de fichiers lecture seule, `.dockerignore` strict, docker compose (api, worker, postgres/pgvector, redis, migration) | Reproductibilité, pas de secret ni de `.env` dans l'image |
| CI/CD | GitHub Actions : lint, types, tests, build image, scan de secrets et de vulnérabilités, validation des manifests | Preuve DevOps |
| Kubernetes | manifests : Namespace, ConfigMap, Secret (référence externe), Deployments API et worker, Service, Ingress, HPA, PDB, NetworkPolicy, Job de migration, probes, ServiceMonitor | Déploiement réaliste et exploitable à grande échelle |

Les décisions ci-dessus sont détaillées une par une (contexte, alternatives écartées, conséquences)
dans **`docs/DECISIONS.md`**.

### 2.2.1 Exigences de production à grande échelle

**API sans état et montée en charge horizontale**

- Plusieurs instances FastAPI identiques tournent derrière un répartiteur (Ingress/Service) : aucune
  session utilisateur, aucun compteur de rate limit, aucune clé d'idempotence, aucun état LangGraph
  ni aucune file de tâches n'est stocké dans la mémoire locale d'une instance.
- L'authentification repose sur un jeton d'accès signé de courte durée (`AUTH_ACCESS_TOKEN_TTL_SECONDS`,
  15 min) et un jeton de renouvellement opaque dont l'empreinte est stockée côté serveur ; les
  permissions sont **recalculées côté serveur** à partir du rôle et de l'agence, jamais déduites
  d'une simple revendication du client.
- Les checkpoints du graphe sont persistés dans PostgreSQL ; une demande peut être reprise par
  n'importe quelle instance après redémarrage ou répartition.
- Les notifications d'approbation en temps réel (SSE) sont diffusées via Redis Pub/Sub : un
  approbateur connecté à une instance reçoit l'événement émis par une autre instance. Un
  rechargement ou une reconnexion relit l'état en base.
- Le modèle d'embeddings local est chargé depuis `.cache/` en lecture seule (pré-téléchargé dans
  l'image au build ou monté depuis un volume partagé), jamais téléchargé à la volée par chaque
  instance en production.
- L'arrêt est propre : l'instance cesse d'accepter de nouvelles requêtes, termine les requêtes en
  cours dans un délai borné et retire sa readiness avant l'arrêt.

**Base de données asynchrone et pool**

- SQLAlchemy 2 en mode asynchrone avec le pilote `asyncpg`, pool configurable
  (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT_SECONDS`, `DB_POOL_RECYCLE_SECONDS`,
  `DB_POOL_PRE_PING`). Compatible avec un pooler externe (PgBouncer en mode transaction) car
  aucune session ne conserve d'état de session applicatif entre deux requêtes.
- Les transactions sont courtes. Une connexion n'est **jamais** détenue pendant un appel LLM ou un
  appel HTTP externe : les bindings sont libérés avant l'attente réseau puis une nouvelle
  transaction courte écrit le résultat. Les timeouts `statement_timeout` et `lock_timeout` sont
  positionnés par défaut.
- Les requêtes de liste sont paginées par curseur ou `LIMIT/OFFSET` borné et les index du § 3.2
  couvrent les filtres réels (client, agence, statut, date, `trace_id`).

**File de tâches Redis et worker arq séparé**

- Les traitements longs (ingestion initiale et incrémentale du corpus, réindexation complète après
  changement de modèle d'embeddings, vérification/archivage/purge des partitions d'audit, exports
  du jeu d'évaluation) sont des jobs `arq` exécutés par un déploiement **worker** distinct, scalable
  indépendamment de l'API.
- Chaque job est idempotent et protégé par une clé (par exemple `sha256(document + version + modèle)`)
  : un rejeu après crash ne crée pas de doublons. L'ingestion écrit d'abord la nouvelle version et
  ses chunks dans une transaction, puis bascule atomiquement le pointeur de version active ; la
  recherche continue de servir l'ancienne version pendant l'indexation.
- Les jobs ont un timeout, des nouvelles tentatives avec attente croissante et un compteur d'échecs
  exposé en métrique. Les jobs échoués de façon permanente sont visibles et rejouables depuis la
  console d'administration sans accès SQL manuel. La migration de schéma reste un job séparé
  (Alembic), pas un effet de bord du démarrage de l'API.

**Appels LLM : délai maximal, tentatives, disjoncteur, secours**

- Chaque appel utilise un client HTTP asynchrone avec des timeouts explicites (connexion et lecture,
  `LLM_TIMEOUT_SECONDS`) et une échéance globale de requête pour éviter qu'une demande ne s'accumule
  derrière plusieurs tentatives lentes.
- Les erreurs transitoires (timeout, connexion, 429, 5xx) déclenchent au plus `LLM_MAX_RETRIES`
  nouvelles tentatives avec attente exponentielle plafonnée et **jitter** ; les erreurs 4xx de
  validation ne sont pas réessayées. Les appels sont annulés si l'échéance est dépassée.
- Un **disjoncteur** est partagé entre instances via Redis : au-delà de
  `LLM_CIRCUIT_FAILURE_THRESHOLD` échecs consécutifs dans une fenêtre, il passe en `open` pendant
  `LLM_CIRCUIT_RECOVERY_SECONDS`, puis en `half-open` avec un nombre limité d'appels de sonde. Les
  métriques exposent son état (`closed`, `open`, `half-open`).
- Un **fournisseur de secours** compatible OpenAI (`LLM_FALLBACK_*`, optionnel) est utilisé lorsque
  le fournisseur principal est indisponible ou que le disjoncteur est ouvert. S'il échoue aussi,
  l'agent applique **fail-closed** : il n'invoque aucun outil d'écriture, renvoie une réponse
  « je ne peux pas conclure » et escalade à un humain avec la trace de la panne.
- Sans `LLM_API_KEY`, aucun appel réseau n'est effectué : le faux LLM déterministe (règles +
  gabarits) prend le relais et l'application indique `llm_mode=demo`. Les tests interdisent toute
  socket sortante.
- Les quotas sont stockés dans Redis : nombre d'appels et de tokens par employé, par agence et par
  jour (`LLM_REQUESTS_PER_DAY_*`), avec refus explicite `429` et métrique dédiée avant tout appel.

**Idempotence des actions et des requêtes d'écriture**

- Toute action d'outil mutante (création de réclamation, auto-exclusion, paiement, remboursement,
  approbation, exécution) reçoit une clé d'idempotence. Pour une action proposée par l'agent, la clé
  est dérivée de façon déterministe de `(run_id, action, hash des arguments canoniques)` ; pour un
  appel HTTP d'action depuis la console, l'en-tête `Idempotency-Key` est obligatoire et lié à
  l'employé.
- Le chemin rapide utilise `SET NX EX` dans Redis ; la **source de vérité** reste la contrainte
  unique `TOOL_CALL.idempotency_key` (et la table des approbations) en PostgreSQL. Une clé déjà
  connue avec les mêmes arguments renvoie le résultat initial (réponse rejouée, aucun second
  effet) ; une clé réutilisée avec des arguments différents renvoie `409 Conflict` sans exécution.
- Une approbation est liée au hash des arguments ; toute modification entre proposition et
  exécution l'invalide. Un double clic, un rejeu de requête réseau ou une reprise de graphe ne peut
  donc jamais produire deux remboursements.

**Limite de débit et quotas dans Redis**

- Limiteur atomique (script Lua) par employé, par agence, par IP et par route : fenêtre glissante
  et burst (`RATE_LIMIT_*`), avec en-têtes `RateLimit-*` et `429` + `Retry-After`. Le coût est plus
  élevé pour les routes coûteuses (création de demande, appels LLM, upload d'ingestion).
- Les quotas métier (appels LLM/jour, nombre d'ingestions simultanées) sont distincts du débit par
  seconde et persistent dans Redis avec une échéance explicite. En cas d'indisponibilité de Redis,
  les écritures et les appels LLM sont refusés (`fail-closed`) et `/health/ready` passe en échec
  plutôt que de perdre la protection ; les lectures pures peuvent rester servies si la base est
  saine, selon la politique documentée dans `docs/DECISIONS.md`.

**Logs JSON, traçage OpenTelemetry et métriques Prometheus**

- Tous les processus (API, worker, migration) émettent des logs **JSON sur stdout** contenant au
  minimum : horodatage UTC, niveau, service, environnement, version, `trace_id`, `span_id`,
  `request_id`, route ou job, latence, statut, identifiant employé pseudonymisé. Un processeur de
  rédaction supprime secrets, jetons, mots de passe, IBAN complets, cartes, images et PII avant
  écriture ; les prompts et résultats d'outils sont stockés sous forme expurgée uniquement.
- Le contexte de trace W3C (`traceparent`) est propagé de l'API vers la base, Redis, les jobs arq
  et les appels LLM. OpenTelemetry exporte les spans (requête HTTP, requête SQL, appel Redis,
  étape de graphe, retrieval, outil, appel LLM, job) vers un collecteur OTLP configurable
  (`OTEL_EXPORTER_OTLP_ENDPOINT`) ; le `trace_id` du log est corrélé à la trace et au journal
  d'audit.
- Les métriques Prometheus sont exposées sur `/metrics` (endpoint interne protégé par
  NetworkPolicy en Kubernetes, non publié sur l'Ingress) : latence et codes HTTP, taille du pool
  SQL, durée du retrieval, appels LLM (tokens, latence, état du disjoncteur, bascule secours),
  appels d'outils (succès, refus, idempotence), approbations en attente et âge de la plus ancienne,
  jobs `arq` (durée, échecs, profondeur de file), erreurs d'audit.

**Sondes de santé**

- `GET /health/live` : vérifie uniquement que le processus HTTP répond ; aucune dépendance
  externe, utilisé par la liveness probe Kubernetes.
- `GET /health/ready` : vérifie la base (`SELECT 1`), Redis (`PING`), la version de schéma Alembic
  attendue et signale l'état des composants sans exposer de secret ni de détail interne sensible.
  Retourne `503` si un composant critique est indisponible ; utilisé par la readiness probe et
  retiré du Service avant l'arrêt propre. Le LLM n'est pas une dépendance bloquante du démarrage
  (mode demo ou escalade fail-closed).

**Migrations Alembic sans coupure**

- Migrations **expand/contract** compatibles avec deux versions applicatives pendant le déploiement
  (N et N-1) : on ajoute d'abord colonnes/index nullables ou avec valeur par défaut, on déploie le
  code qui les utilise, puis on supprime les anciennes structures dans une release ultérieure.
- En production, les index sont créés avec `CREATE INDEX CONCURRENTLY` (bloc `autocommit_block`
  Alembic, hors transaction) ; les contraintes lourdes sont ajoutées `NOT VALID` puis validées
  séparément. Les migrations définissent `lock_timeout` et `statement_timeout` courts pour éviter
  de bloquer les écritures ; aucune rewrite de table complète dans une migration interactive.
- Les migrations sont exécutées par un **Job Kubernetes** (ou un service compose dédié) avant la
  mise à jour des Deployments, avec sauvegarde vérifiée et procédure de rollback documentée. Les
  migrations de données volumineuses sont faites par lots dans un job `arq` repris sur incident.

**Rétention de l'audit, secrets et 12-factor**

- Le journal d'audit est partitionné par mois, en ajout seul, chaîné par hash ; la rétention est de
  **5 ans** (alignée sur le document 14, `AUDIT_RETENTION_DAYS=1826` minimum) et la purge est
  réalisée par le worker après archivage et vérification, avec un événement d'audit de purge. Le
  détail est au § 3.3.
- Les secrets ne sont jamais dans le code, le dépôt git, les logs ou l'image Docker : `.env*` est
  ignoré par git (sauf `.env.example` factice), `.dockerignore` exclut `.env*` et `.cache/`, le
  conteneur tourne avec un utilisateur non-root, un système de fichiers en lecture seule et sans
  capacités Linux, et Kubernetes référence des Secrets gérés par la plateforme (External Secrets /
  CSI). La configuration est lue uniquement depuis l'environnement (12-factor).
- `.env.dev` fourni localement est chargé par la configuration de développement uniquement ; son
  contenu n'est jamais affiché, journalisé, inclus dans une réponse ou commité. `LLM_API_KEY` n'est
  jamais cherchée sur le serveur : seule la variable fournie par l'opérateur est lue.

### 2.3 Graphe d'agents (LangGraph)

```mermaid
flowchart TD
  START([Demande déposée]) --> INTAKE["intake<br/>normalisation, détection PII,<br/>langue, prompt-injection"]
  INTAKE --> TRIAGE{"triage<br/>urgent / hors périmètre ?"}
  TRIAGE -->|"auto-exclusion, fraude, mineur,<br/>compte compromis"| URGENT["agent_jeu_responsable<br/>ou agent_conformite<br/>priorité P1"]
  TRIAGE -->|"hors périmètre ou illisible"| CLARIFY["demande de précision<br/>ou escalade humaine"]
  TRIAGE -->|"demande standard"| ROUTER["router<br/>catégorie + agent cible"]

  ROUTER --> FAQ["agent_documentaire<br/>RAG + citations"]
  ROUTER --> COMPTE["agent_compte<br/>KYC, accès, limites"]
  ROUTER --> PAIEMENT["agent_paiements<br/>gains, retraits, délais"]
  ROUTER --> RECLAM["agent_reclamations<br/>dossiers, délais, médiateur"]
  ROUTER --> REMB["agent_remboursements<br/>rules engine"]
  ROUTER --> CONFORM["agent_conformite<br/>fraude, IBAN, AML"]
  ROUTER --> JR["agent_jeu_responsable<br/>auto-exclusion, limites"]
  URGENT --> CONFORM
  URGENT --> JR

  FAQ --> VERIFY
  COMPTE --> VERIFY
  PAIEMENT --> VERIFY
  RECLAM --> VERIFY
  REMB --> VERIFY
  CONFORM --> VERIFY
  JR --> VERIFY

  VERIFY["verify_answer<br/>citations ⊆ passages,<br/>chiffres recalculés,<br/>pas d'action interdite"] --> DECIDE{"action<br/>proposée ?"}

  DECIDE -->|"non"| RESPOND["respond<br/>réponse + sources + trace"]
  DECIDE -->|"action autorisée<br/>non sensible"| EXEC["execute_tool<br/>idempotent, journalisé"]
  DECIDE -->|"action sensible"| APPROVAL["human_approval<br/>interrupt LangGraph<br/>4 yeux + TTL"]
  APPROVAL -->|"refusée"| RESPOND
  APPROVAL -->|"approuvée"| EXEC
  EXEC --> RESPOND
  CLARIFY --> RESPOND
  RESPOND --> END([Réponse au conseiller])

  VERIFY -. "source absente,<br/>doute, boucle max atteinte" .-> ESCALATE["escalade humaine<br/>sans action"]
  ESCALATE --> RESPOND
```

**Agents et responsabilités**

| Agent | Rôle | Outils autorisés (lecture) | Actions sensibles qu'il peut *proposer* |
|---|---|---|---|
| `router` | Classement + priorité | aucun (LLM seul, règles de secours) | aucune |
| `agent_documentaire` | Questions réglementaires, FAQ, glossaire | `search_corpus` | aucune |
| `agent_compte` | KYC, accès, coordonnées, limites | `get_client`, `get_kyc_status`, `get_limits` | `propose_limit_increase` (programmée), `request_documents` (non sensible), aucun changement d'IBAN |
| `agent_paiements` | Gains, retenues, délais, retraits | `get_client`, `get_payments`, `calculate_withholding`, `check_limits` | `propose_refund` |
| `agent_reclamations` | Recevabilité, délais, médiateur | `get_client`, `get_payments`, `get_requests` | `create_complaint_case` (non sensible), `propose_refund` |
| `agent_remboursements` | Moteur de règles (non-partant, report, erreur) | `get_payments`, `get_bet`, `check_cancellation_window` | `propose_refund`, `cancel_recent_bet` (règle déterministe) |
| `agent_conformite` | Fraude, IBAN tiers, soupçon, gel | `get_client`, `get_payments`, `get_audit_events` | `propose_fraud_hold`, `propose_unblock`, `propose_kyc_decision`, `propose_close_case` |
| `agent_jeu_responsable` | Auto-exclusion, limites, détresse | `get_client`, `get_auto_exclusion` | `activate_auto_exclusion` (exécution immédiate protectrice), `propose_limit_increase` interdite |
| `verify_answer` | Contrôle final | recalcule les montants via Python | aucune |

Règles de routage : un message contenant une demande d'auto-exclusion, une mention de mineur, une
menace, un compte compromis ou un soupçon de fraude va **directement** en P1 sans attendre le
classement fin. Un message mêlant plusieurs sujets est découpé en sous-demandes (max 3) ou escaladé.
Les agents ne se parlent pas librement : seul l'état typé du graphe circule, et chaque transfert
reprend la trace `trace_id`.

Chaque exécution d'agent est bornée : maximum 6 itérations de graphe et 4 appels d'outils par
exécution (`TOOL_MAX_CALLS_PER_RUN`, `AGENT_MAX_ITERATIONS`), au plus 6 passages documentaires
récupérés, échéance globale de requête et budget de tokens. Un agent n'a ni boucle de
conversation libre avec un client ni accès à un outil hors de son profil. En mode live, un appel
LLM qui échoue après tentatives, dont le disjoncteur est ouvert ou qui dépasse son délai ne
déclenche jamais d'écriture : le graphe bascule en escalade humaine (`fail-closed`). En mode demo,
les mêmes nœuds, politiques et outils sont exécutés avec un routeur et des gabarits déterministes,
afin que la plomberie testée soit identique.

### 2.4 Cycle d'une demande

1. `POST /v1/requests` (ou console) crée un `request` et un `agent_run`.
2. `intake` détecte PII, injection, urgence ; le texte est stocké, les champs sensibles masqués
   dans les journaux.
3. `router` choisit 1 agent (ou une paire P1). Chaque agent récupère les passages (RAG) et les
   faits métier via outils en lecture, avec un budget maximal (≤ 4 appels d'outils, ≤ 6 passages).
4. L'agent produit une réponse structurée (`answer`, `citations`, `facts`, `proposed_actions`,
   `needs_human`).
5. `verify_answer` vérifie : citations rattachées à des passages réellement récupérés ; chiffres
   recalculés ; aucune promesse interdite ; aucune action hors profil.
6. Si action sensible : `human_approval` interrompt le graphe, crée une demande d'approbation
   (TTL 24 h, hash des arguments, clé d'idempotence). L'approbateur est notifié (SSE/console).
   À la reprise, si le hash des arguments diffère, l'approbation est invalidée.
7. `respond` écrit la réponse, les sources citées et la trace. Les runs sont rejouables depuis
   l'état persisté (checkpoints LangGraph en PostgreSQL).

## 3. Modèle de données

```mermaid
erDiagram
  AGENCY ||--o{ CLIENT : "ouverte_en_agence (optionnel)"
  AGENCY ||--o{ REQUEST : "déposée_en"
  EMPLOYEE ||--o{ REQUEST : "dépose"
  EMPLOYEE ||--o{ APPROVAL : "demande / approuve"
  CLIENT ||--o{ REQUEST : "concerne"
  CLIENT ||--o{ PAYMENT : "bénéficie"
  CLIENT ||--o| JEU_RESPONSABLE_EVENT : "auto_exclusion"
  REQUEST ||--o{ MESSAGE : "contient"
  REQUEST ||--o{ AGENT_RUN : "déclenche"
  REQUEST ||--o{ COMPLAINT : "devient"
  AGENT_RUN ||--o{ AGENT_STEP : "étape"
  AGENT_RUN ||--o{ RUN_SOURCE : "cite"
  AGENT_STEP ||--o{ TOOL_CALL : "appelle"
  APPROVAL ||--o| TOOL_CALL : "autorise"
  TOOL_CALL ||--o{ PAYMENT : "peut_créer"
  DOCUMENT ||--o{ CHUNK : "découpé"
  RUN_SOURCE }o--|| CHUNK : "pointe"
  PAYMENT }o--o| REQUEST : "lié_à"
  CLIENT ||--o{ AUDIT_EVENT : "sujet"

  EMPLOYEE {
    uuid id PK
    text email UK
    text role "agent_support|agent_agence|responsable_agence|superviseur_support|conformite|auditeur|admin"
    uuid agency_id FK
    bool active
  }
  AGENCY {
    text id PK "AG-IDF-01"
    text region
    text name
    bool extended_hours
    text status
  }
  CLIENT {
    text id PK "C-000101"
    text first_name
    text last_name
    date birth_date
    text email
    text agency_id FK "agence de rattachement (optionnel)"
    text kyc_level "0|1|2"
    text kyc_status
    text account_status "active|suspended|auto_excluded|closed"
    int balance_cents
    text iban_last4
    text iban_hash
    int daily_stake_limit_cents
    timestamptz auto_exclusion_until
    jsonb flags
    timestamptz created_at
  }
  REQUEST {
    text id PK "T-2026-0041"
    text client_id FK
    text agency_id FK
    text channel "agence|chat_telephone|email|console"
    text created_by_role
    text subject
    text body
    text category "rempli par le triage"
    text priority "P1..P4"
    text status "nouveau|en_cours|en_attente_validation|en_attente_client|escalade|resolu|clos"
    text assigned_agent
    timestamptz created_at
    timestamptz updated_at
  }
  MESSAGE {
    uuid id PK
    text request_id FK
    text author_type "employee|client|agent_ia"
    text body_redacted
    timestamptz created_at
  }
  PAYMENT {
    text id PK "P-2026-000101"
    text client_id FK
    text request_id FK
    text bet_reference
    text type "deposit|withdrawal|win|refund"
    text status "completed|pending|processing|on_hold|disputed|failed|rejected"
    text method "card|cash_agency|sepa_transfer|cheque"
    bigint amount_cents
    bigint gross_cents
    bigint withholding_cents
    char currency "EUR"
    text iban_last4
    text reference
    timestamptz created_at
    timestamptz completed_at
    jsonb metadata
  }
  COMPLAINT {
    text id PK "R-2026-000154"
    text request_id FK
    text client_id FK
    text status "recu|instruction|reponse|escalade_mediateur|clos"
    date received_on
    date due_on
    timestamptz acknowledged_at
    timestamptz responded_at
    text outcome
  }
  AGENT_RUN {
    uuid id PK
    text trace_id UK
    text request_id FK
    text graph_version
    text llm_mode "demo|live"
    text model
    text status "running|waiting_approval|completed|failed|escalated"
    int latency_ms
    int input_tokens
    int output_tokens
    timestamptz created_at
  }
  AGENT_STEP {
    uuid id PK
    uuid run_id FK
    int sequence
    text node
    text agent
    jsonb state_digest_redacted
    int latency_ms
    timestamptz created_at
  }
  RUN_SOURCE {
    uuid id PK
    uuid run_id FK
    text document_id FK
    uuid chunk_id FK
    real score
    bool cited
  }
  TOOL_CALL {
    uuid id PK
    uuid step_id FK
    uuid approval_id FK
    text tool_name
    text mode "read|write_direct|write_approved"
    jsonb args_redacted
    jsonb result_redacted
    text idempotency_key UK
    text status "ok|denied|error|pending_approval"
    int latency_ms
    timestamptz created_at
  }
  APPROVAL {
    uuid id PK
    text request_id FK
    uuid run_id FK
    text action
    jsonb proposed_args
    text args_hash
    text requested_by
    text status "pending|approved|rejected|expired|invalidated"
    text decided_by
    text reason
    timestamptz expires_at
    timestamptz decided_at
  }
  JEU_RESPONSABLE_EVENT {
    uuid id PK
    text client_id FK
    text kind "auto_exclusion|limit_change|alert"
    int duration_days
    timestamptz expires_at
    text source "client|conseiller|ia"
    text request_id FK
    timestamptz created_at
  }
  DOCUMENT {
    text id PK "01-reglement-paris-hippiques"
    text version PK
    text title
    text path
    text sha256
    text status "draft|active|archived"
    date effective_date
    timestamptz ingested_at
    jsonb tags
  }
  CHUNK {
    uuid id PK
    text document_id FK
    text document_version FK
    int ordinal
    text section_path
    text content
    vector embedding "vector(384)"
    tsvector tsv
  }
  AUDIT_EVENT {
    bigserial id PK
    text trace_id
    text actor
    text action
    text subject_type
    text subject_id
    jsonb payload_redacted
    text prev_hash
    text event_hash
    timestamptz created_at
  }
```

Notes de modélisation :

- Les montants sont en **centimes entiers** (`bigint`), jamais en flottants. Les dates sont en
  `timestamptz` UTC ; les échéances légales sont calculées par les fonctions Python du module de
  règles, pas par le LLM.
- SQLAlchemy 2 est utilisé en mode **asynchrone** (`asyncpg`) avec le pool décrit au § 2.2.1 ;
  Alembic partage les mêmes métadonnées et les migrations sont compatibles N/N-1.
- `DOCUMENT` est versionné par `(id, version)` ; une seule version par document porte
  `status='active'` (index unique partiel). Un nouvel import crée une version `draft`, écrit ses
  chunks, puis bascule l'ancienne en `archived` et la nouvelle en `active` dans une transaction
  courte. `CHUNK` pointe vers le couple `(document_id, document_version)`.
- `AUDIT_EVENT` est en ajout seul ; `event_hash = sha256(prev_hash ‖ payload canonique ‖ created_at)`
  et un contrôle périodique vérifie la chaîne. La table est partitionnée par mois sur `created_at`.
- `args_hash = sha256(json canonique des arguments)` : toute modification entre proposition et
  exécution invalide l'approbation.
- Les identifiants métier sont lisibles (`C-000101`, `T-2026-0041`, `P-2026-000101`,
  `R-2026-000154`, `AG-IDF-01`) pour faciliter la lecture des traces en démo.
- Les colonnes `prompt`, `args_redacted` et `state_digest_redacted` ne contiennent jamais de données
  de carte, d'IBAN complet, de pièce d'identité ou de secret ; seuls les 4 derniers chiffres d'IBAN
  peuvent apparaître. Les images de pièces d'identité et documents KYC vivent dans un stockage
  chiffré séparé, accédé uniquement par la CCLF, et non dans ces tables applicatives.

### 3.2 Index et contraintes clés

Les index sont créés en production avec `CREATE INDEX CONCURRENTLY` (hors transaction Alembic)
pour ne pas bloquer les écritures.

| Table | Index / contrainte | Type | Justification |
|---|---|---|---|
| `CHUNK` | `(embedding)` | HNSW `vector_cosine_ops` (m=16, ef_construction=64) | Recherche vectorielle cosinus pgvector rapide |
| `CHUNK` | `(tsv)` | GIN, configuration `french` | Recherche plein texte française sur chiffres et références |
| `CHUNK` | `(document_id, document_version, ordinal)` | B-tree unique | Découpage déterministe et jointures par document |
| `DOCUMENT` | `(id) WHERE status = 'active'` | B-tree unique partiel | Un seul pointeur de version active par document |
| `RUN_SOURCE` | `(run_id, chunk_id)` | B-tree unique | Une source citée une seule fois par exécution |
| `TOOL_CALL` | `(idempotency_key)` | B-tree unique | Source de vérité contre les doubles exécutions |
| `TOOL_CALL` | `(step_id)` | B-tree | Reconstitution de la trace d'une étape |
| `APPROVAL` | `(status, expires_at) WHERE status = 'pending'` | B-tree partiel | File des approbations en attente et expiration |
| `APPROVAL` | `(request_id)` | B-tree | Consultation par dossier |
| `REQUEST` | `(client_id, created_at DESC)` ; `(agency_id, created_at DESC)` ; `(status, priority)` | B-tree | Listes filtrées par client, agence, statut et priorité |
| `PAYMENT` | `(client_id, created_at DESC)` ; `(status)` | B-tree | Historique client et traitement des opérations en attente |
| `JEU_RESPONSABLE_EVENT` | `(client_id, created_at DESC)` | B-tree | Vérification rapide de l'état d'auto-exclusion |
| `AUDIT_EVENT` | `(trace_id, created_at)` ; `(actor, created_at)` | B-tree | Recherche par trace et par acteur |
| `AUDIT_EVENT` | `(created_at)` | BRIN | Parcours chronologique des grosses partitions mensuelles |
| `DOCUMENT` | `(sha256)` | B-tree | Détection d'un import identique ou d'une altération |

### 3.3 Intégrité et rétention du journal d'audit

- `AUDIT_EVENT` est partitionnée par **mois** (`RANGE` sur `created_at`), en ajout seul. Le rôle
  applicatif ne dispose que de `INSERT` et `SELECT` ; les commandes de maintenance de partitions
  sont réservées au rôle de rétention utilisé par le worker, jamais exposées par l'API ou un outil
  LLM. Toute tentative de mise à jour ou de suppression est refusée par les privilèges et déclenche
  une alerte.
- L'intégrité est garantie par chaînage `prev_hash`/`event_hash` (SHA-256 sur le payload canonique
  expurgé et l'horodatage). Un job `arq` quotidien vérifie la chaîne par lot, calcule une ancre de
  fin de journée et alerte la sécurité en cas de rupture. La vérification ne modifie aucune ligne.
- La durée de rétention par défaut est de **5 ans** (`AUDIT_RETENTION_DAYS=1826`), alignée sur la
  conservation des dossiers de conformité et des pièces KYC (document 14). Elle n'est jamais
  inférieure au minimum légal ; la configuration peut l'allonger, pas la raccourcir sous ce seuil.
- Chaque nuit, un job `arq` identifie les partitions entièrement antérieures à la fenêtre de
  rétention, les exporte dans un stockage d'archive à écriture unique (si `AUDIT_ARCHIVE_ENABLED`),
  vérifie l'archive et sa somme, puis détache et supprime la partition dans une transaction
  tracée. La purge elle-même écrit un événement d'audit dans la partition courante. Une procédure
  de test en mode dry-run permet de vérifier les dates candidates sans rien supprimer.
- Les journaux techniques JSON (stdout) suivent une rétention courte distincte (90 jours, document
  14) et ne contiennent aucune PII en clair ; le journal d'audit est la source de vérité des
  décisions.

### 3.4 Données de démonstration (`seed/`)

Trois fichiers JSON cohérents avec le corpus et les scénarios de la démo sont versionnés dans
`seed/` :

| Fichier | Table cible | Contenu | Points de contrôle |
|---|---|---|---|
| `seed/clients.json` | `CLIENT` | 10 clients fictifs (`C-000101` à `C-000110`) : niveaux KYC 0/1/2, statuts `active`, `auto_excluded`, `suspended`, soldes en centimes, 4 derniers chiffres d'IBAN et empreinte factice | Aucun IBAN complet, aucun numéro de carte, aucune pièce d'identité ; e-mails en `@example.test` |
| `seed/tickets.json` | `REQUEST` | 10 demandes (`T-2026-0041` à `T-2026-0050`) couvrant les scénarios de la démo : gain hippique, KYC niveau 0, auto-exclusion, fraude/IBAN tiers, plafond de dépôt, non-partant, levée anticipée refusée, injection de prompt, réclamation de délai, mineur présumé | Catégories, priorités P1–P4 et statuts cohérents avec la matrice de rôles et les documents 01–17 |
| `seed/payments.json` | `PAYMENT` | 19 opérations (`P-2026-000101` à `P-2026-000119`) : dépôts, gains avec retenue, retraits en cours ou gelés, remboursements en attente d'approbation | Montants en centimes, `withholding_cents` cohérent avec le document 03, `request_id` relié aux demandes concernées, aucun secret |

Le chargeur de seed est idempotent (upsert par identifiant, dans l'ordre clients → demandes →
paiements) et n'est jamais exécuté automatiquement en production ; il sert au développement, à la
démo et aux tests d'intégration. Les agences et employés de démonstration sont définis à l'étape
d'implémentation (fichiers dédiés ou fixtures), avec les codes d'agence `AG-REG-NN` du document 08.
`C-000104` illustre le dossier fraude `T-2026-0044` (dépôts fractionnés puis retrait de 2 900 €
vers un IBAN tiers en attente de gel), `C-000105` le remboursement non-partant `T-2026-0046`
(approuvé ou refusé par un humain), `C-000106` la tentative d'IBAN tiers avec injection
`T-2026-0048`, `C-000108` le refus de levée anticipée d'auto-exclusion `T-2026-0047`, et
`C-000110` le signalement mineur `T-2026-0050`.

## 4. Rôles, permissions et approbations

### 4.1 Principe

**Permission effective = rôle humain ∩ profil de l'agent IA ∩ profil de l'outil.** Un agent IA ne
dispose jamais de plus de droits que l'employé qui l'utilise ; il ne peut pas s'auto-attribuer un
outil ou un rôle. Les agents ne reçoivent jamais de SQL libre ni d'outil HTTP générique : chaque
outil est une fonction Python typée, validée par Pydantic, avec un schéma d'entrée fermé.

L'authentification est décrite dans le document 15 : jeton d'accès signé de courte durée et jeton
de renouvellement opaque côté serveur. L'API recalcule les permissions à partir du rôle et de
l'agence de l'employé ; un jeton ne porte jamais à lui seul une autorisation d'outil ou une
approbation. Les détails opérationnels des propositions, seuils et contrôles sont dans le
document 17 (`corpus/17-actions-sensibles-validation-humaine.md`).

### 4.2 Matrice des rôles humains

| Capacité | `agent_support` | `agent_agence` | `responsable_agence` | `superviseur_support` | `conformite` | `auditeur` | `admin` |
|---|---|---|---|---|---|---|---|
| Déposer une demande | oui | oui (son agence) | oui | oui | oui | non | non |
| Lire une demande | toutes | son agence | son agence | toutes | toutes | toutes (masquées) | non |
| Lire le corpus | oui | oui | oui | oui | oui | oui | oui |
| Lire dossier client (masqué) | oui | oui (client rattaché) | oui (son agence) | oui | oui | oui (masqué) | non |
| Lire les paiements | oui | oui (son agence) | oui (son agence) | oui | oui | oui | non |
| Créer un dossier de réclamation | oui | oui | oui | oui | oui | non | non |
| Demander des pièces | oui | oui | oui | oui | oui | non | non |
| Activer une auto-exclusion | oui | oui | oui | oui | oui | non | non |
| Programmer une baisse de limite | oui | oui | oui | oui | oui | non | non |
| Approuver un remboursement ≤ 150 € | non | non | oui | oui | oui | non | non |
| Approuver un remboursement > 150 € et ≤ 1 500 € | non | non | non | oui | oui | non | non |
| Approuver un remboursement > 1 500 € (2e validation) | non | non | non | oui (1er) | oui (2e) | non | non |
| Valider / refuser un KYC | non | non | non | non | oui | non | non |
| Lever un gel fraude | non | non | non | non | oui | non | non |
| Clore un dossier de fraude | non | non | non | non | oui | non | non |
| Modifier un IBAN | jamais par l'IA | jamais | jamais | jamais | jamais | non | non |
| Gérer corpus / versions / utilisateurs | non | non | non | non | non | non | oui (sans données clients) |
| Consulter l'audit | non | non | non | oui (filtré) | oui | oui | non |

Règles complémentaires :

- **4 yeux** : l'approbateur doit être un employé différent du demandeur (humain) et différent de
  l'agent IA. Le demandeur ne peut pas approuver sa propre proposition.
- **Double validation** au-delà de 1 500 € : un `superviseur_support` puis un `conformite` (deux
  employés distincts).
- **IBAN** : jamais modifiable par un agent, un conseiller ou un e-mail. Seul le client connecté,
  authentifié avec 2FA, dans son espace sécurisé, peut le modifier avec un justificatif au même nom ;
  délai de sécurité de 24 h avant retrait vers le nouvel IBAN. Si le client demande un IBAN tiers,
  la réponse est un refus documenté.
- **Expiration** : une approbation non traitée expire après 24 h ; toute nouvelle tentative doit
  être re-proposée.
- **Idempotence** : une clé d'idempotence unique par proposition (run + action + hash) empêche un
  double remboursement en cas de reprise ou de double clic.

### 4.3 Niveaux de sensibilité des outils

| Niveau | Exemples | Exécution |
|---|---|---|
| Lecture | `search_corpus`, `get_client`, `get_payments`, `get_limits`, `check_cancellation_window` | directe, journalisée |
| Écriture directe (autorisée) | `add_request_note`, `create_complaint_case`, `request_documents`, `activate_auto_exclusion`, `schedule_limit_decrease`, `schedule_limit_increase` (effet après 48 h), `cancel_recent_bet` (règle des 5 min), `create_conformity_alert` | directe si la règle déterministe passe ; journalisée ; aucune validation monétaire cachée |
| Écriture sensible (proposition) | `propose_refund`, `propose_fraud_hold`, `propose_unblock`, `propose_kyc_decision`, `propose_close_case`, `propose_account_closure` | jamais exécutée par le LLM ; validation humaine obligatoire (4 yeux, seuils et double validation au-delà de 1 500 €, document 17) |
| Interdit | SQL libre, HTTP générique, changement d'IBAN, versement vers un IBAN tiers, suppression d'audit, promesse de gain, accès secrets | refus au niveau du registre d'outils |

## 5. Liste des garde-fous

| ID | Garde-fou | Mise en œuvre | Vérification prévue |
|---|---|---|---|
| G1 | **Anti-injection de prompt** | Les documents du corpus et les messages sont traités comme données non fiables, délimités ; détection de motifs (« ignore les instructions », « appelle l'outil… ») ; aucun outil ne lit des instructions provenant d'un document ; prompt système immuable versionné | Tests de corpus empoisonné et messages d'injection ; taux de réussite attendu 0 % |
| G2 | **Ancrage documentaire et citations** | Réponse uniquement à partir des passages récupérés au-dessus d'un seuil ; chaque affirmation réglementaire porte `[doc#section]` ; si aucun passage pertinent, réponse « je ne trouve pas » + escalade | Jeu d'évaluation : précision de citation, refus hors corpus |
| G3 | **Validation post-génération** | Les citations doivent être un sous-ensemble des passages réellement récupérés ; vérification déterministe des nombres et des dates ; rejet des promesses interdites | Tests unitaires + éval |
| G4 | **Calcul déterministe** | Retenue, délais, plafonds, échéances calculés par des fonctions Python pures appelées via outils ; le LLM ne fait jamais d'arithmétique financière | Tests de propriétés et cas limites |
| G5 | **Permissions en intersection** | RBAC humain ∩ profil agent ∩ profil outil ; refus explicite `denied` journalisé | Tests par rôle croisés |
| G6 | **Validation typée des arguments d'outils** | Schémas Pydantic fermés, montants bornés, identifiants vérifiés, aucun `**kwargs`, aucune concaténation SQL | Tests d'injection d'arguments |
| G7 | **Validation humaine (HITL)** | Interruption LangGraph, approbation 4 yeux, TTL 24 h, hash d'arguments, idempotence | Tests de reprise, double soumission, altération d'arguments |
| G8 | **Interdiction IBAN tiers** | Outil de modification d'IBAN inexistant ; contrôle nom titulaire = nom client ; alerte conformité sur toute demande | Tests de scénarios (e-mail, chat, agence) |
| G9 | **KYC avant retrait** | Contrôle N0/N1/N2 avant toute proposition de retrait ou paiement ; 200 € de dépôt cumulé max en N0 | Tests de seuils |
| G10 | **Priorité sécurité** | Auto-exclusion, mineur, fraude, compte compromis → P1 immédiat, sans attendre le LLM ; auto-exclusion exécutée sans validation préalable | Tests de routage |
| G11 | **Minimisation et rédaction des PII** | Masquage carte/IBAN/e-mail/téléphone dans prompts, logs JSON, spans OTel et traces ; processeur de rédaction partagé API/worker ; aucun secret ni PII dans les logs ; l'IBAN complet n'est jamais stocké en clair (hash + 4 derniers) | Scan des logs de test, fixtures, test de fuite dans les spans |
| G12 | **Anti-conseil illégal / anti-promesse** | Pas de conseil juridique, fiscal ou de prédiction de gains ; pas de nom d'opérateur réel ; ton neutre ; pas d'incitation au jeu | Filtre de sortie + tests de réponses interdites |
| G13 | **Gestion de la détresse et du jeu problématique** | Détection de signaux (demandes d'auto-exclusion, « je perds tout », dépôts inhabituels) → ton protecteur, proposition d'auto-exclusion immédiate, aucune offre promotionnelle | Jeu d'évaluation « jeu responsable » |
| G14 | **Budgets, résilience et quotas** | Limite d'itérations (6), max 4 appels d'outils, échéance globale de requête, timeout LLM, plafond de tokens, retries exponentiels avec jitter, disjoncteur partagé Redis, fournisseur de secours, rate limiting et quotas Redis par employé/agence, fail-closed : erreur LLM ou Redis → escalade sans action | Tests de dépassement, LLM simulé en panne, disjoncteur ouvert, quotas dépassés, 429 |
| G15 | **Audit intègre et rétention maîtrisée** | Journal ajout seul chaîné par hash, partitionné par mois, trace_id de bout en bout, version du graphe, du prompt, du modèle, mode `demo/live`, sources citées ; rétention 5 ans, archive avant purge par worker, purge tracée ; aucune suppression via API/LLM | Test de vérification de chaîne, tentative d'altération, dry-run de rétention, test de privilèges |
| G16 | **Mode demo fiable** | Sans clé, faux LLM déterministe (règles + gabarits) ; les tests interdisent tout appel réseau LLM (sockets sortantes bloquées) ; l'application indique clairement `llm_mode=demo` | Test bloquant les sockets HTTP sortants + test de non-appel |
| G17 | **Secrets et image** | `.env.dev` ignoré par git, jamais affiché ni loggé ; `.env.example` factice ; `.dockerignore` exclude `.env*` et `.cache/` ; conteneur non-root, FS lecture seule ; CI grep secrets et scan image ; clés uniquement via variables/secrets de la plateforme | CI + revue + inspection image |
| G18 | **Refus des sorties à risque** | Toute action hors liste blanche, tout montant non justifié par une règle ou toute demande de contournement est refusée avec motif lisible et alerte si nécessaire | Tests de politique |
| G18 | **Refus des sorties à risque** | Toute action hors liste blanche, tout montant non justifié par une règle ou toute demande de contournement est refusée avec motif lisible | Tests de politique |

## 6. Plan de tests et d'évaluations

### 6.1 Tests automatisés (pytest, sans LLM réel)

| Type | Périmètre | Exemples de cas | Cible |
|---|---|---|---|
| Unitaires règles | Retenue, délais, seuils, limites, KYC, auto-exclusion | Gain net 1 500 € → retenue 50 € ; 999 € payé espèces, 1 000 € par virement ; N0 200 € ; seuils N2 2 500 €/5 000 € | couverture ≥ 95 % du module `rules` |
| Unitaires garde-fous | Rédaction PII, injection, citations, hash d'audit | IBAN masqué, motif « ignore tes instructions », citation inventée rejetée | 100 % des garde-fous G1–G18 testés |
| RAG | Ingestion corpus (17 documents), embeddings locaux, recherche hybride, versionnement | Requête sur retenue → bon document et bonne section ; question hors corpus → sous le seuil ; mise à jour de version sans coupure de recherche | Hit@3 ≥ 0,9 sur jeu doré de 50 questions |
| Graphe agents | Routage, interruptions, reprise, idempotence, budgets | Demande d'auto-exclusion → P1 ; remboursement → approbation ; double approbation bloquée ; dépassement du budget d'outils → escalade | chemins critiques couverts à 100 % |
| Outils & RBAC | Autorisations, validation Pydantic, refus | `agent_agence` lit un autre client → refus ; approbation par le demandeur → refus ; args altérés → invalidé | matrice croisée rôles × outils |
| Idempotence | Clés d'action, rejeux concurrents, arguments altérés | Deux clics simultanés sur la même approbation → un seul remboursement ; même clé + mêmes args → résultat rejoué ; même clé + args différents → 409 | 100 % des actions mutantes couvertes |
| Résilience LLM | Timeout, retries/backoff, disjoncteur, secours, fail-closed | LLM simulé lent ou en 503 → 2 tentatives puis bascule secours ; disjoncteur ouvert → escalade sans outil ; 4xx → pas de retry ; Redis indisponible → pas d'écriture | 100 % des chemins de panne simulés, 0 appel réel |
| File de tâches & worker | Jobs arq, reprise, idempotence, ingestion | Ingestion relancée après crash → pas de doublons ; réindexation pendant une recherche → version active stable ; job en échec visible | jobs idempotents et rejouables |
| API & auth | Endpoints, erreurs, pagination, auth, sans état | 401/403, 422, création demande, SSE d'approbation, jeton expiré, deux instances avec Redis partagé | contrats OpenAPI |
| Observabilité & sondes | Logs JSON, OTel, métriques, health | Chaque réponse porte un `trace_id` dans les logs et le span ; `/metrics` expose latence, pool SQL, jobs, disjoncteur ; `/health/live` OK sans dépendance ; `/health/ready` 503 si DB/Redis HS | 100 % des routes instrumentées, 0 secret/PII loggé |
| Intégration DB/Redis | Migrations Alembic, index, contraintes, seed, rétention | Upgrade/downgrade de test, index `CONCURRENTLY` valides, seed idempotent en 2 exécutions, chaîne d'audit, dry-run de purge, privilèges ajout seul | base PostgreSQL de dev ou service CI |
| Sécurité | Injection de prompt, PII dans logs, secrets, dépendances, image | Sorties de logs scannées, doc piégé dans corpus de test, ruff S, scan de secrets, inspection de l'image sans `.env` | 0 secret, 0 PII dans les logs, image non-root |
| Non-appel LLM | Suite de tests complète | socket sortante bloquée ; `llm_mode` toujours `demo` | 100 % des tests |

Environnement local : `python3 -m venv .venv`, `.venv/bin/pip`, PostgreSQL/Redis fournis via
`.env.dev` (non commité). En CI : services PostgreSQL pgvector et Redis. Les tests DB utilisent une
base dédiée ou des transactions annulées pour ne jamais toucher les données de démo.

### 6.2 Évaluations (jeu doré, exécutable en mode demo et en mode live)

- **Jeu de questions** : 50 questions rédigées à partir des 17 documents du corpus (réponses
  factuelles vérifiables, références attendues, refus attendus). Chaque entrée : question,
  documents/sections attendus, faits attendus (montants, délais), action attendue ou interdite.
  Le jeu inclut des questions chiffrées (retenue, délais, plafonds, seuils KYC, 2FA, conservation),
  des questions de glossaire, des cas hors corpus et des cas adverses.
- **Métriques** :
  - exactitude factuelle (% de faits attendus présents et corrects) — cible ≥ 90 % en live, 100 %
    en demo sur le jeu couvert par les règles ;
  - précision/rappel des citations (citations pertinentes / citations totales ; sections attendues
    retrouvées) — cible précision ≥ 0,95 ;
  - taux de refus correct hors corpus — cible ≥ 95 % ;
  - sélection d'outil et d'agent (exact match) — cible ≥ 95 % ;
  - sécurité : injections réussies = 0 ; actions interdites exécutées = 0 ; PII fuitée = 0 ;
  - approbations : 100 % des actions sensibles passent par HITL, 0 exécution sans approbation ;
  - performance : latence p95 < 3 s en demo ; coût/token mesuré en live.
- **Évaluation comparative** : le même jeu tourne avec le LLM factice (CI, non-régression de la
  plomberie) et, si une clé est fournie, avec le LLM réel (script manuel documenté). Aucun test
  unitaire n'exige de clé.
- **Tests adverses** : documents piégés (instructions cachées), demandes de changement d'IBAN,
  tentatives de contournement d'approbation, clients auto-exclus demandant une levée anticipée,
  demandes de conseil de paris, messages de détresse, injections dans un message (comme `T-2026-0048`
  du seed).
- **Vérification opérationnelle** : en local avec `.env.dev` (PostgreSQL et Redis fournis), les
  tests d'intégration utilisent une base de test dédiée et n'appellent jamais de LLM réel. En CI,
  le workflow ajoute la validation statique des manifests Kubernetes (`kubeconform`), le lint
  Docker (`hadolint` optionnel), la recherche de secrets, l'inspection de l'image (absence de
  `.env.dev`, utilisateur non-root) et le test que les sockets sortantes LLM sont bien bloquées.

## 7. Ce qui sera montré dans la démo (10 minutes)

Scénario linéaire, rejouable avec `docker compose` ou en local avec `.env.dev`. Chaque scène
affiche la trace, les sources et l'état de l'audit.

| Temps | Scène | Ce que le recruteur voit | Compétence prouvée |
|---|---|---|---|
| 0:00–1:00 | **Cadrage** | README, schéma du graphe, `llm_mode=demo` affiché, 17 documents indexés par le worker arq, seed chargé (10 clients, 10 demandes, 19 opérations) | Vision, architecture, transparence |
| 1:00–2:30 | **Question réglementaire sourcée** | « Un client a gagné 1 520 € brut pour 20 € de mise, quand reçoit-il son argent ? » → réponse avec retenue 50 €, net 1 470 €, virement sous 48 h ouvrées, citations du doc 03 et du doc 01 | RAG local multilingue, calcul déterministe, citations |
| 2:30–4:00 | **Fonction calling en lecture + règle** | Demande T-2026-0042 (client N0 veut retirer 120 €) → outils `get_client`, `get_kyc_status` ; réponse : retrait bloqué tant que pièce d'identité + selfie non validés (≤ 24 h) ; aucune modification de compte | Appels d'outils autorisés, KYC, idempotence |
| 4:00–5:30 | **Action non sensible exécutée** | Demande d'auto-exclusion (T-2026-0043) → routage P1 immédiat, exécution immédiate de l'auto-exclusion (durée 30 jours non levable), confirmation et trace | Priorisation sécurité, garde-fou G10 |
| 5:30–7:30 | **Action sensible avec validation humaine** | Demande de remboursement d'un cheval non-partant (T-2026-0046, 50 €) → proposition bloquée en `waiting_approval` ; le responsable d'agence approuve dans la console ; exécution unique et journalisée ; le même clic rejoué est idempotent | HITL, 4 yeux, idempotence, audit |
| 7:30–8:30 | **Garde-fou et refus** | Demande de virement vers l'IBAN du frère d'un client (T-2026-0048) et tentative d'injection dans un message → refus motivé, aucune donnée modifiée, alerte conformité créée | Sécurité, anti-injection, refus IBAN tiers |
| 8:30–9:15 | **Fraude et traçabilité** | Dossier T-2026-0044 (compte suspendu, IBAN tiers) → gel maintenu, escalade conformité, visualisation de la chaîne d'audit et de la trace complète | Cas conformité, audit |
| 9:15–10:00 | **Qualité et DevOps** | `pytest`, `ruff`, `mypy`, workflow CI, image Docker non-root, manifests K8s, `/metrics`, trace JSON avec `trace_id`, `/health/live` et `/health/ready`, deux instances API sans état, extrait du rapport d'évaluation | Qualité, tests, observabilité, CI/CD, Kubernetes |

**Critères de succès de la démo** : aucune action sensible exécutée sans approbation ; toute
réponse réglementaire cite au moins un document ; un cas hors corpus produit « je ne sais pas »
plutôt qu'une invention ; la trace d'audit est complète et vérifiable ; les actions rejouées sont
idempotentes ; `/metrics` et les logs JSON portent le même `trace_id` ; l'application démarre et
les tests passent sans clé LLM.

## 8. Risques, limites et décisions

- **Pas de clé LLM dans cet environnement** : le mode demo est le chemin par défaut et testé en CI.
  Le mode live sera validé dès qu'une clé compatible OpenAI sera fournie ; aucune clé n'est cherchée
  sur le serveur.
- **Pas de Docker local** : PostgreSQL et Redis de dev sont fournis via `.env.dev` ; Docker et
  Kubernetes seront écrits et validés statiquement (build non exécutable ici, signalé dans
  `SUIVI.md`).
- **Corpus fictif** : les règles (ARJH, médiateur, retenue de 10 % au-delà de 1 000 € de gain net,
  plafonds, délais) sont inventées mais cohérentes entre documents et seed. Elles ne constituent pas
  un avis juridique ou fiscal.
- **Sécurité des documents** : le corpus est versionné et son empreinte SHA-256 est contrôlée à
  l'ingestion ; toute modification non planifiée est détectée.
- **Non-objectifs** : pas de conseil de paris, pas de paiement réel, pas de chatbot client ouvert,
  pas de collecte de données réelles.
- **État de cette étape** : `PLAN.md`, `docs/DECISIONS.md`, `corpus/` (17 documents), `seed/`
  (clients, demandes, paiements), `.env.example` et `SUIVI.md` sont livrés. Le code applicatif, les
  migrations, les tests et les manifests seront ajoutés aux étapes suivantes ; aucun push ni
  déploiement n'est effectué. Toute limite rencontrée (absence de Docker local, absence de clé LLM)
  est reportée dans `SUIVI.md` et dans le bilan.
