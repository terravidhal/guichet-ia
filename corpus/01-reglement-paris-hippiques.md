---
doc_id: 01-reglement-paris-hippiques
title: "Règlement des paris hippiques"
version: "3.2"
effective_date: "2026-07-01"
owner: "Direction des opérations hippiques"
classification: "interne"
tags: ["hippique", "paris", "reglement", "rapports"]
---

# Règlement des paris hippiques

## 1. Objet et champ d'application

Ce règlement s'applique à tous les paris hippiques enregistrés en ligne sur paridemo.example ou
dans les 42 agences du réseau PariDemo. Il complète les règles de paiement (document 03), les
limites de mise (document 07) et le fonctionnement des agences (document 08). En cas de
contradiction, le présent règlement prévaut pour les paris hippiques.

Seuls les parieurs âgés de 18 ans révolus, titulaires d'un compte client unique et conforme aux
exigences d'identification (document 05), peuvent parier. Toute mise est ferme et définitive à
compter de la clôture des enregistrements.

## 2. Types de paris proposés

| Type de pari | Condition de gain | Nombre minimum de partants |
|---|---|---|
| Simple Gagnant | Désigner le cheval classé 1er | 2 partants |
| Simple Placé | Désigner un cheval classé parmi les 2 premiers (4 à 7 partants) ou parmi les 3 premiers (8 partants et plus) | 4 partants |
| Couplé Gagnant | Désigner les 2 premiers chevaux, dans n'importe quel ordre | 4 partants |
| Couplé Placé | Désigner 2 chevaux classés parmi les 3 premiers | 8 partants |
| Trio | Désigner les 3 premiers chevaux, dans n'importe quel ordre | 8 partants |
| Multi 5 Désordre | Désigner les 5 premiers chevaux, dans n'importe quel ordre | 12 partants |

Précisions :

- Avec moins de 4 partants, seul le Simple Gagnant est proposé ; avec moins de 2 partants, la
  course est annulée et les mises remboursées (document 10).
- Le Simple Placé ne comporte que 2 places payées lorsque le nombre de partants est compris entre
  4 et 7 ; il comporte 3 places payées à partir de 8 partants.
- Le Couplé Placé et le Trio ne sont pas proposés sur les courses de moins de 8 partants. Le
  Multi 5 Désordre n'est pas proposé sur les courses de moins de 12 partants.
- Les paris sont enregistrés en FCFA, pour une mise minimale de 1 000 FCFA par ticket. Les plafonds par
  type de compte sont fixés par le document 07.
- PariDemo ne propose ni pari à crédit, ni découvert, ni report de mise, ni combinaison de
  plusieurs courses hippiques sur un même ticket.

## 3. Enregistrement, clôture et annulation

- Un ticket est identifié par une référence `B-AAAA-NNNNNN` et fait foi entre le parieur et
  PariDemo. Le ticket papier original est exigible pour tout paiement en agence.
- Les enregistrements sont clôturés **5 minutes avant l'heure officielle de départ** de la course.
  Aucun pari ne peut être enregistré, modifié ou annulé après cette clôture, y compris en ligne.
