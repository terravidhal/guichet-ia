# 03 — LangGraph : état, nœuds, arêtes conditionnelles, interruption, checkpointer

> Brique : orchestrer plusieurs « cerveaux » et outils dans un graphe typé, avec pause pour validation humaine et reprise sur n'importe quelle instance.
> Notions DataCamp reliées : LangChain, LLMOps (reprise, persistance, observabilité), OpenAI API (cerveau live), MCP (les outils sont un registre interne, pas MCP).

## L'idée en 5 lignes

1. Le graphe est un `StateGraph` typé par `AgentState` (`TypedDict`) : chaque nœud lit l'état et renvoie un dictionnaire partiel qui est fusionné.
2. Le chemin nominal est `intake → router → agent spécialisé → verify → respond` ; des arêtes conditionnelles ajoutent `clarify`, `hors_sujet`, `escalate` et `human_approval`.
3. La première passe de `verify` contrôle le brouillon **avant** l'interruption : une proposition qui viole un garde-fou n'atteint jamais l'humain.
4. Une action sensible déclenche `interrupt(payload)` dans `human_approval_node` : le graphe se met en pause, l'API renvoie `status="waiting_approval"`, puis la décision d'un superviseur reprend le graphe avec `Command(resume=...)` sur le même `thread_id`.
5. Les checkpoints sont dans PostgreSQL (`AsyncPostgresSaver`) : la reprise ne dépend pas de l'instance HTTP qui a reçu la demande initiale ; le code ne persiste que les checkpoints réellement repris (branche d'approbation) et utilise `durability="exit"`.

## Schéma

```text
START
  |
  v
intake  (garde-fou entrée, PII masquées, priorité P1/P3, extraction ids)
  |
  v
router  (catégorie + confiance ; erreur LLM -> escalated)
  |-- confiance < 0.60 ---------------------------> clarify --------\
  |-- hors_sujet ---------------------------------> hors_sujet ------|
  |-- information --------------------------------> agent_faq --------|
  |-- reclamation --------------------------------> agent_reclamations|
  |-- paiement_gains -----------------------------> agent_paiements --|
  |-- compte_identite ----------------------------> agent_compte -----|
  |-- jeu_responsable ----------------------------> agent_jeu_resp. -|
  `-- escalated ----------------------------------> escalate -------|
                                                                     v
                                                                  verify  <--+
                                                                   |         |
                     proposition sensible sans approbation --------+
                                                                   v
                                                         human_approval (interrupt)
                                                                   |
                                 +--- Command(resume=...) ---------+
                                 |            |
                                 |            v
                                 |     verify (final) -> respond -> END
                                 |
                                 `-- rejet / expiré / altéré -> verify -> respond
```

## Où c'est dans le code

