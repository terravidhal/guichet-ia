---
doc_id: 16-service-client-contacts
title: "Service client, canaux de contact et priorités de traitement"
version: "3.2"
effective_date: "2026-07-01"
owner: "Direction de la relation client"
classification: "interne"
tags: ["service-client", "contacts", "horaires", "priorites", "escalade", "canaux"]
---

# Service client, canaux de contact et priorités de traitement

## 1. Coordonnées officielles

Seules les coordonnées ci-dessous sont officielles. PariDemo ne diffuse jamais d'autre numéro ni
d'adresse pour demander un paiement, un mot de passe, un code à usage unique ou un changement
d'IBAN. Les noms de domaine et numéros sont fictifs et réservés à la démonstration.

| Service | Coordonnées | Horaires | Délai de réponse indicatif |
|---|---|---|---|
| Service client — téléphone | **01 23 45 67 89** | Lundi à samedi 08 h 30 – 20 h 00 ; dimanche 10 h 00 – 18 h 00 | Immédiat pendant les heures d'ouverture |
| Chat en ligne | Rubrique « Aide » de `paridemo.example` | 7 jours sur 7, 08 h 00 – 22 h 00 | Immédiat hors pics ; sinon demande écrite créée |
| Support par e-mail | `support@paridemo.example` | 7 jours sur 7 (traitement du lundi au samedi) | Sous **48 heures ouvrées** |
| Réclamations | `reclamations@paridemo.example` | Dépôt 24 h / 24 | Accusé de réception sous **48 heures ouvrées** ; réponse sous **15 jours calendaires** |
| Espace Jeu Responsable | Ligne **08 00 00 00 00** (gratuite) et chat dédié | 7 jours sur 7, 08 h 00 – 23 h 00 | Immédiat |
| Médiateur des Jeux de PariDemo (fictif) | `mediateur@paridemo.example` | Saisine écrite | Avis sous 30 jours calendaires (45 jours si complexe) |
| Délégué à la protection des données | `dpo@paridemo.example` | Demande écrite | 1 mois (prolongeable 2 mois si complexe) |
| Support interne Guichet IA | Console interne | Lundi à samedi 08 h 00 – 21 h 00 ; dimanche 09 h 00 – 19 h 00 | Traitement à la réouverture hors horaires |

Adresses postales fictives : Service client — BP 90001 — quartier administratif ; Service Réclamations —
BP 90000 — quartier administratif ; DPO — BP 90002 — quartier administratif ; Médiateur des Jeux de PariDemo —
BP 90003 — quartier administratif.

## 2. Horaires des agences et des services

- **42 agences** réparties dans 8 régions. Horaires standard : lundi à jeudi 09 h 00 – 19 h 30,
  vendredi et samedi 09 h 00 – 20 h 30, dimanche 10 h 00 – 19 h 00 (document 12).
- **8 agences à horaires prolongés** (dont `AG-ZC-01`, `AG-ZN-02`, `AG-ZL-01`, `AG-ZS-01`,
  `AG-ZO-01`, `AG-ZE-01`, `AG-ZV-01`, `AG-ZH-01`) restent ouvertes le vendredi et le samedi
  jusqu'à **22 h 00**.
- Fermetures annuelles : 1er janvier, 1er mai et 25 décembre. Les opérations bancaires (virements,
  chèques) ne sont pas traitées les dimanches et jours fériés légaux.
- Maintenance technique du site et de l'espace client : chaque **mardi de 03 h 00 à 04 h 00**,
  annoncée 24 heures à l'avance. Les paiements de tickets gagnants en agence restent possibles aux
  heures d'ouverture de l'agence.
- Le **Grand Prix de Démo** (épreuve hippique fictive) est organisé le premier dimanche de juin,
  départ à 15 h 15, clôture des enregistrements à 15 h 10 (document 12).

## 3. Canaux de contact et orientation

### 3.1 Client

- **Téléphone** : questions générales, suivi de dossier, difficultés d'accès. Le conseiller
  vérifie l'identité par des questions de sécurité sans jamais demander de mot de passe, de code
  à usage unique complet, de numéro de carte ou d'IBAN complet.
- **Chat en ligne** : questions courantes et assistance ; hors horaires, une demande écrite est
  créée et le client reçoit une référence.
- **E-mail** : demandes écrites, pièces jointes et réclamations ; ne jamais envoyer de pièce
  d'identité ou de justificatif par e-mail non sécurisé, utiliser l'espace sécurisé.
