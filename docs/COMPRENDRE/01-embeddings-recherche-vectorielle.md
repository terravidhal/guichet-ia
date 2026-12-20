# 01 — Embeddings et recherche vectorielle

> Brique : transformer du texte français en vecteurs, puis retrouver les bons passages dans PostgreSQL + pgvector.
> Notions DataCamp reliées : embeddings, Pinecone (équivalent ici : pgvector), OpenAI API (non nécessaire : modèle local), LLMOps (évaluation, seuils, réindexation).

## L'idée en 5 lignes

1. Chaque extrait de document (chunk) est transformé en vecteur de 384 nombres par un modèle multilingue local (`fastembed`), sans appel réseau.
2. En production, la recherche combine deux classements : le cosinus vectoriel (pgvector + index HNSW) et le plein texte français (`tsvector` + index GIN).
3. Les deux listes sont fusionnées par **Reciprocal Rank Fusion** (RRF) : chaque rang apporte `1 / (k + rang)`, ce qui récompense les passages bien classés dans les deux voies.
4. Des seuils empêchent de répondre sur un sujet hors corpus : score vectoriel minimal, couverture des mots significatifs de la question, ou similarité très forte.
5. L'ingestion versionne les documents et remplace les chunks d'une version dans une transaction courte, après calcul des embeddings hors transaction.

## Schéma

```text
Question française
   |
   |-- filter_query_terms() : retire les mots vides (le, la, de, quel, ...)
   |-- LocalEmbedder.embed_query() -> vecteur 384 dims (cache local .cache/fastembed)
   v
PostgreSQL
   |-- _VECTOR_SQL : ORDER BY embedding <=> vecteur  (index HNSW vector_cosine_ops) -> 40 candidats
   `-- _LEXICAL_SQL : WHERE tsv @@ to_tsquery('french', ...) (index GIN) -- ORDER BY ts_rank_cd -> 40 candidats
   v
Fusion RRF : score = 1/(60 + rang_vectoriel) + 1/(60 + rang_lexical)
   v
Filtre de pertinence :
   vector_score >= 0.20  ET  ( vector_score >= 0.65
                               OU (couverture_lexicale >= 0.34 ET vector_score >= 0.35) )
   v
Déduplication par (document_id, section_path) -> top_k = 6 passages avec citation [doc § section]
```

## Où c'est dans le code

- `app/rag/embeddings.py`
  - `LocalEmbedder` : charge le modèle `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384 dimensions) depuis `EMBEDDING_CACHE_DIR` (`.cache/fastembed` par défaut).
  - `LocalEmbedder._get_model()` : chargement paresseux, verrou de chargement, `local_files_only` piloté par `EMBEDDING_LOCAL_FILES_ONLY`.
  - `LocalEmbedder.warmup()` : précharge le modèle au démarrage ; `_encode_sync()` vérifie que la dimension vaut 384 ; `embed_documents()` / `embed_query()` exécutent l'encodage dans un `ThreadPoolExecutor(max_workers=1)` dédié.
- `app/rag/chunking.py`
  - `embeddable_text(document_title, section_path, content)` : texte réellement envoyé au modèle (titre + section + contenu).
  - `chunk_markdown()` / `split_long_text()` / `split_sections()` : découpage déterministe.
- `app/rag/ingest.py`
  - `ingest_corpus()` : parcourt `corpus/*.md`, calcule les embeddings hors transaction, puis persiste.
  - `_has_active_chunks()` : idempotence (document actif avec bons chunks et même SHA-256 ⇒ ignoré).
  - `_persist_document()` : archive l'ancienne version active, supprime les chunks de la version cible, insère les nouveaux chunks.
  - `_invalidate_answer_cache()` : supprime les clés Redis `guichet:rag:answer:*` après un changement de corpus.
- `app/rag/retrieval.py`
  - `retrieve(session, embedder, settings, question, top_k=None)` : fonction centrale.
  - `FRENCH_STOPWORDS`, `filter_query_terms()`, `_query_lexemes()`, `_tsquery_from_lexemes()`.
  - `_VECTOR_SQL` et `_LEXICAL_SQL` : requêtes pgvector et plein texte.
  - `_candidate_from_row()`, `_lexical_coverage()`, boucle RRF et filtres de seuils.
  - `RetrievedPassage.citation` : `"[document_id § section_path]"`.
