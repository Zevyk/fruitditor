"""Exceptions de la bibliothèque .fruit (vocabulaire du verger)."""

__all__ = [
    "ErreurFruit",
    "PasUnFruit",
    "VarieteInconnue",
    "FruitPourri",
    "FruitInconnu",
    "FruitPerime",
    "BocalVerrouille",
    "BocalIndisponible",
    # alias anglais
    "FruitError",
    "NotAFruitFile",
    "UnsupportedVersion",
    "CorruptedFile",
    "InvalidFruit",
    "ExpiredFruit",
    "LockedJar",
    "JarUnavailable",
]


class ErreurFruit(ValueError):
    """Erreur de base de la bibliothèque."""


class PasUnFruit(ErreurFruit):
    """La signature .fruit est absente : ce n'est pas un fichier .fruit."""


class VarieteInconnue(ErreurFruit):
    """Version du format ou drapeaux non gérés par cette bibliothèque."""


class FruitPourri(ErreurFruit):
    """Fichier tronqué, modifié ou abîmé (somme de contrôle fausse, contenu illisible)."""


class FruitInconnu(ErreurFruit):
    """Le fichier contient un caractère qui n'est pas dans l'alphabet des fruits."""


class FruitPerime(ErreurFruit):
    """La date de péremption est dépassée."""

    def __init__(self, message, peremption=None):
        super().__init__(message)
        self.peremption = peremption


class BocalVerrouille(ErreurFruit):
    """Mot de passe manquant ou incorrect (ou bocal falsifié)."""


class BocalIndisponible(ErreurFruit):
    """Le chiffrement nécessite la dépendance optionnelle `cryptography`."""


FruitError = ErreurFruit
NotAFruitFile = PasUnFruit
UnsupportedVersion = VarieteInconnue
CorruptedFile = FruitPourri
InvalidFruit = FruitInconnu
ExpiredFruit = FruitPerime
LockedJar = BocalVerrouille
JarUnavailable = BocalIndisponible
