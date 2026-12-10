import tempfile
import unittest
import zlib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import fruit
from fruit import codec

UTC = timezone.utc


def blob_depuis_doc(doc):
    reste = doc.replace("\n", "")[len(codec.MAGIC) :]
    return codec._fruits_vers_octets(reste[:-8])


def doc_depuis_blob(blob):
    somme = zlib.crc32(blob).to_bytes(4, "big")
    return codec.MAGIC + codec._octets_vers_fruits(blob) + codec._octets_vers_fruits(somme)


class AlphabetTests(unittest.TestCase):
    def test_alphabet_is_16_unique_single_codepoints(self):
        self.assertEqual(len(codec.ALPHABET), 16)
        self.assertEqual(len(set(codec.ALPHABET)), 16)
        self.assertNotIn("\ufe0f", codec.ALPHABET)

    def test_magic_uses_alphabet_only(self):
        self.assertTrue(set(codec.MAGIC) <= set(codec.ALPHABET))


class AllerRetourTests(unittest.TestCase):
    ECHANTILLONS = [
        "",
        "a",
        "Bonjour",
        "Été à Nançay — ça va ?",
        "日本語のテキスト",
        "العربية",
        "🍌🍎 emoji 👨‍👩‍👧‍👦 🇫🇷",
        "e\u0301 (accent combinant)",
        "ligne1\r\nligne2\nligne3\r",
        "nul\x00 cloche\x07 tab\t",
        "\ufeffBOM au début",
        "𝔘𝔫𝔦𝔠𝔬𝔡𝔢 𠜎",
        "a" * 10000,
    ]

    def test_echantillons_avec_et_sans_sechage(self):
        for texte in self.ECHANTILLONS:
            for sec in (True, False):
                for largeur in (0, 7, 64):
                    with self.subTest(texte=texte[:20], sec=sec, largeur=largeur):
                        doc = fruit.presser(texte, sec=sec, largeur_ligne=largeur)
                        self.assertEqual(fruit.eplucher(doc), texte)

    def test_toutes_les_options_ensemble(self):
        texte = "Tout est activé 🍌"
        doc = fruit.presser(
            texte,
            peremption=timedelta(days=30),
            etiquette={"titre": "Test", "auteur": "Moi"},
            sec=True,
        )
        self.assertEqual(fruit.eplucher(doc), texte)

    def test_tous_les_octets(self):
        donnees = bytes(range(256))
        for sec in (True, False):
            self.assertEqual(
                fruit.eplucher_octets(fruit.presser_octets(donnees, sec=sec)), donnees
            )

    def test_toutes_les_valeurs_scalaires_unicode(self):
        texte = "".join(chr(c) for c in range(0x110000) if not 0xD800 <= c <= 0xDFFF)
        self.assertEqual(fruit.eplucher(fruit.presser(texte)), texte)
        self.assertEqual(fruit.eplucher(fruit.presser(texte, sec=False)), texte)

    def test_substitut_isole_refuse(self):
        with self.assertRaises(fruit.ErreurFruit):
            fruit.presser("abc\ud800def")

    def test_espaces_et_crlf_ignores(self):
        doc = fruit.presser("Salut 🍌", largeur_ligne=10)
        self.assertEqual(fruit.eplucher(doc.replace("\n", "\r\n")), "Salut 🍌")
        self.assertEqual(fruit.eplucher("  " + doc.replace("\n", " \n ")), "Salut 🍌")

    def test_alias_anglais(self):
        self.assertIs(fruit.encode, fruit.presser)
        self.assertIs(fruit.decode, fruit.eplucher)
        self.assertIs(fruit.FruitError, fruit.ErreurFruit)
        self.assertEqual(fruit.decode(fruit.encode("alias")), "alias")


