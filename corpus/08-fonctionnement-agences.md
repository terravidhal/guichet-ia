---
doc_id: 08-fonctionnement-agences
title: "Fonctionnement du réseau d'agences"
version: "3.2"
effective_date: "2026-07-01"
owner: "Direction du réseau"
classification: "interne"
tags: ["agences", "reseau", "especes", "operations", "incidents"]
---

# Fonctionnement du réseau d'agences

## 1. Organisation du réseau

PariDemo exploite **42 agences** réparties dans 8 régions :

| Région | Nombre d'agences | Exemple de code |
|---|---|---|
| Zone Centre | 9 | AG-ZC-01 |
| Zone Nord | 7 | AG-ZN-01 |
| Zone Est | 6 | AG-ZE-01 |
| Zone Ouest | 5 | AG-ZO-01 |
| Zone Sud | 5 | AG-ZS-01 |
| Zone Littorale | 4 | AG-ZL-01 |
| Zone des Savanes | 4 | AG-ZV-01 |
| Zone des Hauts Plateaux | 2 | AG-ZH-01 |

Chaque agence est identifiée par un code `AG-ZONE-NN`. Huit agences appliquent des horaires
prolongés le vendredi et le samedi jusqu'à 22 h 00 (document 12).

L'équipe d'une agence comprend un **responsable d'agence**, un **responsable adjoint** dans les
agences de plus de 3 conseillers, et des **conseillers clients**. Les rôles applicatifs associés
sont décrits dans le plan (matrice des droits) : un conseiller peut déposer des demandes et
consulter les dossiers de son agence ; le responsable valide les opérations sensibles et les écarts
de caisse.

## 2. Services rendus en agence

- Ouverture de compte client (sur présentation d'une pièce d'identité ; la validation KYC est
  réalisée par le service conformité, document 05).
- Enregistrement des paris hippiques et sportifs, en espèces ou par carte, dans la limite des
  plafonds du document 07.
- Dépôt en espèces sur le compte client : **250 000 FCFA maximum par client et par jour**, sur
  présentation d'une pièce d'identité ; le client doit être le titulaire du compte. Aucun dépôt en
  espèces n'est accepté pour le compte d'un tiers.
- Paiement des tickets gagnants : en espèces jusqu'à **500 000 FCFA nets par ticket et par client et par
  jour**, sur présentation du ticket original et d'une pièce d'identité au-delà de 75 000 FCFA.
- Au-delà de 500 000 FCFA nets : paiement par virement bancaire ou chèque, traité sous 48 heures ouvrées après
  présentation du ticket (document 03).
- Retrait d'espèces du portefeuille en ligne : non disponible en agence. Les retraits en ligne
  passent exclusivement par virement bancaire sur l'IBAN vérifié.
- Dépôt d'une réclamation et remise d'un accusé de dépôt (document 04).
- Information sur le jeu responsable et remise de la brochure dédiée.

PariDemo ne propose en agence aucun jeu de casino, aucun pari à crédit, aucun découvert et aucune
avance en espèces.

## 3. Espèces et tenue de caisse

- L'encaisse de chaque agence est plafonnée à **1 500 000 FCFA**. Au-delà, un ramassage sécurisé est
  déclenché par le responsable d'agence.
- La caisse est comptée deux fois par jour (ouverture et clôture) par deux personnes différentes
  lorsque l'agence compte plus d'un conseiller.
- Tout écart de caisse supérieur à **15 000 FCFA** est signalé au responsable d'agence et à la Direction du
  réseau dans un délai de **2 heures**, avec ouverture d'un incident `INC-AG-AAAA-NNNN`.
- Les paiements en espèces supérieurs à 500 000 FCFA nets sont interdits, même si la caisse le permet ; le
  terminal bloque l'opération.
- Les fonds des paris sont séparés de la caisse commerciale ; aucun prélèvement sur la caisse n'est
  autorisé sans pièce justificative.

## 4. Paiement d'un ticket en agence

1. Le conseiller vérifie l'authenticité apparente du ticket original (référence `B-AAAA-NNNNNN`,
   code de contrôle, lisibilité) et le scanne dans le terminal.
2. Le terminal affiche le montant brut, la retenue éventuelle et le montant net.
3. Si le net est ≤ 500 000 FCFA : paiement en espèces possible, avec pièce d'identité au-delà de 75 000 FCFA.
   Si le net dépasse 500 000 FCFA : le terminal propose virement ou chèque ; le client fournit un RIB au nom
   du titulaire ou son adresse.
4. Le ticket original est conservé et archivé par l'agence après paiement.
5. Un ticket illisible, déchiré ou dont le code de contrôle est absent n'est pas payé au guichet :
   le conseiller ouvre une réclamation avec photo du ticket et pièce d'identité ; la vérification
   est faite sous 48 heures ouvrées (document 10).
6. Un ticket peut être encaissé dans n'importe quelle agence du réseau.

## 5. Incident technique au guichet

En cas de panne du terminal ou de perte de connexion :

- la prise de paris et les paiements sont suspendus ; l'agence affiche l'information ;
- **aucun ticket manuscrit, aucun reçu improvisé et aucun encaissement manuel** ne sont autorisés ;
- les demandes des clients sont notées dans l'outil de secours ou, à défaut, sur la fiche incident
  `INC-AG-AAAA-NNNN` avec heure, nom du client et référence du ticket ;
- dès rétablissement, le responsable vérifie les opérations et rapproche les éventuels débits ;
- tout double débit est remboursé sous 24 heures après vérification (document 03).

## 6. Rôles des collaborateurs et déontologie

- Un collaborateur ne peut pas parier dans son agence d'affectation ; il peut parier dans une autre
  agence du réseau dans les mêmes conditions que tout client, sans usage d'information interne.
- Un collaborateur ne peut pas utiliser son compte ou celui d'un tiers pour contourner un plafond,
  une auto-exclusion ou une suspension.
- Toute opération sensible (remboursement, régularisation, ouverture de dossier fraude) suit les
  règles d'approbation humaine du document 17 et du plan de garde-fous : un agent ne peut pas
  valider sa propre proposition.
- Les agents et conseillers ne divulguent jamais les coordonnées bancaires complètes d'un client,
  ni les images de pièces d'identité, ni les motifs d'un signalement de soupçon (document 11).
- En cas de suspicion de fraude, d'agression, de tentative d'ouverture de compte pour un mineur ou
  de compte tiers, le collaborateur alerte immédiatement son responsable et dépose une demande
  priorité 1 dans Guichet IA.

## 7. Affichage et information obligatoire

Chaque agence affiche : les horaires, la brochure « Jouer responsable », la ligne d'écoute
08 00 00 00 00 (numéro de démonstration), les plafonds de paiement en espèces, les conditions
générales et le registre des réclamations. Les tarifs (liens de paris) sont affichés sur les
grilles officielles et sur les fiches produits du terminal.
