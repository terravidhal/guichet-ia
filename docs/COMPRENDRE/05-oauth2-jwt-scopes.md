# 05 — OAuth2, JWT et scopes

> Brique : identifier un employé, délivrer un jeton court, recalculer ses droits à chaque requête et protéger les routes sensibles par scopes.
> Notions DataCamp reliées : OpenAI API (sécurité des clés et appels), LLMOps (contrôle d'accès, secrets, audit), MCP (autorisations d'outils côté serveur). Embeddings, Pinecone et LangChain ne sont pas concernés par l'authentification.

## L'idée en 5 lignes

1. `POST /auth/token` applique le flux mot de passe OAuth2 : e-mail + mot de passe, mot de passe vérifié contre un hash Argon2id stocké en base.
2. Le serveur délivre un JWT HS256 court (15 min par défaut) contenant `sub`, `email`, `role`, `agency_id`, `scopes` et des claims standards (`iss`, `aud`, `iat`, `exp`, `jti`).
3. Les scopes ne sont jamais librement choisis par le client : ils sont dérivés du rôle (`ROLE_SCOPES`), et la demande explicite de scopes est validée ou refusée en `400`.
4. À chaque requête protégée, l'employé est relu en base et ses scopes sont **recalculés** : `scope du jeton ∩ scopes actuels du rôle`. Un changement de rôle ou une désactivation s'applique donc immédiatement.
5. Les routes sensibles ajoutent leurs propres contrôles : `/approvals` exige le scope `superviseur`, `/audit` exige `superviseur` ou `admin`, et les décisions d'approbation vérifient en plus le rôle, l'identité de l'approbateur (4 yeux) et le seuil de montant.

## Schéma

```text
POST /auth/token  (username, password)
   |-- rate limit Redis par IP (scope auth)
   |-- SELECT employee par email
   |-- verify_password Argon2id dans un thread (asyncio.to_thread)
   |-- scopes = scopes_for_role(role)  (ou sous-ensemble demandé validé par parse_requested_scopes)
   `-- create_access_token() -> JWT HS256 (15 min) + audit auth.login_succeeded

Requête protégée
   |-- Authorization: Bearer <JWT>  (ou cookie HttpOnly pour la console)
   |-- decode_access_token() : signature, iss, aud, exp, claims requis
   |-- SELECT employee par sub ; actif ?
   |-- scopes effectifs = jetons ⊆ scopes du rôle actuel
   |-- rate limit Redis par employé (scope api)
   |-- route : require_superviseur_scope / require_audit_scope / get_current_employee
   v
Handler (chat, ask, approvals, audit)
```

## Où c'est dans le code

- `app/core/security.py`
  - `Scope` (`agent`, `superviseur`, `admin`), `ROLE_SCOPES` (agent_support/agent_agence ⇒ `agent` ; responsable_agence, superviseur_support, conformite ⇒ `agent` + `superviseur` ; auditeur ⇒ `superviseur` ; admin ⇒ `admin`).
  - `scopes_for_role()`, `parse_requested_scopes()`, `InvalidScopeError`.
  - `hash_password()` / `verify_password()` avec `argon2.PasswordHasher` (Argon2id).
  - `TokenPayload`, `create_access_token()` (claims `sub`, `email`, `role`, `agency_id`, `scopes`, `iss`, `aud`, `iat`, `exp`, `jti`), `decode_access_token()` (algorithme imposé `HS256`, audience, émetteur, claims requis).
- `app/api/routes/auth.py`
  - `issue_token()` : flux OAuth2 mot de passe, rate limiting par IP, audit `auth.login_failed` (empreinte d'e-mail tronquée, jamais l'e-mail en clair) et `auth.login_succeeded` ; met à jour `last_login_at`.
  - `read_me()` : `GET /auth/me`.
- `app/api/deps.py`
  - `oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token", auto_error=False)`.
  - `get_current_employee()` : `401` si absent/invalide/expiré/employé inactif, recalcul d'intersection, rate limiting (429 avec en-têtes `RateLimit-*`, 503 si Redis indisponible).
  - `AuthenticatedEmployee`, `CurrentEmployee`.
