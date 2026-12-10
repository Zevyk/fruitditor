"""Interface en ligne de commande : `fruit presser | eplucher | inspecter | verifier | editer`.

La CLI ne connaît rien du format : tout passe par la bibliothèque `fruit`.
Elle travaille sur des octets (comme gzip) : n'importe quel fichier peut être pressé.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import fruit

PROG = "fruit"
_RELATIF = re.compile(r"^\+(\d+)(h|j|sem)$")


class ErreurCli(Exception):
    """Erreur d'utilisation (message destiné à l'utilisateur)."""


# ---------- analyse des arguments ----------


def _peremption(texte: str):
    m = _RELATIF.match(texte)
    if m:
        n, unite = int(m.group(1)), m.group(2)
        if unite == "h":
            return timedelta(hours=n)
        return timedelta(days=n * (7 if unite == "sem" else 1))
    for analyseur in (date.fromisoformat, datetime.fromisoformat):
        try:
            return analyseur(texte)
        except ValueError:
            continue
    raise argparse.ArgumentTypeError(
        f"date invalide : {texte!r} (attendu AAAA-MM-JJ, AAAA-MM-JJTHH:MM, +30j, +12h ou +2sem)"
    )


def _etiquette(args) -> dict:
    etiquette = {}
    for element in args.etiquette or []:
        cle, separateur, valeur = element.partition("=")
        if not separateur or not cle:
            raise ErreurCli(f"--etiquette attend CLE=VALEUR, reçu {element!r}")
        etiquette[cle] = valeur
    if args.titre:
        etiquette["titre"] = args.titre
    if args.auteur:
        etiquette["auteur"] = args.auteur
    return etiquette


# ---------- entrées / sorties ----------


def _est_entree_standard(entree) -> bool:
    return entree is None or entree == "-"


def _lire_octets(entree) -> bytes:
    if _est_entree_standard(entree):
        return sys.stdin.buffer.read()
    return Path(entree).read_bytes()


def _lire_document(entree) -> str:
    if _est_entree_standard(entree):
        brut = sys.stdin.buffer.read()
        try:
            return brut.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise fruit.PasUnFruit(
                "L'entrée n'est pas du texte : ce n'est pas un fichier .fruit."
            ) from None
    return fruit.cueillir_brut(entree)


def _ecrire(donnees: bytes, sortie, ecraser: bool) -> None:
    if _est_entree_standard(sortie):
        sys.stdout.buffer.write(donnees)
        sys.stdout.buffer.flush()
        return
    cible = Path(sortie)
    if cible.exists() and not ecraser:
        raise ErreurCli(f"« {cible} » existe déjà (ajoute --ecraser pour le remplacer).")
    tmp = cible.with_name(cible.name + ".tmp")
    tmp.write_bytes(donnees)
    tmp.replace(cible)


def _mot_de_passe(args, *, confirmer: bool, invite: str) -> str:
    """Fichier, puis variable FRUIT_MOT_DE_PASSE, puis saisie masquée. Jamais en argument."""
    if args.mot_de_passe_fichier:
        texte = Path(args.mot_de_passe_fichier).read_text(encoding="utf-8")
        return texte.rstrip("\r\n")
    depuis_env = os.environ.get("FRUIT_MOT_DE_PASSE")
    if depuis_env:
        return depuis_env
    try:
        mot_de_passe = getpass.getpass(invite)
        if confirmer and getpass.getpass("Confirmer le mot de passe : ") != mot_de_passe:
            raise ErreurCli("Les deux mots de passe sont différents.")
    except EOFError:
        raise ErreurCli(
            "Impossible de lire le mot de passe (pas de terminal). "
            "Utilise --mot-de-passe-fichier ou FRUIT_MOT_DE_PASSE."
        ) from None
    return mot_de_passe


# ---------- commandes ----------


def cmd_presser(args) -> int:
    donnees = _lire_octets(args.entree)
    options = {"sec": not args.sans_sechage, "largeur_ligne": args.largeur}
    if args.peremption is not None:
        options["peremption"] = args.peremption
    etiquette = _etiquette(args)
    if etiquette:
        options["etiquette"] = etiquette
    if args.mot_de_passe or args.mot_de_passe_fichier:
        options["mot_de_passe"] = _mot_de_passe(args, confirmer=True, invite="Mot de passe : ")

    document = fruit.presser_octets(donnees, **options)

    sortie = args.sortie
    if sortie is None and not _est_entree_standard(args.entree):
        sortie = args.entree + ".fruit"
    _ecrire(document.encode("utf-8"), sortie, args.ecraser)
    if not _est_entree_standard(sortie) and not args.silencieux:
        print(f"Fruit pressé : {sortie}", file=sys.stderr)
    return 0


def cmd_eplucher(args) -> int:
    document = _lire_document(args.entree)
    info = fruit.inspecter(document)
    if not args.accepter_perime and fruit.verifier_fraicheur(document) is fruit.Fraicheur.PERIME:
        raise fruit.FruitPerime(
            f"Ce fruit est périmé depuis le {info.peremption:%d/%m/%Y %H:%M} "
            "(--accepter-perime pour l'ouvrir quand même).",
            peremption=info.peremption,
        )
    mot_de_passe = None
    if info.en_bocal:
        nom = "l'entrée" if _est_entree_standard(args.entree) else args.entree
        mot_de_passe = _mot_de_passe(args, confirmer=False, invite=f"Mot de passe de {nom} : ")
    donnees = fruit.eplucher_octets(document, mot_de_passe, accepter_perime=args.accepter_perime)
    _ecrire(donnees, args.sortie, args.ecraser)
    return 0


def _decrire(chemin: str) -> dict:
    document = fruit.cueillir_brut(chemin)
    info = fruit.inspecter(document)
    return {
        "fichier": str(chemin),
        "version": info.version,
        "sec": info.sec,
        "en_bocal": info.en_bocal,
        "peremption": info.peremption.isoformat(timespec="seconds") if info.peremption else None,
        "fraicheur": fruit.verifier_fraicheur(document).value,
        "etiquette": info.etiquette,
    }


def cmd_inspecter(args) -> int:
    echecs = 0
    resultats = []
    for chemin in args.fichiers:
        try:
            resultats.append(_decrire(chemin))
        except (fruit.ErreurFruit, OSError) as exc:
            echecs += 1
            resultats.append({"fichier": str(chemin), "erreur": str(exc)})

    if args.json:
        print(json.dumps(resultats, ensure_ascii=False, indent=2))
        return 1 if echecs else 0

    oui_non = {True: "oui", False: "non"}
    for i, r in enumerate(resultats):
        if i:
            print()
        print(r["fichier"])
        if "erreur" in r:
            print(f"  erreur      : {r['erreur']}")
            continue
        print(f"  version     : {r['version']}")
        print(f"  séché       : {oui_non[r['sec']]}")
        print(f"  bocal       : {oui_non[r['en_bocal']]}")
        if r["peremption"]:
            print(f"  péremption  : {r['peremption']} ({r['fraicheur']})")
        else:
            print("  péremption  : aucune")
        if r["etiquette"]:
            for cle, valeur in r["etiquette"].items():
                print(f"  étiquette   : {cle} = {valeur}")
        else:
            print("  étiquette   : aucune")
    return 1 if echecs else 0


def cmd_verifier(args) -> int:
    problemes = 0
    for chemin in args.fichiers:
        try:
            document = fruit.cueillir_brut(chemin)
            info = fruit.inspecter(document)
            fraicheur = fruit.verifier_fraicheur(document)
        except (fruit.ErreurFruit, OSError) as exc:
            print(f"POURRI  {chemin} : {exc}")
            problemes += 1
            continue
        if fraicheur is fruit.Fraicheur.PERIME:
            print(f"PERIME  {chemin} (depuis le {info.peremption:%d/%m/%Y})")
            problemes += 1
        else:
            print(f"SAIN    {chemin} ({fraicheur.value})")
    return 1 if problemes else 0


def cmd_editer(args) -> int:
    try:
        import tkinter

        from fruit_editor.app import FruitEditor
    except ImportError:
        raise ErreurCli(
            "L'éditeur graphique n'est pas disponible (Tkinter manquant ?). "
            "Sur Arch Linux : sudo pacman -S tk"
        ) from None
    try:
        FruitEditor(args.entree).mainloop()
    except tkinter.TclError as exc:
        raise ErreurCli(f"Impossible d'ouvrir la fenêtre : {exc}") from None
    return 0


# ---------- construction du parseur ----------


def _construire_parseur() -> argparse.ArgumentParser:
    parseur = argparse.ArgumentParser(
        prog=PROG,
        allow_abbrev=False,
        description="Presse, épluche et inspecte des fichiers .fruit.",
    )
    parseur.add_argument("--version", action="version", version=f"fruit {fruit.__version__}")
    sous = parseur.add_subparsers(dest="commande", required=True, metavar="COMMANDE")

    commun_mdp = argparse.ArgumentParser(add_help=False)
    commun_mdp.add_argument(
        "--mot-de-passe-fichier",
        metavar="FICHIER",
        help="lit le mot de passe dans ce fichier (variable FRUIT_MOT_DE_PASSE sinon saisie masquée)",
    )
    commun_sortie = argparse.ArgumentParser(add_help=False)
    commun_sortie.add_argument("-o", "--sortie", metavar="FICHIER", help="fichier de sortie ('-' = sortie standard)")
    commun_sortie.add_argument("--ecraser", action="store_true", help="remplace le fichier de sortie s'il existe")

    p = sous.add_parser(
        "presser",
        parents=[commun_mdp, commun_sortie],
        allow_abbrev=False,
        help="encode un fichier (ou l'entrée standard) en .fruit",
        description="Encode n'importe quel fichier en .fruit. Sans -o, écrit FICHIER.fruit "
        "(ou la sortie standard si l'entrée est l'entrée standard).",
    )
    p.add_argument("entree", nargs="?", help="fichier à presser ('-' ou absent = entrée standard)")
    p.add_argument("-p", "--mot-de-passe", action="store_true", help="protège par mot de passe (bocal)")
    p.add_argument("--peremption", type=_peremption, metavar="DATE",
                   help="AAAA-MM-JJ, AAAA-MM-JJTHH:MM, ou relatif : +12h, +30j, +2sem")
    p.add_argument("--titre", help="titre (étiquette)")
    p.add_argument("--auteur", help="auteur (étiquette)")
    p.add_argument("--etiquette", action="append", metavar="CLE=VALEUR", help="champ d'étiquette (répétable)")
    p.add_argument("--sans-sechage", action="store_true", help="désactive la compression")
    p.add_argument("--largeur", type=int, default=fruit.LARGEUR_LIGNE, metavar="N",
                   help=f"fruits par ligne, 0 = une seule ligne (défaut : {fruit.LARGEUR_LIGNE})")
    p.add_argument("-q", "--silencieux", action="store_true", help="n'affiche aucun message")
    p.set_defaults(fonction=cmd_presser)

    e = sous.add_parser(
        "eplucher",
        parents=[commun_mdp, commun_sortie],
        allow_abbrev=False,
        help="décode un .fruit (sortie standard par défaut)",
        description="Décode un fichier .fruit. Le résultat est écrit sur la sortie standard sauf avec -o.",
    )
    e.add_argument("entree", nargs="?", help="fichier .fruit ('-' ou absent = entrée standard)")
    e.add_argument("--accepter-perime", action="store_true", help="ouvre même si la date de péremption est dépassée")
    e.set_defaults(fonction=cmd_eplucher)

    i = sous.add_parser(
        "inspecter",
        allow_abbrev=False,
        help="affiche version, options, péremption et étiquette (sans mot de passe)",
    )
    i.add_argument("fichiers", nargs="+", metavar="FICHIER")
    i.add_argument("--json", action="store_true", help="sortie au format JSON")
    i.set_defaults(fonction=cmd_inspecter)

    v = sous.add_parser(
        "verifier",
        allow_abbrev=False,
        help="contrôle l'intégrité et la fraîcheur (code 1 si un fichier est pourri ou périmé)",
    )
    v.add_argument("fichiers", nargs="+", metavar="FICHIER")
    v.set_defaults(fonction=cmd_verifier)

    d = sous.add_parser("editer", allow_abbrev=False, help="ouvre l'éditeur graphique")
    d.add_argument("entree", nargs="?", help="fichier .fruit à ouvrir")
    d.set_defaults(fonction=cmd_editer)

    return parseur


def main(argv=None) -> int:
    for flux in (sys.stdout, sys.stderr):
        try:
            flux.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    args = _construire_parseur().parse_args(argv)
    try:
        return args.fonction(args)
    except BrokenPipeError:
        return 0
    except (fruit.ErreurFruit, ErreurCli, OSError) as exc:
        print(f"{PROG} : erreur : {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