- `app/db/models.py`
  - `Chunk.embedding` : `Vector(384)` (pgvector) ; `Chunk.tsv` : colonne générée `to_tsvector('french', content)`.
  - `Document` : clé `(id, version)`, index unique partiel `ux_documents_active_id` sur `status = 'active'`.
- `app/db/migrations/versions/0001_initial.py`
  - index HNSW : `ix_chunks_embedding_hnsw` (`USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)`), créé en `CONCURRENTLY`.
  - index GIN : `ix_chunks_tsv_gin` (`USING gin (tsv)`), créé en `CONCURRENTLY`.
- `app/core/config.py` : `embedding_*`, `chunk_*`, `retrieval_*` (top_k 6, candidats 40, seuils 0.20 / 0.35 / 0.34 / 0.65, RRF k=60).
- `tests/test_rag.py` : `test_hybrid_retrieval_finds_expected_sections`, `test_out_of_corpus_retrieval_returns_no_passage`, `test_chunking_keeps_headings_and_overlap`, `test_ingestion_is_idempotent_and_stores_embeddings`, `test_new_document_version_archives_old_chunks`.

## Ce qui se passe si on l'enlève

- **Sans embeddings** : la recherche ne reposerait que sur les mots exacts ; « Quand reçoit-on son argent ? » ne retrouverait pas « délai de paiement des gains ».
- **Sans recherche lexicale** : les montants, références (`T-2026-0046`), dates et seuils exacts seraient moins fiables, car un vecteur lisse les chiffres.
- **Sans fusion RRF ni seuils** : un passage moyennement proche sur un mot commun (« Paris » vs « paris sportifs ») pourrait être retenu et le refus hors corpus deviendrait aléatoire.
- **Sans index HNSW/GIN** : chaque recherche ferait un scan complet de `chunks`, acceptable sur 169 chunks, inacceptable à des millions.
- **Sans versionnement des documents** : réindexer écraserait l'ancien règlement pendant qu'une recherche concurrente le lit ; on pourrait citer une version périmée.
- **Sans cache local du modèle** : chaque démarrage d'instance téléchargerait le modèle ONNX, lent et dépendant du réseau.

## Deux exercices pratiques

### Exercice 1 — Changer le découpage et réindexer

- **Modifier** : dans l'environnement, `CHUNK_MAX_CHARS=800` et `CHUNK_OVERLAP_CHARS=100` (ou dans `app/core/config.py`).
- **Lancer** : `CHUNK_MAX_CHARS=800 CHUNK_OVERLAP_CHARS=100 .venv/bin/python -m app.rag.ingest --force`, puis `.venv/bin/python -m app.eval` et `.venv/bin/python -m evals.run_eval`.
- **Observer** : le nombre de chunks indexés augmente, le cache Redis de réponses est vidé, et les scores Hit@3 / MRR / rappel@5 peuvent bouger. Revenez aux valeurs 1200/200 et réindexez pour comparer.

### Exercice 2 — Voir l'effet des seuils sur les refus

- **Modifier** : `RETRIEVAL_MIN_SCORE=0.50` (au lieu de 0.20) dans l'environnement.
- **Lancer** : `.venv/bin/python -m app.eval` puis une question hors corpus et une question du corpus via `/ask`.
- **Observer** : des questions légitimes peuvent devenir des refus (`Hit@3` baisse). Avec `RETRIEVAL_MIN_SCORE=0.0`, des questions hors corpus peuvent trouver un passage et le refus hors corpus baisse. Conclusion : les seuils se règlent ensemble sur un jeu de questions, pas au hasard.

## Solutions

### Solution 1

```bash
CHUNK_MAX_CHARS=800 CHUNK_OVERLAP_CHARS=100 .venv/bin/python -m app.rag.ingest --force
.venv/bin/python -m app.eval
.venv/bin/python -m evals.run_eval
```

`ingest_corpus()` (`app/rag/ingest.py`) découpe chaque document en sections puis en fenêtres de 800 caractères avec 100 caractères de chevauchement. `--force` ignore l'idempotence et remplace les chunks de la version active. Le résultat de `app.eval` s'affiche en JSON (`hit_at_3`, `mrr`, `refusal_accuracy`) ; `evals.run_eval` réécrit `evals/RESULTATS.md`. Les embeddings sont recalculés localement ; aucun appel LLM n'est fait.

### Solution 2

```bash
RETRIEVAL_MIN_SCORE=0.50 .venv/bin/python -m app.eval
RETRIEVAL_MIN_SCORE=0.0  .venv/bin/python -m app.eval
```