- `app/api/routes/chat.py` — `actor_from_employee()`, `require_superviseur_scope()`.
- `app/api/routes/approvals.py` — `list_approvals`, `get_approval`, `decide_approval` exigent `require_superviseur_scope()`.
- `app/api/routes/audit.py` — `require_audit_scope()` accepte `superviseur` ou `admin`.
- `app/agents/approvals.py` — `decide()` : scope superviseur, refus si approbateur = demandeur (identifiant ou e-mail), `allowed_approver_roles(action, args, stage)`, `required_approvals_for()`, deux approbateurs distincts au-delà de 750 000 FCFA.
- `app/core/config.py` — `_reject_insecure_production_secret()` : en `APP_ENV=production`, refuse un secret JWT par défaut ou inférieur à 32 caractères ; `auth_access_token_ttl_seconds=900`, `auth_jwt_secret: SecretStr`.
- Console web : `app/web/deps.py` — `read_web_employee()` lit le cookie `guichet_session` (JWT HttpOnly), refait le même recalcul ; `verify_csrf()` compare cookie et en-tête `X-CSRF-Token` ; `set_session_cookies()` pose le cookie de session et le cookie CSRF.
- `tests/test_security.py` : `test_password_hash_roundtrip`, `test_access_token_roundtrip_and_claim_validation`, `test_expired_token_is_rejected`, `test_token_signed_with_another_secret_is_rejected`, `test_role_scopes_and_requested_scope_validation`.
- `tests/test_health_auth.py` : `test_oauth2_password_flow_and_me`, `test_supervisor_can_request_agent_and_supervisor_scopes`, `test_invalid_credentials_are_rejected_and_audited`, `test_missing_or_invalid_token_is_rejected`, `test_per_user_rate_limit_returns_429`.

## Ce qui se passe si on l'enlève

- **Sans vérification du mot de passe / Argon2id** : n'importe qui pourrait obtenir un jeton ; un stockage en clair exposerait tous les comptes en cas de fuite de base.
- **Sans recalcul côté serveur** : un employé rétrogradé ou désactivé garderait ses droits jusqu'à l'expiration du JWT ; un jeton pourrait revendiquer des scopes qu'il n'a pas.
- **Sans scopes sur les routes sensibles** : un agent pourrait lire tout l'audit ou approuver ses propres remboursements.
- **Sans rate limiting par IP/employé** : une attaque par force brute sur les mots de passe ou une boucle d'agent épuiserait le budget LLM et la base.
- **Sans vérification de l'approbateur** : la règle des 4 yeux tomberait ; le demandeur pourrait valider sa propre action sensible.
- **Sans `SecretStr` ni contrôle production** : un secret par défaut pourrait partir en production et permettre de forger des jetons.

## Deux exercices pratiques

### Exercice 1 — Demander un scope interdit

- **Modifier** : rien.
- **Lancer** :
  ```bash
  curl -s -X POST http://localhost:8000/auth/token \
    -d 'username=agent@paridemo.test&password=Demo-Agent-2026!&scope=admin'
  ```
  Puis, avec un jeton agent valide, appelez `GET /approvals` et `GET /audit`.
- **Observer** : la demande de scope `admin` renvoie `400` (« Scopes demandés invalides ou non autorisés »). Avec un jeton agent, `/approvals` renvoie `403` et `/audit` renvoie `403` aussi ; avec le jeton superviseur, `/approvals` et `/audit` répondent `200`.

### Exercice 2 — Vérifier le recalcul immédiat des scopes

- **Modifier** : temporairement dans `app/core/security.py`, retirez `Scope.SUPERVISEUR` de la ligne `ROLE_SCOPES["superviseur_support"]` (gardez `Scope.AGENT`).
- **Lancer** : `.venv/bin/pytest tests/test_security.py tests/test_health_auth.py -q`, puis un appel `GET /approvals` avec un jeton superviseur déjà émis (ou émis avant la modification).
- **Observer** : le test de scopes échoue et la route `/approvals` renvoie `403` même si le jeton contient encore `superviseur`, car `get_current_employee()` intersecte avec les scopes actuels du rôle relu en base. Remettez la ligne d'origine ensuite.

## Solutions

### Solution 1

