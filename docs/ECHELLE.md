# Tenue en charge et passage à l'échelle — Guichet IA

Ce document rassemble les mesures réelles du test de charge Locust (mode démo déterministe),
les goulots identifiés et corrigés, la capacité estimée et le plan de montée à l'échelle.
Aucun chiffre n'est extrapolé sans être signalé comme estimation.

## 1. Protocole de test

- **Application** : 2 instances API `uvicorn` (`127.0.0.1:8011` et `127.0.0.1:8012`, un seul
  processus/event loop par instance, comme dans l'image Docker) + 1 worker `arq`
  (`python -m arq app.worker.WorkerSettings`).
- **Données** : base PostgreSQL éphémère `guichet_ia_loadtest` recréée à chaque essai
  (`alembic upgrade head`, `python -m app.db.seed`, `python -m app.rag.ingest`), Redis logique 14
  vidé. Les variables du fichier `.env.dev` sont lues par l'application sans jamais être
  affichées ni commitées.
- **Trafic Locust** (`loadtests/locustfile.py`) : 4 requêtes `POST /chat` pour 1 `POST /ask` ;
  chaque utilisateur virtuel s'authentifie une fois via `POST /auth/token`. Le client alterne
  les deux instances à chaque requête. 50 puis 200 utilisateurs simultanés, montée 10 puis
  20 utilisateurs/s, 45 s de mesure après échauffement.
- **Échantillon de questions** : 15 questions `/chat` et 12 questions `/ask` réalistes (issues du
  corpus et du jeu d'évaluation), dont 30 % suffixées d'une référence unique pour **contourner le
  cache de réponses RAG** et exercer embedding + recherche hybride + génération.
- **LLM simulé** : mode démo avec `DEMO_LLM_LATENCY_MS=180` par appel simulé
  (`DemoBrain.route`, `DemoBrain.next_step`, `DemoAnswerGenerator.generate`), soit ~540 ms de
  latence LLM par `/chat` FAQ et 180 ms par `/ask` — aucune clé, aucun réseau LLM.
- **Protection mémoire** : le harnais surveille chaque seconde le RSS de tous ses processus
  (2 API, worker, Locust) et interrompt le test au-delà de 3,8 Go ; le maximum observé est
  resté sous 4 Go (voir tableau).
- **Comptes** : chaque utilisateur virtuel utilise un employé distinct
  (`loadtest-0000@paridemo.test` …) créé uniquement dans la base éphémère. Cela évite une ligne
  `employees.last_login_at` artificiellement chaude (un seul compte partagé) et reproduit un
  service avec plusieurs conseillers ; les limites de débit par utilisateur sont désactivées
  pour mesurer la capacité applicative (elles restent actives en production et testées par
  `tests/test_rate_limit.py`).
- **Environnement** : machine partagée 8 vCPU / 24 Go, charge système externe élevée
  (load average ~6–9 pendant les essais), PostgreSQL 17 et Redis 7 fournis par `.env.dev`.
  Les temps absolus sont donc pessimistes par rapport à un nœud dédié ; les écarts
  avant/après et les compteurs internes (verrous, requêtes SQL, CPU processus) sont les
  indicateurs de référence.

## 2. Résultats avant / après

### 2.1 50 utilisateurs simultanés (45 s)

| Indicateur | Avant optimisations | Après optimisations |
|---|---:|---:|
| Requêtes terminées | 347 | 1 030 |
| Échecs HTTP | 29 (8,4 %) | 0 (0 %) |
| Débit | 7,8 req/s | 23,1 req/s |
| p50 | 2 800 ms | 1 300 ms |
| p95 | 4 800 ms | 3 400 ms |
| p99 | 6 800 ms | 5 000 ms |
| CPU moyen API 1 / API 2 | 109 % / 114 % | 91 % / 93 % (1 cœur chacune) |
| RSS max processus de test | 1 724 Mo | 2 167 Mo |
| Connexions en attente de verrou PostgreSQL (max) | 24 | 2 |
| Transactions PostgreSQL / s (moyenne) | 117 | 63 |
| Mémoire Redis / ops/s (moyenne) | 2,7 Mo / 55 | 4,0 Mo / 163 |
| `/chat` p50 / p95 (ms) | 2 900 / 4 900 | 1 500 / 3 600 |
| `/ask` p50 / p95 (ms) | 500 / 1 000 | 530 / 1 700 |
| `/auth/token` p50 / p95 (ms) | 3 800 / 5 100 (27 échecs) | 860 / 2 180 (0 échec) |

Le « avant » a été mesuré avec le premier harnais (un seul compte de démo partagé par les
50 utilisateurs virtuels) : les 27 échecs `/auth/token` et les 2 échecs `/chat`/`/ask` étaient
des timeouts de verrou PostgreSQL (verrou consultatif global du journal d'audit et mises à jour
concurrentes de la même ligne employé). L'« après » utilise 200 employés virtuels distincts et
corrige les causes structurelles détaillées au § 3.

### 2.2 200 utilisateurs simultanés (45 s, code optimisé)

| Indicateur | Valeur mesurée |
|---|---:|
| Requêtes terminées | 1 206 |
| Échecs | **0** |
| Débit | 27,9 req/s |
| p50 / p95 / p99 | 4 700 / 13 000 / 19 000 ms |
| `/chat` (800 requêtes) p50 / p95 / p99 | 5 600 / 16 000 / 20 000 ms |
| `/ask` (206 requêtes) p50 / p95 / p99 | 4 600 / 9 100 / 9 700 ms |
| `/auth/token` (200 connexions initiales) p50 / p95 | 2 800 / 6 000 ms |
| CPU moyen API 1 / API 2 | 134 % / 137 % |
| RSS total max (2 API + worker + Locust) | **2 863 Mo** (moyenne 1 824 Mo) |
| Mémoire système disponible (min) | 3 691 Mo |
| Connexions PostgreSQL actives (max) | 11 |
| Connexions en attente de verrou (max) | 2 |
| Mémoire Redis (max) / ops/s (moyenne) | 4,2 Mo / 188 |
| Buffer hit ratio PostgreSQL | 100 % |
| Deadlocks | 0 |

À 50 comme à 200 utilisateurs, le débit plafonne autour de **~28 req/s pour 2 instances** :
chaque instance `uvicorn` (un processus Python, un event loop) sature un cœur CPU, et le
temps CPU par requête (auth + graphe + audit + persistance, avec ~30 % de cache miss RAG)
plafonne le débit. La latence augmente avec la concurrence (file d'attente dans l'event loop)
mais aucune requête n'échoue. C'est le comportement attendu d'une API sans état : la capacité
se gagne par **réplicas horizontaux**, pas par un plus gros processus.

### 2.3 Micro-mesures avant / après

| Mesure (cache chaud, une requête) | Avant | Après |
|---|---:|---:|
| Requêtes SQL par `/chat` FAQ (service) | 27 | 6 |
| Transactions/commits PostgreSQL par `/chat` FAQ | ~7 | 1 |
| Verrou global d'audit | 1 verrou consultatif global | 4 096 chaînes indépendantes, verrou de ligne |
| Écritures d'audit par requête | 1 transaction par nœud du graphe | 1 lot, 1 fonction PL/pgSQL |
| CPU processus par `/chat` (hors HTTP) | ~130 ms | ~25–50 ms (mesure bruitée selon charge hôte) |
| Checkpointer LangGraph | 1 `asyncio.Lock` global + checkpoint à chaque superstep | 12 saver parallèles + `durability="exit"` + checkpoint seulement si validation humaine requise |
| Embeddings | modèle chargé au 1er appel, threads ONNX par défaut, `to_thread` partagé | préchargé au démarrage, 1 thread ONNX, executor dédié 1 thread |
| Login Argon2 | synchrone dans l'event loop | `asyncio.to_thread` |
| Pool SQLAlchemy | pre-ping à chaque checkout (aller-retour supplémentaire) | pre-ping désactivé, pool borné 8+12 |

## 3. Goulots trouvés et corrections

1. **Chaîne d'audit sérialisée globalement** (`app/audit/service.py`,
   migrations `0005` à `0008`) : chaque événement prenait un verrou consultatif PostgreSQL
   global et relisait le dernier hash, dans une transaction par nœud du graphe. À 50
   utilisateurs, 24 connexions attendaient ce verrou et `/auth/token` expirait.
   - 4 096 chaînes de hachage indépendantes (`chain_id` dérivé de `sha256(trace_id)`), tête de
     chaîne par ligne dans `audit_chain_heads` (`SELECT … FOR UPDATE`), table
     `audit_chain_heads` initialisée par migration, index `(chain_id, id)`.
   - Fonction PL/pgSQL `audit_append(chain_id, events jsonb)` (migration `0007`) : verrouille
     la tête, calcule les SHA-256 avec `sha256()` natif PostgreSQL, insère tous les événements
     du lot et met à jour la tête en **un seul aller-retour SQL**.
   - Les nœuds du graphe et le service RAG **collectent** leurs événements dans un
     `ContextVar` (`collect_audit_events`) ; `_persist_run_outcome` les écrit en un lot, après
     les autres écritures métier et juste avant le commit, pour ne pas tenir le verrou de
     chaîne pendant les flushes ORM.
   - `verify_audit_chain` parcourt chaque chaîne par `(chain_id, id)` et vérifie aussi les têtes ;
     le trigger append-only et le partitionnement mensuel sont inchangés.
2. **Checkpointer LangGraph** (`app/agents/checkpoint.py`, `app/agents/service.py`) :
   `AsyncPostgresSaver` possède un `asyncio.Lock` unique par instance, ce qui sérialisait
   toutes les lectures/écritures de checkpoints du processus ; de plus `ainvoke` sauvegardait
   un checkpoint à chaque superstep. Correction : `PooledAsyncPostgresSaver` (12 savers
   partageant le pool psycopg, chacun avec son verrou), `durability="exit"`, et persistance
   du checkpoint **uniquement** quand le graphe s'arrête sur la branche
   `branch:to:human_approval` (le seul cas repris plus tard par une autre instance via
   `Command(resume=…)`). Les runs terminaux restent tracés par `agent_runs`, les messages et
   l'audit ; le test HITL complet vérifie qu'un checkpoint existe pour les approbations.
3. **Connexions tenues trop longtemps** (`app/api/deps.py`) : la dépendance d'authentification
   recevait une `AsyncSession` FastAPI qui gardait la connexion SQLAlchemy ouverte pendant
   toute la durée du graphe (et des appels LLM simulés). Elle ouvre désormais une session
   courte pour lire l'employé puis la referme avant le rate limiter et le handler. Avec le
   pool ramené à 8+12 par instance, 50 utilisateurs ne l'épuisent plus (timeout de pool à 30 s
   auparavant). Le pre-ping systématique par checkout a été désactivé (`DB_POOL_PRE_PING=false`),
   ce qui supprimait un `SELECT 1` à chaque session ; la reconnexion reste gérée par SQLAlchemy
   en cas d'erreur de connexion.
