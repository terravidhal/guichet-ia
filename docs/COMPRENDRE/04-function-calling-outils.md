# 04 — Function calling et outils métier

> Brique : laisser le modèle choisir un outil dans une liste fermée et typée, puis exécuter ce choix sous le contrôle du serveur.
> Notions DataCamp reliées : OpenAI API (function calling), LangChain (`bind_tools`), LLMOps (permissions, idempotence, audit), MCP (comparaison : outils internes vs serveur MCP).

## L'idée en 5 lignes

1. Chaque outil est une fonction Python + un modèle Pydantic **strict** (`extra="forbid"`, `frozen=True`, bornes et motifs d'identifiants) ; aucun SQL libre ni HTTP générique n'est exposé au modèle.
2. Le modèle reçoit des schémas OpenAI (`ToolDefinition.openai_schema()`), mais il ne peut choisir que parmi les outils autorisés par son profil d'agent et les scopes de l'employé.
3. Les permissions effectives sont une **intersection** : scope OAuth2 requis (`agent`), profil de l'agent (`AGENT_TOOL_PROFILES`), et pour les rôles d'agence, appartenance du client à l'agence de l'employé.
4. Il y a trois modes : `read` (lecture), `write_direct` (écriture protectrice ou courante : `create_ticket`, `update_ticket`, `activate_auto_exclusion`) et `write_sensitive` (`propose_refund`, `propose_goodwill_credit`, `propose_account_unblock`) qui exige une validation humaine.
5. Toute exécution porte une **clé d'idempotence** : même clé + mêmes arguments ⇒ résultat rejoué ; même clé + autres arguments ⇒ conflit et aucune exécution ; la source de vérité est la contrainte unique de `tool_calls` en PostgreSQL, Redis servant de cache rapide.

## Schéma

```text
Modèle (démo ou live)
   |  choix { tool_name, arguments }  (dans une liste fermée de schémas)
   v
make_agent_node()  (app/agents/graph.py)
   |-- outil hors AGENT_TOOL_PROFILES ? --> escalated, aucun effet
   |-- mode == write_sensitive ? --> precheck() --> proposed_action --> verify --> human_approval
   |-- sinon --> ToolRegistry.execute()  (app/agents/tools.py)
                   |-- validate_arguments() : Pydantic strict
                   |-- authorize() : scopes + profil agent
                   |-- clé idempotence : cache Redis -> si touche, rejeu ou conflit
                   |-- transaction PostgreSQL :
                   |     |-- vérifie ToolCall par idempotency_key (unique)
                   |     |-- handler(session, args, ctx) -> règles métier + agence
                   |     |-- insert ToolCall (args/result redacted) + audit tool.<nom>
                   |     `-- commit
                   |-- Redis setex (TTL IDEMPOTENCY_TTL_HOURS)
                   v
Résultat typé (ToolExecutionResult)
```

## Où c'est dans le code

Déclarations des outils (`app/agents/tools.py`) :
- `_StrictModel` : `ConfigDict(extra="forbid", frozen=True)`.
- Schémas : `SearchClientArgs`, `GetTicketArgs`, `CreateTicketArgs`, `UpdateTicketArgs`, `GetPaymentStatusArgs`, `ProposeRefundArgs` (`amount_cents` 1 à 1 000 000), `ProposeGoodwillCreditArgs` (plafond 10 000 centimes = 50 000 FCFA), `ProposeAccountUnblockArgs`, `ActivateAutoExclusionArgs` (durées `24h`/`7d`/`30d`/`12m`/`definitive`).
- `ToolDefinition` : nom, description, `args_model`, `mode`, `required_scopes`, `handler`, `precheck`, méthode `openai_schema()`.
- `build_default_tools()` déclare les **9 outils** :
  - lecture : `search_client`, `get_ticket`, `get_payment_status` ;
  - écriture directe : `create_ticket`, `update_ticket`, `activate_auto_exclusion` ;
  - écriture sensible : `propose_refund`, `propose_goodwill_credit`, `propose_account_unblock`.
- Handlers : `_search_client`, `_get_ticket`, `_create_ticket`, `_update_ticket`, `_get_payment_status`, `_execute_refund`, `_execute_goodwill`, `_execute_unblock`, `_execute_auto_exclusion`, et prechecks `_precheck_refund`, `_precheck_goodwill`, `_precheck_unblock`.
- Contrôles : `_ensure_client_access()` (rôles `agent_agence`/`responsable_agence` limités à leur agence), `_check_scope_and_profile()`, `ToolRegistry.validate_arguments()`, `authorize()`, `precheck()`, `execute()`, `_record_denied()`, `_redis_get()`, `_redis_set()`.

Côté graphe et schémas :
- `app/agents/state.py` — `AGENT_TOOL_PROFILES`, `SENSITIVE_TOOLS`.
  - `agent_faq` : aucun outil (RAG seul).
  - `agent_reclamations` : lecture + `create_ticket` + `update_ticket` + `propose_refund`/`propose_goodwill_credit`.
  - `agent_paiements` : lecture + `update_ticket` + `propose_refund`/`propose_goodwill_credit`.
  - `agent_compte` : lecture + `update_ticket` + `propose_account_unblock`.
  - `agent_jeu_responsable` : lecture + `update_ticket` + `activate_auto_exclusion`.
- `app/agents/graph.py:make_agent_node()` — `allowed_tools`, `tool_schemas`, budget `tool_max_calls_per_run`, itérations `agent_max_iterations`, branche sensible, idempotence `run:{run_id}:{tool}:{args_hash}`.
- `app/agents/graph.py:human_approval_node()` — exécution approuvée avec clé `approval:{approval_id}:execute`.
- `app/agents/llm.py` — `DemoBrain.next_step()` / `_next_step_decision()` (choix déterministe des outils), `LiveBrain.next_step()` (`bind_tools(tool_schemas, tool_choice="auto")`, premier `tool_call`, contrôle `name in allowed_tools`).
- `app/agents/hashing.py` — `canonical_json()` et `hash_arguments()` (SHA-256 des arguments triés).
- `app/db/models.py` — `ToolCall` (index unique `idempotency_key`, `args_hash`, `args_redacted`, `result_redacted`, `status`, `latency_ms`).
- `tests/test_agents.py` — `test_tools_validation_scopes_and_idempotency`, `test_self_approval_and_missing_scope_are_forbidden`, `test_auto_exclusion_is_immediate_and_early_lift_is_refused`.

## Ce qui se passe si on l'enlève

- **Sans schéma Pydantic strict** : le modèle pourrait injecter des champs arbitraires (`sql`, `url`) et les handlers recevraient des données non prévues ; la surface d'attaque deviendrait incontrôlable.
- **Sans intersection des permissions** : un agent pourrait appeler un outil hors de son métier, ou un employé d'une agence lire un client d'une autre agence.
- **Sans idempotence** : un double clic, un retry réseau ou une reprise de graphe créerait deux remboursements ou deux tickets.
- **Sans `precheck` séparé** : on découvrirait un abonnement ou un client auto-exclu seulement au moment d'exécuter l'action approuvée, après validation humaine.
- **Sans journal `tool_calls`** : impossible de savoir qui a exécuté quoi, avec quels arguments expurgés, en combien de temps, ni de rejouer proprement.

## Deux exercices pratiques

### Exercice 1 — Tester le schéma strict sans base

- **Modifier** : rien dans le code ; écrivez une commande Python qui tente des arguments invalides.
- **Lancer** :
  ```bash
  .venv/bin/python - <<'PY'
  from pydantic import ValidationError
  from app.agents.tools import SearchClientArgs, ProposeGoodwillCreditArgs
  for args in (
      {"client_id": "C-000101", "sql": "DROP TABLE clients"},
      {"client_id": "c-101"},
  ):
      try:
          SearchClientArgs.model_validate(args)
          print("accepté", args)
      except ValidationError as exc:
          print("refusé", args, "->", exc.errors()[0]["type"])
  try:
      ProposeGoodwillCreditArgs.model_validate(
          {"client_id": "C-000101", "amount_cents": 20000, "reason": "test"}
      )
      print("plafond non respecté")
  except ValidationError:
      print("plafond 50 000 FCFA respecté")
  PY
  ```
- **Observer** : le champ supplémentaire `sql` est refusé (`extra_forbidden`), le format `c-101` est refusé (`string_pattern_mismatch`), et 20 000 centimes dépassent le plafond (`less_than_equal`).

### Exercice 2 — Modifier une règle métier et vérifier ses effets

- **Modifier** : dans `app/agents/tools.py`, `_precheck_goodwill()` refuse un client `auto_excluded`. Ajoutez temporairement la même règle pour un client `suspended` : `if client.account_status in {"auto_excluded", "suspended"}: raise ToolBusinessRuleError(...)`.
- **Lancer** : `.venv/bin/pytest tests/test_agents.py -q -k "tools_validation or sensitive_refund"`.
- **Observer** : les tests généraux passent ; pour observer l'effet, proposez un geste commercial sur un client suspendu via le graphe : le `precheck` échoue avant toute approbation et le run escalade sans créer d'`approval_request`. Annulez la modification ensuite.

## Solutions

### Solution 1

`SearchClientArgs` hérite de `_StrictModel` (`extra="forbid"`, `frozen=True`) et déclare `client_id: str | None = Field(default=None, pattern=r"^C-\d{6}$")`. Pydantic v2 rejette donc toute clé inconnue et tout format non conforme. `ProposeGoodwillCreditArgs.amount_cents` est borné par `Field(ge=1, le=10_000)` ; 20 000 échoue. C'est le même modèle qui produit le schéma JSON envoyé au LLM (`ToolDefinition.openai_schema()` → `args_model.model_json_schema()`) et qui revalide la sortie du modèle dans `ToolRegistry.validate_arguments()`. On ne fait jamais confiance au schéma côté modèle seul.

### Solution 2

Le précheck s'exécute dans `ToolRegistry.precheck()` pour les outils `write_sensitive` avant de créer `proposed_action` (voir `make_agent_node`). Une `ToolBusinessRuleError` y est attrapée comme `ToolError` et transforme le run en `escalated` avec un message explicite, sans écriture de proposition ni d'approbation. En mode test, vous pouvez vérifier qu'aucune ligne `ApprovalRequest` n'a été ajoutée pour ce client. Pensez à retirer la règle d'expérimentation : une règle métier réelle doit être cohérente avec le corpus et les tests.

## 8 questions d'entretien

1. **Q : Qu'est-ce que le function calling ?**
   **R :** Le modèle ne reçoit pas d'accès direct à la base : on lui décrit des fonctions (nom, description, paramètres JSON Schema) et il renvoie un appel structuré (`tool_name`, `arguments`). Le serveur valide, autorise et exécute ensuite.
2. **Q : Pourquoi ne pas exposer du SQL ou des requêtes HTTP génériques ?**
   **R :** Parce qu'un modèle peut être manipulé. Un registre d'outils fermé et typé limite ce qu'il peut faire même si le prompt est compromis ; les outils métier expriment le besoin réel (chercher un client, proposer un remboursement) sans donner de pouvoir arbitraire.
3. **Q : Comment sont calculés les droits effectifs d'un outil ?**
   **R :** Par intersection : scopes OAuth2 recalculés du rôle de l'employé (le scope `agent` est requis partout), profil de l'agent (`AGENT_TOOL_PROFILES`), et contrôle d'agence dans les handlers (`_ensure_client_access` et filtre `agency_id` dans `_search_client`).
4. **Q : Différence entre `write_direct` et `write_sensitive` ?**
   **R :** `write_direct` s'exécute après validation schéma/permissions (ex. `create_ticket`, `activate_auto_exclusion`). `write_sensitive` ne peut jamais s'exécuter sans `approved_sensitive=True`, ce qui n'arrive que dans `human_approval_node` après décision valide et vérifiée.
5. **Q : Comment fonctionne l'idempotence ?**
   **R :** Une clé est dérivée des arguments canoniques (`hash_arguments`) et du contexte (`run_id` ou `approval_id`). Redis renvoie le résultat si la clé existe ; PostgreSQL `tool_calls.idempotency_key` (unique) est la vérité. Même clé + mêmes arguments = `reused=True` ; mêmes clés + arguments différents = `ToolIdempotencyConflictError`.
6. **Q : Pourquoi le résultat et les arguments sont-ils expurgés ?**
   **R :** Pour ne pas stocker d'IBAN complet, d'e-mail ou de téléphone dans `tool_calls`, les logs ou l'audit. `redact_mapping()` masque les clés sensibles et `redact_text()` les motifs PII avant l'insertion.
7. **Q : Que se passe-t-il si le modèle appelle un outil inconnu ou hors profil ?**
   **R :** `make_agent_node` vérifie `tool_name in allowed_tools` et escalade (`tool_outside_profile`) sans exécution. `LiveBrain.next_step()` ne transmet que des outils de la liste autorisée, et `ToolRegistry.authorize()` revérifie côté serveur.
8. **Q : Les outils sont-ils un serveur MCP ?**
   **R :** Non. MCP est un protocole standard pour exposer des outils/ressources à des clients LLM. Ici, les outils sont un registre Python interne avec schémas Pydantic et `bind_tools`. Le concept est le même (contrat d'outils typés), mais il n'y a pas de serveur MCP séparé. On pourrait emballer ce registre dans un serveur MCP plus tard sans changer les règles de sécurité serveur.

## Lien avec le parcours DataCamp Associate AI Engineer for Developers

- **OpenAI API** : le format `{"type": "function", "function": {...}}` de `openai_schema()` et l'appel `bind_tools` correspondent au function calling OpenAI ; en mode live, `LiveBrain` lit `response.tool_calls`.
- **LangChain** : `ChatOpenAI.bind_tools(tool_schemas, tool_choice="auto")` est utilisé dans `LiveBrain.next_step()` ; en démo, `DemoBrain` reproduit le contrat sans réseau.
- **MCP** : non implémenté ; la comparaison est utile en entretien : MCP standardise le transport et la découverte d'outils, alors qu'ici le registre est local et les permissions sont appliquées côté serveur avant toute exécution.
- **Embeddings / Pinecone** : les outils n'utilisent pas d'embeddings ; la recherche documentaire est séparée dans `RagService`.
- **LLMOps** : validation, autorisation, précheck, idempotence, audit et limitation de budget sont les contrôles d'exploitation d'un agent outillé.
- **Parcours DataCamp** : le chapitre transpose « function calling » en pratique de production : jamais d'exécution directe de la sortie du modèle.