class OptionsFacultativesTests(unittest.TestCase):
    def test_aucune_option_par_defaut_sauf_le_sechage(self):
        info = fruit.inspecter(fruit.presser("abc"))
        self.assertTrue(info.sec)
        self.assertFalse(info.en_bocal)
        self.assertIsNone(info.peremption)
        self.assertEqual(info.etiquette, {})

    def test_sans_aucune_option(self):
        doc = fruit.presser("abc", sec=False)
        self.assertEqual(blob_depuis_doc(doc)[1], 0)
        info = fruit.inspecter(doc)
        self.assertEqual((info.sec, info.en_bocal, info.peremption, info.etiquette), (False, False, None, {}))

    def test_le_sechage_reduit_la_taille(self):
        texte = "Je répète des fruits. " * 500
        self.assertLess(len(fruit.presser(texte)), len(fruit.presser(texte, sec=False)) // 5)

    def test_etiquette_vide_equivaut_a_aucune(self):
        self.assertEqual(blob_depuis_doc(fruit.presser("x", sec=False, etiquette={}))[1], 0)

    def test_etiquette_invalide(self):
        with self.assertRaises(fruit.ErreurFruit):
            fruit.presser("x", etiquette={"a": 1})

    def test_options_independantes(self):
        for kwargs in (
            {"peremption": timedelta(days=1)},
            {"etiquette": {"titre": "t"}},
            {"sec": False, "etiquette": {"titre": "é"}, "peremption": date(2099, 1, 1)},
        ):
            with self.subTest(kwargs=kwargs):
                self.assertEqual(fruit.eplucher(fruit.presser("ok", **kwargs)), "ok")


class PeremptionTests(unittest.TestCase):
    MAINTENANT = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)

    def doc(self, peremption):
        return fruit.presser("contenu", peremption=peremption)

    def test_fraicheur(self):
        cas = [
            (datetime(2026, 10, 1, tzinfo=UTC), fruit.Fraicheur.PERIME),
            (datetime(2026, 11, 3, tzinfo=UTC), fruit.Fraicheur.MUR),
            (datetime(2026, 12, 15, tzinfo=UTC), fruit.Fraicheur.FRAIS),
        ]
        for peremption, attendu in cas:
            with self.subTest(peremption=peremption):
                self.assertIs(
                    fruit.verifier_fraicheur(self.doc(peremption), maintenant=self.MAINTENANT),
                    attendu,
                )

    def test_sans_date_toujours_frais(self):
        self.assertIs(fruit.verifier_fraicheur(fruit.presser("x")), fruit.Fraicheur.FRAIS)

    def test_seuil_mur_configurable(self):
        doc = self.doc(datetime(2026, 11, 20, tzinfo=UTC))
        self.assertIs(fruit.verifier_fraicheur(doc, maintenant=self.MAINTENANT), fruit.Fraicheur.FRAIS)
        self.assertIs(
            fruit.verifier_fraicheur(doc, maintenant=self.MAINTENANT, seuil_mur=timedelta(days=30)),
            fruit.Fraicheur.MUR,
        )

    def test_perime_refuse_sauf_si_accepte(self):
        doc = self.doc(datetime(2026, 10, 1, tzinfo=UTC))
        with self.assertRaises(fruit.FruitPerime) as ctx:
            fruit.eplucher(doc, maintenant=self.MAINTENANT)
        self.assertIsNotNone(ctx.exception.peremption)
        self.assertEqual(fruit.eplucher(doc, maintenant=self.MAINTENANT, accepter_perime=True), "contenu")

    def test_types_acceptes(self):
        dt = datetime(2030, 1, 1, 8, 30, tzinfo=UTC)
        self.assertEqual(fruit.lire_peremption(self.doc(dt)).timestamp(), dt.timestamp())
        self.assertEqual(fruit.lire_peremption(self.doc(date(2030, 6, 15))).date(), date(2030, 6, 15))
        reste = fruit.lire_peremption(self.doc(timedelta(days=10))) - datetime.now(UTC)
        self.assertAlmostEqual(reste.total_seconds(), 10 * 86400, delta=60)

    def test_type_invalide(self):
        with self.assertRaises(fruit.ErreurFruit):
            fruit.presser("x", peremption="demain")


class EtiquetteTests(unittest.TestCase):
    def test_lecture_sans_decoder(self):
        doc = fruit.presser("secret", etiquette={"titre": "Été", "auteur": "日本"})
        self.assertEqual(fruit.lire_etiquette(doc), {"titre": "Été", "auteur": "日本"})


class ErreursTests(unittest.TestCase):
    def setUp(self):
        self.doc = fruit.presser("Un texte pour les tests", largeur_ligne=0).strip()

    def test_pas_un_fruit(self):
        for mauvais in ("", "hello", "🍌🍌🍌🍌🍌🍌"):
            with self.subTest(mauvais=mauvais), self.assertRaises(fruit.PasUnFruit):
                fruit.eplucher(mauvais)

    def test_tronque(self):
        for coupe in (1, 2, 3, 10):
            with self.subTest(coupe=coupe), self.assertRaises(fruit.FruitPourri):
                fruit.eplucher(self.doc[:-coupe])

    def test_corps_modifie(self):
        i = len(codec.MAGIC) + 6
        autre = codec.ALPHABET[(codec.ALPHABET.index(self.doc[i]) + 1) % 16]
        with self.assertRaises(fruit.FruitPourri):
            fruit.eplucher(self.doc[:i] + autre + self.doc[i + 1 :])

    def test_fruit_inconnu(self):
        i = len(codec.MAGIC) + 6
        with self.assertRaises(fruit.FruitInconnu):
            fruit.eplucher(self.doc[:i] + "X" + self.doc[i + 1 :])

    def test_version_inconnue(self):
        with self.assertRaises(fruit.VarieteInconnue):
            fruit.eplucher(doc_depuis_blob(bytes([9, 0]) + b"x"))

    def test_drapeaux_inconnus(self):
        with self.assertRaises(fruit.VarieteInconnue):
            fruit.eplucher(doc_depuis_blob(bytes([1, 0x10]) + b"x"))

    def test_est_sain(self):
        self.assertTrue(fruit.est_sain(self.doc))
        self.assertFalse(fruit.est_sain(self.doc[:-1]))
        self.assertFalse(fruit.est_sain("texte normal"))

    def test_bombe_de_decompression(self):
        bombe = zlib.compress(b"\0" * 100_000)
        with self.assertRaises(fruit.FruitPourri):
            fruit.rehydrater(bombe, taille_max=1000)
        self.assertEqual(len(fruit.rehydrater(bombe, taille_max=100_000)), 100_000)

    def test_contenu_seche_tronque(self):
        with self.assertRaises(fruit.FruitPourri):
            fruit.rehydrater(zlib.compress(b"bonjour")[:-4])


