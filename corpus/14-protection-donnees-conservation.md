---
doc_id: 14-protection-donnees-conservation
title: "Protection des données personnelles, durées de conservation et sécurité"
version: "3.2"
effective_date: "2026-07-01"
owner: "Direction conformité et Délégué à la protection des données"
classification: "interne"
tags: ["donnees-personnelles", "conservation", "rgpd", "confidentialite", "audit", "incident"]
---

# Protection des données personnelles, durées de conservation et sécurité

> PariDemo est un opérateur **fictif**. Les références réglementaires et les autorités citées
> (ARJH, autorité de protection des données compétente) appartiennent à l'univers de démonstration
> et ne constituent pas un exposé du droit applicable à un opérateur réel.

## 1. Principes et responsabilités

PariDemo traite les données personnelles de ses clients et de ses collaborateurs selon les
principes de licéité, de loyauté, de transparence, de minimisation, d'exactitude, de limitation de
la conservation, d'intégrité et de confidentialité. Les traitements sont documentés dans un
registre interne tenu par la Direction conformité.

- **Responsable de traitement** : PariDemo SAS (société fictive), siège de démonstration au
  quartier administratif.
- **Délégué à la protection des données (DPO)** : `dpo@paridemo.example`, joignable par courrier
  à PariDemo — DPO — BP 90002 — quartier administratif. Le DPO peut être saisi par tout client ou
  collaborateur pour une question relative à ses données.
- **Accès aux données** : strictement limité aux collaborateurs habilités par leur rôle et par
  leur périmètre d'agence. Les conseillers voient le statut KYC et les motifs de rejet, jamais
  l'image des pièces d'identité ni le numéro complet de pièce d'identité (documents 05 et 11).
- **Lieu de stockage** : les données clients, de jeu et de conformité sont hébergées dans la zone
  régionale. Aucun transfert hors de la zone régionale de démonstration n'est réalisé sans base légale
  et garanties appropriées, validées par le DPO.

## 2. Finalités et bases légales (univers fictif)

| Finalité | Données utilisées | Base retenue | Destinataires internes |
|---|---|---|---|
| Ouverture et gestion du compte client | Identité, coordonnées, pièce d'identité, selfie | Exécution du contrat | Service client, agences, CCLF |
| Vérification d'identité (KYC niveau 1 et 2) | Pièce d'identité, selfie, justificatif de domicile, origine des fonds | Obligation légale fictive et exécution du contrat | CCLF uniquement pour les pièces |
| Enregistrement des paris et paiement des gains | Références de tickets, opérations, IBAN vérifié (4 derniers + empreinte) | Exécution du contrat | Service client, agences, Direction financière |
| Prévention de la fraude et lutte contre le blanchiment | Alertes, historiques d'opérations, correspondances de pièces | Obligation légale fictive (intérêt légitime) | CCLF |
| Auto-exclusion et jeu responsable | Durée de mesure, historique des demandes | Intérêt légitime / protection du client | Équipe jeu responsable, service client habilité |
| Réclamations et médiation | Correspondance, pièces du dossier, décisions | Exécution du contrat et intérêt légitime | Service réclamations, médiateur fictif si saisine |
| Sécurité et traçabilité des accès | Journaux de connexion, traces applicatives expurgées | Intérêt légitime (sécurité) | Équipe sécurité, auditeurs habilités |
| Lutte contre la fraude interne | Journal d'audit chaîné, actions et approbations | Intérêt légitime et obligation de contrôle interne | Auditeurs, CCLF, superviseur support filtré |

## 3. Durées de conservation

Les durées ci-dessous sont des **maxima** : les données sont supprimées ou anonymisées dès que la
finalité disparaît, sauf obligation de conservation en cours.

| Catégorie de données | Durée de conservation | Point de départ | Sort à l'échéance |
|---|---|---|---|
| Pièces d'identité, selfies, justificatifs de domicile et d'origine des fonds | **5 ans** | Clôture de la relation client | Suppression sécurisée dans l'espace chiffré CCLF |
| Dossiers de conformité (alertes, examens renforcés, signalements) | **5 ans** | Clôture du dossier ou de la relation | Suppression ou anonymisation agrégée |
| Données de compte, paris et opérations (tickets, paiements, remboursements) | **5 ans** | Dernière opération ou clôture du compte | Anonymisation statistique (références non réidentifiantes) |
| Justificatifs comptables et pièces financières obligatoires | **10 ans** | Clôture de l'exercice comptable | Archive comptable restreinte puis suppression |
| Dossiers de réclamation et de médiation | **5 ans** | Clôture du dossier | Suppression ou anonymisation |
| Journal d'audit chaîné et traces de décisions | **5 ans** (1 826 jours) | Création de l'événement | Archive d'intégrité puis suppression par partition mensuelle |
| Journaux techniques JSON (applications, API, workers) | **90 jours** | Création de la ligne de journal | Suppression automatique (les journaux ne contiennent aucune PII en clair) |
| Traces de performance et métriques agrégées | **13 mois** glissants | Collecte | Agrégation puis suppression |
| Enregistrements d'appels téléphoniques (si réalisés avec consentement) | **6 mois** | Date de l'appel | Suppression ; les conseillers annoncent l'enregistrement |

Le journal d'audit est conservé dans des partitions mensuelles. Un traitement planifié (tâche de
fond séparée) vérifie chaque nuit la chaîne d'intégrité, archive les partitions échues dans un
stockage à écriture unique, puis détache et supprime une partition uniquement lorsque sa date de
fin dépasse la durée de rétention configurée (`AUDIT_RETENTION_DAYS`, minimum légal 1 826 jours).
Toute purge est elle-même tracée et ne peut pas être déclenchée par un agent IA.

