import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import fruit

RACINE = Path(__file__).resolve().parent.parent


def lancer(*args, entree=None, env=None, cwd=None):
    environnement = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONPATH=str(RACINE))
    environnement.pop("FRUIT_MOT_DE_PASSE", None)
    environnement.update(env or {})
    return subprocess.run(
        [sys.executable, "-m", "fruit_cli", *args],
        input=entree,
        capture_output=True,
        env=environnement,
        cwd=cwd,
    )


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_version(self):
        r = lancer("--version")
        self.assertEqual(r.returncode, 0)
        self.assertIn("fruit", r.stdout.decode())

    def test_aller_retour_fichier(self):
        src = self.dir / "note.txt"
        src.write_bytes("Été 🍌\r\nligne2\n".encode() + bytes(range(32)))
        r = lancer("presser", str(src))
        self.assertEqual(r.returncode, 0, r.stderr)
        sortie = self.dir / "note.txt.fruit"
        self.assertTrue(sortie.exists())
        r = lancer("eplucher", str(sortie))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, src.read_bytes())

    def test_aller_retour_tuyau_avec_tous_les_octets(self):
        donnees = bytes(range(256)) * 4
        r1 = lancer("presser", entree=donnees)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        r2 = lancer("eplucher", entree=r1.stdout)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(r2.stdout, donnees)

    def test_interoperable_avec_la_lib(self):
        src = self.dir / "a.txt"
        src.write_text("Compatible 🍌 日本", encoding="utf-8")
        self.assertEqual(lancer("presser", str(src), "-q").returncode, 0)
        self.assertEqual(fruit.cueillir(self.dir / "a.txt.fruit"), "Compatible 🍌 日本")

    def test_options_et_inspecter(self):
        src = self.dir / "x.txt"
        src.write_text("contenu", encoding="utf-8")
        out = self.dir / "x.fruit"
        r = lancer(
            "presser", str(src), "-o", str(out), "--peremption", "+30j",
            "--titre", "Recette", "--auteur", "Moi", "--etiquette", "langue=fr",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        r = lancer("inspecter", "--json", str(out))
        self.assertEqual(r.returncode, 0, r.stderr)
        infos = json.loads(r.stdout)[0]
        self.assertEqual(infos["etiquette"], {"titre": "Recette", "auteur": "Moi", "langue": "fr"})
        self.assertEqual(infos["fraicheur"], "frais")
        self.assertTrue(infos["sec"])
        self.assertFalse(infos["en_bocal"])

    def test_inspecter_texte(self):
        out = self.dir / "t.fruit"
        lancer("presser", "-o", str(out), "--titre", "Zut", "--sans-sechage", entree=b"abc")
        r = lancer("inspecter", str(out))
        texte = r.stdout.decode()
        self.assertIn("séché       : non", texte)
        self.assertIn("titre = Zut", texte)

    def test_perime(self):
        out = self.dir / "p.fruit"
        lancer("presser", "-o", str(out), "--peremption", "2020-01-01", entree=b"vieux")
        r = lancer("eplucher", str(out))
        self.assertEqual(r.returncode, 1)
        self.assertIn("périmé", r.stderr.decode())
        r = lancer("eplucher", str(out), "--accepter-perime")
        self.assertEqual((r.returncode, r.stdout), (0, b"vieux"))

    def test_ecrasement(self):
        out = self.dir / "e.fruit"
        self.assertEqual(lancer("presser", "-o", str(out), entree=b"1").returncode, 0)
        self.assertEqual(lancer("presser", "-o", str(out), entree=b"2").returncode, 1)
        self.assertEqual(lancer("presser", "-o", str(out), "--ecraser", entree=b"2").returncode, 0)
        self.assertEqual(lancer("eplucher", str(out)).stdout, b"2")

    def test_verifier(self):
        bon = self.dir / "bon.fruit"
        perime = self.dir / "perime.fruit"
        pourri = self.dir / "pourri.fruit"
        lancer("presser", "-o", str(bon), entree=b"ok")
        lancer("presser", "-o", str(perime), "--peremption", "2020-01-01", entree=b"ok")
        texte = bon.read_text(encoding="utf-8")
        i = len(fruit.MAGIC) + 6
        autre = fruit.ALPHABET[(fruit.ALPHABET.index(texte[i]) + 1) % 16]
        pourri.write_text(texte[:i] + autre + texte[i + 1 :], encoding="utf-8")
        self.assertEqual(lancer("verifier", str(bon)).returncode, 0)
        r = lancer("verifier", str(perime))
        self.assertEqual(r.returncode, 1)
        self.assertIn("PERIME", r.stdout.decode())
        r = lancer("verifier", str(bon), str(pourri))
        self.assertEqual(r.returncode, 1)
        self.assertIn("POURRI", r.stdout.decode())

    def test_pas_un_fruit(self):
        src = self.dir / "normal.txt"
        src.write_text("bonjour", encoding="utf-8")
        r = lancer("eplucher", str(src))
        self.assertEqual(r.returncode, 1)
        self.assertIn("erreur", r.stderr.decode())

    def test_etiquette_mal_formee(self):
        r = lancer("presser", "--etiquette", "sansegal", entree=b"x")
        self.assertEqual(r.returncode, 1)

    def test_date_invalide(self):
        r = lancer("presser", "--peremption", "demain", entree=b"x")
        self.assertEqual(r.returncode, 2)


@unittest.skipUnless(fruit.bocal_disponible(), "dépendance `cryptography` absente")
class CliBocalTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.out = self.dir / "s.fruit"

    def tearDown(self):
        self._tmp.cleanup()

    def test_mot_de_passe_par_variable(self):
        r = lancer("presser", "-p", "-o", str(self.out), entree=b"secret", env={"FRUIT_MOT_DE_PASSE": "pw"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(lancer("inspecter", "--json", str(self.out)).stdout)[0]["en_bocal"])
        r = lancer("eplucher", str(self.out), env={"FRUIT_MOT_DE_PASSE": "pw"})
        self.assertEqual((r.returncode, r.stdout), (0, b"secret"))
        r = lancer("eplucher", str(self.out), env={"FRUIT_MOT_DE_PASSE": "mauvais"})
        self.assertEqual(r.returncode, 1)

    def test_mot_de_passe_par_fichier(self):
        mdp = self.dir / "mdp.txt"
        mdp.write_text("pomme\n", encoding="utf-8")
        r = lancer("presser", "--mot-de-passe-fichier", str(mdp), "-o", str(self.out), entree=b"x")
        self.assertEqual(r.returncode, 0, r.stderr)
        r = lancer("eplucher", str(self.out), "--mot-de-passe-fichier", str(mdp))
        self.assertEqual((r.returncode, r.stdout), (0, b"x"))

    def test_la_variable_seule_ne_chiffre_pas(self):
        lancer("presser", "-o", str(self.out), entree=b"x", env={"FRUIT_MOT_DE_PASSE": "pw"})
        self.assertFalse(json.loads(lancer("inspecter", "--json", str(self.out)).stdout)[0]["en_bocal"])


if __name__ == "__main__":
    unittest.main()
