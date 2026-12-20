# 15 — Montée en charge et tenue en charge

> Brique : comprendre ce qui limite le débit, ce qui a été optimisé, ce qui a été mesuré (Locust) et comment passer à l'échelle sans casser l'architecture sans état.
> Notions DataCamp reliées : LLMOps (capacité, coûts, exploitation), OpenAI API (latence/coût des appels, cache, rate limits), embeddings (modèle local en mémoire), Pinecone (base vectorielle managée vs pgvector), LangChain/MCP (non concernés par les mesures).

## L'idée en 5 lignes

1. L'application est sans état et se scale horizontalement : le débit d'une instance est limité par un cœur CPU (un processus `uvicorn`, un event loop), pas par un état local.
2. Trois mesures Locust versionnées (`loadtests/results/`) documentent le chemin : `baseline-50` (7,8 req/s, 8,4 % d'échecs, goulots de verrous), `final-50` (23,1 req/s, 0 échec, p95 3,4 s) et `final-200` (27,9 req/s, 0 échec, p95 13 s, RSS total max 2 863 Mo < 4 Go), avec 2 instances API + worker, en mode démo à 180 ms de LLM simulé.
3. Les gains viennent d'optimisations structurelles : audit éclaté en 4 096 chaînes avec append PL/pgSQL groupé, checkpointer PostgreSQL parallèle et sélectif, sessions SQL courtes, persistance paresseuse, N+1 corrigés, index ciblés, embeddings préchargés, cache RAG invalidé à l'ingestion.
4. À 200 utilisateurs, le débit plafonne à ~28 req/s pour 2 instances : la latence monte (file d'attente dans l'event loop) mais aucune requête n'échoue ; la capacité se gagne par réplicas (~10–15 req/s par pod API, donc ~10–12 réplicas pour 200 utilisateurs à p95 < 2 s) et par PgBouncer au-delà de 3 pods.
5. Les coûts et la continuité sont chiffrés dans `docs/ECHELLE.md` : ~0,60 $ pour 1 000 demandes avant cache, ~0,20 $ avec 70 % de cache, PostgreSQL managé + PITR (RPO ≤ 5 min, RTO ≤ 1 h), Redis répliqué/Cluster, archivage audit 5 ans ; limites : mesures en mode démo sur machine partagée, pas de rafale d'écritures/approbations dans le harnais, pas d'autoscaling sur file `arq` câblé.

## Schéma

```text
                  répartiteur / Service K8s (round-robin, sans sticky session)
                         |                         |
                  +------v------+           +------v------+
                  | API pod #1  |           | API pod #2  |   ... N pods (HPA CPU/mémoire)
                  | uvicorn 1   |           | uvicorn 1   |
                  | event loop  |           | event loop  |
                  +------+------+           +------+------+
                         |                         |
        pool SQL 8+12 (SQLAlchemy/asyncpg) + checkpointer 12 (psycopg)
                         |                         |
                         +-----------+-------------+
                                     v
             PostgreSQL + pgvector (HA, réplicas lecture, PgBouncer, PITR)
             Redis (cache RAG, rate limit Lua, verrous/idempotence, file arq)
                                     |
                              +------v------+
                              | worker arq  |  (1–N, jobs ingestion/réindexation)
                              +-------------+

Goulots mesurés et leviers :
  verrou d'audit global     -> 4 096 chaînes + audit_append() en lot (1 aller-retour)
  verrou checkpointer       -> 12 savers parallèles, durability="exit", checkpoint si HITL
  sessions SQL tenues       -> auth lit l'employé puis ferme ; RAG ferme avant génération
  N+1 SQL                   -> une requête clients pour paiements, jointure ticket+client
  embeddings                -> warmup, 1 thread ONNX, executor dédié, cache partagé
  Argon2 sur l'event loop   -> asyncio.to_thread
  débit d'une instance      -> 1 cœur saturé : ajouter des réplicas (HPA), PgBouncer
```

## Où c'est dans le code

Configuration et moteur :
- `app/api/main.py` — `lifespan` crée un moteur SQLAlchemy borné, Redis, embedder préchargé, RAG, checkpointer, registre d'outils, graphe, `AgentService`.
- `app/db/session.py:create_db_engine()` — `pool_size=DB_POOL_SIZE` (8), `max_overflow=DB_MAX_OVERFLOW` (12), `pool_timeout`, `pool_recycle`, `pool_pre_ping` (false par défaut), `command_timeout`, `statement_timeout` (5000 ms), `lock_timeout` (4000 ms).
- `app/api/deps.py:get_current_employee()` — session courte pour relire l'employé, fermée avant le handler ; rate limiting Redis.
- `app/agents/checkpoint.py` — `PooledAsyncPostgresSaver` (12 `AsyncPostgresSaver` sur un pool psycopg `AGENT_CHECKPOINT_POOL_SIZE`), `aput()` ne persiste que les checkpoints `branch:to:human_approval`, `aput_writes()` ignore le reste.
- `app/agents/service.py` — `durability="exit"` sur les `ainvoke`, persistance paresseuse via `ensure_run_started()` (`app/agents/persistence.py`), `_persist_run_outcome()` unique transaction finale.
- `app/audit/service.py` — `collect_audit_events()` (ContextVar), `record_audit_events()` regroupé par chaîne, `chain_id_for_trace()` et `AUDIT_CHAIN_COUNT = 4096`, `audit_append()` PL/pgSQL (migration `0007`), retournement à 256 (0006) puis 4 096 (0008) chaînes, index et têtes dans migrations `0005`–`0008`.
- `app/agents/tools.py` — `_get_payment_status()` charge les clients en une requête pour les rôles d'agence ; `_load_ticket()` fait une jointure `tickets`+`clients` ; index `CONCURRENTLY` dans `0005_audit_chain_shards.py` (`payments(ticket_id, created_at)`, `payments(bet_reference) WHERE NOT NULL`, `clients(email)`).
- `app/rag/embeddings.py` — `LocalEmbedder` avec `ThreadPoolExecutor(max_workers=1)` dédié, `warmup()`, thread ONNX limité (`EMBEDDING_THREADS=1`).
- `app/rag/ingest.py` — `_invalidate_answer_cache()` à chaque changement ; écritures par document en transaction courte.
- `app/api/routes/auth.py` — `asyncio.to_thread(verify_password, ...)` pour Argon2, `last_login_at` flushé avant l'audit.
- `app/core/config.py` — valeurs des pools, timeouts, `demo_llm_latency_ms`, `agent_checkpoint_pool_size`, `rate_limit_*`, `embedding_threads`.

Mesures et documentation :
- `loadtests/locustfile.py` — 4 `POST /chat` pour 1 `POST /ask`, authentification par utilisateur virtuel, alternance entre les deux instances, 30 % de questions suffixées d'une référence unique pour contourner le cache RAG.
- `loadtests/run_load.py` — recrée une base éphémère `guichet_ia_loadtest` et Redis DB 14, crée un employé par utilisateur virtuel (`--users`), lance 2 `uvicorn` (ports 8011/8012) + 1 worker arq, lance Locust, mesure CPU/RSS/PostgreSQL/Redis chaque seconde, coupe à 3 800 Mo de RSS total (`MAX_TOTAL_RSS_MB`), arrête tous les processus dans `finally`, écrit `loadtests/results/<label>.json`.
- `loadtests/results/baseline-50.json`, `final-50.json`, `final-200.json`.
- `docs/ECHELLE.md` — protocole, tableaux avant/après, goulots et corrections, capacité estimée, plan production (PgBouncer, réplicas lecture, PITR, Redis Cluster, KEDA, chiffrage).
- `deploy/helm/guichet-ia/templates/hpa.yaml` et `deploy/k8s/hpa.yaml` — HPA CPU/mémoire ; `values-prod.yaml` : 3 réplicas min, HPA 3→20, PDB 2, anti-affinité requise.
- `Makefile` — `loadtest-50`, `loadtest-200` (durée 45 s, `--unique-rate 0.3`).

## Ce qui se passe si on l'enlève

- **Sans audit shardé/groupé** : le verrou global d'audit sérialise les écritures ; le baseline montrait 24 connexions en attente de verrou et 29 échecs sur 347 requêtes à 50 utilisateurs.
- **Sans checkpointer parallèle et sélectif** : un `asyncio.Lock` unique par processus sérialise les checkpoints, et deux écritures WAL par requête même sans approbation.
- **Sans sessions courtes et persistance paresseuse** : une connexion du pool reste tenue pendant tout le graphe et les appels LLM ; le pool s'épuise et les timeouts explosent.
- **Sans corrections N+1 et index** : chaque `/chat` paie des requêtes SQL inutiles et des scans ; la latence augmente avec la taille des données.
- **Sans warmup des embeddings** : le premier appel charge le modèle ONNX (et éventuellement le télécharge), créant un pic de latence et de mémoire juste après le démarrage.
- **Sans test de charge ni plan de capacité** : impossible de savoir combien de pods prévoir, où est le goulot (CPU event loop vs base vs verrous) ni quel coût LLM attendre.

## Deux exercices pratiques

### Exercice 1 — Lire les résultats de charge versionnés

- **Modifier** : rien.
- **Lancer** :
  ```bash
  jq '{label, users, locust: .locust.aggregate, rss_max_mb: .processes.total_rss_mb_max}' loadtests/results/final-200.json
  jq '{label, users, locust: .locust.aggregate}' loadtests/results/baseline-50.json
  ```
- **Observer** : comparez `requests`, `failures`, `requests_per_second`, `p95_ms` ; vérifiez que `final-200` a 0 échec malgré un p95 de 13 s, signe de saturation CPU sans rejet. Repérez la part de `/chat` (800 requêtes) vs `/ask` (206) et `/auth/token` (200).

### Exercice 2 — Lancer un petit essai de charge et vérifier le nettoyage

- **Modifier** : rien ; choisissez un petit profil pour rester sous 4 Go.
- **Lancer** : `timeout 180 .venv/bin/python loadtests/run_load.py --label essai-20 --users 20 --duration 15 --spawn-rate 5 --unique-rate 0.3`.
- **Observer** : le script recrée la base `guichet_ia_loadtest`, démarre 2 API + worker, exécute Locust, affiche un résumé JSON et écrit `loadtests/results/essai-20.json` ; à la fin, aucun processus `uvicorn`/`arq`/`locust` ne doit rester actif (`ps`). Supprimez le fichier de résultat temporaire si vous ne le versionnez pas.

## Solutions

### Solution 1

`final-200.json` contient l'agrégat Locust (`requests: 1206`, `failures: 0`, `requests_per_second: ~27,9`, `p95_ms: 13000`, `p99_ms: 19000`) et des métriques de ressources (RSS max total ~2 863 Mo, CPU, PostgreSQL, Redis). `baseline-50.json` montre `347` requêtes, `29` échecs (`8,4 %`), `7,8 req/s`, p95 4,8 s : les échecs venaient du verrou d'audit global et de la mise à jour concurrente d'un même compte employé partagé. `final-50.json` montre `1 030` requêtes, `0` échec, `23,1 req/s`, p95 3,4 s. Les clés exactes se lisent avec `jq keys` ; les tableaux récapitulatifs sont dans `docs/ECHELLE.md` § 2.

### Solution 2

Le harnais `run_load.py` recrée la base et Redis de test, crée `users` employés virtuels, démarre les deux instances `uvicorn` et le worker, lance Locust en sous-processus, surveille les processus et la mémoire, puis dans `finally` arrête tous les enfants et supprime la base temporaire (sauf `--keep-temp`). Le RSS total est comparé à `MAX_TOTAL_RSS_MB = 3800` ; si dépassé, le test s'arrête avec `aborted_for_memory`. Un essai 20 utilisateurs / 15 s suffit pour voir le mécanisme sans approcher la limite mémoire. Vérifiez après coup avec `ps -ef | grep -E 'uvicorn|arq|locust'` (aucun processus résiduel).

## 8 questions d'entretien

1. **Q : Quel est le principal facteur limitant d'une instance API ?**
   **R :** Le CPU d'un cœur : un processus `uvicorn` = un event loop Python. Avec 2 instances, le débit mesuré plafonne vers 28 req/s ; les opérations CPU (sérialisation, graphe, hachage, Argon2 délégué en thread, embeddings en thread dédié) et les attentes SQL/Redis déterminent la latence. On scale par réplicas, pas en empilant des workers dans un conteneur.
2. **Q : Pourquoi le baseline à 50 utilisateurs avait-il des échecs ?**
   **R :** Le verrou consultatif global du journal d'audit sérialisait toutes les écritures (24 connexions en attente), et le harnais partageait un seul compte employé, dont la ligne `last_login_at` était mise à jour concurremment. Corrections : 4 096 chaînes d'audit + `audit_append()` en lot, flush avant l'audit, employés distincts par utilisateur virtuel.
3. **Q : Comment le checkpointer a-t-il été optimisé ?**
   **R :** `AsyncPostgresSaver` possède un `asyncio.Lock` global ; `PooledAsyncPostgresSaver` crée 12 savers sur un pool psycopg partagé. De plus, `durability="exit"` réduit les checkpoints intermédiaires et `aput()` ne conserve que les runs sur la branche `branch:to:human_approval`, seuls cas repris plus tard.
4. **Q : Pourquoi la persistance paresseuse du run et de la conversation ?**
   **R :** La plupart des requêtes ne font aucune écriture d'outil ; créer conversation + run avant le graphe coûtait une transaction et un commit par `/chat`. Désormais `_persist_run_outcome()` écrit tout dans l'unique transaction finale ; les chemins qui écrivent avant (outils, approbations) appellent `ensure_run_started()`.
5. **Q : Combien de réplicas pour 200 utilisateurs avec p95 < 2 s ?**
   **R :** Estimation dans `docs/ECHELLE.md` : ~10–15 req/s par pod API selon CPU et cache miss, donc 10 à 12 réplicas API (plage HPA 3–20) sur des nœuds dédiés, avec PgBouncer devant PostgreSQL au-delà de 3 pods et Redis Cluster/HA. Les mesures sur machine partagée sont pessimistes ; à valider par un test de charge sur l'infrastructure cible.
6. **Q : Comment réduire le coût LLM ?**
   **R :** Le cache exact Redis des réponses RAG (clé = question normalisée + paramètres) absorbe les questions récurrentes (hypothèse 70 % → coût ~0,20 $ au lieu de ~0,60 $ pour 1 000 demandes) ; mise en cache uniquement des réponses non sensibles (jamais d'action), plafond `max_tokens`, `temperature=0`, suivi des tokens dans l'audit et les métriques. À très fort volume, auto-héberger via vLLM devient intéressant (~10–20 M de demandes/mois).
7. **Q : Qu'est-ce qui n'est pas testé en charge ?**
   **R :** Le mode live avec un vrai LLM (latence et erreurs réelles), les rafales d'écritures/approbations (outils sensibles), la panne Redis/PostgreSQL, et l'autoscaling Kubernetes réel. Le harnais est en mode démo avec latence simulée et 30 % de cache miss.
8. **Q : Quelles optimisations reste-t-il à faire ?**
   **R :** Scaling KEDA sur la longueur de la file `arq` (décrit, pas câblé), PgBouncer en production, réplicas lecture pour audit/dashboard, pool de connexions par pod ajusté, éventuellement cache sémantique, et suppression des agrégats dashboard à la demande si le volume devient élevé.

## Lien avec le parcours DataCamp Associate AI Engineer for Developers

- **LLMOps** : ce chapitre est la boucle complète mesure → goulot → correction → nouvelle mesure → dimensionnement ; il montre aussi le coût et les RPO/RTO.
- **OpenAI API** : latence, retries, tokens, cache de réponses et coût par requête sont les paramètres d'échelle d'un service LLM ; le mode démo avec latence simulée permet de tester la plomberie sans budget API.
- **Embeddings** : le modèle local consomme ~0,8–1,3 Go de RAM par pod API et un thread CPU ; c'est une contrainte de dimensionnement différente d'un embedding SaaS.
- **Pinecone** : une base vectorielle managée déporterait la montée en charge vectorielle ; ici pgvector suit PostgreSQL (PgBouncer, réplicas, index HNSW) et la capacité se planifie avec le reste.
- **LangChain / MCP** : non concernés par les goulots mesurés en mode démo ; en live, la latence des appels LLM dominerait et imposerait plus de réplicas ou un fournisseur plus rapide.