@unittest.skipUnless(fruit.bocal_disponible(), "dépendance `cryptography` absente")
class BocalTests(unittest.TestCase):
    def test_aller_retour(self):
        for sec in (True, False):
            doc = fruit.mettre_en_bocal("Secret 🍌 日本", "mot de passe é", sec=sec)
            self.assertEqual(fruit.ouvrir_bocal(doc, "mot de passe é"), "Secret 🍌 日本")

    def test_le_contenu_n_apparait_pas_en_clair(self):
        doc = fruit.presser("MOTSECRET" * 20, mot_de_passe="pw", sec=False)
        brut = codec._fruits_vers_octets(doc.replace("\n", "")[len(codec.MAGIC) : -8])
        self.assertNotIn(b"MOTSECRET", brut)

    def test_deux_bocaux_identiques_sont_differents(self):
        self.assertNotEqual(fruit.presser("x", mot_de_passe="pw"), fruit.presser("x", mot_de_passe="pw"))

    def test_mauvais_mot_de_passe(self):
        doc = fruit.presser("x", mot_de_passe="bon")
        with self.assertRaises(fruit.BocalVerrouille):
            fruit.eplucher(doc, "mauvais")

    def test_mot_de_passe_manquant(self):
        with self.assertRaises(fruit.BocalVerrouille):
            fruit.eplucher(fruit.presser("x", mot_de_passe="bon"))

    def test_mot_de_passe_vide_refuse(self):
        with self.assertRaises(fruit.ErreurFruit):
            fruit.presser("x", mot_de_passe="")

    def test_etiquette_et_peremption_lisibles_sans_mot_de_passe(self):
        doc = fruit.presser(
            "x", mot_de_passe="pw", etiquette={"titre": "T"}, peremption=timedelta(days=30)
        )
        info = fruit.inspecter(doc)
        self.assertTrue(info.en_bocal)
        self.assertEqual(info.etiquette, {"titre": "T"})
        self.assertIsNotNone(info.peremption)

    def test_en_tete_authentifie(self):
        """Modifier la date de péremption (CRC recalculé) invalide le bocal."""
        doc = fruit.presser("x", mot_de_passe="pw", peremption=timedelta(days=30))
        blob = bytearray(blob_depuis_doc(doc))
        blob[9] ^= 0x01  # dernier octet de la date de péremption
        falsifie = doc_depuis_blob(bytes(blob))
        with self.assertRaises(fruit.BocalVerrouille):
            fruit.eplucher(falsifie, "pw", accepter_perime=True)

    def test_unicode_normalise_dans_le_mot_de_passe(self):
        doc = fruit.presser("x", mot_de_passe="e\u0301")  # e + accent combinant
        self.assertEqual(fruit.eplucher(doc, "\u00e9"), "x")  # é précomposé


@unittest.skipIf(fruit.bocal_disponible(), "cryptography est installé")
class BocalIndisponibleTests(unittest.TestCase):
    def test_message_clair(self):
        with self.assertRaises(fruit.BocalIndisponible):
            fruit.presser("x", mot_de_passe="pw")


class FichiersTests(unittest.TestCase):
    def test_planter_et_cueillir_conservent_tous_les_caracteres(self):
        texte = "CRLF\r\nLF\nEmoji 🍌 日本 é\x00"
        with tempfile.TemporaryDirectory() as tmp:
            chemin = Path(tmp) / "t.fruit"
            fruit.planter(chemin, texte, etiquette={"titre": "t"})
            self.assertEqual(fruit.cueillir(chemin), texte)
            self.assertFalse(chemin.with_name("t.fruit.tmp").exists())

    def test_cueillir_avec_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            chemin = Path(tmp) / "p.fruit"
            fruit.planter(chemin, "vieux", peremption=datetime(2020, 1, 1, tzinfo=UTC))
            with self.assertRaises(fruit.FruitPerime):
                fruit.cueillir(chemin)
            self.assertEqual(fruit.cueillir(chemin, accepter_perime=True), "vieux")

    def test_bom_utf8_toleree(self):
        with tempfile.TemporaryDirectory() as tmp:
            chemin = Path(tmp) / "bom.fruit"
            chemin.write_bytes(b"\xef\xbb\xbf" + fruit.presser("coucou").encode("utf-8"))
            self.assertEqual(fruit.cueillir(chemin), "coucou")

    def test_fichier_binaire(self):
        with tempfile.TemporaryDirectory() as tmp:
            chemin = Path(tmp) / "bin.fruit"
            chemin.write_bytes(b"\xff\xfe\x00\x80")
            with self.assertRaises(fruit.PasUnFruit):
                fruit.cueillir(chemin)


if __name__ == "__main__":
    unittest.main()