4. **Création initiale de la conversation et du run** : auparavant une transaction (3 inserts +
   commit) avant le graphe pour chaque `/chat`, même sans outil. La persistance est désormais
   **paresseuse** (`app/agents/persistence.py`) : `Conversation`, `AgentRun` et les messages
   sont créés dans l'unique transaction finale ; les chemins qui écrivent avant la fin (outils,
   approbations) appellent `ensure_run_started` pour respecter les clés étrangères.
5. **Embeddings locaux** (`app/rag/embeddings.py`, `app/api/main.py`) : modèle chargé
   explicitement au démarrage (la readiness n'est servie qu'une fois le modèle prêt), 1 thread
   ONNX (`EMBEDDING_THREADS=1`, mesuré plus rapide que 2 sur ce modèle), appels sérialisés
   dans un `ThreadPoolExecutor(max_workers=1)` dédié pour ne pas affamer le pool de threads
   partagé (Argon2, checkpointer). L'ingestion invalide le cache Redis des réponses RAG
   (`guichet:rag:answer:*`) quand le corpus change.
6. **N+1 et index** (`app/agents/tools.py`, migration `0005`) : `_get_payment_status` chargeait
   les clients un par un (jusqu'à 8 requêtes) ; il fait une seule requête pour les rôles
   d'agence. `_load_ticket` fait une jointure ticket+client au lieu de deux requêtes. Index
   ajoutés en `CREATE INDEX CONCURRENTLY` : `payments(ticket_id, created_at DESC)`,
   `payments(bet_reference) WHERE NOT NULL`, `clients(email)`, plus l'index d'audit.
   Index HNSW/GIN existants conservés.
7. **Auth / Argon2** (`app/api/routes/auth.py`) : vérification du mot de passe déléguée au pool
   de threads (`asyncio.to_thread`) pour ne pas bloquer l'event loop ; la mise à jour
   `last_login_at` est flushée avant l'écriture d'audit pour ne pas tenir le verrou de chaîne
   pendant le flush. `uvicorn` reçoit `--timeout-keep-alive 65` (aligné sur l'Ingress) pour
   éviter les courses de connexions keep-alive des clients sous forte charge.
8. **Migrations et compatibilité** : les montées de version restent réversibles et testées
   (`tests/test_migrations_schema.py`) ; `audit_events` reste partitionnée par mois et
   append-only. La création de l'index parent sur table partitionnée se fait dans une
   transaction courte (PostgreSQL interdit `CONCURRENTLY` sur une table partitionnée ; en
   production on crée les index par partition avant de les attacher).

## 4. Capacité estimée

- **Mesuré** : 2 instances = 1 cœur utile chacune (event loop Python) ≈ **14 req/s par
  instance** sur ce matériel, soit ~28 req/s pour 2 instances, sans échec, avec p95 3,4 s à
  50 utilisateurs et p95 13 s à 200 utilisateurs (saturation).
- **Règle de dimensionnement** : ~10–15 req/s par pod API (selon CPU et taux de cache miss),
  ~0,1 cœur CPU par requête mixte `/chat`+`/ask` en mode démo. Pour 200 conseillers actifs
  avec un objectif p95 < 2 s, viser **10 à 12 réplicas API** (HPA 3–20) derrière le Service,
  soit ~140–170 req/s de capacité utile ; les nœuds doivent être dédiés (les mesures ci-dessus
  subissent la contention d'une machine partagée).
- **Worker** : l'ingestion/réindexation est hors du chemin critique ; 1 worker par 200–500
  documents par lot, `ARQ_MAX_JOBS=10`, scaling sur longueur de file.
- **PostgreSQL** : 32 connexions max par pod (20 SQLAlchemy + 12 checkpointer) ; au-delà de
  3 pods, passer par **PgBouncer en mode transaction** (ou un pooler managé) et dimensionner
  `max_connections` côté serveur. Les lectures (audit, dashboard, documents) peuvent aller sur
  des réplicas en lecture.
- **Mémoire** : ~0,8–1,3 Go RSS par pod API avec le modèle `fastembed` chargé (métrique du
  modèle local) + ~75 Mo pour le worker ; 200 utilisateurs ont tenu sous 2,9 Go RSS cumulés
  pour l'ensemble des processus de test, sous la limite de 4 Go. Prévoir requests 1 Gi /
  limits 2 Gi par pod API.

## 5. Plan de passage à grande échelle (production)

### 5.1 Données et stockage

- **PostgreSQL managé HA** (primary + standby synchrone ou asynchrone selon l'objectif RPO),
  sauvegardes automatiques, **PITR** (WAL archivés vers un stockage objet), snapshots
  quotidiens conservés 35 jours, test de restauration trimestriel. Cible : RPO ≤ 5 min,
  RTO ≤ 1 h.
- **Réplicas en lecture** pour `/audit`, tableau de bord, lecture des documents et exports ;
  routage applicatif par `?read_replica` ou service dédié, réplication asynchrone acceptée
  (données de lecture seule, cohérence à quelques secondes). Les écritures (audit, runs,
  outils, approbations) restent sur le primary.
- **PgBouncer** en transaction pooling devant le primary (et chaque réplica), avec
  `default_pool_size` dimensionné par pod ; les sessions applicatives sont déjà courtes et
  sans état préparé persistant.
- **Partitionnement et rétention** : `audit_events` partitionnée par mois ; le job `arq` cron
  `audit_retention_job` (`app/audit/retention.py`, 02 h) crée les partitions futures, purge les
  partitions plus vieilles que `AUDIT_RETENTION_DAYS=1826` avec trace `audit.retention_purged` et
  ancres par chaîne. Pour un archivage froid long (Parquet/JSONL chiffré, lifecycle 5–10 ans),
  brancher un export avant la suppression (non implémenté). Les index sont créés par partition en
  `CONCURRENTLY` avant attachement pour les tables volumineuses. Prévoir ~1 Ko par événement
  audité (7 événements par `/chat` en moyenne, ~7 Go par million de `/chat` avant index) :
  anticiper le stockage et l'archivage dès 50–100 M de requêtes/mois.
- **Sauvegardes Redis** : AOF + réplication vers un replica dans une autre zone ; Redis
  **Cluster** (ou Redis managé HA) pour répartir clés de cache, compteurs de débit, quotas,
  idempotence, disjoncteur et files `arq`. Utiliser des hash tags `{…}` par employé/agence
  pour que les scripts Lua restent mono-slot. Perte de Redis = cache miss + fail-closed sur
  le rate limiter (déjà implémenté) ; ne jamais y stocker la vérité métier.

### 5.2 Kubernetes et autoscaling

- **API** : HPA `autoscaling/v2` sur CPU 65–70 % et mémoire 75–80 % (déjà dans le chart Helm)
  complété par un **HPA sur longueur de file** (adaptateur Prometheus ou KEDA) pour anticiper
  les rafales ; 3–20 réplicas, `maxUnavailable: 0`, anti-affinité inter-zones/nœuds, PDB,
  `topologySpreadConstraints`, terminationGracePeriod 30 s, `preStop` 5 s.
- **Worker** : Deployment séparé 1–N réplicas, scaling sur `LLEN` de la file `arq`
  (`ARQ_QUEUE_NAME`), `job_timeout` et `max_tries` conservés ; les jobs sont idempotents.
- **Modèle d'embeddings** : PVC `ReadWriteMany` pré-rempli (ou image dédiée / téléchargement
  depuis un miroir interne dans l'`initContainer`) ; le préchargement au démarrage évite les
  pics de latence du premier appel.
- **Helm** : `deploy/helm/guichet-ia/` fournit `values.yaml` (dev : 1 réplica API/worker,
  Ingress/HPA/PDB désactivés, seed de démonstration) et `values-prod.yaml` (3 réplicas API
  minimum, HPA 3–20, PDB, anti-affinité requise, Ingress TLS, seed désactivé, secret
  existant). Les secrets ne sont jamais dans le chart : `secret.existingSecret` référence un
  Secret créé par External Secrets / Sealed Secrets. NetworkPolicy et ServiceMonitor sont fournis
  (ServiceMonitor activé en prod) ; l'Ingress refuse `/metrics`.
- **Observabilité** : métriques Prometheus (`/metrics`) : latence HTTP par route, RAG cache
  hit/miss, appels LLM, outils, approbations, erreurs ; ajouter la longueur de file `arq`
  (exposeur Redis) et les connexions PgBouncer. Traces OpenTelemetry OTLP vers un collecteur
  (Tempo/Jaeger) avec `trace_id` propagé dans logs JSON et audit. Alertes : p95 API, taux
  d'erreur 5xx, verrous PostgreSQL, taille de file, rayon d'action du disjoncteur LLM,
  espace disque/archivage.

### 5.3 LLM à grande échelle

- **Fournisseur managé** par défaut (API compatible OpenAI/OpenRouter) : délai max, retries
  exponentiels avec jitter sur 429/5xx/timeouts, **fournisseur de secours** (`LLM_FALLBACK_*`,
  qui hérite de la base et de la clé du principal si vides), quotas journaliers globaux et par
  utilisateur dans Redis (`LLM_DAILY_QUOTA`, `LLM_USER_DAILY_QUOTA`), au moins 800 jetons pour
  les modèles à raisonnement et repli JSON texte validé Pydantic. Le **disjoncteur partagé Redis**
  (`LLM_CIRCUIT_*`) reste un complément non câblé.
- **Auto-hébergement** : `vLLM` (ou TGI) derrière un routeur compatible OpenAI, sur GPU
  (L4/A10G 24 Go pour un 7–8B quantisé, H100/A100 pour plus de débit), réplicas derrière un
  Service et un autoscaling sur profondeur de file GPU/requêtes. Avantages : coût marginal
  faible à fort volume, souveraineté des données ; inconvénients : exploitation GPU, files
  d'attente, nécessité de désactiver le fallback ou de garder un petit modèle de secours.
- **Cache sémantique/exact** : le cache exact Redis par empreinte de question couvre déjà les
  questions récurrentes (70 % du trafic de test). Ajouter un cache normalisé (minuscules,
  accents, formulations proches) et un invalidation par version de corpus ; ne jamais cacher
  de décision d'action sensible.
- **Coût estimé pour 1 000 demandes** (hypothèses : 80 % `/chat` avec 3 appels LLM, 20 %
  `/ask` avec 1 appel ; ~2 500 tokens d'entrée et ~500 de sortie par `/chat`, ~1 400 / ~250
  par `/ask` ; tarif fournisseur petit modèle 0,15 $/M entrée et 0,60 $/M sortie) :
  - volume : ~2,28 M tokens d'entrée, ~0,45 M de sortie ;
  - coût fournisseur : ~0,34 $ + ~0,27 $ ≈ **~0,60 $ pour 1 000 demandes** (≈ 0,0006 $ par
    demande) avant cache ; avec 70 % de réponses servies par le cache Redis, ~**0,20 $** ;
  - auto-hébergé : 1 GPU L4 ~0,6–1,0 $/h peut traiter plusieurs centaines de milliers de
    tokens en quelques minutes ; à 1 000 demandes (~40 s de calcul utile à 25 req/s),
    coût marginal < 0,02 $, mais coût fixe de 1 500–3 000 $/mois pour 2 GPU répliqués et
    exploités 24/7 ; l'auto-hébergement devient intéressant au-delà de ~10–20 M de demandes
    par mois ou pour des contraintes de souveraineté.
  - embeddings : modèle local `fastembed` (CPU), coût marginal quasi nul ; prévoir ~0,8–1,3 Go
    de RAM par pod API.
  Ces montants sont des ordres de grandeur à recalculer avec le tarif négocié et la
  tokenisation réelle du modèle retenu.

### 5.4 Reprise, continuité et sécurité

- **RPO/RTO** : PostgreSQL PITR RPO ≤ 5 min / RTO ≤ 1 h ; Redis répliqué RPO ≤ 1 s /
  RTO ≤ 15 min (perte acceptable = cache, quotas et files à rejouer) ; API et worker sans
  état redéployés par Kubernetes en < 5 min ; fournisseur LLM alternatif ou vLLM de secours.
- **Sauvegardes** : snapshots PostgreSQL quotidiens + WAL continus, rétention 35 jours,
  export mensuel chiffré hors site ; Redis RDB/AOF vers un stockage objet ; tests de restauration
  et d'évacuation de zone documentés et réalisés trimestriellement.
- **Déploiements** : migrations expand/contract (colonnes ajoutées avec défaut, index
  `CONCURRENTLY`, jamais de `DROP` dans la même release que le code), Jobs Helm pré-upgrade,
  rollback applicatif par image précédente ; aucune migration destructive automatique.
- **Sécurité** : secrets via External Secrets / Sealed Secrets, jamais dans l'image ni la
  ConfigMap ; rotation JWT (`AUTH_JWT_SECRET`) et clés LLM ; journal d'audit append-only
  partitionné et vérifiable par chaînes ; chiffrement TLS Ingress + TLS interne Postgres/Redis ;
  images non root, rootfs lecture seule, NetworkPolicy et Pod Security `restricted`.

## 6. Limites connues de cette étape

- Les mesures ont été faites en **mode démo** (pas d'appel LLM réel) sur une **machine
  partagée** : la charge externe (load average 6–9) explique une partie de la latence et de la
  variance ; les chiffres de capacité sont des bornes basses.
- Le harnais complet n'utilise que le CPU et la mémoire comme métriques d'autoscaling dans le
  chart ; le scaling sur longueur de file `arq` (KEDA/adaptateur Prometheus) est décrit dans le
  plan mais pas encore câblé dans le cluster.
- Le test de charge ne couvre pas les parcours d'approbation humaine en masse (outils
  d'écriture), qui ajoutent des écritures et des verrous métier ; les tests fonctionnels
  couvrent ces parcours (`tests/test_agents.py`).
- Docker et Kubernetes ne sont pas exécutables dans cet environnement ; le chart Helm est
  validé statiquement (valeurs, équilibre des templates, contrats de sondes/sécurité/hooks)
  mais n'a pas été rendu par le binaire `helm` ni installé sur un cluster.
- Le client LLM résilient (retries, secours, quotas) et le job de rétention de l'audit sont
  livrés et testés avec de faux clients ; le disjoncteur Redis et l'archivage froid externe
  restent à câbler (voir `SUIVI.md`).
