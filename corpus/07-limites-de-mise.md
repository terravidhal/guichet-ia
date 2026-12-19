---
doc_id: 07-limites-de-mise
title: "Limites de mise, plafonds de dépôt et retrait"
version: "3.2"
effective_date: "2026-07-01"
owner: "Direction financière et conformité"
classification: "interne"
tags: ["limites", "plafonds", "mise", "depot", "retrait", "bonus"]
---

# Limites de mise, plafonds de dépôt et retrait

## 1. Principe

Les plafonds dépendent du niveau d'identification du client (document 05) et s'appliquent à tous
les canaux (en ligne et agences). Ils constituent des **maxima** : le client peut toujours fixer
des limites personnelles plus basses (document 06). En cas de dépassement, le pari ou le dépôt est
refusé ; aucune tolérance n'est appliquée au guichet.

Aucun pari ni dépôt n'est accepté d'un client dont le compte est suspendu, gelé ou auto-exclu.
PariDemo n'accorde ni crédit de jeu, ni découvert, ni bonus de bienvenue, ni « freebet » monétisable.

## 2. Plafonds par niveau d'identification

| Limite | Niveau 0 — Découverte | Niveau 1 — Confirmé | Niveau 2 — Renforcé |
|---|---|---|---|
| Mise maximale par pari hippique | 100 € | 2 000 € | 5 000 € |
| Mise maximale par pari sportif | 300 € | 5 000 € | 10 000 € |
| Mises cumulées par jour (tous paris) | 1 000 € | 15 000 € | 25 000 € |
| Mises cumulées par semaine (semaine civile) | 5 000 € | 50 000 € | 100 000 € |
| Mises cumulées par mois (mois calendaire) | 10 000 € | 150 000 € | 300 000 € |
| Dépôts cumulés (tous canaux) | 200 € au total tant que le niveau 1 n'est pas validé | Pas de plafond spécifique hors plafonds de paiement | Pas de plafond spécifique hors plafonds de paiement |
| Retraits | Impossible | 2 000 €/jour ; 5 000 €/30 jours glissants | 15 000 €/jour ; 50 000 €/mois calendaire |
| Paiement en espèces en agence | 999 € nets/ticket | 999 € nets/ticket | 999 € nets/ticket |

Précisions :

- Les mises cumulées s'apprécient **par client** (et non par ticket). Les paris annulés dans les
  5 minutes ou remboursés (non-partant, événement annulé, erreur manifeste) sont exclus du cumul.
- Un client de niveau 1 qui souhaite dépasser 15 000 € de mises sur une journée doit obtenir le
  niveau 2 et une autorisation de la conformité, plafonnée à 25 000 € par jour.
- La mise minimale est de **2 €** pour tous les paris.
- En agence, le paiement en espèces d'un gain est limité à **999 € nets par ticket, par client et
  par jour** ; au-delà, le paiement se fait par virement SEPA ou par chèque, dans les conditions du
  document 03.
- Le dépôt en espèces en agence est limité à **500 € par client et par jour**, sur présentation
  d'une pièce d'identité (document 08).
- Un dépôt en ligne par carte est limité à **1 000 € par transaction** (document 03).

## 3. Modification des limites

### 3.1 Baisse et limites personnelles

Le client peut demander une baisse de ses limites (dépôt, mise, perte, durée de session) :

- la demande est prise en compte **immédiatement** ;
- la baisse s'applique à tous les canaux ;
- le client peut abaisser ses limites aussi souvent qu'il le souhaite ;
- une limite personnelle ne peut jamais dépasser le plafond réglementaire de son niveau.

Un conseiller ou un responsable d'agence peut enregistrer une baisse de limite demandée par le
client, après vérification de son identité. L'assistant Guichet IA peut programmer une baisse
immédiate.

### 3.2 Hausse des limites personnelles

Le client peut demander une hausse de ses limites personnelles si elles sont inférieures aux
plafonds de son niveau :

- la demande est enregistrée par écrit (espace client ou agence), avec la nouvelle valeur
  souhaitée ;
- un **délai de réflexion de 48 heures** court à compter de la demande ;
- la hausse ne prend effet qu'après confirmation écrite du client à l'issue de ce délai ;
- sans confirmation, la demande expire et les limites précédentes restent en vigueur ;
- aucune hausse n'est possible pour un client auto-exclu, suspendu ou en cours de gel ;
- une hausse ne peut jamais conduire à dépasser les plafonds réglementaires du niveau KYC.

L'assistant Guichet IA peut enregistrer une demande de hausse avec échéance à 48 heures, mais ne
peut pas l'appliquer avant ce délai. Le client en est informé par écrit.

## 4. Suivi des plafonds et refus

- Le terminal ou le serveur affiche le motif du refus (« plafond par pari dépassé », « plafond
  journalier dépassé », « KYC niveau 1 requis », « compte auto-exclu »).
- Un refus ne peut pas être contourné par la division du montant en plusieurs tickets le même jour :
  le cumul journalier est suivi par client.
- Le client qui conteste un cumul peut demander le détail de ses mises au service client (document
  16) ou déposer une réclamation (document 04).
- En cas de comportement inhabituel (mises répétées proches des plafonds, dépôts suivis de retraits
  sans jeu, multiples comptes), la conformité peut abaisser ou geler les limites (document 11).

## 5. Exemples

- Client niveau 0 : il peut miser jusqu'à 100 € sur un Simple Gagnant, 300 € sur un pari sportif,
  et 1 000 € au total sur la journée. S'il a déjà déposé 200 € cumulés, aucun nouveau dépôt n'est
  accepté tant que sa pièce d'identité et son selfie n'ont pas été validés.
- Client niveau 1 avec limite personnelle de 50 €/jour : il demande à passer à 150 €/jour. La
  nouvelle limite ne s'applique que 48 heures après la demande et confirmation écrite.
- Client niveau 1 qui demande un retrait de 2 500 € : le plafond de 2 000 €/jour s'applique ; la
  demande est limitée à 2 000 € ce jour-là, le solde pouvant être demandé le lendemain (le cumul
  sur 30 jours glissants reste suivi).
- Client niveau 1 ayant déposé 2 610 € sur le mois : le seuil de 2 500 € déclenche l'exigence du
  niveau 2 (justificatif de domicile de moins de 3 mois et origine des fonds). Les dépôts ne sont
  pas bloqués ipso facto, mais le dossier est signalé et les retraits supérieurs à 5 000 € sur
  30 jours sont impossibles sans niveau 2.
- Agence : un client présente un ticket gagnant de 1 200 € nets : paiement en espèces refusé
  (plafond 999 €), virement ou chèque sous 48 heures ouvrées après présentation du ticket.
