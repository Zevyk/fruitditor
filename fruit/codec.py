"""Encodeur / décodeur du format .fruit (version 1).

Bibliothèque sans interface graphique. Spécification : voir le README.
Toutes les options (mot de passe, date de péremption, étiquette, séchage)
sont facultatives et indépendantes les unes des autres.
"""

from __future__ import annotations

import enum
import json
import re
import struct
import zlib
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from . import bocal
from .errors import (
    BocalVerrouille,
    ErreurFruit,
    FruitInconnu,
    FruitPerime,
    FruitPourri,
    PasUnFruit,
    VarieteInconnue,
)

__all__ = [
    "ALPHABET",
    "MAGIC",
    "FORMAT_VERSION",
    "LARGEUR_LIGNE",
    "TAILLE_MAX",
    "Fraicheur",
    "Inspection",
    "presser",
    "presser_octets",
    "eplucher",
    "eplucher_octets",
    "mettre_en_bocal",
    "ouvrir_bocal",
    "secher",
    "rehydrater",
    "inspecter",
    "lire_etiquette",
    "lire_peremption",
    "verifier_fraicheur",
    "est_sain",
    "bocal_disponible",
    "cueillir",
    "cueillir_brut",
    "planter",
    # alias anglais
    "encode",
    "encode_bytes",
    "decode",
    "decode_bytes",
    "validate",
    "load",
    "save",
]

# 16 fruits = 16 quartets. Tous sont des points de code Unicode uniques,
# sans sélecteur de variation, pour éviter toute ambiguïté.
ALPHABET = "🍇🍈🍉🍊🍋🍌🍍🥭🍎🍏🍐🍑🍒🍓🫐🥝"
MAGIC = "🍓🍌🍒🥝"
FORMAT_VERSION = 1
SUPPORTED_VERSIONS = frozenset({1})
LARGEUR_LIGNE = 64  # fruits par ligne (0 = pas de retour à la ligne)
TAILLE_MAX = 1 << 30  # taille maximale du contenu une fois réhydraté (1 Gio)

DRAPEAU_SEC = 0x01
DRAPEAU_BOCAL = 0x02
DRAPEAU_PEREMPTION = 0x04
DRAPEAU_ETIQUETTE = 0x08
_DRAPEAUX_CONNUS = 0x0F

_HEX = "0123456789abcdef"
_ENCODE_TABLE = str.maketrans(_HEX, ALPHABET)
_DECODE_TABLE = str.maketrans(ALPHABET, _HEX)
_ALPHABET_SET = frozenset(ALPHABET)
_IGNORES = re.compile(r"[\s\ufeff\ufe0f]+")
_CRC_FRUITS = 8


class Fraicheur(enum.Enum):
    FRAIS = "frais"
    MUR = "mûr"
    PERIME = "périmé"


@dataclass(frozen=True)
class Inspection:
    """Ce que l'on peut lire d'un document sans mot de passe."""

    version: int
    sec: bool
    en_bocal: bool
    peremption: datetime | None
    etiquette: dict = field(default_factory=dict)


@dataclass(frozen=True)
class _Analyse:
    version: int
    drapeaux: int
    peremption_ts: int | None
    etiquette: dict
    entete: bytes
    charge: bytes


# ---------- fruits <-> octets ----------


def _octets_vers_fruits(donnees: bytes) -> str:
    return donnees.hex().translate(_ENCODE_TABLE)


def _fruits_vers_octets(fruits: str) -> bytes:
    inconnus = set(fruits) - _ALPHABET_SET
    if inconnus:
        c = min(inconnus)
        raise FruitInconnu(
            f"Caractère inconnu dans le fichier : {c!r} (U+{ord(c):04X}). "
            "Ce n'est pas un fruit reconnu."
        )
    if len(fruits) % 2:
        raise FruitPourri("Nombre impair de fruits : le fichier est tronqué ou abîmé.")
    return bytes.fromhex(fruits.translate(_DECODE_TABLE))


def _passer_a_la_ligne(fruits: str, largeur: int) -> str:
    if not largeur or largeur <= 0:
        return fruits + "\n"
    return "\n".join(fruits[i : i + largeur] for i in range(0, len(fruits), largeur)) + "\n"


# ---------- séchage (compression) ----------


def secher(donnees: bytes) -> bytes:
    """Compresse des octets (déshydratation)."""
    return zlib.compress(donnees, 9)


def rehydrater(donnees: bytes, taille_max: int = TAILLE_MAX) -> bytes:
    """Décompresse des octets, avec une limite de taille contre les bombes."""
    d = zlib.decompressobj()
    try:
        sortie = d.decompress(donnees, taille_max + 1)
    except zlib.error:
        raise FruitPourri("Contenu séché illisible.") from None
    if len(sortie) > taille_max or d.unconsumed_tail:
        raise FruitPourri("Contenu réhydraté trop volumineux.")
    if not d.eof:
        raise FruitPourri("Contenu séché tronqué.")
    if d.unused_data:
        raise FruitPourri("Données superflues après le contenu séché.")
    return sortie


# ---------- date de péremption ----------


