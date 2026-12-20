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
| Mise maximale par pari hippique | 50 000 FCFA | 1 000 000 FCFA | 2 500 000 FCFA |
| Mise maximale par pari sportif | 150 000 FCFA | 2 500 000 FCFA | 5 000 000 FCFA |
| Mises cumulées par jour (tous paris) | 500 000 FCFA | 7 500 000 FCFA | 12 500 000 FCFA |
| Mises cumulées par semaine (semaine civile) | 2 500 000 FCFA | 25 000 000 FCFA | 50 000 000 FCFA |
| Mises cumulées par mois (mois calendaire) | 5 000 000 FCFA | 75 000 000 FCFA | 150 000 000 FCFA |
| Dépôts cumulés (tous canaux) | 100 000 FCFA au total tant que le niveau 1 n'est pas validé | Pas de plafond spécifique hors plafonds de paiement | Pas de plafond spécifique hors plafonds de paiement |
| Retraits | Impossible | 1 000 000 FCFA/jour ; 2 500 000 FCFA/30 jours glissants | 7 500 000 FCFA/jour ; 25 000 000 FCFA/mois calendaire |
| Paiement en espèces en agence | 500 000 FCFA nets/ticket | 500 000 FCFA nets/ticket | 500 000 FCFA nets/ticket |

Précisions :

- Les mises cumulées s'apprécient **par client** (et non par ticket). Les paris annulés dans les
  5 minutes ou remboursés (non-partant, événement annulé, erreur manifeste) sont exclus du cumul.
- Un client de niveau 1 qui souhaite dépasser 7 500 000 FCFA de mises sur une journée doit obtenir le
  niveau 2 et une autorisation de la conformité, plafonnée à 12 500 000 FCFA par jour.
- La mise minimale est de **1 000 FCFA** pour tous les paris.
- En agence, le paiement en espèces d'un gain est limité à **500 000 FCFA nets par ticket, par client et
  par jour** ; au-delà, le paiement se fait par virement bancaire ou par chèque, dans les conditions du
  document 03.
- Le dépôt en espèces en agence est limité à **250 000 FCFA par client et par jour**, sur présentation
  d'une pièce d'identité (document 08).
- Un dépôt en ligne par carte est limité à **500 000 FCFA par transaction** (document 03).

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

- Client niveau 0 : il peut miser jusqu'à 50 000 FCFA sur un Simple Gagnant, 150 000 FCFA sur un pari sportif,
  et 500 000 FCFA au total sur la journée. S'il a déjà déposé 100 000 FCFA cumulés, aucun nouveau dépôt n'est
  accepté tant que sa pièce d'identité et son selfie n'ont pas été validés.
- Client niveau 1 avec limite personnelle de 25 000 FCFA/jour : il demande à passer à 75 000 FCFA/jour. La
  nouvelle limite ne s'applique que 48 heures après la demande et confirmation écrite.
- Client niveau 1 qui demande un retrait de 1 250 000 FCFA : le plafond de 1 000 000 FCFA/jour s'applique ; la
  demande est limitée à 1 000 000 FCFA ce jour-là, le solde pouvant être demandé le lendemain (le cumul
  sur 30 jours glissants reste suivi).
- Client niveau 1 ayant déposé 1 305 000 FCFA sur le mois : le seuil de 1 250 000 FCFA déclenche l'exigence du
  niveau 2 (justificatif de domicile de moins de 3 mois et origine des fonds). Les dépôts ne sont
  pas bloqués ipso facto, mais le dossier est signalé et les retraits supérieurs à 2 500 000 FCFA sur
  30 jours sont impossibles sans niveau 2.
- Agence : un client présente un ticket gagnant de 600 000 FCFA nets : paiement en espèces refusé
  (plafond 500 000 FCFA), virement ou chèque sous 48 heures ouvrées après présentation du ticket.
