# 09 — File de tâches et worker (`arq` + Redis)

> Brique : sortir les travaux longs (ingestion et réindexation du corpus) du processus HTTP et les exécuter dans un worker séparé, avec reprise et idempotence.
> Notions DataCamp reliées : LLMOps (traitements asynchrones, reprise après échec), embeddings (calcul lourd hors requête), Pinecone (réindexation), OpenAI API (non concerné ici), LangChain (non concerné), MCP (non concerné).

## L'idée en 5 lignes

1. La file de tâches est **arq** sur Redis (`ARQ_QUEUE_NAME`, par défaut `guichet:jobs`) ; un déploiement `worker` distinct exécute `python -m arq app.worker.WorkerSettings`.
2. Le seul job métier livré aujourd'hui est `ingest_corpus_job(force=False)` : il calcule les embeddings hors transaction et persiste chaque document dans une transaction courte et atomique.
3. Le job est **idempotent** : sans `force`, un document déjà actif avec le même SHA-256 et des chunks est ignoré ; avec `force=True` (réindexation), les chunks de la version sont remplacés et le cache Redis des réponses RAG est invalidé.
4. Un crash du worker ne perd pas le travail : arq relance le job (`ARQ_MAX_TRIES=3`, `ARQ_JOB_TIMEOUT_SECONDS=600`) et l'ingestion reprend proprement car chaque document est écrit dans sa propre transaction.
5. Le worker n'a aucun état partagé avec l'API en dehors de PostgreSQL et Redis : il lit la même configuration d'environnement et peut tourner sur une autre machine ou un autre pod.

## Schéma