def _horodatage(valeur) -> int:
    """datetime (naïf = heure locale), date (fin de journée locale) ou timedelta (à partir de maintenant)."""
    if isinstance(valeur, timedelta):
        return int((datetime.now(timezone.utc) + valeur).timestamp())
    if isinstance(valeur, datetime):
        return int(valeur.timestamp())
    if isinstance(valeur, date):
        return int(datetime.combine(valeur, time(23, 59, 59)).timestamp())
    raise ErreurFruit(
        "Date de péremption invalide : attendu datetime, date ou timedelta, "
        f"reçu {type(valeur).__name__}."
    )


def _depuis_horodatage(ts: int) -> datetime:
    try:
        return datetime.fromtimestamp(ts).astimezone()
    except (OverflowError, OSError, ValueError):
        raise FruitPourri("Date de péremption illisible.") from None


def _maintenant_ts(maintenant: datetime | None) -> int:
    return int((maintenant or datetime.now(timezone.utc)).timestamp())


# ---------- construction et analyse ----------


def presser_octets(
    donnees: bytes,
    *,
    mot_de_passe: str | None = None,
    peremption: datetime | date | timedelta | None = None,
    etiquette: dict | None = None,
    sec: bool = True,
    largeur_ligne: int = LARGEUR_LIGNE,
) -> str:
    """Encode des octets quelconques en document .fruit (toutes les options sont facultatives)."""
    drapeaux = 0
    supplement = b""
    charge = donnees

    if sec:
        charge = secher(charge)
        drapeaux |= DRAPEAU_SEC
    if peremption is not None:
        supplement += struct.pack(">q", _horodatage(peremption))
        drapeaux |= DRAPEAU_PEREMPTION
    if etiquette:
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in etiquette.items()):
            raise ErreurFruit("L'étiquette doit être un dictionnaire de chaînes.")
        brut = json.dumps(etiquette, ensure_ascii=False, sort_keys=True).encode("utf-8")
        if len(brut) > 0xFFFF:
            raise ErreurFruit("Étiquette trop grande (64 Kio maximum).")
        supplement += struct.pack(">H", len(brut)) + brut
        drapeaux |= DRAPEAU_ETIQUETTE
    if mot_de_passe is not None:
        drapeaux |= DRAPEAU_BOCAL

    entete = bytes([FORMAT_VERSION, drapeaux]) + supplement
    if mot_de_passe is not None:
        charge = bocal.mettre_en_bocal_octets(charge, mot_de_passe, entete)

    contenu = entete + charge
    somme = zlib.crc32(contenu).to_bytes(4, "big")
    fruits = MAGIC + _octets_vers_fruits(contenu) + _octets_vers_fruits(somme)
    return _passer_a_la_ligne(fruits, largeur_ligne)