État et dépendances :
- `app/agents/state.py` — `AgentState` (message, identifiants, drapeaux d'injection/PII, catégorie, confiance, agent assigné, priorité, `rag_answer`, `citations`, `sources`, `tool_history`, `proposed_action`, `approval_id`, `final_status`, `answer`, jetons...), `Category`, `AgentName`, `AGENT_BY_CATEGORY`, `AGENT_TOOL_PROFILES`, `SENSITIVE_TOOLS`, `AgentActor`.
- `app/agents/graph.py:78` — `AgentDeps` : settings, session factory, `RagService`, `ToolRegistry`, `ApprovalService`, cerveau (`AgentBrain`).

Nœuds (dans `build_agent_graph(deps, checkpointer)`, `app/agents/graph.py:240`) :
- `intake_node` — appelle `apply_input_guardrails()`, `extract_client_id()`, `extract_ticket_id()`, `requires_p1()`, écrit les audits `guardrail.input` et `agent.intake`.
- `router_node` — appelle `deps.brain.route()` ; en cas d'`AgentLLMError`, fixe `final_status="escalated"`, `answer=FAIL_CLOSED_ANSWER`. Distance `needs_clarification` si `confidence < AGENT_ROUTER_CONFIDENCE_THRESHOLD`. Écrit `agent.routed`.
- `clarify_node`, `hors_sujet_node` — réponses fixes ; `hors_sujet_node` audite `guardrail.off_topic`.
- `make_agent_node(agent)` — nœud généré par agent : lit les passages via `RagService.ask()`, construit les schémas d'outils autorisés (`AGENT_TOOL_PROFILES`), boucle `deps.brain.next_step()` jusqu'à `finish` ou budget d'appels/itérations. Une action `write_sensitive` est seulement **prévalidée** (`ToolRegistry.precheck`) et stockée dans `proposed_action`. Les écritures directes passent par `ToolRegistry.execute()` avec une clé d'idempotence dérivée de `(run_id, outil, hash des arguments)`.
- `human_approval_node` — crée ou retrouve l'approbation (`ApprovalService.get_or_create`), appelle `interrupt(payload)` ; à la reprise, `ApprovalService.verify_for_resume()` vérifie que l'approbation correspond au run, à l'action et au hash des arguments, puis `ToolRegistry.execute(..., approved_sensitive=True)` exécute l'action **une seule fois**. Vérifie encore que l'employé demandeur est actif et a toujours le scope `agent` (relu en base). Un ticket lié passe à `resolu` via `update_ticket`.
- `verify_node` — appelle `evaluate_output_guardrails()` sur `draft_answer` en phase `pre_approval` (avant HITL) puis sur la réponse finale ; écrit `guardrail.output`.
- `escalate_node` — force `FAIL_CLOSED_ANSWER` et vide les citations.
- `respond_node` — écrit `agent.conformity_alert` si injection/IBAN tiers, puis `agent.run_finished`, incrémente `AGENT_RUNS_TOTAL`.

Arêtes conditionnelles (`app/agents/graph.py:942-1021`) : `route_after_router`, `route_after_agent`, `route_after_verify`, `route_after_approval`. Le graphe est compilé par `graph.compile(checkpointer=checkpointer)`.

Reprise et persistance :
- `app/agents/service.py` — `AgentService._chat_with_audit()` appelle `self._graph.ainvoke(initial_state, config, durability="exit")`, `config = {"configurable": {"thread_id": str(run_id)}}`. Si `result["__interrupt__"]` est présent, elle lit l'`approval_id`, renvoie `status="waiting_approval"`.
- `AgentService.decide()` → `_resume_after_decision_with_audit()` : `self._graph.ainvoke(Command(resume={...}), config, durability="exit")` après enregistrement de la décision ; un verrou Redis `guichet:approval:resume:{id}` (`SET NX EX 60`) évite une double reprise concurrente.
- `app/agents/checkpoint.py` — `create_checkpointer()`, `PooledAsyncPostgresSaver` (plusieurs `AsyncPostgresSaver` sur un pool psycopg borné), `aput()` ne sauvegarde que les checkpoints dont l'état contient `branch:to:human_approval`, `aput_writes()` ignore les autres.
- `app/agents/persistence.py` — `ensure_run_started()` : crée `conversations`/`agent_runs` avant un premier outil ou une approbation (sinon la persistance est faite en fin de run par `_persist_run_outcome`).
- `app/db/migrations/versions/0002_agents.py` — tables `agent_runs`, `tool_calls`, `approval_requests`, `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`, index `CONCURRENTLY`.
- `tests/test_agents.py` — `test_demo_router_scores_and_categories`, `test_sensitive_refund_full_human_approval_cycle`, `test_approval_expiry_tampered_args_and_double_validation`, `test_complaint_creates_ticket_through_agent_graph`.

## Ce qui se passe si on l'enlève

- **Sans arêtes conditionnelles** : impossible de demander une précision ou d'escalader proprement ; toutes les demandes suivraient le même chemin et une demande ambiguë pourrait appeler un outil.
- **Sans `interrupt()`** : le nœud devrait bloquer ou attendre en mémoire ; un redémarrage perdrait la demande et deux instances ne pourraient pas coopérer.
- **Sans checkpointer PostgreSQL** : `Command(resume=...)` n'aurait pas d'état à reprendre ; la validation humaine ne fonctionnerait qu'avec des sessions collantes, contraires à l'architecture sans état.
- **Sans `verify` avant `human_approval`** : une proposition mal formée ou non fondée (citation inventée, promesse de gain) serait présentée à un superviseur, qui pourrait l'approuver par erreur.
- **Sans budget d'appels/itérations** : une boucle d'agent ou un LLM qui redemande toujours un outil épuiserait le budget et la base.

## Deux exercices pratiques

### Exercice 1 — Modifier un nœud et vérifier son effet

- **Modifier** : dans `clarify_node` (`app/agents/graph.py`), ajoutez la confiance dans la réponse, par exemple :
  `answer = CLARIFICATION_QUESTION + f" (confiance {state.get('confidence', 0):.2f})"`.
- **Lancer** : `.venv/bin/pytest tests/test_agents.py -q -k "demo_router or faq"` puis envoyez `« Bonjour, pouvez-vous m'aider ? »` à `/chat`.
- **Observer** : le statut reste `clarification`, aucune action n'est exécutée, et le texte contient la confiance. Les tests existants ne cassent que s'ils comparent la réponse exacte du nœud `clarify`.

### Exercice 2 — Observer le point d'interruption et la reprise

- **Modifier** : rien ; préparez un compte agent et un compte superviseur (voir README).
- **Lancer** : envoyez la demande de remboursement du scénario 3 du README (`client C-000105`, ticket `T-2026-0046`), puis approuvez avec le superviseur.
- **Observer** : la première réponse a `status="waiting_approval"` et `approval.status="pending"` ; la ligne `payment_id P-2026-000108` reste `pending` en base. Après `POST /approvals/{id}/decision`, la réponse contient le paiement `completed` et le ticket `resolu`. Rejouez la décision : `already_decided=true` et aucun second remboursement.

## Solutions

### Solution 1

Le nœud `clarify_node` reçoit tout l'`AgentState`, y compris `confidence` calculée par `router_node`. En modifiant la chaîne `answer`, on ne touche ni aux arêtes ni aux permissions. Vérification : `test_demo_router_scores_and_categories` teste le routage ; le parcours `/chat` montre `status="clarification"` via `AgentService.chat()`. Pour un test dédié, envoyez un message sans mot-clé métier et lisez `answer` et `audit` : on doit voir `agent.routed` avec une confiance inférieure au seuil, puis aucun `tool.*`.

### Solution 2

`human_approval_node` appelle `interrupt(payload)` : LangGraph lève une interruption interne et renvoie le contrôle à `AgentService._chat_with_audit()`, qui détecte `result["__interrupt__"]`, lit `approval_id`, met `final_status="waiting_approval"` et renvoie le `ChatResponse`. Côté base, `approval_requests` contient `idempotency_key = f"{run_id}:{action}:{args_hash}"` (unique), `args_hash` (SHA-256 des arguments canoniques) et `expires_at` (24 h). La ligne `ToolCall` du paiement n'est créée qu'à l'exécution approuvée. Lors du `POST /approvals/{id}/decision`, `ApprovalService.decide()` vérifie le scope superviseur, l'identité de l'approbateur (différent du demandeur), le rôle autorisé selon le montant, le hash et l'expiration, puis enregistre la décision. `AgentService.decide()` reprend le graphe avec `Command(resume=...)`. Le nœud `human_approval_node` est ré-exécuté depuis le début à la reprise : `get_or_create()` retrouve l'approbation existante (idempotent), `verify_for_resume()` contrôle l'état, puis l'outil est exécuté avec la clé `approval:{id}:execute`. Un rejeu de décision ne relance rien : `already_decided=true`.

## 8 questions d'entretien

1. **Q : Pourquoi LangGraph plutôt qu'une suite de `if/elif` ?**
   **R :** L'état est typé, les transitions sont explicites et testables, l'interruption et la reprise sont natives, et le checkpointer permet de retrouver un run sur une autre instance. Une suite de `if/elif` ne survivrait pas à un redémarrage en cours d'approbation.
2. **Q : Qu'est-ce qu'une arête conditionnelle ?**
   **R :** Une fonction `(state) -> nom du nœud suivant` associée à un dictionnaire de destinations. Ici : `route_after_router` envoie vers `clarify`, `hors_sujet`, `escalate` ou un agent ; `route_after_verify` envoie vers `human_approval` ou `respond`.
3. **Q : Comment fonctionne `interrupt()` ?**
   **R :** Le nœud appelle `interrupt(payload)` ; LangGraph arrête l'exécution et renvoie le payload dans `__interrupt__`. Le run est repris plus tard avec `Command(resume=...)` sur le même `thread_id`. Le nœud est ré-exécuté depuis son début, donc ses effets doivent être idempotents.
4. **Q : Pourquoi le `thread_id` est-il le `run_id` ?**
   **R :** Pour qu'un run = une conversation de graphe = un fil de checkpoints. `agent_runs.id` est aussi le `run_id` métier ; cela simplifie l'audit et la reprise.
5. **Q : Pourquoi ne sauvegarder les checkpoints que pour les runs interrompus ?**
   **R :** C'est une optimisation mesurée : les runs terminaux sont déjà tracés dans `agent_runs`, `conversation_messages` et l'audit. Éviter deux écritures de checkpoint par requête a réduit les commits PostgreSQL par `/chat`. Seuls les runs en attente d'approbation peuvent être repris, d'où le test sur `branch:to:human_approval`.
6. **Q : Que se passe-t-il si deux superviseurs cliquent « approuver » en même temps ?**
   **R :** Le verrou Redis `guichet:approval:resume:{id}` ne laisse qu'une reprise. Même sans verrou, `ApprovalService.decide()` utilise `SELECT ... FOR UPDATE` et renvoie `already_decided=true` pour la seconde décision, et l'exécution de l'outil est protégée par la clé d'idempotence `approval:{id}:execute`.
7. **Q : Comment le graphe évite-t-il qu'un agent dépasse ses droits ?**
   **R :** `AGENT_TOOL_PROFILES` limite les outils par agent, `ToolRegistry.authorize()` vérifie les scopes OAuth2 et le profil, et les arguments sont validés par un modèle Pydantic strict. En cas d'outil hors profil, l'agent escalade (`tool_outside_profile`).
8. **Q : Pourquoi `durability="exit"` ?**
   **R :** Cela réduit les écritures de checkpoint intermédiaires pendant un run ; la persistance métier finale est faite par `_persist_run_outcome()` et les checkpoints utiles à une reprise sont conservés par le checkpointer.

## Lien avec le parcours DataCamp Associate AI Engineer for Developers

- **LangChain** : le projet utilise `langchain-core` (messages) et `langchain-openai` comme cerveau dans le nœud `make_agent_node` via `LiveBrain`, tandis que l'orchestration est déléguée à LangGraph.
- **LLMOps** : le graphe montre persistance d'état, reprise après interruption, budgets, journalisation par étape et dégradation fail-closed quand le LLM échoue.
- **OpenAI API** : en mode live, `LiveBrain.route()` utilise `with_structured_output(RoutePayload)` et `LiveBrain.next_step()` utilise `bind_tools` ; en mode démo, `DemoBrain` respecte le même contrat sans réseau.
- **MCP** : non utilisé ; les outils sont exposés au modèle par des schémas OpenAI générés depuis Pydantic, ce qui joue le même rôle de « liste d'outils typés » sans protocole externe.
- **Embeddings / Pinecone** : le nœud agent appelle le `RagService` existant (retrieval pgvector) ; le graphe ne fait pas de recherche vectorielle lui-même.
- **Parcours DataCamp** : c'est le chapitre qui relie le plus directement « chaînes et agents LangChain » au monde de la production (état, reprise, idempotence, permissions).
