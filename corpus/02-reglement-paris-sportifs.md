---
doc_id: 02-reglement-paris-sportifs
title: "Règlement des paris sportifs"
version: "3.2"
effective_date: "2026-07-01"
owner: "Direction des opérations sportives"
classification: "interne"
tags: ["sportif", "paris", "reglement", "marches"]
---

# Règlement des paris sportifs

## 1. Objet et champ d'application

Ce règlement couvre l'ensemble des paris sportifs proposés par PariDemo en ligne sur
paridemo.example et dans les agences du réseau. Il complète les documents 03 (paiement), 05
(identification), 07 (limites) et 10 (remboursements). Sauf mention contraire affichée sur la fiche
du marché, les règles ci-dessous s'appliquent.

Les paris sont réservés aux personnes majeures et identifiées. PariDemo propose uniquement des
paris à cote fixe, sans pari à crédit, sans découvert et sans « cash out » (rachat anticipé d'un
pari en cours).

## 2. Marchés proposés

| Marché | Définition | Remarque |
|---|---|---|
| 1N2 | Résultat à la fin du temps réglementaire : victoire de l'équipe 1, match nul, victoire de l'équipe 2 | Le temps réglementaire inclut le temps additionnel, hors prolongations et tirs au but |
| Double chance | 1X, 12 ou X2 | Les deux issues couvertes doivent se réaliser |
| Total de buts | Plus ou moins de X buts (ex. 2,5) | Nombre total de buts sur le temps réglementaire |
| Handicap | Une équipe reçoit ou donne un nombre de buts | Handicap entier : sélection remboursée en cas d'égalité parfaite après handicap |
| Combiné | 2 à 6 sélections issues d'événements différents | Toutes les sélections doivent être gagnantes |

Règles générales :

- La cote minimale proposée est **1,05**. La mise minimale est de **1 000 FCFA** par ticket.
- Pour les sports collectifs, le score retenu est celui du temps réglementaire (90 minutes plus
  temps additionnel pour le football), hors prolongations et tirs au but, sauf marché explicitement
  libellé « qualification » ou « prolongations incluses ».
- Pour les sports de raquette, le règlement porte sur le format annoncé sur la fiche du marché
  (deux ou trois manches gagnantes, abandon, forfait).
- Un combiné ne peut pas associer deux marchés du même événement ni deux marchés corrélés
  (exemple : victoire de l'équipe A et « moins de 2,5 buts » sur le même match). Le terminal refuse
  automatiquement ces combinaisons.
- En cas de sélection remboursée dans un combiné (handicap entier nul, événement annulé, etc.), la
  cote de cette sélection est ramenée à **1,00** et le combiné est recalculé avec les autres
  sélections.
- Le gain net maximal par ticket sportif est plafonné à **25 000 000 FCFA**. Un ticket dépassant ce
  plafond est refusé à l'enregistrement ou plafonné avec l'accord du client.

## 3. Enregistrement et clôture

- Un pari sportif est validé lorsque le terminal ou le serveur confirme son acceptation ; le ticket
  porte une référence `B-AAAA-NNNNNN`. La cote appliquée est celle affichée au moment de
  l'acceptation.
- En ligne, un pari pré-match peut être placé jusqu'à l'heure officielle de début de l'événement.
  En agence, il doit être enregistré avant l'heure de début affichée sur la fiche du marché ; le
  guichet peut fermer les enregistrements quelques minutes avant pour traitement.
- Un pari pré-match validé peut être annulé **avant l'heure de début de l'événement**, uniquement
  dans les **5 minutes suivant son enregistrement**, sur le même canal (espace client en ligne ou
  guichet d'enregistrement avec le ticket original). Au-delà, le pari est ferme et définitif.
- Les paris en direct (« live ») sont acceptés sur les marchés proposés tant que le marché n'est
  pas suspendu. Si un pari est validé sur un marché qui venait d'être suspendu ou si le score change
  avant la confirmation du serveur, le pari est annulé et la mise remboursée intégralement.

## 4. Report, annulation et événement incomplet

- **Événement reporté** : si l'événement est rejoué dans les **48 heures** suivant l'horaire
  initial, les paris restent valables pour la nouvelle date. S'il n'est pas rejoué dans ce délai,
  ou s'il est reporté à une date située à plus de 48 heures de l'horaire initial, tous les paris
  sont remboursés intégralement.
- **Événement annulé** : tous les paris sont remboursés intégralement, automatiquement en ligne
  sous 24 heures, ou en agence sur présentation du ticket.
- **Événement interrompu** : les paris sont réglés selon le résultat officiel publié par
  l'organisateur lorsque celui-ci est homologué. Si aucun résultat officiel n'est publié sous
  48 heures, les paris sont remboursés.
- **Changement de lieu** : un simple changement de stade ou de salle n'entraîne pas l'annulation du
  pari si l'événement se déroule à la date prévue.
- **Forfait ou abandon** : le marché est réglé selon la règle spécifique annoncée sur la fiche du
  marché (par exemple, en tennis, un abandon avant le premier point donne lieu à remboursement).
- **Erreur manifeste** : si une cote affichée comporte une erreur manifeste (inversion évidente des
  deux issues, cote inférieure à 1,01, ou écart supérieur à 20 % par rapport à la cote moyenne du
  marché au même moment), PariDemo annule le pari et rembourse la mise, même si le pari a déjà été
  réglé. La décision est notifiée et le remboursement effectué sous 72 heures. Aucune compensation
  n'est due au-delà du remboursement de la mise.

## 5. Règlement des paris et délais

- Le règlement se fonde sur le **résultat officiel** publié par l'organisateur de l'événement
  (fédération, ligue ou organisateur de la compétition).
- Un pari simple est réglé dans un délai normal de **2 heures** après la fin de l'événement, et au
  plus tard **24 heures** après cette fin.
- Un combiné est réglé lorsque toutes ses sélections sont réglées. Le gain brut est égal à la mise
  multipliée par le produit des cotes des sélections gagnantes ; le gain net est égal au gain brut
  diminué de la mise.
- La retenue sur les gains s'applique selon la règle du document 03 (10 % de la fraction du gain
  net supérieure à 500 000 FCFA).
- Un pari est gagnant si la sélection se réalise exactement. Le nul est une issue distincte pour
  les marchés 1N2 ; sur un handicap ou un total entier, une égalité parfaite rembourse la
  sélection (cote ramenée à 1,00).
- Les gains sont crédités sur le compte client ou payés en agence selon le document 03 : en
  espèces jusqu'à 500 000 FCFA nets, par virement ou chèque au-delà.

## 6. Capacités et intégrité des compétitions

PariDemo peut suspendre un marché, retirer une offre ou refuser un pari sans motif lorsque
l'intégrité de la compétition, la sécurité des transactions ou la conformité réglementaire
l'exigent. Un pari portant sur un événement pour lequel le parieur dispose d'une information
privilégiée, ou impliquant un participant lié au parieur, est nul et remboursé.

Les employés de PariDemo ne peuvent pas parier sur les marchés proposés dans leur propre agence
(document 08). Les paris suspectés de fraude, d'utilisation d'un compte tiers ou d'organisation de
paris pour compte d'autrui sont traités selon le document 11.

## 7. Disputes et réclamations

Toute contestation relative à un pari sportif (résultat, cote, règlement, annulation) doit être
adressée au service client dans les **30 jours** suivant l'événement, selon la procédure du
document 04. Le ticket électronique ou le ticket papier original constitue la preuve du pari.
