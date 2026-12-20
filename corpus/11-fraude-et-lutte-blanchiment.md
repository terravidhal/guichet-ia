---
doc_id: 11-fraude-et-lutte-blanchiment
title: "Fraude, comptes tiers et lutte contre le blanchiment"
version: "3.2"
effective_date: "2026-07-01"
owner: "Cellule Conformité et Lutte contre la Fraude (CCLF)"
classification: "interne — diffusion restreinte"
tags: ["fraude", "conformite", "blanchiment", "gel", "compte-tiers", "kyc"]
---

# Fraude, comptes tiers et lutte contre le blanchiment

## 1. Organisation et principes

La **Cellule Conformité et Lutte contre la Fraude (CCLF)** comprend des analystes conformité et un
responsable conformité. Elle est seule habilitée à :

- valider ou refuser une vérification d'identité (niveau 1 et niveau 2) ;
- prononcer ou lever un gel de compte ou d'opération ;
- clore un dossier de fraude ou un compte pour motif de fraude ;
- décider d'un examen renforcé et d'un signalement de soupçon.

Les conseillers, les responsables d'agence et les agents IA du Guichet IA peuvent **signaler**,
**documenter** et **proposer** une mesure, mais ne peuvent ni la décider ni la lever. Un agent IA
ne reçoit jamais de motif confidentiel de signalement dans ses réponses au client.

Les obligations décrites ci-dessous (signalement à l'ARJH, au service de renseignement financier
compétent, gel, conservation) s'inscrivent dans l'univers fictif de PariDemo et ne constituent pas
un exposé du droit applicable à un opérateur réel.

## 2. Signaux d'alerte

Une alerte est déclenchée notamment en présence de l'un ou plusieurs des éléments suivants :

- **Compte tiers** : demande de paiement vers un IBAN ou une carte au nom d'une autre personne ;
  dépôt effectué par un tiers ; utilisation du compte par une autre personne que le titulaire.
- **Incohérence d'identité** : nom du titulaire différent de la carte ou de l'IBAN, document
  falsifié ou retouché, selfie ne correspondant pas à la pièce, âge incohérent, tentative
  d'inscription d'un mineur.
- **Multiplicité** : plusieurs comptes partageant la même pièce d'identité, le même IBAN, la même
  carte, le même numéro de téléphone, la même adresse IP ou le même appareil.
- **Comportement de blanchiment** : dépôts importants suivis de retraits rapides sans mise
  significative (« jeu nul »), fractionnement des dépôts sous les seuils, utilisation de moyens de
  paiement multiples au nom de tiers, demandes répétées de changement d'IBAN.
- **Abus de dispositifs** : tentative de contournement d'une auto-exclusion ou d'un plafond,
  utilisation d'un compte tiers pour continuer à parier, comptes multiples pour capter des
  avantages.
- **Anomalies de paiement** : paiements multiples sur une même carte refusée, justice ou
  contestation bancaire suspecte, chèque sans provision.
- **Atteinte à l'intégrité** : information privilégiée sur un événement, organisation de paris pour
  compte d'autrui, collusion avec un participant.
- **Sécurité** : suspicion de compte compromis, connexion inhabituelle, tentative d'accès aux
  documents d'identité d'un autre client, ingénierie sociale auprès d'un conseiller.

Un dépôt en espèces supérieur à **250 000 FCFA** en agence est déjà plafonné et contrôlé avec pièce
d'identité (document 08). Les opérations en espèces au-delà de ce plafond sont refusées.

## 3. Mesures conservatoires

| Mesure | Qui décide | Durée | Effet |
|---|---|---|---|
| Gel préventif d'une opération | Analyste conformité (ou responsable d'agence en urgence, à confirmer sous 2 h par la CCLF) | 24 heures | L'opération est suspendue ; le compte reste consultable |
| Prolongation du gel | Analyste conformité | Jusqu'à 72 heures au total | Paiements et paris concernés suspendus |
| Suspension du compte | Responsable conformité | Jusqu'à 30 jours, renouvelable une fois avec motif | Aucun dépôt, aucun pari, aucun retrait ; gains déjà acquis sur paris antérieurs non concernés |
| Blocage d'un compte mineur | Tout collaborateur (immédiat) + CCLF | Définitif | Clôture sous 24 h, remboursement des dépôts sans gain |
| Clôture pour fraude confirmée | Responsable conformité | Définitive | Compte fermé ; gains issus d'opérations frauduleuses non versés |

Toute mesure est notifiée au client par écrit avec sa référence, dans les meilleurs délais, **sauf**
lorsque la loi ou l'enquête interdit d'informer le client (voir section 6). Le client peut déposer
une réclamation (document 04) ; le gel et la suspension restent en vigueur pendant l'instruction.

## 4. Comptes tiers et IBAN

- Un IBAN de retrait doit être au nom du titulaire du compte (document 05). Toute demande de
  versement vers un IBAN tiers est refusée, y compris si elle est présentée comme un « mandat
  familial » ou une « procuration verbale ».
