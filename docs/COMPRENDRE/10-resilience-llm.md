# 10 — Résilience des appels LLM

> Brique : limiter l'impact d'un fournisseur LLM lent, en panne ou en limite de débit, sans jamais exécuter d'action non sûre ni inventer de réponse.
> Notions DataCamp reliées : OpenAI API (timeouts, retries, erreurs 429/5xx), LLMOps (dégradation contrôlée, mode démo, métriques), LangChain (`ChatOpenAI`), embeddings/Pinecone (non concernés), MCP (non concerné).

## L'idée en 5 lignes

1. **Deux modes explicites** : sans `LLM_API_KEY`, l'application utilise un cerveau déterministe (`DemoBrain`, `DemoAnswerGenerator`) sans réseau ; avec une clé, elle utilise `LiveBrain` / `LiveAnswerGenerator` via `langchain-openai`.
2. **Aucune bascule silencieuse** : si une clé est configurée et que l'appel live échoue, l'application ne retombe pas en mode démo ; elle échoue en mode fermé (escalade superviseur ou `503` sur `/ask`).
3. **Bornes d'attente** : chaque appel LLM live est encadré par `asyncio.wait_for(..., timeout=LLM_TIMEOUT_SECONDS)` et par le paramètre `timeout` de `ChatOpenAI` ; le run complet est lui-même borné par `AGENT_REQUEST_TIMEOUT_SECONDS` (60 s).
4. **Erreurs transitoires** : `LiveBrain` transmet `max_retries=LLM_MAX_RETRIES` (2 par défaut) à `ChatOpenAI` ; `LiveAnswerGenerator` utilise `max_retries=0` pour ne pas masquer un échec de génération. Une erreur 4xx ou un échec définitif lève `AgentLLMError` / `AnswerGenerationError`.
5. **Résilience livrée (étape finitions)** : `app/core/llm_client.py` appelle l'API compatible OpenAI/OpenRouter avec `max_tokens >= 800`, retire le raisonnement, réessaie les 429/5xx/timeouts avec backoff+jitter, bascule sur `LLM_FALLBACK_*` (base et clé héritées du principal si vides) et applique les quotas journaliers `LLM_DAILY_QUOTA` / `LLM_USER_DAILY_QUOTA` dans Redis. `LiveBrain` tente le JSON natif puis les outils natifs, avec repli sur une sortie JSON texte validée Pydantic (nouvelle tentative si invalide). Le disjoncteur partagé Redis (`LLM_CIRCUIT_*`) reste un complément non câblé.

## Schéma

```text
Settings.llm_mode
   |-- pas de clé (ou vide) -------------------> mode DEMO
   |                                               |- DemoBrain (routage + choix d'outils)
   |                                               `- DemoAnswerGenerator (extraction + citations)
   |                                               aucun réseau, aucune clé
   `-- LLM_API_KEY définie ---------------------> mode LIVE
                                                   |- LiveBrain : ChatOpenAI(timeout, max_retries=LLM_MAX_RETRIES)
                                                   |     with_structured_output / bind_tools
                                                   |     asyncio.wait_for(timeout=LLM_TIMEOUT_SECONDS)
                                                   `- LiveAnswerGenerator : ChatOpenAI(timeout, max_retries=0)
                                                         asyncio.wait_for(...) + vérification citations

En cas d'échec en mode live :
   routeur/cerveau -> AgentLLMError -> graphe : final_status="escalated", FAIL_CLOSED_ANSWER
   générateur RAG -> AnswerGenerationError -> /ask : 503 ; dans le graphe : escalade
   jamais de bascule silencieuse vers le mode démo, jamais d'action d'outil
