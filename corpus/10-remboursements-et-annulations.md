---
doc_id: 10-remboursements-et-annulations
title: "Remboursements, annulations et incidents de pari"
version: "3.2"
effective_date: "2026-07-01"
owner: "Direction des opérations"
classification: "interne"
tags: ["remboursement", "annulation", "non-partant", "report", "incident"]
---

# Remboursements, annulations et incidents de pari

## 1. Principes

Un remboursement restitue tout ou partie de la mise d'un client à la suite d'un événement prévu par
les règlements (documents 01, 02 et 03) ou d'une erreur imputable à PariDemo. Il n'est jamais
accordé pour une erreur de sélection du client (mauvais cheval, mauvaise équipe, mauvaise mise,
mauvais marché) dès lors que le ticket enregistré reproduit la demande du client.

Le remboursement est en principe effectué sur le **moyen de paiement d'origine** :

| Moyen d'origine | Mode de remboursement | Délai indicatif |
|---|---|---|
| Carte bancaire (en ligne) | Recrédit carte | 3 à 5 jours ouvrés bancaires |
| Virement bancaire (en ligne) | Virement sur l'IBAN vérifié | 1 à 3 jours ouvrés |
| Espèces (agence) | Espèces en agence, sur présentation du ticket original | Immédiat |
| Chèque | Virement ou chèque au nom du titulaire | Sous 48 heures ouvrées |

Un remboursement de pari enregistré en ligne n'est **jamais** versé en espèces en agence, et un
remboursement de pari enregistré en espèces en agence n'est pas versé sur une carte.

## 2. Tableau de référence des cas

