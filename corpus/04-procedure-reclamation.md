---
doc_id: 04-procedure-reclamation
title: "Procédure de réclamation et médiation"
version: "3.2"
effective_date: "2026-07-01"
owner: "Direction de la relation client"
classification: "interne"
tags: ["reclamation", "litige", "mediateur", "delais", "procedure"]
---

# Procédure de réclamation et médiation

## 1. Qui peut réclamer

Une réclamation peut être déposée par :

- le **titulaire du compte client** lui-même ;
- une personne disposant d'un **mandat écrit** signé du titulaire, accompagné d'une copie de la
  pièce d'identité du mandant et de celle du mandataire ;
- un représentant légal pour un client placé sous tutelle, sur justification.

Une réclamation déposée par un tiers sans mandat est enregistrée mais ne peut pas être instruite ;
le service client informe le demandeur de la nécessité du mandat.

## 2. Délais pour réclamer

| Objet de la réclamation | Point de départ | Délai maximum |
|---|---|---|
| Pari contesté (résultat, cote, non-partant, remboursement) | Date de l'événement ou de la course | 30 jours calendaires |
| Paiement, retrait, dépôt, gain (délai, montant, absence) | Date de l'opération ou de la demande | 30 jours calendaires |
| Fonctionnement du compte (KYC, accès, clôture, IBAN) | Date de la décision ou de l'incident | 30 jours calendaires |
| Auto-exclusion ou limite contestée | Date de la mesure | 30 jours calendaires |
| Soupçon de fraude ou compte suspendu | Date de la mesure | 30 jours calendaires |

Passé ce délai, la réclamation peut être déclarée irrecevable, sauf lorsque le client démontre
qu'il n'a pu agir dans le délai pour un motif légitime (hospitalisation, éloignement, incident
technique) ou lorsque la réglementation impose un traitement particulier.

Les réclamations relatives à l'identité d'un mineur, à un compte compromis ou à une fraude en cours
sont traitées **immédiatement** en priorité 1, sans attendre le délai de recevabilité.

## 3. Canaux de dépôt

Un dossier est identifié par une référence `R-AAAA-NNNNNN`. Il peut être déposé :

- dans l'espace client en ligne, rubrique « Mes réclamations » (canal recommandé) ;
- par e-mail à `reclamations@paridemo.example` ;
- dans n'importe quelle agence du réseau, sur le registre des réclamations (un accusé de dépôt
  est remis) ;
- par courrier à PariDemo — Service Réclamations — BP 90000 — quartier administratif (adresse fictive de
  démonstration).

Le dossier doit préciser : nom du titulaire, identifiant client `C-NNNNNN` si connu, référence du
ticket `B-AAAA-NNNNNN` ou de l'opération `P-AAAA-NNNNNN`, description précise des faits, date de
l'incident et résultat attendu. Les pièces utiles (ticket original, reçu, capture d'écran,
justificatif bancaire) sont jointes dès que possible.

## 4. Accusé de réception et instruction

- **Accusé de réception** : envoyé au plus tard **48 heures ouvrées** après le dépôt, avec la
  référence `R-AAAA-NNNNNN` et le nom de l'instruction.
- **Réponse motivée** : envoyée dans un délai de **15 jours calendaires** à compter du dépôt.
- **Prolongation** : pour les dossiers complexes (multiples opérations, vérification bancaire,
  enquête fraude), le délai peut être porté à **30 jours calendaires au maximum**. Le client est
  informé de la prolongation **avant le 15e jour**, avec le motif.
- **Demande de pièces** : si un document manque, le service client demande la pièce dans les
  meilleurs délais et accorde un délai de **15 jours calendaires** pour la fournir. Le délai de
  réponse est suspendu pendant cet échange, puis reprend pour la durée restante.
- **Réponse** : elle est écrite, motivée, et indique la suite donnée : acceptation, rejet,
  proposition commerciale ou demande d'information complémentaire. Toute acceptation donne lieu à
  un remboursement ou à une régularisation sous **5 jours ouvrés**.

## 5. Suites données

| Issue | Effet | Délai |
|---|---|---|
| Réclamation acceptée | Remboursement, correction du compte, levée de la mesure ou geste documenté | Régularisation sous 5 jours ouvrés |
| Réclamation partiellement acceptée | Exécution de la partie acceptée + explication de la partie rejetée | Régularisation sous 5 jours ouvrés |
| Réclamation rejetée | Réponse motivée avec rappel des voies de recours | 15 jours calendaires (30 max si prolongation) |
| Irrecevable | Motif précis (délai, mandat manquant, hors périmètre) | 15 jours calendaires |

## 6. Médiation

En cas de désaccord persistant après la réponse finale, ou si aucune réponse n'a été reçue dans le
délai de 15 jours calendaires, le client peut saisir gratuitement le **Médiateur des Jeux de
PariDemo** (instance de médiation indépendante et fictive) :

- saisine dans un délai de **30 jours calendaires** après la réponse finale, ou directement après le
  15e jour en l'absence de réponse ;
- saisine par écrit à `mediateur@paridemo.example` ou par courrier, avec la référence du dossier
  `R-AAAA-NNNNNN` et la réponse de PariDemo ;
- le médiateur rend un avis motivé dans un délai de **30 jours calendaires**, porté à **45 jours**
  pour les dossiers complexes ;
- l'avis est une proposition : si le client l'accepte par écrit dans les **15 jours**, PariDemo
  s'engage à l'exécuter sous 15 jours ouvrés ; s'il le refuse, le litige peut être porté devant la
  juridiction compétente.

La saisine du médiateur suspend les délais de prescription et n'interrompt pas le fonctionnement
normal du compte, sauf mesure conservatoire de fraude.

## 7. Traitement interne et usage de l'assistant Guichet IA

Le service client et les agences peuvent utiliser l'assistant interne **Guichet IA** pour préparer
l'instruction d'une réclamation. Les règles suivantes s'appliquent :

- un dossier `R-AAAA-NNNNNN` est créé dès le dépôt, avec la date d'échéance calculée à 15 jours
  calendaires (ou 30 jours en cas de prolongation notifiée) ;
- l'assistant peut rédiger un brouillon de réponse sourcé et proposer les opérations de
  remboursement ou de correction ; **une réponse défavorable ou toute opération financière doit être
  validée par un humain** avant envoi ou exécution, selon la procédure du document 17 et le plan de
  garde-fous ;
- une réclamation portant sur une fraude, un mineur, une auto-exclusion ou un compte compromis est
  routée en priorité 1 vers le service compétent ;
- toutes les réponses, décisions et pièces sont conservées dans le dossier et tracées.

## 8. Exemples de délais

- Réclamation déposée le lundi 7 décembre : accusé de réception au plus tard le mercredi
  9 décembre (48 heures ouvrées) ; réponse au plus tard le mardi 22 décembre (15 jours calendaires).
- Réclamation complexe du 7 décembre : le client est informé au plus tard le mardi 22 décembre que
  la réponse est reportée au plus tard le mercredi 6 janvier (30 jours calendaires).
- Réponse finale reçue le 22 décembre : le client a jusqu'au 21 janvier pour saisir le médiateur
  (30 jours calendaires).