- **Agence** : dépôt d'une réclamation avec accusé de dépôt, paiement d'un ticket original,
  dépôt en espèces (250 000 FCFA maximum par jour et par client), ouverture de compte et information
  sur le jeu responsable.
- **Espace client** : seul canal permettant de modifier l'IBAN (avec 2FA et justificatif), de
  consulter les opérations et de gérer les limites personnelles ; l'auto-exclusion en ligne y est
  effective sous 5 minutes.
- **Urgence jeu responsable** : ligne gratuite 08 00 00 00 00 ou chat dédié, 7 jours sur 7 de
  08 h 00 à 23 h 00. En cas de détresse ou de risque pour la personne, orienter vers les services
  d'urgence compétents et alerter le référent jeu responsable (document 06).

### 3.2 Conseillers et agences

- Le **Guichet IA** est l'outil interne de classement, de recherche documentaire et de préparation
  des actions. Il ne remplace ni la décision humaine sur les actions sensibles ni les outils
  métier. Un conseiller peut toujours escalader une demande à son responsable, au superviseur
  support ou à la CCLF.
- Une demande déposée hors des horaires du Guichet IA est enregistrée et traitée à la réouverture.
  Les dispositifs de protection du client (auto-exclusion en ligne ou en agence, blocage d'un
  compte compromis, refus d'un IBAN tiers) restent disponibles selon leurs canaux et horaires
  propres.
- Un conseiller ne communique jamais le motif détaillé d'un signalement de soupçon, l'image d'une
  pièce d'identité ou des coordonnées bancaires complètes. Il ne promet jamais un gain, ne
  conseille pas un cheval ou une équipe et ne propose pas de crédit de jeu.

## 4. Priorités de traitement dans Guichet IA

| Priorité | Définition | Exemples | Règle de traitement |
|---|---|---|---|
| **P1 — Sécurité immédiate** | Risque pour une personne, un compte, une opération ou une obligation légale | Demande d'auto-exclusion, détresse, suspicion de mineur, compte compromis, fraude ou IBAN tiers en cours, tentative de contournement | Routage immédiat vers l'agent jeu responsable ou conformité, sans attendre le classement fin. Les actions protectrices (auto-exclusion) sont exécutées sans validation préalable. |
| **P2 — Blocage financier ou opérationnel** | Client empêché d'accéder à son argent ou à son compte, opération anormale | Retrait bloqué à tort, double débit, gain non crédité, compte suspendu sans motif connu, réclamation proche de l'échéance | Traitement le jour ouvré ou à la réouverture ; revue par un responsable si action sensible. |
| **P3 — Demande standard** | Question réglementaire, procédure, information sur un dossier | Calcul de retenue, délai de paiement, pièces KYC, règle de non-partant, horaires | Traitement dans l'ordre d'arrivée ; réponse sourcée par le corpus. |
| **P4 — Information ou amélioration** | Question générale sans urgence ni impact financier | Demande de précision sur l'affichage, retour d'expérience, question de glossaire | Traitement à la convenance de l'équipe. |

Règles de vigilance :

- Un message qui mêle plusieurs sujets est découpé en sous-demandes (3 au maximum) ou escaladé à un
  humain. Un sujet P1 ne doit jamais être retardé par les autres sujets du message.
- Une demande illisible, hors périmètre ou demandant une prédiction de gain reçoit une demande de
  précision ou un refus motivé, sans invention de règle.
- Toute réponse réglementaire cite au moins un document du corpus et ne contient aucune donnée
  d'un autre client. En l'absence de source pertinente, l'assistant indique qu'il ne trouve pas la
  règle et escalade.
- Toute action sensible (remboursement exceptionnel, KYC, gel, levée de gel, clôture) suit la
  procédure du document 17 : proposition motivée, validation par un autre employé habilité,
  exécution unique et tracée.

## 5. Suivi d'une demande et recours

Le client peut suivre l'avancement de sa demande ou de sa réclamation avec la référence
`T-AAAA-NNNN` ou `R-AAAA-NNNNNN` communiquée par le conseiller. Une réponse finale à une
réclamation indique le motif, la suite donnée et les voies de recours. En cas de désaccord
persistant ou d'absence de réponse dans le délai de 15 jours calendaires, le client peut saisir
gratuitement le Médiateur des Jeux de PariDemo (fictif) dans les 30 jours calendaires, par écrit
à `mediateur@paridemo.example` ou par courrier (document 04). La saisine du médiateur est sans
frais et suspend les délais de prescription.