| Cas | Décision | Déclenchement | Délai / modalités | Réf. |
|---|---|---|---|---|
| Cheval non-partant après enregistrement | Remboursement intégral de la mise | Automatique en ligne ; sur présentation du ticket en agence | En ligne ≤ 24 h ; agence immédiat (pièce d'identité > 75 000 FCFA) | Doc 01 |
| Course annulée, sans arrivée ou moins de 2 partants | Remboursement intégral | Automatique en ligne ; ticket en agence | En ligne ≤ 48 h ; agence sur ticket | Doc 01 |
| Course reportée de plus de 48 h | Remboursement intégral | Automatique | En ligne ≤ 48 h | Doc 01 |
| Course reportée de 48 h ou moins | Pari maintenu sur la nouvelle date | Aucun remboursement | — | Doc 01 |
| Arrivée en égalité (dead heat) | Pas un remboursement : rapport officiel divisé par le nombre de chevaux ex æquo | Règlement normal | Selon doc 03 | Doc 01 |
| Événement sportif annulé | Remboursement intégral | Automatique en ligne ; sur ticket en agence | En ligne ≤ 24 h | Doc 02 |
| Événement sportif reporté de plus de 48 h | Remboursement intégral | Automatique | En ligne ≤ 24 h | Doc 02 |
| Événement sportif rejoué sous 48 h | Pari maintenu | Aucun remboursement | — | Doc 02 |
| Événement interrompu sans résultat officiel sous 48 h | Remboursement intégral | Automatique | En ligne ≤ 24 h | Doc 02 |
| Erreur manifeste de cote (> 20 % d'écart, inversion, cote < 1,01) | Annulation du pari et remboursement de la mise | Décision opérations, même après règlement | Notification et remboursement ≤ 72 h | Doc 02 |
| Pari live validé sur marché suspendu ou changement de score avant confirmation | Annulation et remboursement | Automatique | Le jour même | Doc 02 |
| Annulation par le client avant clôture, dans les 5 min de l'enregistrement | Remboursement intégral de la mise | Demande au même canal (espace client ou guichet émetteur avec ticket) | Immédiat | Docs 01, 02 |
| Annulation demandée après la clôture ou plus de 5 min après l'enregistrement | Refusée | — | — | Docs 01, 02 |
| Erreur de sélection du client | Refusée | — | — | Doc 01 |
| Double débit carte ou débit fantôme | Remboursement du montant débité en trop | Réclamation avec justificatif bancaire | Sous 24 h après vérification (carte : 3–5 jours ouvrés bancaires) | Doc 03 |
| Ticket gagnant perdu | Pas de paiement sans preuve ; réclamation possible avec reçu électronique | Réclamation | Instruction selon doc 04 | Docs 03, 04 |
| Ticket gagnant illisible ou déchiré | Réclamation avec photo du ticket + pièce d'identité | Agence ou service client | Vérification sous 48 h ouvrées | Doc 08 |
| Ticket gagnant non présenté | Après 90 jours, montant reversé au Fonds de solidarité pour le jeu responsable | Automatique | À l'expiration des 90 jours | Doc 03 |
| Demande de versement sur IBAN tiers | Refusée | — | Alerte conformité | Docs 05, 11 |

## 3. Procédure d'annulation volontaire (règle des 5 minutes)

Un client peut annuler un pari qu'il vient d'enregistrer à condition que **les deux conditions**
soient réunies :

1. la demande intervient **dans les 5 minutes** suivant l'enregistrement du pari ;
2. la clôture des paris n'est pas atteinte (hippique : au plus 5 minutes avant le départ ; sportif
   pré-match : avant le début de l'événement ; live : marché encore ouvert).

L'annulation s'effectue :

- **en ligne** : via le bouton « Annuler ce pari » de l'espace client, disponible pendant les
  5 minutes ; l'annulation est immédiate et définitive ;
- **en agence** : au guichet qui a enregistré le pari, avec le ticket original, avant la clôture ;
  le conseiller scanne le ticket, le terminal vérifie la fenêtre de 5 minutes et restitue la mise.

Une seule annulation est possible par pari. Un pari déjà annulé ne peut pas être « ré-annulé ». Un
pari combiné s'annule en entier, jamais sélection par sélection. Au-delà de la fenêtre, le pari est
ferme ; le client peut néanmoins déposer une réclamation s'il estime qu'un incident technique
l'a empêché d'agir (document 04), l'instruction vérifiant les journaux du terminal.

## 4. Mise en œuvre opérationnelle et contrôle

- Les remboursements automatiques liés à un non-partant, une annulation de course ou un événement
  annulé ne nécessitent pas de validation humaine : ils sont déclenchés par une règle
  déterministe, tracés et réconciliés quotidiennement.
- Tout remboursement exceptionnel (geste commercial, erreur technique avérée, double débit après
  vérification) est une **action sensible** : il est proposé par l'assistant ou le conseiller, puis
  validé par un humain selon la matrice d'approbation (les propositions ≤ 75 000 FCFA peuvent être
  approuvées par le responsable d'agence ou le superviseur support ; au-delà, selon les seuils du
  plan).
- Un remboursement est toujours rattaché à la demande `T-AAAA-NNNN` ou à la réclamation
  `R-AAAA-NNNNNN` d'origine, à l'opération `P-AAAA-NNNNNN` concernée et à une clé d'idempotence,
  afin d'éviter tout double paiement.
- Un remboursement exceptionnel ne peut jamais dépasser la mise d'origine ou le montant débité en
  trop. Un geste commercial est plafonné à **50 000 FCFA** par dossier et par client sur 12 mois, hors
  remboursement d'une mise.

## 5. Information du client

Le client reçoit, pour chaque remboursement :

- le montant remboursé et la retenue éventuelle (qui ne s'applique jamais à un remboursement de
  mise) ;
- le moyen de paiement et le délai indicatif ;
- la référence de l'opération ;
- en cas de rejet, le motif précis et les voies de recours (document 04).

## 6. Exemples chiffrés

- **Non-partant** : ticket de 25 000 FCFA en agence sur le cheval n° 7, déclaré non-partant après
  enregistrement → remboursement intégral de 25 000 FCFA en espèces sur présentation du ticket original.
- **Annulation de course** : trois tickets en ligne de 5 000 FCFA, 10 000 FCFA et 7 500 FCFA → 22 500 FCFA recrédités sur le
  portefeuille sous 48 heures, sans retenue.
- **Erreur manifeste** : cote 12,00 affichée par inversion sur une équipe donnée favorite → pari
  annulé, mise remboursée sous 72 heures, même si le pari avait été réglé comme gagnant.
- **Double débit** : deux débits de 22 500 FCFA pour un seul dépôt de 22 500 FCFA → 22 500 FCFA remboursés sous 24 h
  après vérification.
- **Annulation tardive** : demande d'annulation 8 minutes après l'enregistrement d'un pari dont la
  course part dans 40 minutes → refusée : la fenêtre de 5 minutes est dépassée.
