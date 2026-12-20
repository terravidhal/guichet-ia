# 07 — Traçabilité et audit

> Brique : reconstituer chaque demande étape par étape, conserver un journal infalsifiable en ajout seul et exposer une lecture filtrée aux superviseurs.
> Notions DataCamp reliées : LLMOps (observabilité, audit, reproductibilité), OpenAI API (traces d'appels et tokens), LangChain (callbacks/étapes), MCP (traçabilité des outils). Embeddings/Pinecone : les recherches RAG sont auditées avec leurs citations.

## L'idée en 5 lignes

1. Chaque requête HTTP reçoit un `trace_id` (issu du span OpenTelemetry ou généré), propagé dans les logs JSON, les événements d'audit, les réponses API et la console (`x-trace-id`, `trace_id`).
2. Les nœuds du graphe, le RAG, les outils et les approbations émettent des `AuditEntry` typées ; elles sont **collectées** par requête dans un `ContextVar` puis écrites en un seul lot transactionnel à la fin (`collect_audit_events` / `record_audit_events`).
3. `audit_events` est partitionnée par mois sur `created_at`, en ajout seul (un trigger refuse `UPDATE`/`DELETE`), et chaînée par SHA-256 : chaque événement contient `prev_hash` et `event_hash = sha256(prev_hash | payload canonique expurgé | created_at)`.
4. Pour tenir la charge, la chaîne est éclatée en **4 096 chaînes indépendantes** (`chain_id = sha256(trace_id) mod 4096`) ; une fonction PL/pgSQL `audit_append()` verrouille la tête de chaîne, calcule les hash et insère le lot en un aller-retour.
5. `GET /audit` (scope `superviseur` ou `admin`) lit les événements expurgés avec filtres (`trace_id`, `actor`, `action`, `subject_type`, `subject_id`, `since`, `until`) et pagination bornée ; la console `/ui/trace/{run_id}` reconstruit le parcours lisible.

## Schéma

```text
Requête HTTP
  |  ObservabilityMiddleware : trace_id + span OTel + ContextVar
  v
collect_audit_events()  (ContextVar liste)
  |-- nœud intake : guardrail.input, agent.intake
  |-- routeur : agent.routed
  |-- RAG : retrieval.search
  |-- outils : tool.<nom>, tool.denied
  |-- approbations : approval.requested / approved / rejected / expired / invalidated / executed
  |-- verify : guardrail.output
  `-- fin : agent.response, agent.run_finished, agent.conformity_alert
  v
_persist_run_outcome() : UNE transaction
  |-- écritures métier (run, messages, tool_calls...)
  |-- record_audit_events(session, lot)
  |     |-- redact_mapping(payload)
  |     |-- regroupe par chain_id = sha256(trace_id)[:2] % 4096
  |     `-- SELECT audit_append(chain_id, events jsonb)
  |           |-- lock audit_chain_heads(chain_id)
  |           |-- sha256(prev_hash | payload | created_at) natif PostgreSQL
  |           |-- INSERT audit_events (partition du mois)
  |           `-- UPDATE audit_chain_heads
  `-- COMMIT

Lecture :
  GET /audit (scope superviseur/admin) -> list_audit_events(), payload_redacted déjà expurgé
  /ui/trace/<run_id> -> load_trace_view() (app/web/trace.py)
  verify_audit_chain() -> recalcule toutes les chaînes + têtes
```

## Où c'est dans le code

- `app/audit/service.py`
  - `AuditEntry`, `GENESIS_HASH`, `AUDIT_CHAIN_COUNT = 4096`, `CHAIN_LOCK_KEY`.
  - `collect_audit_events()` (context manager, `ContextVar`), `emit_audit_events()` (bufferise si collecteur actif, sinon écrit tout de suite), `record_audit_events()`, `record_audit_event()`.
  - `chain_id_for_trace()` : `int.from_bytes(sha256(trace_id).digest()[:2], "big") % 4096`.
  - `_canonical_payload()`, `compute_event_hash()`.
  - `list_audit_events()` (bornes `limit` ≤ 200, `offset`) et `verify_audit_chain()`.
- `app/db/models.py` — `AuditEvent` (`chain_id`, `prev_hash`, `event_hash`, `payload_redacted`), `AuditChainHead`. Les autres tables de traçabilité : `AgentRun` (`trace_id`, statut, catégorie, confiance, agent, latence, jetons), `ToolCall`, `ApprovalRequest`, `ConversationMessage`.
- `app/db/migrations/versions/`
  - `0001_initial.py` : `audit_events` partitionnée par mois (`PARTITION BY RANGE (created_at)`), partitions 2026-12, 2027-01 et défaut, index trace/acteur/BRIN, trigger `audit_events_append_only` qui lève une exception sur `UPDATE`/`DELETE`.
  - `0005_audit_chain_shards.py`, `0006_audit_chain_256.py`, `0007_audit_append_function.py`, `0008_audit_chain_4096.py` : tête de chaîne, retournement à 256 puis 4096 chaînes, fonction `audit_append(p_chain_id, p_events)`.
- Émission depuis le graphe : `app/agents/graph.py` (`intake_node`, `router_node`, `hors_sujet_node`, `respond_node`, `verify_node`, `human_approval_node`), `app/agents/approvals.py` (`get_or_create`, `decide`), `app/agents/tools.py` (`execute`, `_record_denied`), `app/rag/service.py` (`_record_search`).
- Persistance finale : `app/agents/service.py:_persist_run_outcome()` écrit le lot `pending_audit + response_entry` dans la même transaction que le run et les messages ; `_finalize_failure()` en cas d'exception du graphe.
- Lecture API : `app/api/routes/audit.py` — `require_audit_scope()`, `read_audit_events()` ; `app/api/routes/approvals.py` pour les décisions ; console `app/web/routes.py` et `app/web/trace.py:load_trace_view()`.
- Logs corrélés : `app/core/logging.py` (`set_trace_context`, `JsonFormatter`, `get_trace_id`), `app/api/middleware.py:ObservabilityMiddleware` (extrait `traceparent`, crée le span, pose `x-trace-id`/`x-request-id`, masque l'identifiant employé en `employee_pseudo`).
- Configuration : `app/core/config.py:audit_retention_days = 1826` (5 ans, aligné document 14).
- Tests : `tests/test_audit.py` (`test_audit_chain_is_valid_and_payload_is_redacted`, `test_audit_events_are_append_only`, `test_chain_verification_detects_broken_link`, `test_partitioned_audit_table_routes_to_a_partition`, `test_settings_default_retention_is_five_years`), `tests/test_traceability.py`, `tests/test_redaction.py`.

## Ce qui se passe si on l'enlève

- **Sans collecte par requête** : chaque nœud ouvrirait sa propre transaction et prendrait le verrou d'audit ; mesuré à 50 utilisateurs, cela provoquait des attentes de verrou et des timeouts `/auth/token` (voir `docs/ECHELLE.md`).
- **Sans chaînage ni tête de chaîne** : rien ne prouverait qu'un événement n'a pas été modifié ou supprimé ; un administrateur DB pourrait réécrire l'historique sans détection.
- **Sans trigger append-only** : un bug applicatif ou un compte compromis pourrait `UPDATE`/`DELETE` des preuves.
- **Sans partitionnement** : la table deviendrait des dizaines de millions de lignes et toute purge/rétention serait coûteuse et verrouillante.
- **Sans `trace_id` partagé** : impossible de relier un log, un span, une réponse API et une suite d'événements d'audit pour la même demande.
- **Sans rétention définie** : la conservation des pièces KYC (document 14) serait incohérente ou le stockage grossirait sans fin. Le job planifié de création de partitions futures et de purge tracée est livré (`app/audit/retention.py`, cron arq 02 h) avec événement `audit.retention_purged` et ancres `audit_chain_anchors` ; l'archivage froid externe reste à brancher.

## Deux exercices pratiques

### Exercice 1 — Lire la piste complète d'une demande

- **Modifier** : rien.
- **Lancer** : authentifiez un agent, envoyez une demande `POST /chat`, notez `trace_id` et `run_id`. Puis :
  ```bash
  curl -s "http://localhost:8000/audit?trace_id=<TRACE_ID>&limit=100" \
    -H "Authorization: Bearer <TOKEN_SUP>"
  ```
  et ouvrez `/ui/trace/<RUN_ID>` avec le compte superviseur.
- **Observer** : les événements sont triés du plus récent au plus ancien (`created_at DESC, id DESC`) dans l'API ; la console les remet dans l'ordre chronologique du parcours. On retrouve `guardrail.input`, `agent.intake`, `agent.routed`, `retrieval.search`, `tool.*` éventuel, `guardrail.output`, `agent.response`, `agent.run_finished`, avec durées, jetons et payload expurgé (aucun IBAN/e-mail en clair).

### Exercice 2 — Vérifier l'immuabilité et la chaîne

- **Modifier** : rien ; tentez une altération volontaire en base avec un petit script.
- **Lancer** :
  ```bash
  .venv/bin/python - <<'PY'
  import asyncio
  from sqlalchemy import text
  from sqlalchemy.exc import DBAPIError
  from app.core.config import get_settings
  from app.db.session import create_db_engine
  from app.db.models import AuditEvent
  from sqlalchemy import select

  async def main():
      engine = create_db_engine(get_settings())
      try:
          async with engine.begin() as conn:
              row = (await conn.execute(select(AuditEvent.id).limit(1))).first()
              if row is None:
                  print("aucun événement : lancez d'abord une requête /chat")
                  return
              try:
                  await conn.execute(
                      text("UPDATE audit_events SET payload_redacted = '{}'::jsonb WHERE id = :id"),
                      {"id": row.id},
                  )
                  print("UPDATE accepté (problème !)")
              except DBAPIError as exc:
                  print("UPDATE refusé par le trigger :", type(exc.orig).__name__)
      finally:
          await engine.dispose()

  asyncio.run(main())
  PY
  ```
  Puis, dans une session, appelez `verify_audit_chain(session)` (`app/audit/service.py`).
- **Observer** : l'`UPDATE` est refusé par le trigger `audit_events_append_only` ; `verify_audit_chain` renvoie `True` tant que la chaîne est intacte. Le test `test_chain_verification_detects_broken_link` montre qu'une altération insérée hors trigger est bien détectée (`False`).

## Solutions

### Solution 1

Chaque `AuditEntry` porte le même `trace_id` que le span HTTP : `get_trace_id()` est lu dans `AgentService` et passé aux nœuds, au RAG et aux outils. `GET /audit` filtre sur `AuditEvent.trace_id` et renvoie `payload_redacted` (déjà expurgé par `redact_mapping()` à l'écriture). La console `load_trace_view()` relit les événements du run et les étapes connues (`guardrail.input`, `agent.routed`, `retrieval.search`, `tool.*`, `approval.*`, `guardrail.output`, `agent.response`) pour afficher libellés, durées et jetons. Les réponses `/chat` contiennent aussi `trace_id` et `run_id`, ce qui rend la corrélation immédiate.

### Solution 2

Le trigger `audit_events_append_only()` est défini `BEFORE UPDATE OR DELETE ON audit_events` et exécute `RAISE EXCEPTION 'audit_events is append-only'`. Toute tentative via SQLAlchemy lève une `DBAPIError` (wrapping de l'erreur PostgreSQL). `verify_audit_chain()` parcourt toutes les lignes par `(chain_id, id)`, vérifie `prev_hash` contre le hash attendu (`GENESIS_HASH` = 64 zéros au départ), recalcule `sha256(prev_hash | payload canonique | created_at ISO)` et compare à `event_hash` ; enfin il vérifie que chaque `AuditChainHead.prev_hash` correspond au dernier hash de sa chaîne. C'est ce que fait `test_chain_verification_detects_broken_link` en cassant un lien.

## 8 questions d'entretien

1. **Q : Pourquoi un journal d'audit chaîné par hash ?**
   **R :** Pour détecter toute modification, suppression ou réordonnancement d'un événement. Chaque `event_hash` dépend du précédent : altérer une ligne casse tous les hash suivants, et `verify_audit_chain` le détecte.
2. **Q : Pourquoi 4 096 chaînes au lieu d'une seule ?**
   **R :** Une chaîne unique impose un verrou global et une lecture du dernier hash à chaque écriture. À 50 utilisateurs, le verrou d'audit créait 24 connexions en attente et des timeouts. Avec 4 096 chaînes choisies par `sha256(trace_id)`, les requêtes parallèles écrivent sur des têtes différentes tout en gardant l'ordre par trace.
3. **Q : Que contient exactement un événement d'audit ?**
   **R :** `id`, `created_at`, `trace_id`, `actor`, `action`, `subject_type`, `subject_id`, `payload_redacted` (JSONB expurgé), `chain_id`, `prev_hash`, `event_hash`. Aucune valeur PII en clair.
4. **Q : Pourquoi collecter les événements en fin de requête ?**
   **R :** Pour éviter une transaction et un verrou d'audit par nœud. Les événements sont mis dans un `ContextVar`, puis insérés dans la même transaction que le run et les messages par `_persist_run_outcome()`, après les autres écritures métier.
5. **Q : Qui peut lire `/audit` et avec quelles limites ?**
   **R :** Les jetons ayant le scope `superviseur` ou `admin` (`require_audit_scope`). Les filtres sont bornés par Pydantic/Query (`limit` 1..200, `offset` ≤ 100 000, longueurs max des chaînes) ; un agent reçoit `403`, sans jeton `401`.
6. **Q : Comment les logs sont-ils corrélés aux traces et à l'audit ?**
   **R :** `ObservabilityMiddleware` crée un span OpenTelemetry, met `trace_id`/`span_id`/`request_id` dans des `ContextVar` ; `JsonFormatter` les ajoute à chaque log JSON ; les événements d'audit reçoivent le même `trace_id` ; les réponses HTTP renvoient `x-trace-id`.
7. **Q : Qu'est-ce qui empêche un employé de supprimer ses traces ?**
   **R :** Aucun outil ni endpoint ne permet de modifier l'audit ; le trigger PostgreSQL bloque `UPDATE`/`DELETE` ; l'API n'expose que la lecture ; le rôle applicatif ne devrait avoir que `INSERT`/`SELECT` en production (principe indiqué dans l'ADR-012). Toute suppression passerait par une opération DBA tracée hors application.
8. **Q : Comment est gérée la rétention de 5 ans ?**
   **R :** `AUDIT_RETENTION_DAYS=1826` est la valeur par défaut. Un job arq quotidien (`audit_retention_job`, 02 h) crée les partitions mensuelles futures et purge celles dont la fin dépasse la rétention ; chaque purge écrit `audit.retention_purged` et met à jour les ancres par chaîne pour que la vérification reste valide. L'archivage froid externe n'est pas encore implémenté.

## Lien avec le parcours DataCamp Associate AI Engineer for Developers

- **LLMOps** : le journal d'audit, les identifiants de trace et la vérification d'intégrité sont le cœur de la reproductibilité et de la conformité d'un système IA en production.
- **OpenAI API** : chaque appel LLM est rattaché au run et à l'audit (`input_tokens`, `output_tokens`, mode, durée) ; en live, les tokens proviennent de `usage_metadata`/`token_usage`.
- **LangChain** : les callbacks LangChain ne suffisent pas pour un audit réglementaire immuable ; ici l'émission est explicite dans les nœuds et outils, puis scellée en base.
- **MCP** : si des outils passaient par MCP, chaque appel d'outil devrait tout de même être audité côté serveur (`tool.<nom>`, `tool.denied`), comme ici dans `ToolRegistry`.
- **Embeddings / Pinecone** : `retrieval.search` trace les passages, citations et durées ; un index vectoriel externe devrait aussi être corrélé par `trace_id`.
- **Parcours DataCamp** : chapitre qui répond à « comment prouver ce qui s'est passé ? » en entretien et en audit.
