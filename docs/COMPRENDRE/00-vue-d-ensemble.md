# 00 — Vue d'ensemble : le trajet d'une demande de bout en bout

> Chapitre d'entrée. À lire en premier, puis chaque chapitre détaille une brique.
> Projet : **Guichet IA**, assistant interne du groupe fictif **PariDemo**.
> Notions DataCamp reliées : OpenAI API, embeddings, Pinecone, LangChain, LLMOps, MCP.

## L'idée en 5 lignes

1. Un conseiller envoie un message à `POST /chat` avec son jeton OAuth2 ; l'API vérifie le jeton, recalcule ses scopes, applique le rate limiting Redis et crée un `run`.
2. Le graphe LangGraph masque les données personnelles, détecte les manipulations, classe la demande dans une catégorie et la route vers un agent spécialisé (FAQ, réclamations, paiements, compte, jeu responsable).
3. L'agent interroge le corpus par RAG hybride (pgvector + plein texte français) et appelle uniquement des outils métier typés autorisés par son profil et les scopes de l'employé.
4. Une action sensible (remboursement, geste commercial, déblocage) est transformée en proposition, mise en pause par `interrupt()` et exécutée seulement après validation d'un superviseur différent (4 yeux) ; la reprise est idempotente.
5. La réponse est vérifiée en sortie (citations réelles, pas de PII, pas de promesse de gain), puis enregistrée avec conversation, traces et événements d'audit chaînés ; la console `/ui/`, `/audit` et `/metrics` permettent de tout relire.

## Schéma

```text
Conseiller (navigateur ou API)
   |  POST /chat  (Bearer JWT)
   v
[API FastAPI sans état]
   |-- get_current_employee : JWT -> employé relu en base -> scopes recalculés -> rate limit Redis
   |-- ObservabilityMiddleware : trace_id, span OpenTelemetry, log JSON, métrique HTTP
   v
[AgentService.chat]
   |-- graphe LangGraph (thread_id = run_id, checkpointer PostgreSQL)
   |     intake -> router -> agent spécialisé -> verify -> respond
   |                 |          |                 |
   |                 |          |-- RagService.ask (retrieval hybride + réponse ancrée)
   |                 |          |-- ToolRegistry.execute (outils Pydantic, idempotence)
   |                 |          `-- si action sensible :
   |                 |                verify (pré-approbation) -> human_approval (interrupt)
   |                 |                      ^
   |                 |                      | Command(resume=...) après POST /approvals/{id}/decision
   |                 `-- clarify / hors_sujet / escalate
   v
PostgreSQL (métier, chunks, checkpoints, audit chaîné) + Redis (cache RAG, rate limit, idempotence, verrous)
```

## Où c'est dans le code

Point d'entrée HTTP :
- `app/api/main.py` — `create_app()` construit l'application et son `lifespan` (engine SQLAlchemy, Redis, embedder, service RAG, checkpointer, registre d'outils, service d'approbations, graphe compilé, `AgentService`).
- `app/api/routes/chat.py` — `chat()` valide `ChatRequest`, appelle `AgentService.chat(actor_from_employee(employee), payload)`.
- `app/api/deps.py` — `get_current_employee()` décode le JWT, relit l'employé, recalcule l'intersection des scopes, applique `RateLimiter.check()`.
- `app/api/middleware.py` — `ObservabilityMiddleware.__call__()` ouvre le span serveur, propage `traceparent`, injecte `trace_id` dans les logs et compte les métriques.

Orchestration et graphe :
- `app/agents/service.py` — `AgentService.chat()`, `_chat_with_audit()`, `_persist_run_outcome()`, `decide()`, `_resume_after_decision_with_audit()`.
- `app/agents/graph.py` — `build_agent_graph()` et les nœuds `intake_node`, `router_node`, `make_agent_node`, `human_approval_node`, `verify_node`, `respond_node`, plus les routeurs `route_after_router`, `route_after_agent`, `route_after_verify`, `route_after_approval`.
- `app/agents/state.py` — `AgentState` (état typé), `Category`, `AgentName`, `AGENT_TOOL_PROFILES`.
- `app/agents/llm.py` — `build_brain()`, `DemoBrain.route()` / `next_step()`, `LiveBrain.route()` / `next_step()`.