`/auth/token` lit `form_data.scopes` (le paramètre de formulaire `scope` d'`OAuth2PasswordRequestForm`). `allowed_scopes = scopes_for_role(employee.role)` ; pour un agent, `{"agent"}`. `parse_requested_scopes(["admin"], allowed)` lève `InvalidScopeError` et la route répond `400`. Un jeton agent contient `scopes=["agent"]`. `GET /approvals` appelle `require_superviseur_scope()` et renvoie `403`. `GET /audit` appelle `require_audit_scope()` et renvoie `403`. Un superviseur a `agent` + `superviseur` et passe les deux. Pour obtenir un jeton superviseur : `username=superviseur@paridemo.test&password=Demo-Superviseur-2026!`.

### Solution 2

Le JWT signé contient les scopes au moment de l'émission, mais `get_current_employee()` ne les utilise pas aveuglément : il calcule `current_role_scopes = scopes_for_role(employee.role)` puis ne garde que `scope.value in payload.scopes and scope in current_role_scopes`. Retirer `superviseur` du rôle coupe donc l'accès immédiatement, sans attendre l'expiration des 15 minutes et sans liste de révocation. La contrepartie est une lecture `employees` par clé primaire à chaque requête protégée (peu coûteuse). Le même mécanisme existe dans `read_web_employee()` pour la console.

## 8 questions d'entretien

1. **Q : Pourquoi un JWT court (15 min) plutôt qu'une session serveur ?**
   **R :** L'API est sans état : aucun stockage de session en mémoire d'instance n'est nécessaire, ce qui permet plusieurs réplicas. La durée courte limite la fenêtre en cas de vol de jeton ; combinée à la relecture de l'employé en base, elle permet une révocation quasi immédiate.
2. **Q : Pourquoi Argon2id et pas MD5/SHA-256/bcrypt ?**
   **R :** Argon2id est l'algorithme recommandé pour les mots de passe (résistant GPU et side-channel, paramétrable en mémoire/temps). Un hash rapide comme SHA-256 se casse par force brute. bcrypt reste acceptable mais Argon2id est l'état de l'art actuel.
3. **Q : Qu'est-ce qu'un scope OAuth2 dans ce projet ?**
   **R :** Une permission grossière portée par le jeton (`agent`, `superviseur`, `admin`) et vérifiée côté serveur. Les scopes sont dérivés du rôle en base, puis intersectés avec ceux du jeton.
4. **Q : Pourquoi relire l'employé à chaque requête ?**
   **R :** Pour qu'une désactivation ou un changement de rôle soit immédiat et pour empêcher qu'un jeton forgé/ancien donne des droits obsolètes. Le coût est une lecture par clé primaire.
5. **Q : Pourquoi ne pas mettre les permissions fines dans le JWT ?**
   **R :** Un JWT est autoporteur : une révocation exigerait une liste noire ou une attente d'expiration. Ici les permissions fines viennent du rôle, du profil d'agent, de l'agence et de la base au moment de l'action.
6. **Q : Que contient le JWT et comment est-il signé ?**
   **R :** `sub`, `email`, `role`, `agency_id`, `scopes`, `iss`, `aud`, `iat`, `exp`, `jti`, signé HS256 avec `AUTH_JWT_SECRET` (`SecretStr`). Le décodage impose l'algorithme, l'émetteur, l'audience et la présence des claims requis ; un mauvais secret ou une expiration donne `401`.
7. **Q : Pourquoi ne pas accepter le scope demandé par le client ?**
   **R :** Ce serait une élévation de privilèges triviale : un agent demanderait `admin`. Le serveur valide la demande contre `ROLE_SCOPES` et refuse tout scope inconnu ou non détenu.
8. **Q : Quelles différences entre l'API et la console web pour l'authentification ?**
   **R :** L'API utilise `Authorization: Bearer`. La console pose le même JWT dans un cookie `HttpOnly` (`guichet_session`) et ajoute un cookie CSRF + en-tête `X-CSRF-Token` vérifié sur les formulaires. La console recalcule aussi les scopes. Les cookies ne sont pas `Secure` en développement (`AUTH_COOKIE_SECURE=false`) et doivent l'être en production.

## Lien avec le parcours DataCamp Associate AI Engineer for Developers

- **LLMOps** : gestion des secrets (`SecretStr`, refus des secrets factices en production), rotation possible de `AUTH_JWT_SECRET`, audit des connexions, contrôle d'accès des agents et des outils.
- **OpenAI API** : le même réflexe s'applique aux clés LLM : elles sont lues dans l'environnement, jamais dans le code, les logs ou l'image, et `LLM_API_KEY` vide déclenche le mode démo.
- **MCP** : MCP définit ses propres mécanismes d'autorisation ; ici, l'autorisation d'un outil est entièrement côté serveur (JWT + rôle + profil d'agent), ce qui reste la bonne pratique même derrière MCP.
- **Embeddings / Pinecone / LangChain** : non concernés directement ; notez que les scopes protègent l'accès aux endpoints qui utilisent le RAG (`/ask`, `/chat`).
- **Parcours DataCamp** : chapitre de sécurité applicative indispensable avant d'exposer un agent à des données clients.
