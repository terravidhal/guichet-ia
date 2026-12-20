# 11 — Observabilité : logs JSON, traces, métriques, sondes

> Brique : savoir ce qui se passe en production (latence, erreurs, tokens, cache, approbations) sans exposer de secrets ni de PII, et laisser Kubernetes décider quand un pod est vivant ou prêt.
> Notions DataCamp reliées : LLMOps (surveillance, métriques, logs structurés), OpenAI API (tokens, latence, erreurs), LangChain (instrumentation), Pinecone/pgvector (durées de retrieval). MCP : non concerné.

## L'idée en 5 lignes

1. **Logs JSON structurés** sur stdout : chaque ligne contient `timestamp`, `level`, `service`, `environment`, `version`, `logger`, `message` expurgé, `trace_id`, `span_id`, `request_id` et des extras expurgés.
2. **Traces OpenTelemetry** : le middleware ASGI ouvre un span `SERVER` par requête HTTP, propage le `traceparent` W3C entrant, renvoie `x-trace-id` et `x-request-id`, et corrèle les logs/audits par `trace_id` ; en mode OTel activé, SQLAlchemy est instrumenté et les spans sont exportés en OTLP.
3. **Métriques Prometheus** exposées sur `/metrics` : requêtes HTTP, latence, décisions de rate limiting, RAG (requêtes, retrieval, génération, chunks indexés), appels LLM, runs d'agents, appels d'outils, approbations.
4. **Sondes** : `/health/live` et `/health` répondent `200` tant que le processus vit (sans dépendance) ; `/health/ready` vérifie PostgreSQL (`SELECT 1` + révision Alembic attendue) et Redis (`PING`) et répond `503` sinon ; le LLM n'est pas bloquant pour la readiness.
5. **Zone d'ombre assumée** : les spans métier fins (un span par nœud de graphe, par outil, par appel LLM) ne sont pas encore émis ; la finesse par étape vient de l'audit et des événements/logs corrélés par `trace_id`. La métrique `AGENT_ROUTE_CONFIDENCE` est déclarée mais pas encore alimentée. `/metrics` est protégé par `METRICS_TOKEN` (en-tête `Authorization: Bearer` ou `X-Metrics-Token`) ou, sans jeton, réservé aux appels directs depuis `METRICS_ALLOWED_NETWORKS` sans en-tête de proxy ; l'Ingress refuse `/metrics` et NetworkPolicy/ServiceMonitor sont fournis.

## Schéma

```text
Requête HTTP
  |  traceparent (W3C) éventuel
  v
ObservabilityMiddleware.__call__()
  |-- TraceContextTextMapPropagator.extract()
  |-- tracer.start_as_current_span("METHOD route", kind=SERVER)
  |-- ContextVar : trace_id, span_id, request_id (x-request-id ou uuid)
  |-- réponse : en-têtes x-request-id, x-trace-id
  |-- logs JSON : http_request (method, route, status, latency_ms, employee_pseudo)
  |-- Prometheus : guichet_http_requests_total, guichet_http_request_duration_seconds
  v
Handler FastAPI
  |-- logs applicatifs JSON (rag_ask_completed, agent_*, ...) avec trace_id
  |-- métriques métier : RAG_*, LLM_*, AGENT_*, RATE_LIMIT_*
  `-- audit_events (chaque étape, même trace_id)

Exploitation :
  /health/live  -> 200 sans dépendance
  /health/ready -> PostgreSQL (SELECT 1 + alembic_version == tête attendue) + Redis PING
                   -> 200 ready / 503 unavailable (composants détaillés dans le JSON)
  /metrics      -> generate_latest() Prometheus (404 si METRICS_ENABLED=false ; jeton ou réseau interne)
  OTLP          -> si OTEL_ENABLED=true : OTLPSpanExporter(BatchSpanProcessor) ; SQLAlchemy instrumenté
