# 02 — RAG : découpage, citations, refus

> Brique : répondre en français uniquement à partir du corpus interne, avec une citation vérifiable pour chaque extrait, ou refuser proprement.
> Notions DataCamp reliées : OpenAI API (génération), embeddings (retrieval), Pinecone (remplacé par pgvector), LangChain (`ChatOpenAI`), LLMOps (cache, garde-fous, évaluation), MCP (non utilisé).

## L'idée en 5 lignes

1. Le corpus est composé de 17 documents Markdown français avec un en-tête YAML (`doc_id`, `title`, `version`, ...) ; le découpage suit les titres `##`/`###` pour que chaque chunk garde son contexte.
2. La question est nettoyée, cherchée dans le cache Redis, puis envoyée à la recherche hybride ; seuls les passages retenus sont montrés au générateur.
3. En mode démo, un générateur extractif choisit des phrases/tableaux des passages et accole la citation exacte `[document_id § section]` ; en mode live, un LLM compatible OpenAI rédige à partir des seuls passages.
4. Après génération, chaque citation est vérifiée contre l'ensemble des passages fournis ; une citation inventée ou une réponse sans citation déclenche `GroundingViolationError` et une réponse `503` (aucune invention silencieuse).
5. Sans passage pertinent, la réponse est un refus français explicite (`refused=true`, `citations=[]`, `sources=[]`), jamais une réponse vague inventée.

## Schéma

```text
Question
  |
  v
RagService.ask()  (app/rag/service.py)
  |-- normalisation + redaction PII
  |-- RagAnswerCache.get(cle SHA-256)  --> si hit : retour cached=true + audit retrieval.search
  |-- session SQL courte : retrieve()  --> passages[] (vide = refus)
  |-- fermeture de la session AVANT génération
  |-- AnswerGenerator.generate(question, passages)
  |     |- DemoAnswerGenerator : phrases/tableaux extraits + citation
  |     `- LiveAnswerGenerator : ChatOpenAI + contrôle des citations
  |-- RagAnswerCache.set() (TTL 300 s)
  `-- audit retrieval.search + log rag_ask_completed + métriques
```

## Où c'est dans le code

