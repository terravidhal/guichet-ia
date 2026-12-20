---
doc_id: 03-paiement-gains-et-delais
title: "Paiement des gains, retenue et délais"
version: "3.2"
effective_date: "2026-07-01"
owner: "Direction financière"
classification: "interne"
tags: ["paiement", "gains", "retrait", "delais", "retenue"]
---

# Paiement des gains, retenue et délais

## 1. Principes généraux

Les montants sont exprimés et réglés en francs CFA (FCFA). PariDemo ne facture **aucun frais** de dépôt,
de retrait ou de virement ; seule la banque du client peut appliquer ses propres frais. Les délais
exprimés en « jours ouvrés » courent du lundi au samedi, hors jours fériés légaux (document 12).

Tout paiement est effectué :

- au titulaire du compte client, après vérification de son identité (document 05) ;
- sur un compte bancaire (IBAN) ouvert au nom du titulaire, ou par carte au nom du titulaire ;
- jamais au profit d'un tiers, jamais en espèces pour un pari enregistré en ligne.

Un compte au niveau d'identification 0 (non vérifié) ne peut pas demander de retrait. Les dépôts
cumulés d'un compte de niveau 0 sont plafonnés à **100 000 FCFA**.

## 2. Retenue sur les gains

Une retenue réglementaire fictive de **10 %** s'applique à la fraction du **gain net** supérieure à
**500 000 FCFA**, pour chaque ticket (hippique ou sportif), au moment du règlement ou du paiement :

```
gain net = rapport brut − mise
retenue = 10 % × max(0, gain net − 500 000 FCFA)
montant crédité ou versé = rapport brut − retenue
```

Exemples :

| Mise | Rapport brut | Gain net | Retenue | Montant net versé |
|---|---|---|---|---|
| 10 000 FCFA | 760 000 FCFA | 750 000 FCFA | 25 000 FCFA | 735 000 FCFA |
| 5 000 FCFA | 505 000 FCFA | 500 000 FCFA | 0 FCFA | 505 000 FCFA |
| 5 000 FCFA | 505 002 FCFA | 500 002 FCFA | 0 FCFA (arrondi) | 505 002 FCFA |
| 1 000 FCFA | 12 500 FCFA | 11 500 FCFA | 0 FCFA | 12 500 FCFA |

La retenue est calculée au franc FCFA le plus proche (arrondi commercial : 0,5 FCFA arrondi au franc supérieur).
Un ticket combiné est traité comme un seul ticket pour l'application du seuil de 500 000 FCFA. Le seuil
s'apprécie **par ticket**, jamais par journée ni par compte.

## 3. Gains hippiques

