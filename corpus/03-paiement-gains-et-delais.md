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

Les montants sont exprimés et réglés en euros (EUR). PariDemo ne facture **aucun frais** de dépôt,
de retrait ou de virement ; seule la banque du client peut appliquer ses propres frais. Les délais
exprimés en « jours ouvrés » courent du lundi au samedi, hors jours fériés légaux (document 12).

Tout paiement est effectué :

- au titulaire du compte client, après vérification de son identité (document 05) ;
- sur un compte bancaire (IBAN) ouvert au nom du titulaire, ou par carte au nom du titulaire ;
- jamais au profit d'un tiers, jamais en espèces pour un pari enregistré en ligne.

Un compte au niveau d'identification 0 (non vérifié) ne peut pas demander de retrait. Les dépôts
cumulés d'un compte de niveau 0 sont plafonnés à **200 €**.

## 2. Retenue sur les gains

Une retenue réglementaire fictive de **10 %** s'applique à la fraction du **gain net** supérieure à
**1 000 €**, pour chaque ticket (hippique ou sportif), au moment du règlement ou du paiement :

```
gain net = rapport brut − mise
retenue = 10 % × max(0, gain net − 1 000 €)
montant crédité ou versé = rapport brut − retenue
```

Exemples :

| Mise | Rapport brut | Gain net | Retenue | Montant net versé |
|---|---|---|---|---|
| 20 € | 1 520,00 € | 1 500,00 € | 50,00 € | 1 470,00 € |
| 10 € | 1 010,00 € | 1 000,00 € | 0,00 € | 1 010,00 € |
| 10 € | 1 010,01 € | 1 000,01 € | 0,0001 € arrondi à 0,00 € | 1 010,01 € |
| 2 € | 25,00 € | 23,00 € | 0,00 € | 25,00 € |

La retenue est calculée au centime le plus proche (arrondi commercial : 0,005 € arrondi à 0,01 €).
Un ticket combiné est traité comme un seul ticket pour l'application du seuil de 1 000 €. Le seuil
s'apprécie **par ticket**, jamais par journée ni par compte.

## 3. Gains hippiques

| Canal | Événement | Délai de crédit ou de paiement | Mode |
|---|---|---|---|
| En ligne | Publication des rapports définitifs (≤ 15 min après l'arrivée officielle) | Crédit sur le portefeuille sous 30 minutes | Crédit portefeuille |
| Agence | Ticket gagnant de 999 € nets ou moins | Immédiat au guichet | Espèces |
| Agence | Ticket gagnant de plus de 999 € nets | Paiement initié sous 48 heures ouvrées après présentation du ticket | Virement SEPA ou chèque |
| En ligne | Retrait du portefeuille | Traitement sous 24 heures ouvrées | Virement SEPA sur IBAN vérifié |

Précisions sur les paiements en agence :

- Un ticket gagnant peut être encaissé dans n'importe quelle agence du réseau, sur présentation du
  **ticket papier original**. Une copie, une photo ou un ticket illisible ne permet pas un paiement
  immédiat (procédure de réclamation, document 10).
- Une pièce d'identité est demandée pour tout paiement en espèces supérieur à **150 €**.
- Le plafond de paiement en espèces est de **999 € nets par ticket et par client et par jour**.
  Au-delà, le paiement se fait exclusivement par virement SEPA ou par chèque établi au nom du
  titulaire du ticket.
- Pour un paiement par virement ou chèque supérieur à 999 €, le client doit fournir un RIB au nom
  du titulaire du ticket ; à défaut, le chèque est envoyé au nom et à l'adresse du titulaire après
  vérification d'identité.
- Les frais éventuels d'encaissement d'un chèque sont à la charge de la banque du client.

## 4. Gains sportifs

- Un pari simple est réglé dans un délai normal de 2 heures après la fin de l'événement, et au plus
  tard 24 heures. Un combiné est réglé dès que toutes ses sélections le sont (document 02).
- En ligne, les gains sont crédités automatiquement sur le portefeuille dès le règlement.
- En agence, les gains sont payés selon les mêmes règles que les gains hippiques : espèces jusqu'à
  999 € nets, virement ou chèque au-delà, sous 48 heures ouvrées après présentation du ticket
  gagnant.

## 5. Retraits et dépôts

### 5.1 Retraits

- Retrait minimum : **10 €**. Le montant demandé ne peut pas dépasser le solde disponible du
  portefeuille.
- Le retrait est effectué sur l'IBAN vérifié au nom du titulaire, après authentification renforcée
  (2FA pour tout retrait supérieur à 1 000 €, document 15).
- Traitement par PariDemo : **24 heures ouvrées** maximum après validation de la demande.
- Réception bancaire SEPA : généralement **1 à 3 jours ouvrés** après le traitement.
- Plafonds de retrait :
  - Niveau 1 : **2 000 € par jour** et **5 000 €** sur 30 jours glissants ;
  - Niveau 2 : **15 000 € par jour** et **50 000 € par mois calendaire**.
- Un retrait supérieur à 5 000 € sur 30 jours glissants nécessite le niveau d'identification 2
  (pièce d'identité, justificatif de domicile, origine des fonds — document 05).
- En cas d'échec d'un virement (IBAN rejeté, compte clôturé), les fonds sont recrédités sur le
  portefeuille sous 48 heures et le client est invité à mettre à jour son IBAN dans son espace
  sécurisé.

### 5.2 Dépôts

- En ligne par carte : de 5 € à 1 000 € par transaction, carte au nom du titulaire. Les dépôts par
  carte tierce sont refusés.
- En agence en espèces : **500 € maximum par jour et par client**, sur présentation d'une pièce
  d'identité. Aucun dépôt en espèces n'est accepté pour le compte d'un tiers.
- Les dépôts sont crédités immédiatement sur le portefeuille.
- Un compte de niveau 0 (non vérifié) ne peut pas dépasser **200 € de dépôts cumulés** ; au-delà,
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

- **Gain hippique en agence** : mise 20 €, rapport définitif 76,00, rapport brut 1 520 €, gain net
  1 500 €, retenue 50 €, net à payer 1 470 €. Montant supérieur à 999 € : virement SEPA ou chèque
  sous 48 heures ouvrées après présentation du ticket.
- **Petit gain en espace** : mise 10 €, rapport brut 85 €, gain net 75 €, retenue 0 €, paiement en
  espèces immédiat.
- **Retrait en ligne** : solde de 2 500 €, demande le lundi à 10 h 00, compte niveau 1. Plafond
  journalier de 2 000 € : la demande est limitée à 2 000 € ce jour ; le solde de 500 € pourra être
  demandé le lendemain. Traitement sous 24 heures ouvrées, réception SEPA en 1 à 3 jours ouvrés.
- **Dépôt en agence** : un client verse 500 € en espèces le matin ; il ne pourra plus verser
  d'espèces le même jour, mais pourra recharger par carte en ligne dans la limite de son niveau.