```

## Où c'est dans le code

Logs :
- `app/core/logging.py`
  - `_trace_id`, `_span_id`, `_request_id` (`ContextVar`), `set_trace_context()`, `get_trace_id()`, `get_span_id()`, `get_request_id()`.
  - `JsonFormatter.format()` : construit le dict JSON, applique `redact_text()` au message et `redact_mapping()` aux extras/exceptions ; `RESERVED_RECORD_KEYS` évite de dupliquer les champs standard.
  - `configure_logging()` : handler stdout JSON (ou texte si `LOG_JSON=false`), niveau `LOG_LEVEL`, coupe `uvicorn.access` et passe `httpx`/`httpcore`/`asyncpg` en WARNING.
- `app/api/middleware.py:ObservabilityMiddleware.__call__()` : span serveur, extraction/injection W3C, en-têtes, log `http_request`, métriques HTTP, nettoyage du contexte, `employee_pseudo = sha256(employee_id)[:12]` (jamais l'identifiant en clair), `span.update_name` avec la route réelle, statut `ERROR` si `>= 500`.

Traces OpenTelemetry :
- `app/core/telemetry.py:setup_telemetry()` : `Resource` (`service.name`, `deployment.environment`, `service.version`), `TracerProvider`, export OTLP gRPC si `OTEL_ENABLED=true` (`OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_INSECURE`), `SQLAlchemyInstrumentor().instrument(...)` si activé.
- `app/api/main.py` : appelle `setup_telemetry()`, passe le tracer au middleware.
- Limite actuelle : seuls le span HTTP du middleware et les spans SQLAlchemy (si OTel activé) sont émis ; pas de spans explicites par nœud LangGraph/outil/LLM.

Métriques Prometheus :
- `app/core/metrics.py` — `HTTP_REQUESTS_TOTAL`, `HTTP_REQUEST_DURATION_SECONDS`, `RATE_LIMIT_DECISIONS_TOTAL`, `RAG_QUERIES_TOTAL`, `RAG_RETRIEVAL_DURATION_SECONDS`, `RAG_GENERATION_DURATION_SECONDS`, `RAG_CHUNKS_INDEXED_TOTAL`, `LLM_CALLS_TOTAL`, `LLM_CALL_DURATION_SECONDS`, `AGENT_RUNS_TOTAL`, `AGENT_ROUTE_CONFIDENCE` (déclarée, non alimentée), `AGENT_TOOL_CALLS_TOTAL`, `AGENT_APPROVALS_TOTAL`.
- Émissions : `app/api/middleware.py` (HTTP), `app/core/rate_limit.py` (`RATE_LIMIT_DECISIONS_TOTAL`), `app/rag/service.py` (`RAG_QUERIES_TOTAL`, `RAG_RETRIEVAL_DURATION_SECONDS`), `app/rag/generator.py` (`RAG_GENERATION_DURATION_SECONDS`, `LLM_CALLS_TOTAL`, `LLM_CALL_DURATION_SECONDS`), `app/rag/ingest.py` (`RAG_CHUNKS_INDEXED_TOTAL`), `app/agents/graph.py` (`AGENT_RUNS_TOTAL`), `app/agents/tools.py` (`AGENT_TOOL_CALLS_TOTAL`), `app/agents/approvals.py` (`AGENT_APPROVALS_TOTAL`).
- `app/api/routes/health.py:metrics_endpoint()` : `generate_latest()` ou `404` si `metrics_enabled=false` ; route ajoutée hors schéma OpenAPI dans `app/api/main.py`.

Sondes :
- `app/api/routes/health.py`
  - `liveness()` sur `GET /health` et `GET /health/live` : statut, service, version, `llm_mode`.
  - `_check_database_component()` : `asyncio.timeout(3.0)`, `check_database()` (`SELECT 1`), `get_schema_revision()` comparée à `expected_schema_revision` (tête Alembic lue au démarrage par `_expected_schema_revision()` dans `app/api/main.py`).
  - `_check_redis_component()` : `redis.ping()` avec timeout `redis_socket_timeout_seconds`.
  - `readiness()` : `asyncio.gather` sur DB et Redis, `200` si tous `ok`, sinon `503` avec `components` (`ok`/`unavailable`/`outdated`) ; log `readiness_failed`.
- `app/db/session.py` — `check_database()`, `get_schema_revision()`.
- Console : `app/web/dashboard.py:load_dashboard_metrics()` compte runs, part autonome, approbations en attente, refus, latence moyenne (agrégats à la demande).
- Tests : `tests/test_health_auth.py` (`test_health_live_ready_and_metrics`, `test_readiness_is_503_when_redis_is_down`), `tests/test_redaction.py` (`test_json_formatter_contains_trace_id_and_redacts_extras`), `tests/test_traceability.py`.

## Ce qui se passe si on l'enlève

- **Sans logs structurés** : impossible de filtrer par `trace_id` ou `tenant` dans un agrégateur (Loki/ELK), et risque de PII dans stdout.
- **Sans métriques** : impossible de dimensionner les pods (HPA sur CPU/mémoire), de détecter une chute du cache RAG, une hausse de latence de génération ou un pic de refus/approbations.
- **Sans sondes** : Kubernetes enverrait du trafic à un pod qui n'a pas fini de charger le modèle ou dont la base schéma n'est pas à jour ; un redémarrage ne serait pas détecté.
- **Sans corrélation trace/audit** : le débogage d'un incident (un remboursement refusé, une réponse bizarre) demanderait de recouper à la main des logs non reliés.
- **Sans séparation live/ready** : coupler la liveness à Redis ferait redémarrer en boucle tous les pods pendant une panne Redis, aggravant la panne ; ici la liveness reste locale et la readiness signale l'indisponibilité.

## Deux exercices pratiques

### Exercice 1 — Lire les sondes, les en-têtes et les métriques

- **Modifier** : rien.
- **Lancer** : `make dev` dans un terminal, puis :
  ```bash
  curl -sI http://localhost:8000/health/live
  curl -s http://localhost:8000/health/ready
  curl -s http://localhost:8000/metrics | grep -E 'guichet_(http_requests_total|rag_queries_total|agent_runs_total|llm_calls_total)'
  ```
  Envoyez une requête `/chat` et regardez les en-têtes `x-trace-id`, `x-request-id` de la réponse ainsi que les lignes JSON dans le terminal de l'API.
- **Observer** : `/health/live` répond `200` sans toucher la base ; `/health/ready` détaille `database: ok`, `redis: ok` ; `/metrics` expose les compteurs. La ligne de log `http_request` contient le même `trace_id` que l'en-tête et l'événement d'audit, et les extras sensibles sont remplacés par `[REDACTED]`.

### Exercice 2 — Alimenter la métrique de confiance du routeur

- **Modifier** : dans `app/agents/graph.py`, importez `AGENT_ROUTE_CONFIDENCE` depuis `app.core.metrics`, puis dans `router_node`, juste après `confidence = float(decision.confidence)`, ajoutez :
  `AGENT_ROUTE_CONFIDENCE.labels(category=category.value).observe(confidence)`.
- **Lancer** : `.venv/bin/pytest tests/test_agents.py -q` puis quelques requêtes `/chat` et `curl -s http://localhost:8000/metrics | grep guichet_agent_route_confidence`.
- **Observer** : la métrique apparaît avec des buckets par catégorie et des compteurs `_count`/`_sum` ; la confiance n'est plus seulement dans l'audit, elle est agrégée pour un tableau de bord ou une alerte. Annulez ou gardez la modification selon votre exercice (elle est utile en production).