Le filtre est dans `retrieve()` : `if candidate.vector_score < settings.retrieval_min_score: continue`. À 0,50 on coupe des passages dont le cosinus est entre 0,20 et 0,50 ; à 0,0 on laisse tout passer et la couverture lexicale reste le seul garde-fou (ou une similarité forte). Le bon réglage est un compromis mesuré : ici 0,20 avec le filet lexical 0,34 / 0,35 et le filet « similarité forte » 0,65.

## 8 questions d'entretien

1. **Q : Pourquoi 384 dimensions ?**
   **R :** C'est la taille de sortie du modèle `paraphrase-multilingual-MiniLM-L12-v2`. Elle est fixée dans `EMBEDDING_DIMENSIONS`, dans `Vector(384)` et vérifiée à l'encodage. Changer de modèle impose une migration de dimension et une réindexation via worker.
2. **Q : Différence entre recherche vectorielle et recherche lexicale ?**
   **R :** La vectorielle capte le sens et les reformulations ; la lexicale capte les mots exacts, chiffres, références et négations. On combine les deux pour éviter les faiblesses de chacune.
3. **Q : Qu'est-ce que RRF et pourquoi k = 60 ?**
   **R :** Reciprocal Rank Fusion additionne `1/(k + rang)` pour chaque liste classée. k = 60 est une valeur standard qui atténue l'écart entre le 1er et le 2e rang et évite qu'une seule liste domine. Ici chaque voie pèse pareil.
4. **Q : Pourquoi un index HNSW plutôt qu'un IVFFlat ?**
   **R :** HNSW offre un bon rappel et une latence faible sans phase d'entraînement des listes (contrairement à IVFFlat). En contrepartie il consomme plus de mémoire et coûte plus cher à construire. Les paramètres `m=16` et `ef_construction=64` sont dans la migration 0001.
5. **Q : Pourquoi ne pas utiliser Pinecone ?**
   **R :** Pour garder une seule source de vérité transactionnelle avec les données métier et l'audit, éviter un second système à sauvegarder et simplifier les tests locaux. Pinecone apporte l'échelle managée ; pgvector suffit ici et se remplace plus tard derrière une interface `Embedder`/`retrieve`.
6. **Q : Comment évite-t-on de répondre sur un sujet hors corpus ?**
   **R :** Double garde : le routeur classe `hors_sujet` sous le seuil de confiance, et `retrieve()` exige un score vectoriel minimal plus une couverture lexicale suffisante (ou une similarité très forte). Sans passage retenu, `RagService.ask()` renvoie le refus explicite.
7. **Q : Que se passe-t-il si on change le modèle d'embeddings ?**
   **R :** Les anciens vecteurs ne sont plus comparables aux nouveaux. Il faut pré-télécharger le modèle, faire une réindexation complète (`make reindex` ou job `arq` avec `force=True`), idéalement dans une nouvelle version de colonne/table au sens expand/contract. Le cache de réponses est invalidé à l'ingestion.
8. **Q : Pourquoi les embeddings sont-ils calculés hors transaction ?**
   **R :** L'encodage peut prendre du temps (surtout au premier appel). Garder une transaction ouverte pendant ce temps bloquerait des connexions et des verrous. `_persist_document()` n'ouvre la transaction qu'après le calcul des vecteurs.

## Lien avec le parcours DataCamp Associate AI Engineer for Developers

- **Embeddings** : chapitre central — vecteurs denses, similarité cosinus, modèle multilingue, impact du découpage sur la recherche.
- **Pinecone** : le cours présente une base vectorielle managée ; ici l'équivalent fonctionnel est pgvector (colonne `Vector(384)`, index HNSW) et la leçon transférable est le couple « index + top_k + seuil ».
- **OpenAI API** : les embeddings OpenAI ne sont pas utilisés (coût, réseau, données internes) ; le code isole le calcul derrière `Embedder` pour pouvoir en brancher un plus tard.
- **LangChain** : non impliqué dans le retrieval (requêtes SQL explicites et typées) ; `langchain-openai` sert uniquement à la génération/routage en mode live.
- **LLMOps** : seuils configurables, évaluation Hit@3/MRR/refus, réindexation idempotente et invalidation de cache sont les réflexes d'exploitation d'un index.
- **MCP** : sans objet pour la recherche vectorielle ; le chapitre suivant montre comment le corpus devient des réponses citées.