| Canal | Événement | Délai de crédit ou de paiement | Mode |
|---|---|---|---|
| En ligne | Publication des rapports définitifs (≤ 15 min après l'arrivée officielle) | Crédit sur le portefeuille sous 30 minutes | Crédit portefeuille |
| Agence | Ticket gagnant de 500 000 FCFA nets ou moins | Immédiat au guichet | Espèces |
| Agence | Ticket gagnant de plus de 500 000 FCFA nets | Paiement initié sous 48 heures ouvrées après présentation du ticket | Virement bancaire ou chèque |
| En ligne | Retrait du portefeuille | Traitement sous 24 heures ouvrées | Virement bancaire sur IBAN vérifié |

Précisions sur les paiements en agence :

- Un ticket gagnant peut être encaissé dans n'importe quelle agence du réseau, sur présentation du
  **ticket papier original**. Une copie, une photo ou un ticket illisible ne permet pas un paiement
  immédiat (procédure de réclamation, document 10).
- Une pièce d'identité est demandée pour tout paiement en espèces supérieur à **75 000 FCFA**.
- Le plafond de paiement en espèces est de **500 000 FCFA nets par ticket et par client et par jour**.
  Au-delà, le paiement se fait exclusivement par virement bancaire ou par chèque établi au nom du
  titulaire du ticket.
- Pour un paiement par virement ou chèque supérieur à 500 000 FCFA, le client doit fournir un RIB au nom
  du titulaire du ticket ; à défaut, le chèque est envoyé au nom et à l'adresse du titulaire après
  vérification d'identité.
- Les frais éventuels d'encaissement d'un chèque sont à la charge de la banque du client.

## 4. Gains sportifs

- Un pari simple est réglé dans un délai normal de 2 heures après la fin de l'événement, et au plus
  tard 24 heures. Un combiné est réglé dès que toutes ses sélections le sont (document 02).
- En ligne, les gains sont crédités automatiquement sur le portefeuille dès le règlement.
- En agence, les gains sont payés selon les mêmes règles que les gains hippiques : espèces jusqu'à
  500 000 FCFA nets, virement ou chèque au-delà, sous 48 heures ouvrées après présentation du ticket
  gagnant.

## 5. Retraits et dépôts

### 5.1 Retraits

- Retrait minimum : **5 000 FCFA**. Le montant demandé ne peut pas dépasser le solde disponible du
  portefeuille.
- Le retrait est effectué sur l'IBAN vérifié au nom du titulaire, après authentification renforcée
  (2FA pour tout retrait supérieur à 500 000 FCFA, document 15).
- Traitement par PariDemo : **24 heures ouvrées** maximum après validation de la demande.
- Réception bancaire : généralement **1 à 3 jours ouvrés** après le traitement.
- Plafonds de retrait :
  - Niveau 1 : **1 000 000 FCFA par jour** et **2 500 000 FCFA** sur 30 jours glissants ;
  - Niveau 2 : **7 500 000 FCFA par jour** et **25 000 000 FCFA par mois calendaire**.
- Un retrait supérieur à 2 500 000 FCFA sur 30 jours glissants nécessite le niveau d'identification 2
  (pièce d'identité, justificatif de domicile, origine des fonds — document 05).
- En cas d'échec d'un virement (IBAN rejeté, compte clôturé), les fonds sont recrédités sur le
  portefeuille sous 48 heures et le client est invité à mettre à jour son IBAN dans son espace
  sécurisé.

### 5.2 Dépôts

- En ligne par carte : de 2 500 FCFA à 500 000 FCFA par transaction, carte au nom du titulaire. Les dépôts par
  carte tierce sont refusés.
- En agence en espèces : **250 000 FCFA maximum par jour et par client**, sur présentation d'une pièce
  d'identité. Aucun dépôt en espèces n'est accepté pour le compte d'un tiers.
- Les dépôts sont crédités immédiatement sur le portefeuille.
- Un compte de niveau 0 (non vérifié) ne peut pas dépasser **100 000 FCFA de dépôts cumulés** ; au-delà,
  la vérification d'identité est requise et les dépôts sont bloqués jusqu'à validation.

## 6. Tickets échus, doublons et incidents

- **Validité des tickets** : un ticket gagnant est valable **90 jours** à compter de la date de
  l'événement (course ou match). Passé ce délai, le montant non réclamé est reversé au Fonds de
  solidarité pour le jeu responsable.
- **Double débit ou débit fantôme** : après vérification, le montant débité en trop est remboursé
  sous **24 heures** sur le moyen de paiement d'origine (carte : 3 à 5 jours ouvrés bancaires).
- **Erreur de destinataire ou IBAN tiers** : tout versement demandé vers un IBAN dont le titulaire
  n'est pas le client est refusé ; le client est invité à corriger sa demande dans son espace
  sécurisé (documents 05, 11 et 15).
- **Réclamation** : toute contestation d'un paiement doit être déposée dans les **30 jours** de
  l'opération, selon le document 04.
- **Suspension pour fraude** : en cas de gel pour soupçon (document 11), les paiements concernés
  peuvent être suspendus 24 heures, prolongés jusqu'à 72 heures par un analyste conformité.

## 7. Exemples chiffrés de référence

- **Gain hippique en agence** : mise 10 000 FCFA, rapport définitif 76,00, rapport brut 760 000 FCFA, gain net
  750 000 FCFA, retenue 25 000 FCFA, net à payer 735 000 FCFA. Montant supérieur à 500 000 FCFA : virement bancaire ou chèque
  sous 48 heures ouvrées après présentation du ticket.
- **Petit gain en espace** : mise 5 000 FCFA, rapport brut 42 500 FCFA, gain net 37 500 FCFA, retenue 0 FCFA, paiement en
  espèces immédiat.
- **Retrait en ligne** : solde de 1 250 000 FCFA, demande le lundi à 10 h 00, compte niveau 1. Plafond
  journalier de 1 000 000 FCFA : la demande est limitée à 1 000 000 FCFA ce jour ; le solde de 250 000 FCFA pourra être
  demandé le lendemain. Traitement sous 24 heures ouvrées, réception bancaire en 1 à 3 jours ouvrés.
- **Dépôt en agence** : un client verse 250 000 FCFA en espèces le matin ; il ne pourra plus verser
  d'espèces le même jour, mais pourra recharger par carte en ligne dans la limite de son niveau.
