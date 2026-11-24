"""Import des relevés UBS (lot F1) : camt.053 (ISO 20022) et export CSV de l'e-banking UBS.

Ce paquet s'appelle « importation » et non « import » : import est un mot réservé de Python, un paquet app.fin_annee.import ne pourrait pas être importé.
Les modules modele, camt053, montants, normalisation, dedup, csv_profil, profils, integrite sont des COPIES d'Akin Finances (en-tête de chaque fichier ; liste
dans docs/FIN-ANNEE-F1.md). lecture.py (détection du format, contrôles du compte), service.py (base fin-annee.db) et iban.py sont écrits pour Time Billing.
Aucun réseau, aucun fichier d'origine conservé, aucun libellé ni montant ni IBAN dans les journaux ni dans les messages d'erreur (codes seulement).
"""