Découpage et ingestion :
- `app/rag/chunking.py` — `load_corpus_file()` (frontmatter YAML + SHA-256), `split_sections()` (titres `##`/`###`, ignore les blocs de code ```), `split_long_text()` (fenêtres `CHUNK_MAX_CHARS` + `CHUNK_OVERLAP_CHARS`), `chunk_markdown()`, `embeddable_text()`.
- `app/rag/ingest.py` — `ingest_corpus()`, `_persist_document()`, `_has_active_chunks()`. Chaque chunk stocke `section_path` et un contenu qui commence par le titre de section.
- `app/db/models.py` — `Document`, `Chunk` (`content`, `section_path`, `ordinal`, `embedding`, `tsv`).

Recherche et cache :
- `app/rag/retrieval.py` — `retrieve()`, `RetrievedPassage.citation`, seuils de pertinence.
- `app/rag/cache.py` — `cache_key(question, settings)` (empreinte SHA-256 incluant modèle, mode LLM, top_k et seuils), `RagAnswerCache.get()` / `set()` (TTL `RETRIEVAL_CACHE_TTL_SECONDS`, 300 s).
- `app/core/config.py` — `retrieval_cache_ttl_seconds`, `chunk_max_chars`, `chunk_overlap_chars`, `llm_max_output_tokens`.

Génération :
- `app/rag/generator.py`
  - `REFUSAL_MESSAGE` : texte exact du refus.
  - `DemoAnswerGenerator.generate()` : déterministe, sans réseau ; `_body_units()`, `_unit_score()`, `_question_tokens()` choisissent les extraits les plus proches de la question.
  - `LiveAnswerGenerator.generate()` : appelle `_call_llm()`, rejette « REFUS » ou vide, extrait toutes les citations via `CITATION_RE` et lève `GroundingViolationError` si une citation n'est pas dans `allowed`.
  - `_build_grounding_messages()` : prompt système strict (français, uniquement les passages, format de citation, réponse `REFUS` si insuffisant).
  - `build_answer_generator(settings)` : choisit démo ou live selon `settings.llm_mode`.
- `app/rag/service.py` — `RagService.ask()`, `RagService._record_search()` : orchestration et audit.
- `app/rag/schemas.py` — `AskRequest`, `AskResponse`, `RagAnswer`, `SourceView` (extrait tronqué à 320 caractères, scores vectoriel, lexical, RRF).
- `app/api/routes/ask.py` — `ask()` : endpoint authentifié `POST /ask`, transforme `AnswerGenerationError` en `503`.
- `app/agents/graph.py` — `make_agent_node()` appelle `deps.rag_service.ask()` pour tous les agents et injecte `rag_answer`, `citations`, `sources`, `rag_refused` dans l'état ; `compose_answer()` évite de répéter un refus sans fait métier.
- `tests/test_rag.py` : `test_ask_endpoint_is_authenticated_grounded_and_cached`, `test_ask_endpoint_refuses_out_of_corpus_questions`, `test_live_generator_checks_citations_without_network`.

## Ce qui se passe si on l'enlève

- **Sans découpage par titres** : les tableaux et questions FAQ seraient coupés au milieu ; une réponse pourrait citer une section qui ne contient pas l'information.
- **Sans vérification des citations en sortie** : un LLM pourrait inventer `[03-paiement-gains-et-delais § XYZ]` ou répondre sans source ; l'utilisateur croirait le corpus fautif.
- **Sans refus explicite** : le modèle répondrait à partir de ses connaissances générales, ce qui est inacceptable pour des règles de paris, des montants et des délais.
- **Sans cache Redis** : chaque question répétée relancerait embedding, SQL et LLM ; le coût et la latence augmenteraient alors que 70 % du trafic est répétitif.
- **Sans audit `retrieval.search`** : impossible de savoir quels passages ont fondé une réponse, ni si elle venait du cache.

## Deux exercices pratiques

### Exercice 1 — Voir le cache et les citations changer

- **Modifier** : rien ; ajoutez éventuellement un suffixe unique à la question pour contourner le cache.
- **Lancer** : posez deux fois la même question à `POST /ask` avec un jeton agent, puis une troisième fois avec un suffixe unique, par exemple `« Quelle est la retenue sur les gains d'un pari hippique ? (test 42) »`.
- **Observer** : `cached` vaut `false` au premier appel, `true` au deuxième, `false` au troisième. Comparez `citations` et `sources[].citation` : chaque citation de la réponse figure dans les sources. Regardez `GET /audit?trace_id=...` : chaque appel écrit un `retrieval.search` avec `cached`, `passages`, `citations`, `input_tokens`, `output_tokens`.

### Exercice 2 — Provoquer une citation inventée

- **Modifier** : écrivez un petit script Python (ou un test) qui remplace le générateur par un faux générateur renvoyant une citation absente des passages.
- **Lancer** : le script ci-dessous.
- **Observer** : `GroundingViolationError` (ou `AnswerGenerationError`) est levée ; `RagService.ask()` ne renvoie pas de réponse inventée ; via l'API, `/ask` renvoie `503` avec le message « Aucune réponse n'a été inventée ».

```python
import asyncio
from app.core.config import get_settings
from app.db.session import create_db_engine, create_session_factory
from app.rag.embeddings import LocalEmbedder
from app.rag.generator import GeneratedAnswer, GroundingViolationError, LiveAnswerGenerator
from app.rag.service import RagService

class FakeCache:
    async def get(self, key): return None
    async def set(self, key, value): pass

class FakeGenerator:
    async def generate(self, question, passages):
        raise GroundingViolationError("Citation not present in passages")

async def main():
    s = get_settings()
    engine = create_db_engine(s)
    rag = RagService(s, create_session_factory(engine), LocalEmbedder(s), FakeCache(), FakeGenerator())
    try:
        await rag.ask("Quelle est la retenue sur les gains d'un pari hippique ?")
    except GroundingViolationError as exc:
        print("bloqué :", exc)
    finally:
        rag._embedder.close()
        await engine.dispose()

asyncio.run(main())
```

## Solutions

### Solution 1

`POST /ask` appelle `RagService.ask()`. La clé de cache est `cache_key(normalized_question, settings)` : elle inclut la question normalisée (minuscules, espaces réduits) et les paramètres de retrieval/modèle. Un suffixe unique change la clé, donc force un miss et un nouveau calcul de retrieval + génération. Le premier appel renvoie `cached=false`, le second `cached=true` (via `model_copy(update={"cached": True})`). Les citations sont contrôlées en mode live par `LiveAnswerGenerator.generate()` ; en démo, elles sont construites directement depuis `passage.citation`. Le `trace_id` est récupéré par `_record_search()` et écrit dans `retrieval.search`.

### Solution 2

Le script ci-dessus remplace le générateur par un faux qui lève `GroundingViolationError`. `RagService.ask()` laisse remonter l'exception après avoir audité l'échec (`error="GroundingViolationError"`). Dans le vrai chemin live, la même erreur survient si `LiveAnswerGenerator.generate()` détecte un marqueur `[doc § section]` inconnu ou aucune citation. L'endpoint `POST /ask` (`app/api/routes/ask.py:ask`) attrape `AnswerGenerationError` et renvoie `503`. Remarque : une utilisation réelle de `LiveAnswerGenerator` nécessiterait une clé LLM ; le test unitaire `test_live_generator_checks_citations_without_network` injecte un faux appel pour vérifier ce contrôle sans réseau.

## 8 questions d'entretien

1. **Q : Qu'est-ce qu'un RAG ?**
   **R :** Retrieval-Augmented Generation : on récupère des passages pertinents dans une base documentaire, puis on demande au modèle de répondre uniquement à partir d'eux, avec citations. Cela réduit les hallucinations et rend la réponse vérifiable.
2. **Q : Pourquoi découper par titres Markdown plutôt que par taille fixe ?**
   **R :** Pour conserver le contexte sémantique (titre de section, tableau, question FAQ entière) et pouvoir citer une section précise. Les sections trop longues sont ensuite fenêtrées avec chevauchement.
3. **Q : Que garantit la citation `[document_id § section]` ?**
   **R :** Elle relie chaque affirmation à un document et une section du corpus versionné. `verify_node` et `LiveAnswerGenerator` vérifient que la citation appartient aux sources réellement récupérées.
4. **Q : Que se passe-t-il si le LLM répond sans citation ?**
   **R :** `LiveAnswerGenerator` lève `GroundingViolationError`, l'endpoint `/ask` renvoie `503`, et dans le graphe le nœud `verify` bloque la réponse (`ungrounded_citation`) pour la remplacer par `FAIL_CLOSED_ANSWER` et escalader.
5. **Q : Pourquoi fermer la session SQL avant la génération ?**
   **R :** Pour ne pas immobiliser une connexion du pool pendant un appel LLM ou une génération longue. Le pool est borné (8 + 12 par défaut) et partagé entre toutes les requêtes concurrentes.
6. **Q : Le cache Redis peut-il servir une réponse périmée après mise à jour du corpus ?**
   **R :** En principe non : `ingest_corpus()` appelle `_invalidate_answer_cache()` dès qu'un document change, et la clé inclut version de modèle et paramètres de retrieval. En cas d'échec Redis, le cache est ignoré (miss) et la base reste la vérité.
7. **Q : Que contient le prompt du générateur live ?**
   **R :** Un prompt système strict (français, uniquement les passages, format de citation, `REFUS` si insuffisant, pas de conseil de pari) et un prompt humain avec les passages numérotés et la question expurgée des PII (`_build_grounding_messages`).
8. **Q : Comment mesure-t-on la qualité du RAG ?**
   **R :** Avec `make eval` (jeu doré de 50 questions : Hit@3, MRR, taux de refus hors corpus) et `make eval-cases` (47 cas : routage, rappel@5, refus, blocage d'injections). Les chiffres versionnés sont en mode démo, sans LLM réel.

## Lien avec le parcours DataCamp Associate AI Engineer for Developers

- **OpenAI API** : le générateur live utilise un client compatible OpenAI (`langchain-openai`), avec timeout, `max_retries=0`, température 0 et plafond de tokens ; sans clé, le générateur démo reproduit le même contrat sans réseau.
- **Embeddings** : `RagService.ask()` s'appuie sur le retrieval hybride du chapitre 01 (embedding local + pgvector + plein texte).
- **Pinecone** : remplacé par pgvector ; la logique « top_k + seuil + métadonnées de citation » est identique à celle d'un index managé.
- **LangChain** : `ChatOpenAI` et les messages `SystemMessage`/`HumanMessage` sont utilisés en mode live ; en démo, aucune dépendance réseau n'est nécessaire.
- **LLMOps** : le RAG illustre cache, TTL, invalidation, audit des recherches, contrôle des sorties et évaluations hors ligne.
- **MCP** : non utilisé ; le corpus est exposé comme outil interne via `RagService`, pas comme serveur MCP.