```text
API (processus HTTP)                    Worker (processus séparé)
  |  python -m app.rag.ingest --enqueue   |  python -m arq app.worker.WorkerSettings
  |        |                              |   startup(): configure_logging,
  |        v                              |     engine PostgreSQL, session_factory,
  |  jobs.enqueue_ingestion()             |     LocalEmbedder (cache .cache/fastembed)
  |        |  Redis pool arq               |
  |        `-- enqueue_job("ingest_corpus_job", force) --> [ Redis: guichet:jobs ] --> ingest_corpus_job(ctx)
  |                                                                  |  trace_id = job_id (si 32 hex)
  |                                                                  |  ingest_corpus(settings, session_factory, embedder, force)
  |                                                                  |    |-- lire corpus/*.md (SHA-256)
  |                                                                  |    |-- si déjà actif + mêmes chunks + même SHA -> skip
  |                                                                  |    |-- chunker + embedder hors transaction
  |                                                                  |    `-- _persist_document() transaction courte
  |                                                                  |          archive anciennes versions, remplace chunks, active version
  |                                                                  `-- log JSON rag_ingest_job_completed
  |                                                                  (shutdown : embedder.close(), engine.dispose())
  v
PostgreSQL (documents, chunks, vecteurs)  <-- même base -->  PostgreSQL
Redis (file arq, cache réponses RAG invalidé après changement)
```

## Où c'est dans le code

- `app/worker.py`
  - `startup(ctx)` : `configure_logging`, crée l'engine PostgreSQL, `session_factory`, `LocalEmbedder` et les place dans `ctx`.
  - `shutdown(ctx)` : ferme l'embedder et dispose l'engine.
  - `WorkerSettings` : `functions = [ingest_corpus_job]`, `queue_name = ARQ_QUEUE_NAME`, `max_jobs = ARQ_MAX_JOBS` (10), `job_timeout = ARQ_JOB_TIMEOUT_SECONDS` (600), `max_tries = ARQ_MAX_TRIES` (3), `redis_settings = RedisSettings.from_dsn(REDIS_URL)`.
- `app/rag/jobs.py`
  - `ingest_corpus_job(ctx, force=False)` : dérive `trace_id` du `job_id` (UUID 32 caractères hexadécimal ou nouveau UUID), appelle `set_trace_context()`, utilise le `session_factory`/`embedder` du `ctx` (ou en crée/dispose si absents : utile pour les tests et l'invocation directe), appelle `ingest_corpus()`, loggue les compteurs.
  - `enqueue_ingestion(settings, force=False)` : ouvre un pool arq (`create_pool(RedisSettings.from_dsn(...))`), appelle `pool.enqueue_job("ingest_corpus_job", force, _queue_name=settings.arq_queue_name)`, referme le pool.
- `app/rag/ingest.py`
  - `ingest_corpus(settings, session_factory, *, embedder=None, force=False)` : boucle sur `corpus/*.md`, `_has_active_chunks()`, `chunk_markdown()`, `embed_documents()`, `_persist_document()`, `_invalidate_answer_cache()`.
  - `_persist_document()` : une transaction par document ; archive les autres versions actives, met à jour/crée `Document`, supprime les `Chunk` de la version cible, insère les nouveaux.
  - `_main()` : CLI `python -m app.rag.ingest [--force] [--enqueue]` ; sans `--enqueue`, exécute l'ingestion en ligne ; avec `--enqueue`, appelle `enqueue_ingestion()` et imprime `{"status": "queued", "job_id": ...}`.
- `app/core/config.py` — `arq_queue_name`, `arq_max_jobs`, `arq_job_timeout_seconds`, `arq_max_tries`, `redis_url`.
- `Makefile` — `worker` (`python -m arq app.worker.WorkerSettings`), `ingest` (en ligne), `ingest-async` (`python -m app.rag.ingest --enqueue`), `reindex` (`--force`).
- `docker-compose.yml` — service `worker` avec `command: ["python", "-m", "arq", "app.worker.WorkerSettings"]`, dépend de `postgres`, `redis` et du service `migrate` terminé.
- `deploy/k8s/worker-deployment.yaml` et `deploy/helm/guichet-ia/templates/deployment-worker.yaml` — déploiement séparé, même ConfigMap et Secret que l'API, sondes et ressources dédiées.
- Tests : `tests/test_rag.py` — `test_arq_ingest_job_is_idempotent` (appelle `ingest_corpus_job` avec un `ctx` simple et vérifie qu'un second passage saute les documents), `test_ingestion_is_idempotent_and_stores_embeddings`, `test_new_document_version_archives_old_chunks`.

## Ce qui se passe si on l'enlève

- **Sans worker séparé** : une réindexation lancée dans une route HTTP bloquerait un processus API pendant plusieurs secondes ou minutes ; un redémarrage perdrait le travail, et l'API ne pourrait pas rester réactive sous charge.
- **Sans file Redis** : impossible de déclencher le travail depuis un pod et de le faire exécuter par un autre ; pas de suivi, pas de nouvelles tentatives.
- **Sans idempotence** : un job relancé après crash recréerait des chunks en double ou laisserait un document actif sans chunks ; les foreign keys et les index uniques finiraient par bloquer.
- **Sans écriture atomique par document** : une recherche concurrente pourrait voir une version à moitié remplacée (anciens et nouveaux chunks mélangés), donc citer un règlement incohérent.
- **Sans arrêt propre (`shutdown`)** : l'embedder laisserait son thread/ONNX actif et le pool PostgreSQL serait abandonné à chaque redémarrage.

## Deux exercices pratiques

### Exercice 1 — Envoyer l'ingestion dans la file

- **Modifier** : rien.
- **Lancer** : dans un terminal `make worker` (ou `.venv/bin/python -m arq app.worker.WorkerSettings`) ; dans un autre, lancez :
  ```bash
  .venv/bin/python -m app.rag.ingest --enqueue --force
  ```
- **Observer** : la commande affiche immédiatement `{"status": "queued", "job_id": "..."}` et rend la main. Dans les logs du worker, vous voyez `rag_ingest_job_completed` avec `documents_indexed`, `chunks_indexed`, et le cache Redis des réponses RAG a été vidé (une question `/ask` n'est plus `cached=true` juste après).

### Exercice 2 — Constater qu'un job attend le worker

- **Modifier** : rien ; il faut juste arrêter le worker.
- **Lancer** : arrêtez le worker (Ctrl+C), enqueuez un job `--force`, puis redémarrez le worker.
- **Observer** : tant que le worker est arrêté, la commande `--enqueue` rend la main et aucune écriture n'a lieu ; à son redémarrage, arq dépile le job et exécute l'ingestion. Relancez ensuite une ingestion normale : les documents inchangés sont sautés (`documents_skipped=17`). C'est la preuve de la reprise et de l'idempotence.

## Solutions

### Solution 1

`enqueue_ingestion()` ouvre un pool arq sur `REDIS_URL`, pousse un message dans la liste arq de la file `guichet:jobs` avec le nom de fonction `"ingest_corpus_job"` et l'argument `force=True` (passé en positionnel dans `enqueue_job`), puis referme le pool. Le worker, au démarrage, s'abonne à la même file (`queue_name = ARQ_QUEUE_NAME`) et à la même base Redis ; il exécute `ingest_corpus_job(ctx, force=True)`. `startup()` fournit `settings`, `session_factory` et `embedder` dans `ctx`. Le job calcule les vecteurs hors transaction puis `_persist_document()` remplace les chunks version par version ; à la fin, `_invalidate_answer_cache()` supprime les clés `guichet:rag:answer:*`.

### Solution 2

Redis conserve le message du job même sans worker : arq ne le retire qu'après exécution réussie (ou échec définitif). Chaque document est dans une transaction propre (`_persist_document`), donc un arrêt brutal au milieu laisse les documents déjà traités complets et les autres dans leur état précédent. Au redémarrage, `job_timeout` et `max_tries` encadrent l'exécution ; `ingest_corpus()` revérifie `_has_active_chunks()` et le SHA-256 pour ne pas refaire le travail déjà fait. Avec `force=False`, un corpus inchangé donne `documents_skipped=17` et `documents_indexed=0`.

## 8 questions d'entretien

1. **Q : Pourquoi ne pas utiliser `BackgroundTasks` de FastAPI ?**
   **R :** Le traitement vit dans le processus HTTP : il est perdu au redémarrage, il bloque une connexion/worker si mal utilisé, il n'est pas partagé entre réplicas et il n'y a ni reprise ni suivi. arq stocke le job dans Redis et un worker dédié le consomme.
2. **Q : Pourquoi arq plutôt que Celery ?**
   **R :** arq est asyncio natif, léger, et s'appuie sur Redis déjà présent. Celery + RabbitMQ ajouterait un broker et un modèle de workers plus lourd pour un seul type de job ici. Le choix reste réversible car le job est isolé dans `app/rag/jobs.py`.
3. **Q : Pourquoi un worker séparé pour l'ingestion ?**
   **R :** Parce que le calcul d'embeddings et l'écriture de chunks sont lourds et ne doivent pas dégrader la latence de `/chat` et `/ask` ; le worker peut aussi être scalé indépendamment sur la longueur de file.
4. **Q : Comment le job est-il idempotent ?**
   **R :** `_has_active_chunks()` vérifie l'existence du document actif et de ses chunks, et le SHA-256 du fichier confirme que le contenu n'a pas changé ; avec `force=True`, les chunks de la version active sont supprimés et réinsérés dans la même transaction.
5. **Q : Que se passe-t-il si le worker plante pendant l'ingestion ?**
   **R :** arq relance le job jusqu'à `max_tries` ; les documents déjà persistés sont complets (une transaction par document), les autres seront refaits. Au pire, la réindexation reprend depuis le début, ce qui est sûr mais coûteux ; aucune version partielle n'est activée.
6. **Q : Pourquoi invalider le cache des réponses RAG après ingestion ?**
   **R :** Parce qu'une réponse en cache peut citer un ancien chunk ou un ancien texte. Les autres clés ne sont pas touchées ; le cache est un simple accélérateur, la base reste la vérité.
7. **Q : Comment déployer le worker ?**
   **R :** Même image que l'API, commande `python -m arq app.worker.WorkerSettings`, même configuration/secret. En compose c'est le service `worker` ; en Kubernetes c'est un Deployment séparé (`worker-deployment.yaml`, chart Helm `deployment-worker.yaml`) sans port HTTP.
8. **Q : Quels jobs manquent encore ?**
   **R :** L'ingestion/réindexation et la rétention de l'audit existent : `audit_retention_job` est planifié en cron arq à 02 h (`WorkerSettings.cron_jobs`) et crée les partitions futures puis purge les échues avec trace et ancres. L'archivage froid externe reste à ajouter. Les migrations Alembic sont un Job distinct (Compose `migrate`, Kubernetes `migrate-job.yaml`), pas un job arq.

## Lien avec le parcours DataCamp Associate AI Engineer for Developers

- **LLMOps** : file de tâches, worker séparé, reprise sur crash, timeouts, max_tries, logs structurés et invalidation de cache sont les briques d'exploitation d'un pipeline IA.
- **Embeddings** : le gros du travail du worker est le calcul d'embeddings locaux `fastembed` et le remplacement des chunks/vecteurs.
- **Pinecone** : en cas de réindexation d'un index managé, le même schéma s'applique (job idempotent, version de document, bascule atomique, invalidation de cache) ; ici l'index est dans PostgreSQL.
- **OpenAI API** : non utilisé pour l'ingestion (embeddings locaux), mais un futur job d'évaluation live ou de traitement par lots pourrait suivre le même modèle worker.
- **LangChain / MCP** : non concernés par cette brique ; le worker ne sert pas d'outil aux agents.