## 4. Données de paiement et réduction des risques

- Aucun numéro complet de carte bancaire, cryptogramme ou IBAN complet n'est stocké dans les
  bases applicatives, les prompts, les journaux techniques ou les traces. Seuls les 4 derniers
  chiffres de l'IBAN et une empreinte (hash) sont conservés pour les rapprochements.
- Les paiements par carte sont opérés par un prestataire de paiement (PSP) fictif ; PariDemo ne
  reçoit que des jetons et des statuts.
- Les pièces d'identité et selfies sont chiffrés au repos, stockés dans un compartiment séparé, et
  leur accès est journalisé avec l'identité de l'agent CCLF et le motif de consultation.
- Les données affichées dans l'assistant Guichet IA sont minimisées : identifiant client
  `C-NNNNNN`, statut KYC, statut du compte, montants et 4 derniers chiffres d'IBAN suffisent aux
  réponses courantes. L'assistant n'a jamais accès à l'image des documents ni au numéro complet
  de pièce d'identité.

## 5. Droits des personnes

Tout client peut exercer ses droits d'accès, de rectification, d'effacement (dans les limites des
obligations de conservation), de limitation, d'opposition et de portabilité en écrivant à
`dpo@paridemo.example` ou par courrier. La demande est traitée dans un délai d'**un mois**, qui
peut être prolongé de **deux mois** en cas de demande complexe ; le client est informé de la
prolongation avant l'expiration du premier mois. Une vérification d'identité est demandée avant
toute communication. L'exercice des droits est gratuit.

Les décisions à effet juridique ou significatif sur un client (gel, suspension, clôture, refus
KYC) sont prises par un employé habilité de la CCLF, jamais par le seul assistant Guichet IA. Un
client peut demander une explication humaine sur une décision le concernant et déposer une
réclamation selon le document 04. Une demande de suppression d'un signalement de soupçon ou d'une
pièce soumise à conservation légale est mise en attente et traitée conformément aux obligations
applicables.

## 6. Journal d'audit et traçabilité des actions

- Chaque événement d'audit contient l'horodatage, le `trace_id`, l'acteur (employé ou système),
  l'action, le sujet (`C-NNNNNN`, `T-AAAA-NNNN`, `P-AAAA-NNNNNN`, `R-AAAA-NNNNNN`), le résultat
  expurgé, une référence aux arguments (empreinte) et le chaînage `prev_hash`/`event_hash`.
- Le journal est en **ajout seul** : aucune mise à jour ni suppression n'est autorisée par le
  rôle applicatif. Une vérification périodique recalcule la chaîne ; toute rupture déclenche une
  alerte de sécurité et un incident.
- Les traces et journaux ne contiennent jamais de mot de passe, de clé, de jeton, d'IBAN complet,
  de numéro de carte, d'image de pièce d'identité ou de contenu de signalement confidentiel.
- Les motifs confidentiels des signalements de soupçon ne sont visibles que par la CCLF ; les
  autres profils, y compris le superviseur support et l'auditeur non habilité, ne voient qu'un
  statut neutre de vérification en cours (document 11).

## 7. Sécurité, sous-traitants et incidents

- Les accès sont nominatifs, protégés par authentification à deux facteurs pour les profils
  internes et pour les clients lors des opérations sensibles, et revus tous les six mois
  (document 15).
- Les prestataires qui traitent des données pour PariDemo sont liés par un contrat de
  sous-traitance fictif, évalués avant engagement, et n'agissent que sur instruction documentée.
  La liste des sous-traitants est communiquée par le DPO sur demande.
- Les sauvegardes sont chiffrées, conservées **35 jours**, restaurables, et hébergées dans la zone
  régionale. Les tests de restauration sont réalisés deux fois par an.
- Tout incident de sécurité (fuite, accès non autorisé, altération de données, compte compromis)
  est qualifié sous **24 heures**. S'il présente un risque pour les droits et libertés, il est
  notifié à l'autorité de protection des données fictive sous **72 heures**, inscrit au registre
  des incidents et, lorsque le risque est élevé, communiqué aux clients concernés dans les
  meilleurs délais. Un bilan annuel est présenté au responsable conformité.
- En cas de compte compromis signalé par un client, l'accès est bloqué immédiatement en priorité
  1, les opérations en cours sont examinées et un nouveau dispositif d'authentification est
  exigé avant réactivation (document 15).

## 8. Usage de l'assistant Guichet IA et données personnelles

L'assistant Guichet IA est un outil **interne**, réservé aux collaborateurs habilités. Il traite
les données strictement nécessaires à l'instruction de la demande :

- les messages sont expurgés des PII avant les appels aux modèles lorsqu'elles ne sont pas
  nécessaires à la décision, et les journaux conservent une version masquée ;
- les réponses réglementaires ne contiennent aucune donnée d'un autre client ;
- les actions sensibles sont proposées puis validées par un humain (document 17) ;
- les fournisseurs de modèles et les journaux applicatifs ne reçoivent jamais de secret, d'IBAN
  complet, de numéro de carte ni d'image de pièce d'identité ;
- les traces conservent le `trace_id`, le mode du modèle (`demo` ou `live`), le modèle utilisé et
  les références des sources citées, afin de permettre un contrôle ultérieur par un auditeur.

Toute évolution du traitement (nouvelle finalité, nouveau fournisseur, nouvelle durée de
conservation) doit faire l'objet d'une validation préalable du DPO et d'une mise à jour du
présent document.
