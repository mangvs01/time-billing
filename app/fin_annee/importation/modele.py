# COPIE (BFA-F1, 18/11/2026) de /root/akin-etape1-finances/infra/vault-mac/finances-ingest/akin_finances/modele.py — dépôt Akin Finances au commit 1cae42d, sha256 de l'original fb29f8dcc2566a31…
# Copie, pas dépendance : adaptations éventuelles listées dans docs/FIN-ANNEE-F1.md (section « Origine des copies »).
"""Schéma commun. Montants en centimes entiers (signe = sens : crédit > 0, débit < 0), dates au format ISO."""
from dataclasses import dataclass, field, asdict
from typing import Optional


class ErreurFormat(ValueError):
    """Fichier illisible ou non conforme. Le message ne contient jamais de libellé, montant ni IBAN (règle de journalisation)."""


@dataclass(frozen=True)
class Transaction:
    compte: str
    date: str                       # date comptable, AAAA-MM-JJ
    valeur: str                     # date de valeur (= date comptable si absente)
    montant_centimes: int
    devise: str
    libelle: str                    # libellé nettoyé (préfixes de mode et référence retirés)
    libelle_brut: str
    contrepartie: Optional[str] = None
    reference: Optional[str] = None       # référence de paiement (QRR 27 chiffres ou SCOR)
    type_reference: Optional[str] = None  # "QRR" | "SCOR" | None
    ref_banque: Optional[str] = None      # référence propre à la banque (AcctSvcrRef), non utilisée pour la déduplication
    mode: Optional[str] = None            # carte | lsv | ordre_permanent | qr | twint | None
    solde_apres: Optional[int] = None     # solde courant publié par la banque (CSV avec colonne Solde)
    source: str = ""                      # SHA-256 du fichier d'origine
    position: int = 0                     # numéro d'ordre dans le fichier, à partir de 1
    cle_dedup: str = ""                   # (compte, date, montant, libellé nettoyé, référence)
    rang_jour: int = 1                    # rang d'occurrence de la clé (deux cafés identiques : 1 puis 2)
    cle_externe: Optional[str] = None     # identifiant propre à la banque, fiable (OFX FITID) : même compte + même identifiant = même opération
    # ADAPTATION BILL-RC54 : cellules de description SÉPARÉES (Description1, 2, 3 d'un export UBS) pour isoler le tiers ; jamais dans la clé de déduplication
    descriptions: tuple = ()
    # ADAPTATION BILL-RC54 : lignes de détail d'un ordre groupé qui suivent la ligne totale : ((sous-montant en centimes, (Description1, 2, 3)), …)
    details: tuple = ()

    @property
    def identifiant(self) -> str:
        return "%s#%d" % (self.cle_dedup, self.rang_jour)


@dataclass
class Releve:
    compte: str
    format: str                           # "csv" | "camt053"
    sha256: str
    devise: str
    transactions: list
    solde_ouverture: Optional[int] = None
    solde_cloture: Optional[int] = None
    origine_soldes: Optional[str] = None  # "fichier" | "declare" | None
    periode_debut: Optional[str] = None   # période publiée par le fichier (camt) ou observée (CSV)
    periode_fin: Optional[str] = None
    periode_declaree: bool = False        # vrai si la période vient du fichier (les dates doivent alors y rester)
    version: Optional[str] = None
    ignorees: int = 0                     # écritures non comptabilisées (statut ≠ BOOK)
    anomalies: list = field(default_factory=list)   # codes détectés à la lecture, rejetés par le contrôle d'intégrité
    compte_relie: bool = True             # faux : le compte du fichier n'a pas été relié à un identifiant interne (camt.053 en mode opaque)


@dataclass
class Controle:
    statut: str                           # "ok" | "rejete" | "non_verifiable"
    motifs: list = field(default_factory=list)      # codes, sans donnée du relevé
    ecart_centimes: Optional[int] = None

    def en_dict(self):
        return asdict(self)