RAG, outils, garde-fous, audit :
- `app/rag/service.py` — `RagService.ask()` (cache Redis, retrieval, génération ancrée, audit `retrieval.search`).
- `app/rag/retrieval.py` — `retrieve()` (cosinus pgvector + `ts_rank_cd` + RRF + seuils).
- `app/agents/tools.py` — `ToolRegistry.execute()`, `build_default_tools()`, schémas Pydantic `*Args`.
- `app/agents/approvals.py` — `ApprovalService.get_or_create()`, `decide()`, `verify_for_resume()`.
- `app/guardrails/input.py` — `apply_input_guardrails()` ; `app/guardrails/output.py` — `evaluate_output_guardrails()`.
- `app/audit/service.py` — `record_audit_events()` (lot atomique via `audit_append`), `collect_audit_events()`.
- `app/db/session.py` — `create_db_engine()`, `create_session_factory()`, `check_database()`, `get_schema_revision()`.

Tests de référence :
- `tests/test_agents.py` — `test_chat_faq_citations_and_conversation_persistence`, `test_sensitive_refund_full_human_approval_cycle`, `test_prompt_injection_and_third_party_iban_are_refused_and_audited`.
- `tests/test_traceability.py` — `test_chat_trace_audits_every_step_with_duration_and_tokens`.

## Ce qui se passe si on l'enlève

- **Sans le graphe et son routeur** : chaque message partirait au même traitement ; une question documentaire déclencherait des outils métier, et une demande ambiguë pourrait exécuter une action au lieu de demander une précision.
- **Sans séparation API / outils typés** : le LLM choisirait librement ses actions ; c'est la porte ouverte aux injections et aux dépassements de droits.
- **Sans validation humaine** : un remboursement ou un déblocage serait exécuté sur simple sortie du modèle, sans second regard ni trace exploitable.
- **Sans `run_id` / `trace_id`** : impossible de relier une réponse à ses sources, ses appels d'outils, son audit et ses métriques ; le débogage en production deviendrait du bouche-à-oreille.
- **Sans worker ni PostgreSQL/Redis** : ingestion et réindexation bloqueraient les requêtes HTTP, et deux instances ne partageraient ni cache, ni quotas, ni reprise d'approbation.

## Deux exercices pratiques

### Exercice 1 — Suivre une demande dans la console et dans l'audit

- **Modifier** : rien au départ ; utilisez un compte de démo.
- **Lancer** : démarrez l'API puis envoyez une question réglementaire :
  ```bash
  curl -s -X POST http://localhost:8000/auth/token \
    -d 'username=agent@paridemo.test&password=Demo-Agent-2026!'
  curl -s -X POST http://localhost:8000/chat \
    -H "Authorization: Bearer <TOKEN>" -H "Content-Type: application/json" \
    -d '{"message":"Quelle est la retenue sur les gains d’un pari hippique ?"}'
  ```
- **Observer** : la réponse contient `run_id`, `trace_id`, `agent`, `citations`, `sources`, `actions` ; ouvrez `/ui/trace/<run_id>` puis `GET /audit?trace_id=<trace_id>` avec un jeton superviseur. Vous devez voir `guardrail.input`, `agent.intake`, `agent.routed`, `retrieval.search`, `guardrail.output`, `agent.response`.

### Exercice 2 — Provoquer une clarification

- **Modifier** : le seuil de confiance du routeur.
- **Lancer** : envoyez un message volontairement vague, par exemple « Bonjour, pouvez-vous m'aider ? ».
- **Observer** : avec le seuil par défaut (`AGENT_ROUTER_CONFIDENCE_THRESHOLD=0.60`), le graphe passe par `clarify` et ne lance aucun outil. Avec un seuil à `0.0`, la même demande part vers `agent_faq`. Notez le `status` (`clarification` contre `completed` ou `refused`) et la présence ou non de `retrieval.search` dans l'audit.

## Solutions

### Solution 1

Le jeton est un JWT HS256 court (`AUTH_ACCESS_TOKEN_TTL_SECONDS=900`). Le `run_id` est le `thread_id` LangGraph ; `trace_id` est le `trace_id` du span OpenTelemetry, réutilisé dans chaque événement d'audit et dans le log JSON. Dans `/ui/trace/<run_id>`, `load_trace_view()` (`app/web/trace.py`) relit les `audit_events` du run et ordonne les étapes ; dans l'API, `GET /audit?trace_id=...` exige le scope `superviseur` ou `admin` (`app/api/routes/audit.py:read_audit_events`). Le `payload_redacted` est déjà expurgé à l'écriture.

### Solution 2