def _analyser(document: str) -> _Analyse:
    fruits = _IGNORES.sub("", document)
    if not fruits.startswith(MAGIC):
        raise PasUnFruit("Signature absente : ce n'est pas un fichier .fruit.")
    reste = fruits[len(MAGIC) :]
    if len(reste) < 4 + _CRC_FRUITS:
        raise FruitPourri("Fichier trop court : il manque des fruits.")

    contenu = _fruits_vers_octets(reste[:-_CRC_FRUITS])
    attendu = int.from_bytes(_fruits_vers_octets(reste[-_CRC_FRUITS:]), "big")
    if zlib.crc32(contenu) != attendu:
        raise FruitPourri("Somme de contrôle incorrecte : le fichier a été modifié ou abîmé.")

    version, drapeaux = contenu[0], contenu[1]
    if version not in SUPPORTED_VERSIONS:
        raise VarieteInconnue(f"Version {version} du format non gérée.")
    if drapeaux & ~_DRAPEAUX_CONNUS:
        raise VarieteInconnue("Drapeaux inconnus : fichier produit par une version plus récente ?")

    pos = 2
    peremption_ts = None
    etiquette: dict = {}
    if drapeaux & DRAPEAU_PEREMPTION:
        if len(contenu) < pos + 8:
            raise FruitPourri("Date de péremption tronquée.")
        (peremption_ts,) = struct.unpack(">q", contenu[pos : pos + 8])
        pos += 8
    if drapeaux & DRAPEAU_ETIQUETTE:
        if len(contenu) < pos + 2:
            raise FruitPourri("Étiquette tronquée.")
        (taille,) = struct.unpack(">H", contenu[pos : pos + 2])
        brut = contenu[pos + 2 : pos + 2 + taille]
        if len(brut) != taille:
            raise FruitPourri("Étiquette tronquée.")
        try:
            etiquette = json.loads(brut.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise FruitPourri("Étiquette illisible.") from None
        if not isinstance(etiquette, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in etiquette.items()
        ):
            raise FruitPourri("Étiquette invalide.")
        pos += 2 + taille

    return _Analyse(version, drapeaux, peremption_ts, etiquette, contenu[:pos], contenu[pos:])


def eplucher_octets(
    document: str,
    mot_de_passe: str | None = None,
    *,
    accepter_perime: bool = False,
    maintenant: datetime | None = None,
) -> bytes:
    """Décode un document .fruit en octets."""
    a = _analyser(document)
    if a.peremption_ts is not None and not accepter_perime:
        if _maintenant_ts(maintenant) > a.peremption_ts:
            quand = _depuis_horodatage(a.peremption_ts)
            raise FruitPerime(
                f"Ce fruit est périmé depuis le {quand:%d/%m/%Y %H:%M}.", peremption=quand
            )
    charge = a.charge
    if a.drapeaux & DRAPEAU_BOCAL:
        if mot_de_passe is None:
            raise BocalVerrouille("Ce fichier est protégé par un mot de passe.")
        charge = bocal.ouvrir_bocal_octets(charge, mot_de_passe, a.entete)
    if a.drapeaux & DRAPEAU_SEC:
        charge = rehydrater(charge)
    return charge


def presser(texte: str, **options) -> str:
    """Encode du texte (tout caractère Unicode) en document .fruit.

    Options : mot_de_passe, peremption, etiquette, sec (True par défaut), largeur_ligne.
    """
    try:
        donnees = texte.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ErreurFruit(
            f"Caractère non encodable (U+{ord(texte[exc.start]):04X}, substitut isolé)."
        ) from None
    return presser_octets(donnees, **options)


def eplucher(document: str, mot_de_passe: str | None = None, **options) -> str:
    """Décode un document .fruit en texte.

    Options : accepter_perime, maintenant.
    """
    donnees = eplucher_octets(document, mot_de_passe, **options)
    try:
        return donnees.decode("utf-8")
    except UnicodeDecodeError:
        raise FruitPourri("Le contenu décodé n'est pas du texte UTF-8 valide.") from None


def mettre_en_bocal(texte: str, mot_de_passe: str, **options) -> str:
    """Raccourci : `presser` avec un mot de passe."""
    return presser(texte, mot_de_passe=mot_de_passe, **options)


def ouvrir_bocal(document: str, mot_de_passe: str, **options) -> str:
    """Raccourci : `eplucher` avec un mot de passe."""
    return eplucher(document, mot_de_passe, **options)


# ---------- lecture sans mot de passe ----------


def inspecter(document: str) -> Inspection:
    """Lit l'en-tête (version, options, péremption, étiquette) sans mot de passe."""
    a = _analyser(document)
    peremption = _depuis_horodatage(a.peremption_ts) if a.peremption_ts is not None else None
    return Inspection(
        version=a.version,
        sec=bool(a.drapeaux & DRAPEAU_SEC),
        en_bocal=bool(a.drapeaux & DRAPEAU_BOCAL),
        peremption=peremption,
        etiquette=dict(a.etiquette),
    )


def lire_etiquette(document: str) -> dict:
    """L'étiquette du document (dictionnaire vide s'il n'y en a pas)."""
    return inspecter(document).etiquette


def lire_peremption(document: str) -> datetime | None:
    """La date de péremption (fuseau local) ou None."""
    return inspecter(document).peremption


def verifier_fraicheur(
    document: str,
    *,
    maintenant: datetime | None = None,
    seuil_mur: timedelta = timedelta(days=7),
) -> Fraicheur:
    """FRAIS, MUR (péremption dans moins de `seuil_mur`) ou PERIME. Sans date : FRAIS."""
    ts = _analyser(document).peremption_ts
    if ts is None:
        return Fraicheur.FRAIS
    reste = ts - _maintenant_ts(maintenant)
    if reste < 0:
        return Fraicheur.PERIME
    if reste <= seuil_mur.total_seconds():
        return Fraicheur.MUR
    return Fraicheur.FRAIS


def est_sain(document: str) -> bool:
    """Vrai si le document est structurellement intact (signature, version, somme de contrôle)."""
    try:
        _analyser(document)
    except ErreurFruit:
        return False
    return True


def bocal_disponible() -> bool:
    """Vrai si le chiffrement par mot de passe est utilisable."""
    return bocal.disponible()


# ---------- fichiers ----------


def cueillir_brut(chemin: str | Path) -> str:
    """Lit un fichier et renvoie son contenu brut (la salade de fruits), sans le décoder."""
    try:
        with Path(chemin).open("r", encoding="utf-8-sig", newline="") as fh:
            return fh.read()
    except UnicodeDecodeError:
        raise PasUnFruit("Ce fichier n'est pas du texte : ce n'est pas un fichier .fruit.") from None


def cueillir(chemin: str | Path, mot_de_passe: str | None = None, **options) -> str:
    """Lit un fichier .fruit et renvoie le texte décodé."""
    return eplucher(cueillir_brut(chemin), mot_de_passe, **options)


def planter(chemin: str | Path, texte: str, **options) -> None:
    """Écrit un fichier .fruit (écriture atomique via un fichier temporaire)."""
    cible = Path(chemin)
    document = presser(texte, **options)
    tmp = cible.with_name(cible.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(document)
    tmp.replace(cible)


# ---------- alias anglais ----------

encode = presser
encode_bytes = presser_octets
decode = eplucher
decode_bytes = eplucher_octets
validate = est_sain
load = cueillir
save = planter
