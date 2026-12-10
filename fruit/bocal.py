"""Chiffrement optionnel (« mise en bocal »).

Mot de passe -> clé avec scrypt (bibliothèque standard), puis chiffrement
authentifié ChaCha20-Poly1305 (dépendance optionnelle : `cryptography`).
"""

from __future__ import annotations

import hashlib
import os
import unicodedata

from .errors import BocalIndisponible, BocalVerrouille, ErreurFruit, FruitPourri

SEL_LEN = 16
NONCE_LEN = 12
TAG_LEN = 16
SCRYPT_N = 1 << 15
SCRYPT_R = 8
SCRYPT_P = 1
CLE_LEN = 32


def disponible() -> bool:
    """Vrai si le chiffrement est utilisable (dépendance `cryptography` installée)."""
    try:
        from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305  # noqa: F401
    except ImportError:
        return False
    return hasattr(hashlib, "scrypt")


def _chacha():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
    except ImportError:
        raise BocalIndisponible(
            "Le mot de passe nécessite la dépendance optionnelle : "
            "pip install 'fruit-format[bocal]'"
        ) from None
    return ChaCha20Poly1305


def _cle(mot_de_passe: str, sel: bytes) -> bytes:
    secret = unicodedata.normalize("NFKC", mot_de_passe).encode("utf-8")
    return hashlib.scrypt(
        secret,
        salt=sel,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=CLE_LEN,
        maxmem=128 * 1024 * 1024,
    )


def mettre_en_bocal_octets(donnees: bytes, mot_de_passe: str, associe: bytes) -> bytes:
    """Chiffre `donnees`. `associe` (l'en-tête) est authentifié mais pas chiffré."""
    if not isinstance(mot_de_passe, str) or mot_de_passe == "":
        raise ErreurFruit("Le mot de passe doit être une chaîne non vide.")
    chacha = _chacha()
    sel = os.urandom(SEL_LEN)
    nonce = os.urandom(NONCE_LEN)
    chiffre = chacha(_cle(mot_de_passe, sel)).encrypt(nonce, donnees, associe)
    return sel + nonce + chiffre


def ouvrir_bocal_octets(charge: bytes, mot_de_passe: str, associe: bytes) -> bytes:
    """Déchiffre une charge produite par `mettre_en_bocal_octets`."""
    if len(charge) < SEL_LEN + NONCE_LEN + TAG_LEN:
        raise FruitPourri("Bocal trop court : le contenu chiffré est tronqué.")
    chacha = _chacha()
    from cryptography.exceptions import InvalidTag

    sel = charge[:SEL_LEN]
    nonce = charge[SEL_LEN : SEL_LEN + NONCE_LEN]
    chiffre = charge[SEL_LEN + NONCE_LEN :]
    try:
        return chacha(_cle(mot_de_passe, sel)).decrypt(nonce, chiffre, associe)
    except InvalidTag:
        raise BocalVerrouille("Mot de passe incorrect (ou bocal falsifié).") from None