On peut modifier temporairement via l'environnement au lancement, sans toucher au code :

```bash
AGENT_ROUTER_CONFIDENCE_THRESHOLD=0.0 make dev
```

(ou mettre la variable dans l'environnement du processus). Pour un test propre, écrivez un test qui instancie `Settings(agent_router_confidence_threshold=0.0, ...)` et vérifie que `DemoBrain().route("Bonjour, pouvez-vous m'aider ?", [])` renvoie une confiance inférieure à 0,60 avec le seuil par défaut. Attention : ne baissez pas ce seuil en production, car une demande ambiguë partirait vers un agent susceptible d'agir.

## 8 questions d'entretien

1. **Q : Pourquoi l'API est-elle dite « sans état » ?**
   **R :** Aucune session, aucun compteur ni graphe n'est conservé en mémoire d'instance. Tout état partagé est dans PostgreSQL (checkpoints, runs, audit) ou Redis (cache, rate limit, verrous). On peut donc ajouter ou retirer des instances derrière un répartiteur.
2. **Q : Que porte le `thread_id` du graphe ?**
   **R :** Le `run_id` (UUID) de la demande. Il sert de clé de checkpoint et permet à n'importe quelle instance de reprendre un run interrompu en attente d'approbation.
3. **Q : Pourquoi séparer `intake`, `router` et les agents spécialisés ?**
   **R :** Chaque étape a une responsabilité unique et traçable : sécurité d'entrée, classification, puis traitement métier avec des outils limités au profil de l'agent. Cela permet aussi de court-circuiter vers `clarify`, `hors_sujet` ou `escalate`.
4. **Q : Un agent peut-il exécuter un remboursement seul ?**
   **R :** Non. `propose_refund` est en `write_sensitive` ; l'agent ne produit qu'une proposition, le graphe s'interrompt et un humain habilité, différent du demandeur, doit décider.
5. **Q : Que se passe-t-il si le message contient un IBAN ou un e-mail ?**
   **R :** `apply_input_guardrails()` masque les PII avant tout stockage ou prompt, et l'événement `guardrail.input` note les types masqués sans la valeur.
6. **Q : Pourquoi vérifier les citations en sortie alors que le RAG fournit déjà les passages ?**
   **R :** Un LLM peut inventer une citation ou une affirmation. `verify_node` recalcule que chaque citation appartient aux sources récupérées ; sinon la réponse est remplacée par `FAIL_CLOSED_ANSWER` et le run est escaladé.
7. **Q : Comment une approbation est-elle reprise par une autre instance ?**
   **R :** La décision est enregistrée en base, puis `AgentService.decide()` relance le graphe avec `Command(resume=...)` sur le même `thread_id`. Un verrou Redis court empêche deux reprises simultanées ; PostgreSQL garantit l'idempotence.
8. **Q : Que se passe-t-il si Redis tombe ?**
   **R :** Le rate limiter échoue en mode fermé (`503`) et `/health/ready` renvoie `503` : on préfère refuser que laisser passer sans quotas ni idempotence. Le cache RAG, lui, est best-effort (miss silencieux si Redis est indisponible car la base reste la vérité).

## Lien avec le parcours DataCamp Associate AI Engineer for Developers

- **OpenAI API** : le projet utilise un client compatible OpenAI (`langchain-openai`) en mode live et un mode démo déterministe sans clé ; les mêmes contrats de routage et d'outils s'appliquent aux deux.
- **Embeddings** : la recherche documentaire s'appuie sur des embeddings locaux `fastembed` (384 dimensions), utilisés par `RagService.ask()` via `retrieve()`.
- **Pinecone** : non utilisé ici ; le rôle de base vectorielle est tenu par PostgreSQL + pgvector pour garder une seule source de vérité transactionnelle.
- **LangChain** : `langchain-openai` et `langchain-core` servent au cerveau live (`LiveBrain`, `LiveAnswerGenerator`) ; l'orchestration multi-agents est faite avec LangGraph.
- **LLMOps** : le trajet complet montre la boucle d'exploitation : traces OpenTelemetry, logs JSON, métriques Prometheus, évaluations hors ligne, approbations humaines et audit chaîné.
- **MCP** : le projet n'implémente pas MCP ; les outils sont un registre Python typé avec schémas Pydantic et permissions en intersection. Le principe (décrire des outils et laisser le modèle choisir dans une liste fermée) est le même, sans serveur MCP externe.