```

## Où c'est dans le code

Sélection du mode :
- `app/core/config.py` — `Settings.llm_mode` (`"live"` si `llm_api_key` non vide, sinon `"demo"`), `llm_timeout_seconds = 20.0`, `llm_max_retries = 2`, `llm_max_output_tokens = 1200`, `demo_llm_latency_ms = 0`.
- Champs de résilience consommés par `LLMClient` : `llm_timeout_seconds`, `llm_max_retries`, `llm_backoff_base_seconds`, `llm_backoff_max_seconds`, `llm_max_output_tokens` (minimum 800), `llm_daily_quota`, `llm_user_daily_quota`, `llm_fallback_base_url`, `llm_fallback_api_key`, `llm_fallback_model`. Le disjoncteur (`llm_circuit_failure_threshold`, `llm_circuit_recovery_seconds`, `llm_circuit_half_open_max_calls`) est déclaré mais pas encore consommé.
- `app/agents/llm.py:build_brain(settings, redis)` — retourne `LiveBrain` ou `DemoBrain`.
- `app/rag/generator.py:build_answer_generator(settings, redis)` — retourne `LiveAnswerGenerator` ou `DemoAnswerGenerator`.
- `app/core/llm_client.py` — `LLMClient.complete()` (retries, secours, quotas, raisonnement retiré, JSON texte) ; les tests sont dans `tests/test_llm_resilience.py` avec de faux transports et de faux clients.

Mode live :
- `app/agents/llm.py:LiveBrain._llm()` — `ChatOpenAI(model=..., base_url=..., api_key=..., timeout=settings.llm_timeout_seconds, max_retries=settings.llm_max_retries, temperature=0, max_tokens=...)`.
- `LiveBrain.route()` — `with_structured_output(RoutePayload, include_raw=True)` + `asyncio.wait_for` ; toute exception devient `AgentLLMError("Router LLM unavailable")`.
- `LiveBrain.next_step()` — `bind_tools(tool_schemas, tool_choice="auto")` + `asyncio.wait_for` ; toute exception devient `AgentLLMError("Agent LLM unavailable")`.
- `app/rag/generator.py:LiveAnswerGenerator._call_llm()` — `ChatOpenAI(..., timeout=..., max_retries=0, temperature=0, max_tokens=...)` + `asyncio.wait_for` ; `generate()` convertit les échecs en `AnswerGenerationError` et les citations invalides en `GroundingViolationError`.

Comportement en échec :
- `app/agents/graph.py:router_node()` — `except AgentLLMError` ⇒ `final_status="escalated"`, `answer=FAIL_CLOSED_ANSWER`.
- `app/agents/graph.py:make_agent_node()` — `except AgentLLMError` / `except Exception` autour du RAG ⇒ `_halt("escalated", FAIL_CLOSED_ANSWER, ...)` ; aucun outil n'est exécuté après une erreur LLM.
- `app/agents/service.py:_chat_with_audit()` — `asyncio.wait_for(self._graph.ainvoke(...), timeout=agent_request_timeout_seconds)` ; toute exception du graphe ⇒ `_finalize_failure(status="escalated", answer=FAIL_CLOSED_ANSWER)` et audit.
- `app/api/routes/ask.py:ask()` — `except AnswerGenerationError` ⇒ `503` avec message « Aucune réponse n'a été inventée ; veuillez escalader ».
- Métriques : `app/rag/generator.py` incrémente `LLM_CALLS_TOTAL` (`mode`, `outcome`) et observe `LLM_CALL_DURATION_SECONDS` en mode live ; `app/core/metrics.py` déclare ces métriques.
- Tests : `tests/test_config.py` (`test_llm_mode_is_demo_without_key_and_live_with_key`), `tests/test_rag.py` (`test_live_generator_checks_citations_without_network`), `tests/conftest.py` (`block_external_network` bloque toute socket sortante hors loopback et `LLM_API_KEY=""` en CI).

## Ce qui se passe si on l'enlève

- **Sans timeout** : un fournisseur qui ne répond pas immobiliserait des requêtes jusqu'à la fin du run (ou indéfiniment) et saturerait le pool de connexions/workers.
- **Sans `fail-closed`** : après une erreur LLM, le graphe pourrait continuer et exécuter un outil sur un état incomplet, ou renvoyer une réponse vide présentée comme valide.
- **Sans mode démo** : impossible de développer, tester ou démontrer sans clé ; la CI ferait des appels réseau payants et non déterministes.
- **Sans borne de tokens (`max_tokens`)** : un modèle bavard pourrait consommer le budget et la latence sur chaque réponse.
- **Sans plan de résilience avancée** : une panne prolongée du fournisseur donnerait des échecs à chaque requête (escalades/503) au lieu de basculer sur un secours ou d'ouvrir le disjoncteur pour protéger le système. C'est la principale limite actuelle de cette brique.

## Deux exercices pratiques

### Exercice 1 — Vérifier le choix de mode et le fail-closed

- **Modifier** : rien ; écrivez un court script qui construit `Settings` avec et sans clé et inspecte les objets cerveau/générateur.
- **Lancer** :
  ```bash
  .venv/bin/python - <<'PY'
  from app.agents.llm import DemoBrain, LiveBrain, build_brain
  from app.core.config import Settings
  from app.rag.generator import DemoAnswerGenerator, LiveAnswerGenerator, build_answer_generator

  demo = Settings(_env_file=None, llm_api_key="")
  live = Settings(_env_file=None, llm_api_key="fake-key-for-object-test")
  print("demo:", demo.llm_mode, type(build_brain(demo)).__name__, type(build_answer_generator(demo)).__name__)
  print("live:", live.llm_mode, type(build_brain(live)).__name__, type(build_answer_generator(live)).__name__)
  PY
  ```
- **Observer** : `demo` donne `DemoBrain` et `DemoAnswerGenerator` ; `live` donne `LiveBrain` et `LiveAnswerGenerator`. Aucun appel réseau n'est fait (on ne fait que construire les objets). Pour le fail-closed, lisez `router_node`/`make_agent_node` : `AgentLLMError` force `escalated` et `FAIL_CLOSED_ANSWER`.

### Exercice 2 — Simuler un backoff exponentiel avec jitter (plan à câbler)

- **Modifier** : créez `/tmp/backoff_demo.py` qui implémente la politique décrite dans l'ADR-006 avec les bornes de `Settings`.
- **Lancer** : `LLM_BACKOFF_BASE_SECONDS=0.5 LLM_BACKOFF_MAX_SECONDS=4 .venv/bin/python /tmp/backoff_demo.py`.
- **Observer** : pour 3 échecs transitoires simulés, les délais croissent de façon exponentielle (0,5 s puis 1 s puis 2 s, plafonnés à 4 s) avec un jitter aléatoire ; un échec 4xx n'est pas réessayé. Vous voyez pourquoi ce code doit vivre autour des appels `LiveBrain`/`LiveAnswerGenerator` et partager un compteur Redis entre instances, pas dans un `time.sleep` par requête.

## Solutions

### Solution 1

`Settings.llm_mode` est une propriété qui teste `llm_api_key.get_secret_value().strip()`. `build_brain()` et `build_answer_generator()` choisissent l'implémentation en conséquence. `LiveBrain._llm()` passe `timeout=llm_timeout_seconds` et `max_retries=llm_max_retries` ; `LiveAnswerGenerator._call_llm()` passe `timeout` et `max_retries=0`. Les appels sont enveloppés par `asyncio.wait_for`. En cas d'échec : `AgentLLMError` dans le cerveau ⇒ `escalated` + `FAIL_CLOSED_ANSWER` ; `AnswerGenerationError` dans `/ask` ⇒ `503` ; dans le graphe, l'exception du RAG arrête le nœud agent avant tout outil. Aucun retour silencieux en mode démo n'est codé, ce qui évite de faire croire à l'utilisateur que le LLM a répondu.

### Solution 2

Exemple de simulation :

```python
import asyncio, os, random, time
BASE = float(os.environ.get("LLM_BACKOFF_BASE_SECONDS", 0.5))
CAP = float(os.environ.get("LLM_BACKOFF_MAX_SECONDS", 4.0))

