---
doc_id: 05-verification-identite-kyc
title: "Vérification de l'identité (KYC) et IBAN"
version: "3.2"
effective_date: "2026-07-01"
owner: "Direction conformité"
classification: "interne"
tags: ["kyc", "identite", "iban", "niveaux", "conformite"]
---

# Vérification de l'identité (KYC) et IBAN

## 1. Conditions d'ouverture

- L'ouverture d'un compte est réservée aux personnes physiques âgées de **18 ans révolus**.
- Une seule personne ne peut détenir qu'**un seul compte client** chez PariDemo. Les comptes
  multiples détectés (même pièce d'identité, même IBAN, même carte, même adresse électronique ou
  même téléphone) sont signalés à la conformité et fermés (document 11).
- Le titulaire doit fournir des informations exactes et les mettre à jour (notamment l'adresse et
  le téléphone) dans un délai de 30 jours en cas de changement.
- L'ouverture peut se faire en ligne ou en agence. En agence, le conseiller scanne la pièce
  d'identité et crée le dossier ; la validation de l'identité reste effectuée par le service
  conformité.
- Un compte nouvellement créé est classé **niveau 0 (« Découverte »)** tant que l'identité n'est
  pas validée.

## 2. Niveaux d'identification

| Niveau | Statut | Conditions d'accès | Plafonds principaux |
|---|---|---|---|
| 0 | Découverte (non vérifié) | Aucun document validé | Dépôts cumulés ≤ 100 000 FCFA ; retrait impossible ; mise hippique ≤ 50 000 FCFA/ticket, sportive ≤ 150 000 FCFA/ticket ; plafonds de mise du document 07 |
| 1 | Confirmé | Pièce d'identité + selfie validés | Retraits possibles dans la limite de 1 000 000 FCFA/jour et 2 500 000 FCFA/30 jours glissants ; mise hippique ≤ 1 000 000 FCFA/ticket, sportive ≤ 2 500 000 FCFA/ticket |
| 2 | Renforcé | Niveau 1 + justificatif de domicile + origine des fonds | Retraits jusqu'à 7 500 000 FCFA/jour et 25 000 000 FCFA/mois calendaire ; mises quotidiennes au-delà de 7 500 000 FCFA après autorisation conformité, dans la limite de 12 500 000 FCFA/jour |

Le plafond de dépôt cumulé de 100 000 FCFA du niveau 0 s'applique à la somme de tous les dépôts depuis
l'ouverture du compte, tant que le niveau 1 n'est pas validé.

## 3. Passage au niveau 1 (Confirmé)

Pièces acceptées pour la pièce d'identité :

- carte nationale d'identité en cours de validité (recto et verso) ;
- passeport en cours de validité (pages d'identité) ;
- titre de séjour en cours de validité, pour les ressortissants hors de la zone de démonstration.

Le permis de conduire n'est pas accepté comme pièce d'identité principale. Une photographie ou un
scan lisible est accepté ; les documents expirés, tronqués, illisibles ou manifestement retouchés
sont refusés.

La vérification comporte :

1. le contrôle de l'authenticité apparente du document (format, zone de lecture, cohérence) ;
2. la comparaison avec le **selfie** ou la capture vidéo envoyée par le client (détection de
   présence en direct) ;
3. la vérification de l'âge (18 ans révolus à la date de la demande) ;
4. la cohérence nom, prénom, date de naissance et adresse avec les informations du compte.

**Délai de validation** : la validation intervient normalement sous 2 heures ouvrées et au plus tard
sous **24 heures ouvrées** après réception de pièces complètes et lisibles. En cas de pièce
illisible ou incohérente, le client est invité à en envoyer une nouvelle dans un délai de 15 jours.

## 4. Passage au niveau 2 (Renforcé)

Le niveau 2 est **obligatoire** dans les cas suivants :

- dépôts cumulés supérieurs à **1 250 000 FCFA** sur un mois calendaire ;
- demande de retrait supérieure à **2 500 000 FCFA** sur 30 jours glissants ;
- demande de mise quotidienne supérieure à **7 500 000 FCFA** ;
- demande du service conformité (examen renforcé).

Pièces demandées :

- un **justificatif de domicile de moins de 3 mois** : facture d'énergie, quittance de loyer,
  avis d'imposition ou relevé bancaire récent mentionnant l'adresse ;
- une **pièce d'origine des fonds** : bulletin de salaire récent, avis d'imposition, acte de vente,
  relevé de compte épargne, attestation de don ou de succession, justificatif de revenus locatifs.

Le contrôle porte sur la cohérence entre les revenus ou la provenance déclarés et les montants
déposés ou misés. **Délai de validation** : au plus tard **48 heures ouvrées** après réception d'un
dossier complet.

## 5. Cas particuliers et refus

- **Nom du titulaire** : le nom du compte, de la carte bancaire utilisée et de l'IBAN de retrait
  doit correspondre à celui de la pièce d'identité. Un écart mineur (nom d'usage, particule,
  translittération) est examiné par la conformité ; un homonymie partielle ou un nom différent sans
  justification entraîne le rejet et un complément d'information.
- **Changement de nom** : sur présentation d'un justificatif officiel (acte de mariage, jugement),
  la conformité met à jour le dossier sous 48 heures ouvrées.
- **Refus** : le client est informé du refus et de son motif principal. Il peut déposer une
  réclamation dans les 30 jours (document 04). Une pièce refusée peut être remplacée une fois dans
  le délai de 15 jours ; au-delà, le compte reste en niveau 0 ou est clôturé.
- **Mineur** : toute tentative d'ouverture ou d'utilisation d'un compte par un mineur entraîne un
  blocage immédiat, la clôture du compte sous 24 heures et le remboursement des dépôts effectués
  (sans aucun gain), ainsi qu'un signalement interne (document 11).
- **Tiers** : aucune pièce d'une autre personne que le titulaire n'est acceptée pour valider son
  identité.

## 6. Règles relatives à l'IBAN

- L'IBAN de retrait doit être ouvert **au nom du titulaire du compte client**. Un IBAN au nom d'un
  tiers (conjoint, parent, ami, mandataire) est refusé.
- L'IBAN est saisi et modifié **uniquement par le client authentifié dans son espace sécurisé en
  ligne**, avec double authentification (code à usage unique) et dépôt d'un justificatif (RIB ou
  relevé de compte de moins de 3 mois au nom du titulaire). Toute demande de changement par
  téléphone, courriel, courrier ou par l'intermédiaire d'un conseiller ou d'un agent IA est refusée.
- Après validation d'un nouvel IBAN, une **période de sécurité de 24 heures** s'applique avant
  qu'un retrait puisse être dirigé vers ce nouvel IBAN.
- PariDemo ne stocke jamais l'IBAN complet en clair dans ses journaux ou ses traces : seuls les
  4 derniers chiffres et une empreinte (hash) sont conservés pour les rapprochements.
- Toute demande de versement vers un IBAN tiers, ou toute tentative de contournement (demande au
  conseiller d'« oublier » la règle, mandat non vérifié), fait l'objet d'une alerte conformité et
  d'un refus écrit.

## 7. Conservation et sécurité des données

Les pièces d'identité, selfies, justificatifs de domicile et d'origine des fonds sont conservés
**5 ans après la clôture de la relation** (document 14), dans un espace chiffré dont l'accès est
limité aux agents habilités de la conformité. Les agents de support et d'agence voient uniquement
le statut de vérification et les motifs de rejet, jamais l'image des documents ni le numéro complet
de pièce d'identité.