- Un pari validé peut être annulé **avant la clôture des paris**, uniquement dans les **5 minutes
  suivant son enregistrement**, sur le même canal (en ligne dans l'espace client, ou au guichet
  d'enregistrement avec le ticket original). L'annulation est définitive et la mise est restituée
  intégralement. Un seul report d'annulation en ligne est autorisé par pari.
- Toute modification de l'heure de départ est affichée en agence et en ligne. La clôture reste
  fixée à 5 minutes avant la nouvelle heure de départ.

## 4. Non-partants et arrivées particulières

### 4.1 Cheval non-partant

Un cheval déclaré non-partant avant la clôture des paris ne peut plus être joué. Si un cheval est
déclaré non-partant **après** l'enregistrement d'un pari :

- la mise correspondante est **intégralement remboursée**, quelle que soit la formule (Simple,
  Couplé, Trio, Multi 5) ;
- le remboursement est automatique en ligne, sous **24 heures** après la constatation du
  non-partant ;
- en agence, le remboursement est versé en espèces au guichet, sur présentation du ticket
  original et d'une pièce d'identité si le montant dépasse 75 000 FCFA.

Si plusieurs chevaux sont non-partants, seules les mises portant sur ces chevaux sont remboursées ;
les autres sélections du ticket restent engagées. Ces mises remboursées ne sont pas prises en
compte dans les plafonds de mise (document 07).

### 4.2 Arrivée en égalité (dead heat)

Lorsque plusieurs chevaux sont classés ex æquo par les commissaires, le rapport officiel est
**divisé par le nombre de chevaux ex æquo**, la mise restant intégralement engagée. Exemple : pour
un Simple Gagnant au rapport officiel de 12,00 avec deux chevaux ex æquo à la première place, le
rapport appliqué à chacun des deux chevaux est de 6,00.

### 4.3 Disqualification et résultat officiel

Les rapports sont établis sur l'arrivée officielle homologuée par les commissaires de course. Une
décision définitive prise après homologation ne remet pas en cause les paiements déjà effectués,
sauf erreur matérielle de calcul constatée dans un délai de 72 heures ; une telle erreur est
corrigée par la Direction des opérations hippiques et notifiée au parieur.

## 5. Calcul des rapports

Les paris hippiques PariDemo sont des paris mutuels : les mises sont mutualisées par course et par
type de pari, puis réparties entre les gagnants après déduction des prélèvements sur les enjeux :

| Formule | Prélèvement sur les enjeux | Retour aux joueurs |
|---|---|---|
| Simple Gagnant et Simple Placé | 15 % | 85 % |
| Couplé Gagnant et Couplé Placé | 18 % | 82 % |
| Trio | 20 % | 80 % |
| Multi 5 Désordre | 20 % | 80 % |

- Les cotes affichées avant la course sont **indicatives**. Seul le rapport définitif calculé après
  l'arrivée officielle fait foi.
- Les rapports définitifs sont publiés au plus tard **15 minutes** après l'arrivée officielle.
- Le gain brut d'un ticket est égal à la mise multipliée par le rapport définitif. Le gain net est
  égal au gain brut diminué de la mise. La retenue éventuelle sur les gains est calculée selon le
  document 03.
- Un ticket peut porter plusieurs sélections (par exemple deux Simple Gagnant sur le même cheval ou
  deux Couplé Gagnant). Chaque sélection est traitée séparément pour le calcul du rapport, mais la
  retenue sur les gains est calculée au niveau du ticket.

## 6. Courses annulées, reportées ou sans arrivée

- Si la course est annulée avant le départ, ou si aucun cheval n'est classé, tous les paris sont
  remboursés intégralement, automatiquement en ligne sous 48 heures, ou en agence sur présentation
  du ticket.
- Si la course est reportée de plus de 48 heures par rapport à l'horaire initial, les paris sont
  remboursés. Si elle est reportée de 48 heures ou moins, les paris restent valables pour la
  nouvelle échéance.
- Les pleins et les faux départs donnent lieu à un nouveau départ si les commissaires le décident ;
  les paris restent alors engagés sur le nouveau départ. En cas d'annulation définitive, le
  remboursement suit la règle ci-dessus.

## 7. Paiement des gains et validité des tickets

- Les gains sont crédités selon les modalités et délais du document 03 : en ligne sous 30 minutes
  après publication des rapports définitifs, en agence en espèces jusqu'à 500 000 FCFA nets, ou par
  virement ou chèque au-delà.
- Un ticket gagnant est valable **90 jours** à compter de la date de la course. Passé ce délai, le
  montant est reversé au Fonds de solidarité pour le jeu responsable (document 03).
- Les réclamations relatives à un pari hippique se font dans les 30 jours de la course, selon le
  document 04.

## 8. Responsabilité et jeu responsable

PariDemo ne saurait être tenu responsable d'une erreur de sélection imputable au parieur (mauvais
cheval, mauvaise formule, mauvaise mise) dès lors que le ticket enregistré reproduit exactement la
demande. Tout incident technique à l'enregistrement doit être signalé immédiatement en agence ou
via le service client (document 16).

PariDemo rappelle que les paris peuvent être addictifs : les dispositifs de limitation, d'alerte et
d'auto-exclusion sont décrits aux documents 06 et 07. Aucun pari n'est accepté d'un client
auto-exclu ou dont le compte est suspendu.