async def call_with_backoff(errors):
    for attempt, status in enumerate(errors):
        await asyncio.sleep(0)  # simulate the call
        if status == 200:
            return "ok"
        if 400 <= status < 500 and status != 429:
            raise RuntimeError("non transient error")
        delay = min(CAP, BASE * (2 ** attempt)) * (0.5 + random.random() / 2)
        print(f"attempt {attempt+1} status {status} -> sleep {delay:.2f}s")
        await asyncio.sleep(delay)
    raise RuntimeError("exhausted")

asyncio.run(call_with_backoff([429, 503, 500]))
```

Ce code n'existe pas dans le dépôt : c'est le plan à intégrer autour des appels LangChain, avec un compteur d'échecs partagé dans Redis (clé par fournisseur, seuil `LLM_CIRCUIT_FAILURE_THRESHOLD`, ouverture `LLM_CIRCUIT_RECOVERY_SECONDS`, `half-open` à `LLM_CIRCUIT_HALF_OPEN_MAX_CALLS`) et un fournisseur de secours (`LLM_FALLBACK_*`) si le primaire est ouvert. En attendant, le timeout et le fail-closed existants protègent contre les blocages et les actions non sûres.

## 8 questions d'entretien

1. **Q : Pourquoi un mode démo déterministe ?**
   **R :** Pour développer, tester et démontrer sans clé, sans réseau et sans coût, avec des résultats reproductibles. La CI bloque les sockets sortantes et appelle uniquement le mode démo ; les tests n'utilisent jamais de LLM réel.
2. **Q : Pourquoi ne pas basculer silencieusement en mode démo si le LLM live échoue ?**
   **R :** Parce que l'utilisateur croirait que le modèle réel a répondu. En mode live, un échec doit être visible et sûr : escalade superviseur ou `503`, sans exécution d'action. C'est un choix explicite de l'ADR-006.
3. **Q : Que se passe-t-il exactement si `LiveBrain.route()` échoue ?**
   **R :** L'exception est convertie en `AgentLLMError`. `router_node()` renvoie `final_status="escalated"`, `answer=FAIL_CLOSED_ANSWER`, `error="AgentLLMError"`. Aucun agent spécialisé n'est appelé, donc aucun outil.
4. **Q : Que se passe-t-il si `/ask` échoue en mode live ?**
   **R :** `LiveAnswerGenerator` lève `AnswerGenerationError` ; la route `/ask` répond `503` avec un message invitant à escalader. Aucune réponse partielle ou inventée n'est renvoyée.
5. **Q : `LLM_MAX_RETRIES=2` suffit-il comme stratégie de résilience ?**
   **R :** Non. Le client résilient ajoute backoff exponentiel avec jitter, fournisseur de secours et quotas journaliers, et les tests les exercent avec un faux transport. Le disjoncteur partagé Redis n'est pas encore câblé.
6. **Q : Pourquoi un disjoncteur doit-il être partagé dans Redis ?**
   **R :** Parce que plusieurs instances API traitent les requêtes. Un disjoncteur en mémoire ouvrirait et fermerait différemment par instance ; partagé, il protège globalement le fournisseur et évite la tempête de retries quand il est déjà en panne.
7. **Q : Comment géreriez-vous les erreurs 4xx vs 5xx/429 ?**
   **R :** Une 4xx (hors 429) est une erreur de requête : inutile de réessayer, on remonte l'échec. Les 5xx, 429 et timeouts sont transitoires : nombre de tentatives borné, attente exponentielle avec jitter, puis ouverture du disjoncteur si le seuil est franchi.
8. **Q : Quelles métriques surveiller pour un fournisseur LLM ?**
   **R :** Latence par appel, taux d'erreur par statut, nombre de retries, état du disjoncteur (fermé/ouvert/half-open), bascules vers le secours, tokens d'entrée/sortie et coût. Ici `LLM_CALLS_TOTAL` et `LLM_CALL_DURATION_SECONDS` couvrent déjà appels et durée en mode live ; latence globale et taux d'erreur HTTP sont dans `HTTP_*` et les logs JSON.

## Lien avec le parcours DataCamp Associate AI Engineer for Developers

- **OpenAI API** : le chapitre applique directement les bonnes pratiques API : clé dans l'environnement, timeout, retries bornés, gestion des 429/5xx, `max_tokens`, température 0 pour la stabilité.
- **LLMOps** : distinction demo/live, fail-closed, métriques d'appels, gap assumé (disjoncteur/secours/quotas) : c'est la gestion d'exploitation d'une dépendance externe.
- **LangChain** : `ChatOpenAI` fournit `timeout`, `max_retries` et `with_structured_output`/`bind_tools` ; l'enveloppe `asyncio.wait_for` et les exceptions métier sont gérées dans notre code.
- **Embeddings / Pinecone** : le modèle d'embeddings est local, donc pas de panne réseau pour le retrieval ; la réindexation passe par le worker idempotent.
- **MCP** : si des outils passaient par un serveur MCP distant, il faudrait appliquer les mêmes timeouts, retries et fail-closed autour des appels d'outils.
- **Parcours DataCamp** : chapitre qui prépare les questions d'entretien sur la fiabilité et la dégradation contrôlée d'un système IA.
