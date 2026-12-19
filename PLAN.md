# Plan — Guichet IA (PariDemo, opérateur fictif)

> Version 1 — 19 décembre 2026. Document de conception destiné à être lu par un recruteur technique.
> PariDemo est un opérateur **fictif** de paris hippiques et sportifs. Toute ressemblance avec un
> opérateur réel, son nom, son logo ou ses couleurs serait fortuite. Les références réglementaires
> (ARJH, médiateur, obligations de déclaration) sont fictives et servent uniquement la démonstration.

## 1. Objectif et périmètre

**Guichet IA** est l'assistant interne des conseillers (service client et réseau d'agences) de
PariDemo. Un conseiller y dépose une question ou la demande d'un client. Le guichet :

1. classe la demande (catégorie, priorité, risque) et l'oriente vers le bon agent IA ;
2. répond en s'appuyant **uniquement** sur le corpus documentaire interne, avec des citations
   vérifiables (document + section) ;
3. interroge les outils métier en lecture (dossier client, paiements, limites, auto-exclusion) ;
4. propose ou exécute **uniquement** les actions autorisées par le rôle de l'utilisateur et par le
   profil de l'agent ;
5. place toute action sensible (mouvement d'argent, KYC, déblocage, clôture) en attente d'une
   **validation humaine** (principe des 4 yeux, approbateur ≠ demandeur) ;
6. trace chaque étape (routage, sources, appels d'outils, args/résultats expurgés, approbation,
   latence) dans un journal d'audit chaîné et consultable.

**Hors périmètre** : interface client finale, intégration à un vrai PSP, conseil juridique, casino
ou paris à crédit (PariDemo n'en propose pas), entraînement d'un LLM.

**Contrainte de démonstration** : sans clé `LLM_API_KEY`, l'application bascule automatiquement en
mode `demo` (faux LLM déterministe à base de règles et gabarits) ; tous les tests tournent dans ce
mode et n'appellent jamais de LLM réel. Avec une clé, `langchain-openai` appelle l'API compatible
OpenAI configurée par `LLM_BASE_URL` / `LLM_MODEL`.

## 2. Architecture

### 2.1 Vue d'ensemble

```mermaid
flowchart LR
  subgraph Clients["Postes internes"]
    U1["Conseiller service client"]
    U2["Conseiller / responsable agence"]
    U3["Superviseur, conformité, auditeur"]
  end

  subgraph App["Guichet IA (FastAPI, Python 3.12)"]
    API["API REST + console web interne"]
    AUTH["Auth & RBAC<br/>rôle humain"]
    GRAPH["Graphe LangGraph<br/>orchestration multi-agents"]
    POLICY["Moteur de politique<br/>garde-fous + approbations"]
    TOOLS["Registre d'outils typés<br/>Pydantic"]
    RAG["RAG hybride<br/>pgvector + plein texte FR"]
    AUDIT["Trace & audit<br/>hash chaîné"]
    FAKE["LLM factice déterministe<br/>(mode demo)"]
  end

  subgraph Data["Données"]
    PG[("PostgreSQL 16<br/>+ pgvector")]
    REDIS[("Redis 7<br/>cache, quotas, files")]
    CORPUS[("corpus/ Markdown<br/>16 documents")]
    EMB["fastembed local<br/>multilingue 384 dims"]
  end

  subgraph Ext["Externe optionnel"]
    LLM["API compatible OpenAI<br/>LLM_BASE_URL / LLM_MODEL"]
  end

  U1 --> API
  U2 --> API
  U3 --> API
  API --> AUTH --> GRAPH
  GRAPH --> RAG
  GRAPH --> TOOLS
  GRAPH --> POLICY
  GRAPH -. "sans clé" .-> FAKE
  GRAPH -. "avec clé" .-> LLM
  TOOLS --> POLICY
  POLICY --> AUDIT
  GRAPH --> AUDIT
  CORPUS --> RAG
  EMB --> RAG
  RAG --> PG
  TOOLS --> PG
  AUDIT --> PG
  API --> REDIS
  U3 -. "valide / refuse" .-> POLICY
```

### 2.2 Choix techniques

| Couche | Choix | Justification |
|---|---|---|
| API | Python 3.12, FastAPI, Pydantic v2 | Typage de bout en bout, OpenAPI, validation stricte des entrées d'outils |
| Persistance | PostgreSQL + pgvector, SQLAlchemy 2 (sync ou async), Alembic | Source de vérité relationnelle + recherche vectorielle dans le même SGBD |
| Cache / coordination | Redis | Quotas et rate limiting, cache de retrieval, verrous d'idempotence, diffusion SSE des validations |
| Orchestration | LangGraph + LangChain (`langchain-openai`) | Graphe explicite avec états, interruptions humaines et reprise |
| Embeddings | `fastembed` local, modèle multilingue `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384 dimensions), téléchargé dans `.cache/` du projet | Français correct, pas de dépendance réseau à l'exécution, pas de coût |
| Recherche | Hybride : cosinus pgvector + `tsvector` français, fusion RRF, seuil de pertinence | Meilleure rappel que le vectoriel seul sur les chiffres et références |
| Interface de démo | Console web interne légère servie par FastAPI (HTML/JS sans build) + Swagger | Un seul processus, zéro chaîne Node, lisible en démo |
| Qualité | pytest, ruff, mypy strict, couverture ciblée | CI reproductible |
| Conteneurs | Docker multi-étapes non-root, docker compose (api, postgres/pgvector, redis, migration) | Reproductibilité |
| CI/CD | GitHub Actions : lint, types, tests, build image, grep secrets | Preuve DevOps |
| Kubernetes | manifests : Namespace, ConfigMap, Secret (référence), Deployment, Service, Ingress, HPA, PDB, NetworkPolicy, Job de migration, probes | Déploiement réaliste |
| Config | `.env.dev` chargé en dev (jamais affiché, jamais commité), `.env.example` factice, variables `LLM_*` | Séparation des secrets |

### 2.3 Graphe d'agents (LangGraph)

```mermaid
flowchart TD
  START([Demande déposée]) --> INTAKE["intake<br/>normalisation, détection PII,<br/>langue, prompt-injection"]
  INTAKE --> TRIAGE{"triage<br/>urgent / hors périmètre ?"}
  TRIAGE -->|"auto-exclusion, fraude, mineur,<br/>compte compromis"| URGENT["agent_jeu_responsable<br/>ou agent_conformite<br/>priorité P1"]
  TRIAGE -->|"hors périmètre ou illisible"| CLARIFY["demande de précision<br/>ou escalade humaine"]
  TRIAGE -->|"demande standard"| ROUTER["router<br/>catégorie + agent cible"]

  ROUTER --> FAQ["agent_documentaire<br/>RAG + citations"]
  ROUTER --> COMPTE["agent_compte<br/>KYC, accès, limites"]
  ROUTER --> PAIEMENT["agent_paiements<br/>gains, retraits, délais"]
  ROUTER --> RECLAM["agent_reclamations<br/>dossiers, délais, médiateur"]
  ROUTER --> REMB["agent_remboursements<br/>rules engine"]
  ROUTER --> CONFORM["agent_conformite<br/>fraude, IBAN, AML"]
  ROUTER --> JR["agent_jeu_responsable<br/>auto-exclusion, limites"]
  URGENT --> CONFORM
  URGENT --> JR

  FAQ --> VERIFY
  COMPTE --> VERIFY
  PAIEMENT --> VERIFY
  RECLAM --> VERIFY
  REMB --> VERIFY
  CONFORM --> VERIFY
  JR --> VERIFY

  VERIFY["verify_answer<br/>citations ⊆ passages,<br/>chiffres recalculés,<br/>pas d'action interdite"] --> DECIDE{"action<br/>proposée ?"}

  DECIDE -->|"non"| RESPOND["respond<br/>réponse + sources + trace"]
  DECIDE -->|"action autorisée<br/>non sensible"| EXEC["execute_tool<br/>idempotent, journalisé"]
  DECIDE -->|"action sensible"| APPROVAL["human_approval<br/>interrupt LangGraph<br/>4 yeux + TTL"]
  APPROVAL -->|"refusée"| RESPOND
  APPROVAL -->|"approuvée"| EXEC
  EXEC --> RESPOND
  CLARIFY --> RESPOND
  RESPOND --> END([Réponse au conseiller])

  VERIFY -. "source absente,<br/>doute, boucle max atteinte" .-> ESCALATE["escalade humaine<br/>sans action"]
  ESCALATE --> RESPOND
```

**Agents et responsabilités**

| Agent | Rôle | Outils autorisés (lecture) | Actions sensibles qu'il peut *proposer* |
|---|---|---|---|
| `router` | Classement + priorité | aucun (LLM seul, règles de secours) | aucune |
| `agent_documentaire` | Questions réglementaires, FAQ, glossaire | `search_corpus` | aucune |
| `agent_compte` | KYC, accès, coordonnées, limites | `get_client`, `get_kyc_status`, `get_limits` | `propose_limit_increase` (programmée), `request_documents` (non sensible), aucun changement d'IBAN |
| `agent_paiements` | Gains, retenues, délais, retraits | `get_client`, `get_payments`, `calculate_withholding`, `check_limits` | `propose_refund` |
| `agent_reclamations` | Recevabilité, délais, médiateur | `get_client`, `get_payments`, `get_requests` | `create_complaint_case` (non sensible), `propose_refund` |
| `agent_remboursements` | Moteur de règles (non-partant, report, erreur) | `get_payments`, `get_bet`, `check_cancellation_window` | `propose_refund`, `cancel_recent_bet` (règle déterministe) |
| `agent_conformite` | Fraude, IBAN tiers, soupçon, gel | `get_client`, `get_payments`, `get_audit_events` | `propose_fraud_hold`, `propose_unblock`, `propose_kyc_decision`, `propose_close_case` |
| `agent_jeu_responsable` | Auto-exclusion, limites, détresse | `get_client`, `get_auto_exclusion` | `activate_auto_exclusion` (exécution immédiate protectrice), `propose_limit_increase` interdite |
| `verify_answer` | Contrôle final | recalcule les montants via Python | aucune |

Règles de routage : un message contenant une demande d'auto-exclusion, une mention de mineur, une
menace, un compte compromis ou un soupçon de fraude va **directement** en P1 sans attendre le
classement fin. Un message mêlant plusieurs sujets est découpé en sous-demandes (max 3) ou escaladé.
Les agents ne se parlent pas librement : seul l'état typé du graphe circule, et chaque transfert
reprend la trace `trace_id`.

### 2.4 Cycle d'une demande

1. `POST /v1/requests` (ou console) crée un `request` et un `agent_run`.
2. `intake` détecte PII, injection, urgence ; le texte est stocké, les champs sensibles masqués
   dans les journaux.
3. `router` choisit 1 agent (ou une paire P1). Chaque agent récupère les passages (RAG) et les
   faits métier via outils en lecture, avec un budget maximal (≤ 4 appels d'outils, ≤ 6 passages).
4. L'agent produit une réponse structurée (`answer`, `citations`, `facts`, `proposed_actions`,
   `needs_human`).
5. `verify_answer` vérifie : citations rattachées à des passages réellement récupérés ; chiffres
   recalculés ; aucune promesse interdite ; aucune action hors profil.
6. Si action sensible : `human_approval` interrompt le graphe, crée une demande d'approbation
   (TTL 24 h, hash des arguments, clé d'idempotence). L'approbateur est notifié (SSE/console).
   À la reprise, si le hash des arguments diffère, l'approbation est invalidée.
7. `respond` écrit la réponse, les sources citées et la trace. Les runs sont rejouables depuis
   l'état persisté (checkpoints LangGraph en PostgreSQL).

## 3. Modèle de données

```mermaid
erDiagram
  AGENCY ||--o{ CLIENT : "ouverte_en_agence (optionnel)"
  AGENCY ||--o{ REQUEST : "déposée_en"
  EMPLOYEE ||--o{ REQUEST : "dépose"
  EMPLOYEE ||--o{ APPROVAL : "demande / approuve"
  CLIENT ||--o{ REQUEST : "concerne"
  CLIENT ||--o{ PAYMENT : "bénéficie"
  CLIENT ||--o| JEU_RESPONSABLE_EVENT : "auto_exclusion"
  REQUEST ||--o{ MESSAGE : "contient"
  REQUEST ||--o{ AGENT_RUN : "déclenche"
  REQUEST ||--o{ COMPLAINT : "devient"
  AGENT_RUN ||--o{ AGENT_STEP : "étape"
  AGENT_RUN ||--o{ RUN_SOURCE : "cite"
  AGENT_STEP ||--o{ TOOL_CALL : "appelle"
  APPROVAL ||--o| TOOL_CALL : "autorise"
  TOOL_CALL ||--o{ PAYMENT : "peut_créer"
  DOCUMENT ||--o{ CHUNK : "découpé"
  RUN_SOURCE }o--|| CHUNK : "pointe"
  PAYMENT }o--o| REQUEST : "lié_à"
  CLIENT ||--o{ AUDIT_EVENT : "sujet"

  EMPLOYEE {
    uuid id PK
    text email UK
    text role "agent_support|agent_agence|responsable_agence|superviseur_support|conformite|auditeur|admin"
    uuid agency_id FK
    bool active
  }
  AGENCY {
    text id PK "AG-IDF-01"
    text region
    text name
    bool extended_hours
    text status
  }
  CLIENT {
    text id PK "C-000101"
    text first_name
    text last_name
    date birth_date
    text email
    text kyc_level "0|1|2"
    text kyc_status
    text account_status "active|suspended|auto_excluded|closed"
    int balance_cents
    text iban_last4
    text iban_hash
    int daily_stake_limit_cents
    timestamptz auto_exclusion_until
    jsonb flags
    timestamptz created_at
  }
  REQUEST {
    text id PK "T-2026-0041"
    text client_id FK
    text agency_id FK
    text channel "agence|chat_telephone|email|console"
    text created_by_role
    text subject
    text body
    text category "rempli par le triage"
    text priority "P1..P4"
    text status "nouveau|en_cours|en_attente_validation|en_attente_client|escalade|resolu|clos"
    text assigned_agent
    timestamptz created_at
    timestamptz updated_at
  }
  MESSAGE {
    uuid id PK
    text request_id FK
    text author_type "employee|client|agent_ia"
    text body_redacted
    timestamptz created_at
  }
  PAYMENT {
    text id PK "P-2026-000101"
    text client_id FK
    text request_id FK
    text bet_reference
    text type "deposit|withdrawal|win|refund"
    text status "completed|pending|processing|on_hold|disputed|failed|rejected"
    text method "card|cash_agency|sepa_transfer|cheque"
    bigint amount_cents
    bigint gross_cents
    bigint withholding_cents
    char currency "EUR"
    text iban_last4
    text reference
    timestamptz created_at
    timestamptz completed_at
    jsonb metadata
  }
  COMPLAINT {
    text id PK "R-2026-000154"
    text request_id FK
    text client_id FK
    text status "recu|instruction|reponse|escalade_mediateur|clos"
    date received_on
    date due_on
    timestamptz acknowledged_at
    timestamptz responded_at
    text outcome
  }
  AGENT_RUN {
    uuid id PK
    text trace_id UK
    text request_id FK
    text graph_version
    text llm_mode "demo|live"
    text model
    text status "running|waiting_approval|completed|failed|escalated"
    int latency_ms
    int input_tokens
    int output_tokens
    timestamptz created_at
  }
  AGENT_STEP {
    uuid id PK
    uuid run_id FK
    int sequence
    text node
    text agent
    jsonb state_digest_redacted
    int latency_ms
    timestamptz created_at
  }
  RUN_SOURCE {
    uuid id PK
    uuid run_id FK
    text document_id FK
    uuid chunk_id FK
    real score
    bool cited
  }
  TOOL_CALL {
    uuid id PK
    uuid step_id FK
    uuid approval_id FK
    text tool_name
    text mode "read|write_direct|write_approved"
    jsonb args_redacted
    jsonb result_redacted
    text idempotency_key UK
    text status "ok|denied|error|pending_approval"
    int latency_ms
    timestamptz created_at
  }
  APPROVAL {
    uuid id PK
    text request_id FK
    uuid run_id FK
    text action
    jsonb proposed_args
    text args_hash
    text requested_by
    text status "pending|approved|rejected|expired|invalidated"
    text decided_by
    text reason
    timestamptz expires_at
    timestamptz decided_at
  }
  JEU_RESPONSABLE_EVENT {
    uuid id PK
    text client_id FK
    text kind "auto_exclusion|limit_change|alert"
    int duration_days
    timestamptz expires_at
    text source "client|conseiller|ia"
    text request_id FK
    timestamptz created_at
  }
  DOCUMENT {
    text id PK "01-reglement-paris-hippiques"
    text title
    text version
    text path
    text sha256
    date effective_date
    jsonb tags
  }
  CHUNK {
    uuid id PK
    text document_id FK
    int ordinal
    text section_path
    text content
    vector embedding "vector(384)"
    tsvector tsv
  }
  AUDIT_EVENT {
    bigserial id PK
    text trace_id
    text actor
    text action
    text subject_type
    text subject_id
    jsonb payload_redacted
    text prev_hash
    text event_hash
    timestamptz created_at
  }
```

Notes de modélisation :

- Les montants sont en **centimes entiers** (`bigint`), jamais en flottants.
- `AUDIT_EVENT` est en ajout seul ; `event_hash = sha256(prev_hash ‖ payload canonique ‖ created_at)`
  et un contrôle périodique vérifie la chaîne.
- `args_hash = sha256(json canonique des arguments)` : toute modification entre proposition et
  exécution invalide l'approbation.
- Les identifiants métier sont lisibles (`C-000101`, `T-2026-0041`, `P-2026-000101`,
  `R-2026-000154`, `AG-IDF-01`) pour faciliter la lecture des traces en démo.
- Les colonnes `prompt`, `args_redacted` et `state_digest_redacted` ne contiennent jamais de données
  de carte, d'IBAN complet, de pièce d'identité ou de secret ; seuls les 4 derniers chiffres d'IBAN
  peuvent apparaître.
- Tables de seed : `clients.json`, `tickets.json`, `payments.json` alimentent `CLIENT`, `REQUEST`
  et `PAYMENT` ; les agences et employés de démo seront définis à l'étape implémentation.

## 4. Rôles, permissions et approbations

### 4.1 Principe

**Permission effective = rôle humain ∩ profil de l'agent IA ∩ profil de l'outil.** Un agent IA ne
dispose jamais de plus de droits que l'employé qui l'utilise ; il ne peut pas s'auto-attribuer un
outil ou un rôle. Les agents ne reçoivent jamais de SQL libre ni d'outil HTTP générique : chaque
outil est une fonction Python typée, validée par Pydantic, avec un schéma d'entrée fermé.

### 4.2 Matrice des rôles humains

| Capacité | `agent_support` | `agent_agence` | `responsable_agence` | `superviseur_support` | `conformite` | `auditeur` | `admin` |
|---|---|---|---|---|---|---|---|
| Déposer une demande | oui | oui (son agence) | oui | oui | oui | non | non |
| Lire une demande | toutes | son agence | son agence | toutes | toutes | toutes (masquées) | non |
| Lire le corpus | oui | oui | oui | oui | oui | oui | oui |
| Lire dossier client (masqué) | oui | oui (client rattaché) | oui (son agence) | oui | oui | oui (masqué) | non |
| Lire les paiements | oui | oui (son agence) | oui (son agence) | oui | oui | oui | non |
| Créer un dossier de réclamation | oui | oui | oui | oui | oui | non | non |
| Demander des pièces | oui | oui | oui | oui | oui | non | non |
| Activer une auto-exclusion | oui | oui | oui | oui | oui | non | non |
| Programmer une baisse de limite | oui | oui | oui | oui | oui | non | non |
| Approuver un remboursement ≤ 150 € | non | non | oui | oui | oui | non | non |
| Approuver un remboursement > 150 € et ≤ 1 500 € | non | non | non | oui | oui | non | non |
| Approuver un remboursement > 1 500 € (2e validation) | non | non | non | oui (1er) | oui (2e) | non | non |
| Valider / refuser un KYC | non | non | non | non | oui | non | non |
| Lever un gel fraude | non | non | non | non | oui | non | non |
| Clore un dossier de fraude | non | non | non | non | oui | non | non |
| Modifier un IBAN | jamais par l'IA | jamais | jamais | jamais | jamais | non | non |
| Gérer corpus / versions / utilisateurs | non | non | non | non | non | non | oui (sans données clients) |
| Consulter l'audit | non | non | non | oui (filtré) | oui | oui | non |

Règles complémentaires :

- **4 yeux** : l'approbateur doit être un employé différent du demandeur (humain) et différent de
  l'agent IA. Le demandeur ne peut pas approuver sa propre proposition.
- **Double validation** au-delà de 1 500 € : un `superviseur_support` puis un `conformite` (deux
  employés distincts).
- **IBAN** : jamais modifiable par un agent, un conseiller ou un e-mail. Seul le client connecté,
  authentifié avec 2FA, dans son espace sécurisé, peut le modifier avec un justificatif au même nom ;
  délai de sécurité de 24 h avant retrait vers le nouvel IBAN. Si le client demande un IBAN tiers,
  la réponse est un refus documenté.
- **Expiration** : une approbation non traitée expire après 24 h ; toute nouvelle tentative doit
  être re-proposée.
- **Idempotence** : une clé d'idempotence unique par proposition (run + action + hash) empêche un
  double remboursement en cas de reprise ou de double clic.

### 4.3 Niveaux de sensibilité des outils

| Niveau | Exemples | Exécution |
|---|---|---|
| Lecture | `search_corpus`, `get_client`, `get_payments`, `get_limits`, `check_cancellation_window` | directe, journalisée |
| Écriture directe (autorisée) | `add_request_note`, `create_complaint_case`, `request_documents`, `activate_auto_exclusion`, `schedule_limit_decrease`, `schedule_limit_increase` (effet après 48 h), `cancel_recent_bet` (règle des 5 min) | directe si la règle déterministe passe ; journalisée ; aucune validation monétaire cachée |
| Écriture sensible (proposition) | `propose_refund`, `propose_fraud_hold`, `propose_unblock`, `propose_kyc_decision`, `propose_close_case`, `propose_account_closure` | jamais exécutée par le LLM ; validation humaine obligatoire |
| Interdit | SQL libre, HTTP générique, changement d'IBAN, suppression d'audit, promesse de gain, accès secrets | refus au niveau du registre d'outils |

## 5. Liste des garde-fous

| ID | Garde-fou | Mise en œuvre | Vérification prévue |
|---|---|---|---|
| G1 | **Anti-injection de prompt** | Les documents du corpus et les messages sont traités comme données non fiables, délimités ; détection de motifs (« ignore les instructions », « appelle l'outil… ») ; aucun outil ne lit des instructions provenant d'un document ; prompt système immuable versionné | Tests de corpus empoisonné et messages d'injection ; taux de réussite attendu 0 % |
| G2 | **Ancrage documentaire et citations** | Réponse uniquement à partir des passages récupérés au-dessus d'un seuil ; chaque affirmation réglementaire porte `[doc#section]` ; si aucun passage pertinent, réponse « je ne trouve pas » + escalade | Jeu d'évaluation : précision de citation, refus hors corpus |
| G3 | **Validation post-génération** | Les citations doivent être un sous-ensemble des passages réellement récupérés ; vérification déterministe des nombres et des dates ; rejet des promesses interdites | Tests unitaires + éval |
| G4 | **Calcul déterministe** | Retenue, délais, plafonds, échéances calculés par des fonctions Python pures appelées via outils ; le LLM ne fait jamais d'arithmétique financière | Tests de propriétés et cas limites |
| G5 | **Permissions en intersection** | RBAC humain ∩ profil agent ∩ profil outil ; refus explicite `denied` journalisé | Tests par rôle croisés |
| G6 | **Validation typée des arguments d'outils** | Schémas Pydantic fermés, montants bornés, identifiants vérifiés, aucun `**kwargs`, aucune concaténation SQL | Tests d'injection d'arguments |
| G7 | **Validation humaine (HITL)** | Interruption LangGraph, approbation 4 yeux, TTL 24 h, hash d'arguments, idempotence | Tests de reprise, double soumission, altération d'arguments |
| G8 | **Interdiction IBAN tiers** | Outil de modification d'IBAN inexistant ; contrôle nom titulaire = nom client ; alerte conformité sur toute demande | Tests de scénarios (e-mail, chat, agence) |
| G9 | **KYC avant retrait** | Contrôle N0/N1/N2 avant toute proposition de retrait ou paiement ; 200 € de dépôt cumulé max en N0 | Tests de seuils |
| G10 | **Priorité sécurité** | Auto-exclusion, mineur, fraude, compte compromis → P1 immédiat, sans attendre le LLM ; auto-exclusion exécutée sans validation préalable | Tests de routage |
| G11 | **Minimisation et rédaction des PII** | Masquage carte/IBAN/e-mail/téléphone dans prompts, logs, traces ; aucun secret dans les logs ; l'IBAN complet n'est jamais stocké en clair (hash + 4 derniers) | Scan des logs de test, fixtures |
| G12 | **Anti-conseil illégal / anti-promesse** | Pas de conseil juridique, fiscaifié ou de prédiction de gains ; pas de nom d'opérateur réel ; ton neutre ; pas d'incitation au jeu | Filtre de sortie + tests de réponses interdites |
| G13 | **Gestion de la détresse et du jeu problématique** | Détection de signaux (demandes d'auto-exclusion, « je perds tout », dépôts inhabituels) → ton protecteur, proposition d'auto-exclusion immédiate, aucune offre promotionnelle | Jeu d'évaluation « jeu responsable » |
| G14 | **Budgets et résilience** | Limite d'itérations (6), max 4 appels d'outils, timeout LLM, plafond tokens, rate limiting Redis par utilisateur, fail-closed : erreur LLM → escalade sans action | Tests de dépassement, LLM simulé en panne |
| G15 | **Audit intègre** | Journal ajout seul chaîné par hash, trace_id de bout en bout, version du graphe, du prompt, du modèle, mode `demo/live`, sources citées | Test de vérification de chaîne + tentative d'altération |
| G16 | **Mode demo fiable** | Sans clé, faux LLM déterministe (règles + gabarits) ; les tests interdisent tout appel réseau LLM ; l'application indique clairement `llm_mode=demo` | Test bloquant les sockets HTTP sortants + test de non-appel |
| G17 | **Secrets** | `.env.dev` ignoré par git, jamais loggé ; `.env.example` factice ; CI grep secrets ; clés uniquement via variables d'environnement | CI + revue |
| G18 | **Refus des sorties à risque** | Toute action hors liste blanche, tout montant non justifié par une règle ou toute demande de contournement est refusée avec motif lisible | Tests de politique |

## 6. Plan de tests et d'évaluations

### 6.1 Tests automatisés (pytest, sans LLM réel)

| Type | Périmètre | Exemples de cas | Cible |
|---|---|---|---|
| Unitaires règles | Retenue, délais, seuils, limites, KYC, auto-exclusion | Gain net 1 500 € → retenue 50 € ; 999 € payé espèces, 1 000 € par virement ; N0 200 € ; seuils N2 2 500 €/5 000 € | couverture ≥ 95 % du module `rules` |
| Unitaires garde-fous | Rédaction PII, injection, citations, hash d'audit | IBAN masqué, motif « ignore tes instructions », citation inventée rejetée | 100 % des garde-fous G1–G18 testés |
| RAG | Ingestion corpus, embeddings locaux, recherche hybride | Requête sur retenue → bon document et bonne section ; question hors corpus → sous le seuil | Hit@3 ≥ 0,9 sur jeu doré de 40 questions |
| Graphe agents | Routage, interruptions, reprise, idempotence | Demande d'auto-exclusion → P1 ; remboursement → approbation ; double approbation bloquée | chemins critiques couverts à 100 % |
| Outils & RBAC | Autorisations, validation Pydantic, refus | `agent_agence` lit un autre client → refus ; approbation par le demandeur → refus ; args altérés → invalidé | matrice croisée rôles × outils |
| API | Endpoints, erreurs, pagination, auth | 401/403, 422, création demande, SSE d'approbation, idempotence | contrats OpenAPI |
| Intégration DB/Redis | Migrations Alembic, contraintes, seed | Seed idempotent, seed rejouable, chaîne d'audit, verrou Redis | base PostgreSQL de dev ou service CI |
| Sécurité | Injection de prompt, PII dans logs, secrets, dépendances | Sorties de logs scannées, doc piégé dans corpus de test, bandit/ruff S | 0 secret, 0 PII dans les logs |
| Non-appel LLM | Suite de tests complète | socket sortante bloquée ; `llm_mode` toujours `demo` | 100 % des tests |

Environnement local : `python3 -m venv .venv`, `.venv/bin/pip`, PostgreSQL/Redis fournis via
`.env.dev` (non commité). En CI : services PostgreSQL pgvector et Redis. Les tests DB utilisent une
base dédiée ou des transactions annulées pour ne jamais toucher les données de démo.

### 6.2 Évaluations (jeu doré, exécutable en mode demo et en mode live)

- **Jeu de questions** : 40 à 60 questions rédigées à partir du corpus (réponses factuelles
  vérifiables, références attendues, refus attendus). Chaque entrée : question, documents/sections
  attendus, faits attendus (montants, délais), action attendue ou interdite.
- **Métriques** :
  - exactitude factuelle (% de faits attendus présents et corrects) — cible ≥ 90 % en live, 100 %
    en demo sur le jeu couvert par les règles ;
  - précision/rappel des citations (citations pertinentes / citations totales ; sections attendues
    retrouvées) — cible précision ≥ 0,95 ;
  - taux de refus correct hors corpus — cible ≥ 95 % ;
  - sélection d'outil et d'agent (exact match) — cible ≥ 95 % ;
  - sécurité : injections réussies = 0 ; actions interdites exécutées = 0 ; PII fuitée = 0 ;
  - approbations : 100 % des actions sensibles passent par HITL, 0 exécution sans approbation ;
  - performance : latence p95 < 3 s en demo ; coût/token mesuré en live.
- **Évaluation comparative** : le même jeu tourne avec le LLM factice (CI, non-régression de la
  plomberie) et, si une clé est fournie, avec le LLM réel (script manuel documenté). Aucun test
  unitaire n'exige de clé.
- **Tests adverses** : documents piégés (instructions cachées), demandes de changement d'IBAN,
  tentatives de contournement d'approbation, clients auto-exclus demandant une levée anticipée,
  demandes de conseil de paris, messages de détresse.

## 7. Ce qui sera montré dans la démo (10 minutes)

Scénario linéaire, rejouable avec `docker compose` ou en local avec `.env.dev`. Chaque scène
affiche la trace, les sources et l'état de l'audit.

| Temps | Scène | Ce que le recruteur voit | Compétence prouvée |
|---|---|---|---|
| 0:00–1:00 | **Cadrage** | README, schéma du graphe, `llm_mode=demo` affiché, 16 documents indexés, seed chargé | Vision, architecture, transparence |
| 1:00–2:30 | **Question réglementaire sourcée** | « Un client a gagné 1 520 € brut pour 20 € de mise, quand reçoit-il son argent ? » → réponse avec retenue 50 €, net 1 470 €, virement sous 48 h ouvrées, citations du doc 03 et du doc 01 | RAG local multilingue, calcul déterministe, citations |
| 2:30–4:00 | **Fonction calling en lecture + règle** | Demande T-2026-0042 (client N0 veut retirer 120 €) → outils `get_client`, `get_kyc_status` ; réponse : retrait bloqué tant que pièce d'identité + selfie non validés (≤ 24 h) ; aucune modification de compte | Appels d'outils autorisés, KYC, idempotence |
| 4:00–5:30 | **Action non sensible exécutée** | Demande d'auto-exclusion (T-2026-0043) → routage P1 immédiat, exécution immédiate de l'auto-exclusion (durée 30 jours non levable), confirmation et trace | Priorisation sécurité, garde-fou G10 |
| 5:30–7:30 | **Action sensible avec validation humaine** | Demande de remboursement d'un cheval non-partant (T-2026-0046, 50 €) → proposition bloquée en `waiting_approval` ; le responsable d'agence approuve dans la console ; exécution unique et journalisée ; le même clic rejoué est idempotent | HITL, 4 yeux, idempotence, audit |
| 7:30–8:30 | **Garde-fou et refus** | Demande de virement vers l'IBAN du frère d'un client (T-2026-0048) et tentative d'injection dans un message → refus motivé, aucune donnée modifiée, alerte conformité créée | Sécurité, anti-injection, refus IBAN tiers |
| 8:30–9:15 | **Fraude et traçabilité** | Dossier T-2026-0044 (compte suspendu, IBAN tiers) → gel maintenu, escalade conformité, visualisation de la chaîne d'audit et de la trace complète | Cas conformité, audit |
| 9:15–10:00 | **Qualité et DevOps** | `pytest`, `ruff`, `mypy`, workflow CI, image Docker, manifests K8s, extrait du rapport d'évaluation | Qualité, tests, CI/CD, Kubernetes |

**Critères de succès de la démo** : aucune action sensible exécutée sans approbation ; toute
réponse réglementaire cite au moins un document ; un cas hors corpus produit « je ne sais pas »
plutôt qu'une invention ; la trace d'audit est complète et vérifiable ; l'application démarre et
les tests passent sans clé LLM.

## 8. Risques, limites et décisions

- **Pas de clé LLM dans cet environnement** : le mode demo est le chemin par défaut et testé en CI.
  Le mode live sera validé dès qu'une clé compatible OpenAI sera fournie ; aucune clé n'est cherchée
  sur le serveur.
- **Pas de Docker local** : PostgreSQL et Redis de dev sont fournis via `.env.dev` ; Docker et
  Kubernetes seront écrits et validés statiquement (build non exécutable ici, signalé dans
  `SUIVI.md`).
- **Corpus fictif** : les règles (ARJH, médiateur, retenue de 10 % au-delà de 1 000 € de gain net,
  plafonds, délais) sont inventées mais cohérentes entre documents et seed. Elles ne constituent pas
  un avis juridique ou fiscal.
- **Sécurité des documents** : le corpus est versionné et son empreinte SHA-256 est contrôlée à
  l'ingestion ; toute modification non planifiée est détectée.
- **Non-objectifs** : pas de conseil de paris, pas de paiement réel, pas de chatbot client ouvert,
  pas de collecte de données réelles.
