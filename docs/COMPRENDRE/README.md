# Comprendre Guichet IA — cours pour maîtriser le projet à 100 %

Ce dossier explique **Guichet IA** (assistant interne du groupe fictif **PariDemo**) chapitre par chapitre, en français simple. Chaque chapitre suit le même plan : l'idée en 5 lignes, un schéma, où c'est dans le code (fichiers et fonctions), ce qui se passe si on l'enlève, deux exercices pratiques avec solutions séparées, huit questions d'entretien, et le lien avec le parcours **DataCamp Associate AI Engineer for Developers** (OpenAI API, embeddings, Pinecone, LangChain, LLMOps, MCP).

## Ordre de lecture conseillé

1. [00 — Vue d'ensemble : le trajet d'une demande](00-vue-d-ensemble.md)
2. [01 — Embeddings et recherche vectorielle](01-embeddings-recherche-vectorielle.md)
3. [02 — RAG : découpage, citations, refus](02-rag.md)
4. [03 — LangGraph : état, nœuds, arêtes, interruption, checkpointer](03-langgraph.md)
5. [04 — Function calling et outils métier](04-function-calling-outils.md)
6. [05 — OAuth2, JWT et scopes](05-oauth2-jwt-scopes.md)
7. [06 — Garde-fous](06-gardefous.md)
8. [07 — Traçabilité et audit](07-tracabilite-audit.md)
9. [08 — Évaluations](08-evaluations.md)
10. [09 — File de tâches et worker](09-file-de-taches-worker.md)
11. [10 — Résilience des appels LLM](10-resilience-llm.md)
12. [11 — Observabilité](11-observabilite.md)
13. [12 — Docker et Docker Compose](12-docker-compose.md)
14. [13 — Kubernetes, Helm et HPA](13-kubernetes-helm-hpa.md)
15. [14 — Intégration continue](14-ci.md)
16. [15 — Montée en charge](15-montee-en-charge.md)

Documents compagnons :
- [`../DEMO-5-MIN.md`](../DEMO-5-MIN.md) — script mot à mot d'une démo de 5 minutes.
- [`../QUESTIONS-PIEGES.md`](../QUESTIONS-PIEGES.md) — 30 questions difficiles avec réponses.
- [`../DECISIONS.md`](../DECISIONS.md) — ADR-001 à ADR-026.
- [`../ECHELLE.md`](../ECHELLE.md) — mesures Locust et plan de capacité.

## Tableau de correspondance avec le parcours DataCamp

| Chapitre | OpenAI API | Embeddings | Pinecone (→ pgvector) | LangChain | LLMOps | MCP (→ outils internes) |
|---|---|---|---|---|---|---|
| 00 Vue d'ensemble | ● | ● | ○ | ● | ● | ○ |
| 01 Embeddings / vectoriel | ○ | ● | ● | – | ● | – |
| 02 RAG | ● | ● | ● | ● | ● | ○ |
| 03 LangGraph | ● | ○ | ○ | ● | ● | ● |
| 04 Outils / function calling | ● | – | – | ● | ● | ● |
| 05 OAuth2 / JWT / scopes | ○ | – | – | – | ● | ● |
| 06 Garde-fous | ● | ○ | – | ● | ● | ● |
| 07 Traçabilité / audit | ● | ○ | ○ | ● | ● | ● |
| 08 Évaluations | ● | ● | ● | ○ | ● | ○ |
| 09 Worker / file | – | ● | ● | – | ● | – |
| 10 Résilience LLM | ● | – | – | ● | ● | ○ |
| 11 Observabilité | ● | ● | ○ | ● | ● | ● |
| 12 Docker / Compose | ● | ● | ○ | – | ● | – |
| 13 Kubernetes / Helm | ● | ● | ● | – | ● | – |
| 14 CI | ● | ● | ○ | – | ● | – |
| 15 Montée en charge | ● | ● | ● | – | ● | ○ |

Légende : ● notion centrale du chapitre · ○ appliquée en passant ou comparée · – sans objet.
Rappels : **Pinecone n'est pas utilisé** (remplacé par PostgreSQL + pgvector) ; **MCP n'est pas implémenté** (les outils sont un registre interne typé) ; **aucun appel LLM réel** n'a été fait faute de clé (mode démo déterministe) ; le client LLM réel (retries 429/5xx, secours, quotas, raisonnement retiré, repli JSON texte) et le job de rétention de l'audit (partitions futures + purge tracée) sont **livrés et testés avec de faux clients** ; le disjoncteur partagé Redis et l'archivage froid externe restent à câbler.

## Comment travailler ce cours

Pour chaque chapitre :
1. Lisez « L'idée en 5 lignes » puis récitez-la de mémoire.
2. Suivez le schéma en ouvrant les fichiers cités dans « Où c'est dans le code ».
3. Répondez aux 8 questions à l'oral avant de lire les réponses.
4. Faites les deux exercices sans regarder les solutions, puis comparez.
5. Refaites la démo de 5 minutes (`../DEMO-5-MIN.md`) à voix haute.