- Un mandat écrit régulier ne permet pas de contourner l'exigence de titulaire : le versement ne
  peut être fait que sur un compte au nom du titulaire ; un mandataire habilité peut uniquement
  agir sur les démarches administratives, pas détourner les fonds vers son propre compte.
- Le changement d'IBAN se fait exclusivement par le client dans son espace sécurisé, avec 2FA et
  justificatif, suivi d'un délai de sécurité de 24 heures (document 15).
- Tout conseiller ou agent qui reçoit une demande de changement d'IBAN par téléphone, courriel ou
  chat la refuse et crée une alerte conformité. Aucun conseiller ni agent IA ne peut modifier un
  IBAN.
- Une carte bancaire utilisée pour un dépôt doit être au nom du titulaire. Un dépôt par une carte
  tierce est refusé et peut déclencher un examen renforcé.

## 5. Examen renforcé et origine des fonds

Un examen renforcé (niveau 2, document 05) est déclenché :

- au-delà de 1 250 000 FCFA de dépôts sur un mois calendaire ;
- pour toute demande de retrait supérieure à 2 500 000 FCFA sur 30 jours glissants ;
- pour toute demande de mise quotidienne supérieure à 7 500 000 FCFA ;
- sur décision de la CCLF (client à risque, pays ou structure complexe, personne politiquement
  exposée, incohérence entre revenus et flux).

Le client fournit un justificatif de domicile de moins de 3 mois et une pièce d'origine des fonds
(bulletin de salaire, avis d'imposition, acte de vente, relevé d'épargne, attestation de don ou de
succession). La CCLF vérifie la cohérence entre l'origine déclarée et les montants déposés ou
misés. Un dossier incomplet pendant **15 jours** après demande bloque les opérations concernées et
peut conduire à une suspension.

## 6. Signalement de soupçon et confidentialité

- Lorsqu'une opération paraît suspecte, la CCLF peut établir un signalement interne puis, si les
  conditions sont réunies, un **signalement de soupçon** au service de renseignement financier
  compétent et à l'ARJH (univers fictif).
- Il est **interdit d'informer le client** de l'existence d'un signalement de soupçon ou de
  l'identité du déclarant. Les demandes du client sont traitées par des réponses neutres indiquant
  seulement qu'une vérification est en cours.
- Aucune donnée de signalement n'apparaît dans les traces accessibles aux agents de support, aux
  agences ou aux auditeurs non habilités. Les motifs détaillés ne sont visibles que par la CCLF.
- Le signalement de bonne foi ne peut donner lieu à aucune sanction interne à l'encontre du
  collaborateur.

## 7. Lutte contre le blanchiment au quotidien

- **Connaissance de la relation** : identité vérifiée avant toute relation durable ; niveau 2
  lorsque les seuils sont franchis ; mise à jour des informations à la demande de la CCLF.
- **Surveillance des flux** : contrôle des dépôts fractionnés, des retraits sans activité de jeu,
  des montants inhabituels par rapport au profil et des changements d'IBAN répétés.
- **Espèces** : dépôt plafonné à 250 000 FCFA/jour/client en agence, avec pièce d'identité ; paiement de
  gains plafonné à 500 000 FCFA nets en espèces ; aucun encaissement pour compte tiers.
- **Conservation** : les pièces d'identité, justificatifs et dossiers de conformité sont conservés
  **5 ans après la clôture de la relation** (document 14).
- **Formation et séparation des tâches** : les analystes conformité ne peuvent pas valider une
  opération qu'ils ont eux-mêmes proposée ; les accès aux pièces d'identité sont limités et
  journalisés.

## 8. Fraude interne et sécurité

- Tout collaborateur qui constate un vol de caisse, un détournement, une fausse validation KYC, un
  usage détourné de ses accès ou une collusion doit alerter immédiatement son responsable et la
  CCLF.
- Un collaborateur soupçonné est suspendu de ses accès applicatifs le temps de l'instruction, sans
  préjudice de la présomption d'innocence.
- Les accès sont nominatifs, revus tous les six mois, et toute action sensible est tracée avec
  l'identité de l'employé et l'approbation associée.
- Un incident de sécurité (fuite de données, compte compromis, accès non autorisé) est qualifié
  sous **24 heures** et notifié à l'autorité de protection des données compétente sous **72 heures**
  si des données personnelles sont concernées (document 14).

## 9. Exemple de traitement

Un client niveau 1 demande par courriel le versement de son solde de 1 450 000 FCFA sur l'IBAN de son
frère. Le conseiller refuse la demande (l'IBAN doit être au nom du titulaire) et crée une alerte.
Si le compte avait déjà fait l'objet de dépôts importants suivis d'une demande de retrait sans jeu,
la CCLF peut poser un gel préventif de 24 heures, prolongé à 72 heures après examen, puis décider
d'une suspension de 30 jours ou d'une clôture si la fraude est confirmée. En aucun cas le
conseiller ou l'agent IA ne valide le changement d'IBAN ou ne promet la levée du gel.
