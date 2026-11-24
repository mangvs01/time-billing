"""Jeux de test FICTIFS du lot F3 (plan comptable et catégorisation) : un relevé camt.053 inventé dont chaque mouvement illustre UNE règle ou UN cas qui exige l'humain.
Aucune donnée réelle (société, noms, montants, références inventés)."""
from tests import fixtures_fin_annee as fx

OUVERTURE = 5000000


def ecritures():
    E = fx.ecriture
    return [
        E("2026-10-01", -180000, libelle="Loyer bureau fictif octobre", nom="Régie Imaginaire SA", ref_banque="F3-01"),             # 1 : loyer -> 6000 (sûr)
        E("2026-10-03", -8900, libelle="Abonnement mobile fictif", nom="Swisscom (Suisse) SA", ref_banque="F3-02"),                  # 2 : télécom -> 6510 (sûr)
        E("2026-10-05", -2500, libelle="Prix du compte Business-Paket fictif", ref_banque="F3-03"),                                  # 3 : frais bancaires -> 6940 (sûr)
        E("2026-10-06", -450000, libelle="Salaire octobre fictif", nom="Personne Fictive", ref_banque="F3-04"),                      # 4 : salaire -> proposé 5000, à confirmer
        E("2026-10-07", -120000, libelle="Acompte impôt 2026 fictif", nom="Administration fiscale cantonale", ref_banque="F3-05"),   # 5 : impôt -> proposé 2208, à confirmer
        E("2026-10-08", -50000, libelle="Virement fictif", nom="Propriétaire Fictif", ref_banque="F3-06"),                           # 6 : aucune règle (apprentissage)
        E("2026-10-09", -50000, libelle="Virement fictif bis", nom="Propriétaire Fictif", ref_banque="F3-07"),                       # 7 : idem, même contrepartie
        E("2026-10-12", -350000, libelle="Licence Microsoft annuelle fictive", nom="Microsoft Irlande Fictive", ref_banque="F3-08"), # 8 : informatique 6570, mais gros montant -> à valider
        E("2026-10-15", 150000, libelle="Facture 2026-31", nom="Dupont Imaginaire SA", ref_banque="F3-09"),                           # 9 : relié à la facture 2026-31 (F2) -> 1100
        E("2026-10-20", -33300, libelle="Papeterie fictive", nom="Papeterie du Lac Fictive", ref_banque="F3-10"),                     # 10 : aucune règle
        E("2026-10-22", -15000, libelle="Assurance choses locaux fictive", nom="La Mobilière Fictive", ref_banque="F3-11"),           # 11 : assurances -> 6300 (sûr)
        E("2026-10-25", -9000, libelle="Cotisation fictive", nom="Caisse cantonale genevoise de compensation", ref_banque="F3-12"),   # 12 : AVS -> 5700 (sûr)
        E("2026-10-26", -9900, libelle="Versement 3e pilier A fictif", ref_banque="F3-13"),                                          # 13 : privé -> proposé 2850, à confirmer
        E("2026-10-27", 1000, libelle="Intérêts créanciers fictifs", ref_banque="F3-14"),                                            # 14 : produits financiers 6950 (sûr)
    ]


def camt_f3():
    return fx.camt(fx.stmt(ecritures(), OUVERTURE, "2026-10-01", "2026-10-31"))


CSV_FIDUCIAIRE = ("Numéro;Libellé;PME\n1020;Banque UBS CHF;1020\n1100;Clients;1100\n3400;Honoraires;\n6000;Loyer et charges locatives;6000\n6510;Téléphone et internet;6510\n"
                  "6999;Compte spécial fiduciaire;\n").encode("utf-8")
