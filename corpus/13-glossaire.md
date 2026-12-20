---
doc_id: 13-glossaire
title: "Glossaire opérationnel PariDemo"
version: "3.2"
effective_date: "2026-07-01"
owner: "Direction de la relation client"
classification: "interne"
tags: ["glossaire", "definitions", "vocabulaire", "assistant"]
---

# Glossaire opérationnel PariDemo

## 1. Objet

Ce glossaire fixe le sens des termes utilisés dans les documents internes, dans les dossiers
clients et dans les réponses de l'assistant **Guichet IA**. Lorsqu'une réponse s'appuie sur un
terme du glossaire, elle cite le document de référence applicable (par exemple le document 03
pour la retenue). Les définitions ne remplacent pas les règles détaillées des documents cités.

## 2. Termes généraux et acteurs

| Terme | Définition |
|---|---|
| **PariDemo** | Opérateur **fictif** de paris hippiques et sportifs, qui exploite le site `paridemo.example` et 42 agences en Afrique centrale. Toute ressemblance avec un opérateur réel serait fortuite. |
| **Guichet IA** | Assistant interne des conseillers et des agences. Il classe les demandes, répond avec des sources, lit les données métier via des outils autorisés et propose les actions sensibles à validation humaine. |
| **Conseiller** | Collaborateur du service client (`agent_support`) ou d'une agence (`agent_agence`) qui dépose une demande dans le Guichet IA et accompagne le client. |
| **Responsable d'agence** | Collaborateur qui encadre une agence, contrôle la caisse et peut approuver certains remboursements dans la limite de ses droits (document 17). |
| **Superviseur support** | Responsable hiérarchique du service client, habilité à approuver les remboursements et à consulter l'audit filtré. |
| **CCLF** | Cellule Conformité et Lutte contre la Fraude. Seule habilitée à valider ou refuser un KYC, à prononcer ou lever un gel, et à clore un dossier de fraude (document 11). |
| **Auditeur** | Profil en lecture seule, sans capacité de dépôt ni d'approbation, qui consulte les traces et l'audit. |
| **Client** | Personne physique majeure titulaire d'un compte client unique, identifiée par un identifiant `C-NNNNNN`. |
| **Espace client** | Interface en ligne sécurisée du client, accessible sur `paridemo.example` ; seule voie pour modifier un IBAN. |
| **Espace Jeu Responsable** | Dispositif d'écoute et d'information de PariDemo, joignable 7 jours sur 7 de 08 h 00 à 23 h 00 (document 06). |

## 3. Identification et compte

| Terme | Définition |
|---|---|
| **KYC** | *Know Your Customer* : vérification de l'identité du client. Comporte trois niveaux : 0 « Découverte », 1 « Confirmé », 2 « Renforcé » (document 05). |
| **Niveau 0 — Découverte** | Compte non vérifié : dépôts cumulés plafonnés à 100 000 FCFA, retrait impossible, mise hippique ≤ 50 000 FCFA/ticket, mise sportive ≤ 150 000 FCFA/ticket. |
| **Niveau 1 — Confirmé** | Pièce d'identité et selfie validés par la CCLF : retraits possibles dans la limite de 1 000 000 FCFA/jour et 2 500 000 FCFA/30 jours glissants. |
| **Niveau 2 — Renforcé** | Niveau 1 complété par un justificatif de domicile de moins de 3 mois et une pièce d'origine des fonds ; obligatoire au-delà de 1 250 000 FCFA de dépôts sur un mois calendaire ou pour un retrait supérieur à 2 500 000 FCFA sur 30 jours glissants. |
| **IBAN vérifié** | Compte bancaire ouvert **au nom du titulaire du compte client**, saisi uniquement par le client dans son espace sécurisé avec 2FA et justificatif. Un délai de sécurité de 24 heures s'applique après validation d'un nouvel IBAN. |
| **IBAN tiers** | IBAN dont le titulaire n'est pas le client. Tout versement vers un IBAN tiers est refusé et peut déclencher une alerte conformité (documents 05 et 11). |
| **2FA** | Authentification à deux facteurs : mot de passe + code à usage unique. Obligatoire pour tout retrait supérieur à 500 000 FCFA et pour tout changement d'IBAN (documents 03 et 15). |
| **Auto-exclusion** | Mesure de blocage de tous les paris et dépôts, à la demande du client, pour 24 heures, 7 jours, 30 jours, 12 mois ou de façon définitive. Immédiate et irrévocable pendant sa durée (document 06). |
| **Limite personnelle** | Limite de dépôt, de mise, de perte ou de durée de session choisie par le client, toujours inférieure ou égale au plafond de son niveau KYC. Une baisse est immédiate ; une hausse prend effet après 48 heures et confirmation écrite (document 07). |

## 4. Paris et paiements