## Solutions

### Solution 1

`/health/live` appelle `liveness()` qui ne lit que `request.app.state.settings` : aucune dépendance réseau, donc un pod dont Redis est tombé reste vivant (mais pas prêt). `/health/ready` exécute en parallèle `_check_database_component()` (timeout 3 s, `SELECT 1`, `SELECT version_num FROM alembic_version` comparé à la tête Alembic) et `_check_redis_component()` (timeout court, `PING`). Si l'un échoue, `is_ready=False` et la réponse est `503` avec le détail des composants. Le middleware pose `trace_id` depuis le contexte du span OpenTelemetry (`format(span_context.trace_id, "032x")`) et l'ajoute aux en-têtes `x-trace-id`/`x-request-id`. Les métriques proviennent du registre par défaut de `prometheus_client` ; `/metrics` fait `generate_latest()`.

### Solution 2

`AGENT_ROUTE_CONFIDENCE` est un `Histogram` labellisé par `category`, déclaré dans `app/core/metrics.py`. L'observer dans `router_node` enregistre chaque routage, qu'il finisse en clarification ou non (à placer après le calcul de `category`/`confidence` et avant les retours d'erreur). Dans `/metrics`, on obtient `guichet_agent_route_confidence_count{category="..."}` et `..._sum`, et les buckets permettent de voir la part de demandes sous le seuil de 0,60. Vérifiez que le test existant de routage ne dépend pas des métriques globales ; en cas de test parallèle, utilisez le registre Prometheus par défaut sans réinitialiser les compteurs.

## 8 questions d'entretien

1. **Q : Différence entre liveness et readiness ?**
   **R :** La liveness dit si le processus doit être redémarré (ici : processus vivant, sans dépendance). La readiness dit s'il peut recevoir du trafic (ici : PostgreSQL accessible avec le bon schéma Alembic + Redis joignable). Une panne Redis rend le pod non prêt sans le faire redémarrer en boucle.
2. **Q : Pourquoi `/metrics` ne doit-il pas être public ?**
   **R :** Il expose la topologie, les volumes, les taux d'erreur et les noms de routes, utiles à un attaquant. Ici l'application exige un jeton (`METRICS_TOKEN`) s'il est configuré, sinon elle n'accepte qu'un appel direct depuis un réseau interne autorisé ; l'Ingress refuse `/metrics` et une NetworkPolicy limite les sources. Le code prévoit aussi `METRICS_ENABLED=false`.
3. **Q : Comment un log, une trace et un événement d'audit sont-ils reliés ?**
   **R :** Par le `trace_id` : le span OpenTelemetry du middleware le génère (ou reprend le `traceparent` entrant), le stocke dans un `ContextVar`, `JsonFormatter` l'écrit dans chaque log, les événements d'audit le reçoivent en paramètre, et la réponse HTTP renvoie `x-trace-id`.
4. **Q : Comment évite-t-on les PII et secrets dans les logs ?**
   **R :** `JsonFormatter` applique `redact_text()` au message et `redact_mapping()` aux extras ; `redact_mapping()` masque les clés contenant `password`, `secret`, `token`, `api_key`, `iban`, etc. et remplace les motifs PII par des marqueurs. Les clés `SecretStr` de configuration ne sont jamais journalisées.
5. **Q : Pourquoi un log JSON plutôt qu'un log texte ?**
   **R :** Pour être ingéré et filtré sans regex par un agrégateur (Loki, ELK, Cloud Logging) : champs `trace_id`, `route`, `status`, `latency_ms` interrogeables. Le texte reste possible avec `LOG_JSON=false` pour le développement.
6. **Q : Quelles métriques regarderiez-vous en premier en production ?**
   **R :** Latence HTTP p95/p99 par route, taux de 5xx, `guichet_rate_limit_decisions_total{outcome}`, `guichet_rag_queries_total{cache}` (taux de hit), `guichet_llm_calls_total{outcome}` et `guichet_llm_call_duration_seconds`, `guichet_agent_runs_total{status}` (escalades/refus), approbations en attente et durée des jobs arq. Les métriques de pool SQL/Redis sont à ajouter via les exporters standard.
7. **Q : Pourquoi les spans OTel ne couvrent-ils pas chaque nœud du graphe ?**
   **R :** C'est une limite actuelle : le middleware crée un span par requête et SQLAlchemy est auto-instrumenté, mais les nœuds/tools/LLM ne créent pas de spans enfants explicites. La traçabilité fine est dans `audit_events` et les logs. L'ajout de spans manuels autour des nœuds est une amélioration identifiée.
8. **Q : Pourquoi ne pas rendre la readiness dépendante du LLM ?**
   **R :** Parce que l'application doit rester disponible en mode démo ou en escalade humaine même si le fournisseur LLM est en panne. La disponibilité du LLM est une dégradation fonctionnelle (fail-closed), pas une raison de retirer le pod du service.

## Lien avec le parcours DataCamp Associate AI Engineer for Developers

- **LLMOps** : logs, métriques, traces, sondes et dashboard sont le socle de l'exploitation d'un service IA ; le chapitre relie directement instrumentation et décisions d'exploitation.
- **OpenAI API** : les compteurs `LLM_CALLS_TOTAL`, `LLM_CALL_DURATION_SECONDS` et les jetons dans l'audit/logs permettent de surveiller latence, erreurs et coût des appels.
- **LangChain** : LangSmith/callbacks sont l'équivalent managé de l'observabilité de chaînes ; ici l'instrumentation est maison (middleware, ContextVar, métriques) et ne dépend d'aucun SaaS.
- **Embeddings / Pinecone** : `RAG_RETRIEVAL_DURATION_SECONDS`, `RAG_QUERIES_TOTAL{cache}`, `RAG_CHUNKS_INDEXED_TOTAL` mesurent l'index et son cache ; un index externe demanderait aussi ses propres métriques de latence/erreur.
- **MCP** : si des outils MCP étaient ajoutés, il faudrait tracer et métrer leurs appels (durée, erreurs) comme `AGENT_TOOL_CALLS_TOTAL` le fait pour les outils internes.