| Terme | Définition |
|---|---|
| **Ticket** | Preuve d'un pari, identifiée par une référence `B-AAAA-NNNNNN`. Le ticket papier original est exigible pour un paiement en agence. |
| **Opération** | Mouvement financier (dépôt, retrait, gain, remboursement) identifié par `P-AAAA-NNNNNN`. |
| **Demande** | Sollicitation déposée dans Guichet IA, identifiée par `T-AAAA-NNNN`. |
| **Réclamation** | Dossier de litige identifié par `R-AAAA-NNNNNN`, instruit selon le document 04. |
| **Agence** | Point de vente du réseau, identifié par `AG-ZONE-NN` (exemple `AG-ZC-01`). Le réseau compte 42 agences dans 8 régions (document 08). |
| **Incident d'agence** | Fiche `INC-AG-AAAA-NNNN` ouverte notamment pour un écart de caisse supérieur à 15 000 FCFA ou une panne de terminal (document 08). |
| **Pari hippique** | Pari mutuel sur une course de chevaux (Simple, Couplé, Trio, Multi 5 Désordre) ; le rapport définitif est publié au plus tard 15 minutes après l'arrivée officielle (document 01). |
| **Pari sportif** | Pari à cote fixe sur un événement sportif (1N2, double chance, total de buts, handicap, combiné). Le gain net maximal par ticket est plafonné à 25 000 000 FCFA (document 02). |
| **Rapport définitif** | Rapport officiel publié après l'arrivée homologuée d'une course hippique ; les cotes affichées avant la course sont indicatives. |
| **Gain brut** | Mise multipliée par le rapport définitif (hippique) ou par le produit des cotes des sélections gagnantes (sportif). |
| **Gain net** | Gain brut diminué de la mise. C'est sur cette base qu'est calculée la retenue. |
| **Retenue** | Prélèvement fictif de 10 % sur la fraction du gain net supérieure à 500 000 FCFA, appliqué **par ticket**. Exemple : gain net 750 000 FCFA → retenue 25 000 FCFA (document 03). |
| **Non-partant** | Cheval déclaré non-partant après l'enregistrement d'un pari : la mise correspondante est intégralement remboursée (document 10). |
| **Dead heat (égalité)** | Arrivée où plusieurs chevaux sont classés ex æquo : le rapport officiel est divisé par le nombre de chevaux ex æquo, sans rembourser la mise (document 01). |
| **Règle des 5 minutes** | Annulation possible d'un pari enregistré depuis moins de 5 minutes, avant la clôture des enregistrements, sur le même canal ; une seule annulation par pari (documents 01, 02 et 10). |
| **Remboursement automatique** | Remboursement déclenché par une règle déterministe (non-partant, course annulée, événement annulé) sans validation humaine, mais tracé et réconcilié (document 10). |
| **Remboursement exceptionnel** | Geste commercial, correction d'erreur technique ou double débit avéré : action sensible soumise à validation humaine et plafonnée à 50 000 FCFA de geste commercial par dossier et par client sur 12 mois (documents 10 et 17). |
| **Erreur manifeste de cote** | Cote inversée, inférieure à 1,01 ou s'écartant de plus de 20 % de la cote moyenne du marché : le pari est annulé et la mise remboursée sous 72 heures (document 02). |

## 5. Réclamations, conformité et contrôle interne

| Terme | Définition |
|---|---|
| **Médiateur des Jeux de PariDemo** | Instance de médiation indépendante et **fictive**, saisie gratuitement après une réponse finale ou après 15 jours sans réponse (document 04). |
| **ARJH** | Autorité de régulation des jeux hippiques **fictive** dans l'univers de démonstration ; toute obligation de signalement mentionnée est fictive (document 11). |
| **Gel préventif** | Suspension temporaire d'une opération par un analyste conformité, pour 24 heures, prolongeable jusqu'à 72 heures (document 11). |
| **Suspension de compte** | Mesure prononcée par le responsable conformité pour 30 jours maximum, renouvelable une fois avec motif ; aucun dépôt, pari ou retrait. |
| **Signalement de soupçon** | Transmission interne/externe par la CCLF en cas d'opération suspecte ; il est interdit d'en informer le client (document 11). |
| **Validation humaine (HITL)** | Principe des **4 yeux** : une action sensible proposée par l'assistant ou un conseiller n'est exécutée qu'après approbation par un autre employé habilité, différent du demandeur. L'approbation expire après 24 heures (document 17). |
| **Approbation vs exécution** | L'approbation autorise une action ; l'exécution est réalisée par le système une seule fois, avec une clé d'idempotence. Un même clic rejoué ne crée pas un second paiement. |
| **Idempotence** | Propriété d'une action dont la répétition avec la même clé produit le même résultat sans effet supplémentaire. Toute action d'outil porte une clé unique ; une clé réutilisée avec des arguments différents est rejetée. |
| **Journal d'audit** | Journal en ajout seul, chaîné par empreinte SHA-256, qui conserve acteur, action, sujet, résultat expurgé et horodatage pour chaque décision et chaque appel d'outil (documents 14 et 17). |
| **PII** | Données personnelles identifiantes (nom complet, e-mail, téléphone, IBAN complet, numéro de pièce d'identité, image). Elles sont minimisées et masquées dans les prompts, les journaux et les traces. |
| **Rédaction / expurgation** | Remplacement des données sensibles par une forme masquée (par exemple `IBAN ****7842` ou `C-000101` pseudonymisé dans les logs) avant écriture dans un journal ou une trace. |
| **Agent IA** | Composant logiciel autonome mais encadré du Guichet IA (routage, documentation, compte, paiements, réclamations, remboursements, conformité, jeu responsable). Il ne dispose que d'outils typés autorisés par son profil et par le rôle de l'employé. |

## 6. Règles d'usage du glossaire

- Une réponse de Guichet IA qui emploie un terme défini ici doit citer le document source du
  chiffre ou de la règle concernée ; le glossaire seul ne suffit pas à justifier une décision.
- En cas de contradiction entre le glossaire et un règlement (documents 01, 02, 03 ou 05), le
  règlement prévaut et le glossaire doit être corrigé à sa prochaine version.
- Les termes « ARJH », « médiateur » et « signalement » relèvent de l'univers fictif de PariDemo et
  ne constituent pas un exposé du droit applicable à un opérateur réel.
