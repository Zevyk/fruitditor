# fruit-format

Spécification et implémentation de référence du format de fichier **`.fruit`**, avec bibliothèque Python, éditeur de texte graphique et interface en ligne de commande.

## 1. Vue d'ensemble

Un fichier `.fruit` contient du texte Unicode (ou des octets quelconques) encodé à l'aide d'un alphabet de seize fruits. Le contenu n'est pas lisible dans un éditeur de texte standard ; il l'est uniquement au moyen d'une implémentation conforme de la présente spécification.

Le format propose quatre options, **toutes facultatives et indépendantes** :

| Option | Rôle | Par défaut |
|---|---|---|
| Séchage | Compression du contenu | Activé |
| Bocal | Chiffrement par mot de passe | Désactivé |
| Péremption | Date après laquelle le fichier est considéré périmé | Désactivée |
| Étiquette | Métadonnées (titre, auteur...) lisibles sans mot de passe | Aucune |

Le projet comprend trois composants :

| Composant | Rôle | Dépendances |
|---|---|---|
| `fruit` | Bibliothèque d'encodage, de décodage et d'inspection | Aucune (le bocal nécessite `cryptography`, en option) |
| `fruit_editor` | Éditeur de texte graphique | `fruit`, Tkinter |
| `fruit_cli` | Commande `fruit` | `fruit` |

L'éditeur et la ligne de commande n'implémentent aucune logique de format : toute lecture et écriture passe par la bibliothèque.

Deux paquets complémentaires sont distribués séparément : `fruit-exemples` (fichiers d'exemple) et `fruit-integration-linux` (type MIME, lanceur `.desktop`, icônes).

## 2. Spécification (version 1)

Les mots-clés DOIT, NE DOIT PAS et PEUT sont à interpréter comme dans la RFC 2119.

### 2.1 Structure

Un document est une suite de fruits composée, dans l'ordre, de :

| Section | Taille | Contenu |
|---|---|---|
| Signature | 4 fruits | `🍓🍌🍒🥝` |
| En-tête | 2 octets minimum | Version (`0x01`), drapeaux |
| Péremption | 8 octets, si le drapeau est actif | Horodatage Unix en secondes (UTC), entier signé, gros-boutiste |
| Étiquette | 2 + L octets, si le drapeau est actif | Longueur L (entier non signé, gros-boutiste), puis JSON UTF-8 |
| Charge | N octets | Contenu (voir 2.4) |
| Somme de contrôle | 4 octets | CRC-32 (IEEE 802.3) de tout ce qui se trouve entre la signature et la somme, gros-boutiste |

Chaque octet est représenté par deux fruits (voir 2.2). La signature est écrite directement en fruits.

### 2.2 Alphabet

Chaque octet est scindé en deux quartets, chacun représenté par un fruit (quartet de poids fort en premier) :

```
0 🍇  1 🍈  2 🍉  3 🍊  4 🍋  5 🍌  6 🍍  7 🥭
8 🍎  9 🍏  A 🍐  B 🍑  C 🍒  D 🍓  E 🫐  F 🥝
```

Tous les fruits de l'alphabet sont des points de code Unicode uniques, sans sélecteur de variation. Un document pèse donc environ huit fois la taille de son contenu en UTF-8 : le séchage est activé par défaut pour cette raison.

### 2.3 Drapeaux

| Bit | Nom | Signification |
|---|---|---|
| `0x01` | Sec | La charge est compressée (zlib) |
| `0x02` | Bocal | La charge est chiffrée |
| `0x04` | Péremption | La section Péremption est présente |
| `0x08` | Étiquette | La section Étiquette est présente |

Un décodeur DOIT rejeter un document dont un bit inconnu est actif.

### 2.4 Charge

Le contenu texte DOIT être encodé en UTF-8, sans BOM. L'ensemble des valeurs scalaires Unicode (U+0000 à U+10FFFF, hors substituts) est pris en charge. Un encodeur DOIT appliquer les étapes dans l'ordre : séchage, puis mise en bocal. Un décodeur applique l'ordre inverse. Un décodeur DOIT limiter la taille du contenu réhydraté (1 Gio dans l'implémentation de référence).

### 2.5 Bocal

- Clé : scrypt (N = 2^15, r = 8, p = 1), 32 octets, sur le mot de passe normalisé NFKC puis encodé en UTF-8.
- Chiffrement : ChaCha20-Poly1305 (RFC 8439), authentifié.
- Charge chiffrée : sel (16 octets) ‖ nonce (12 octets) ‖ texte chiffré ‖ étiquette d'authentification (16 octets).
- Données associées authentifiées : l'en-tête, la péremption et l'étiquette. Les modifier invalide le bocal.
- L'étiquette et la date de péremption restent **lisibles sans mot de passe**.

### 2.6 Péremption et fraîcheur

Un document périmé (date dépassée) DOIT être refusé par le décodeur, sauf demande explicite de l'appelant. L'implémentation de référence distingue trois états : *frais*, *mûr* (péremption dans moins de 7 jours, seuil configurable) et *périmé*.

### 2.7 Présentation

- Un encodeur PEUT insérer des retours à la ligne. L'implémentation de référence en insère un tous les 64 fruits.
- Un décodeur DOIT ignorer les espaces blancs, les retours à la ligne, le BOM et U+FE0F.
- Un décodeur DOIT rejeter tout autre caractère situé hors de l'alphabet.

### 2.8 Erreurs

| Condition | Exception | Alias anglais |
|---|---|---|
| Signature absente | `PasUnFruit` | `NotAFruitFile` |
| Version ou drapeaux inconnus | `VarieteInconnue` | `UnsupportedVersion` |
| Fichier tronqué, modifié ou illisible | `FruitPourri` | `CorruptedFile` |
| Caractère hors alphabet | `FruitInconnu` | `InvalidFruit` |
| Date de péremption dépassée | `FruitPerime` | `ExpiredFruit` |
| Mot de passe manquant ou incorrect | `BocalVerrouille` | `LockedJar` |
| Chiffrement indisponible | `BocalIndisponible` | `JarUnavailable` |

Toutes héritent de `ErreurFruit` (`FruitError`).

## 3. Installation

Prérequis : Python 3.9 ou supérieur. Tkinter pour l'éditeur.

```bash
pip install .                # bibliothèque, éditeur et commande `fruit`
pip install '.[bocal]'       # avec le chiffrement par mot de passe
```

Sur Arch Linux, `pip install` hors environnement virtuel est refusé par le système (PEP 668). Utilise `pipx` :

```bash
sudo pacman -S tk noto-fonts-emoji python-pipx
pipx install '.[bocal]'
```

`tk` fournit Tkinter, `noto-fonts-emoji` l'affichage des emojis. Les commandes `fruit` et `fruit-editor` sont alors disponibles.

## 4. Utilisation

### Bibliothèque

```python
import fruit
from datetime import date

# Cas simple : aucune option, contenu séché par défaut
fruit.planter("note.fruit", "Bonjour 🍌")
print(fruit.cueillir("note.fruit"))              # Bonjour 🍌

# Toutes les options sont facultatives et combinables
doc = fruit.presser(
    "Contenu confidentiel",
    mot_de_passe="pomme-de-terre",               # bocal (nécessite fruit-format[bocal])
    peremption=date(2027, 1, 1),                 # ou datetime, ou timedelta(days=30)
    etiquette={"titre": "Recette", "auteur": "Moi"},
)

fruit.lire_etiquette(doc)                        # lisible sans mot de passe
fruit.verifier_fraicheur(doc)                    # Fraicheur.FRAIS / MUR / PERIME
fruit.eplucher(doc, "pomme-de-terre")            # texte d'origine
```

N'importe quel contenu (images, archives...) peut être encodé avec `presser_octets()` et décodé avec `eplucher_octets()`.

### Vocabulaire

| Action | Fonction | Alias anglais |
|---|---|---|
| Encoder | `presser()` / `presser_octets()` | `encode()` / `encode_bytes()` |
| Décoder | `eplucher()` / `eplucher_octets()` | `decode()` / `decode_bytes()` |
| Lire un fichier | `cueillir()` | `load()` |
| Écrire un fichier | `planter()` | `save()` |
| Vérifier l'intégrité | `est_sain()` | `validate()` |
| Vérifier la fraîcheur | `verifier_fraicheur()` | |
| Chiffrer / déchiffrer | `mettre_en_bocal()` / `ouvrir_bocal()` | |
| Compresser / décompresser | `secher()` / `rehydrater()` | |
| Lire l'en-tête sans mot de passe | `inspecter()`, `lire_etiquette()`, `lire_peremption()` | |

### Ligne de commande

```bash
fruit presser note.txt                       # crée note.txt.fruit
fruit presser note.txt -p --peremption +30j --titre "Recette"
fruit presser image.png -o image.fruit       # tout type de fichier
echo "Salut" | fruit presser > salut.fruit

fruit eplucher note.txt.fruit                # écrit sur la sortie standard
fruit eplucher image.fruit -o image.png

fruit inspecter note.txt.fruit               # version, options, péremption, étiquette (--json possible)
fruit verifier *.fruit                       # code de sortie 1 si un fichier est pourri ou périmé
fruit editer note.txt.fruit                  # ouvre l'éditeur graphique
```

Options de `fruit presser` :

| Option | Effet |
|---|---|
| `-o FICHIER` | Fichier de sortie (`-` = sortie standard). Par défaut : `FICHIER.fruit` |
| `-p`, `--mot-de-passe` | Protège par mot de passe (bocal) |
| `--mot-de-passe-fichier F` | Lit le mot de passe dans un fichier (implique `-p`) |
| `--peremption DATE` | `AAAA-MM-JJ`, `AAAA-MM-JJTHH:MM`, ou relatif : `+12h`, `+30j`, `+2sem` |
| `--titre`, `--auteur`, `--etiquette CLE=VALEUR` | Étiquette (le dernier est répétable) |
| `--sans-sechage` | Désactive la compression |
| `--largeur N` | Fruits par ligne (`0` = une seule ligne) |
| `--ecraser` | Remplace le fichier de sortie s'il existe |

Le mot de passe n'est **jamais** passé en argument (il apparaîtrait dans la liste des processus) : il est lu dans l'ordre depuis `--mot-de-passe-fichier`, la variable d'environnement `FRUIT_MOT_DE_PASSE`, puis par saisie masquée. `fruit eplucher` le demande automatiquement pour un fichier protégé. Codes de sortie : `0` succès, `1` erreur, `2` mauvaise utilisation.

### Éditeur

```bash
fruit-editor                             # nouveau document
fruit-editor note.fruit                  # ou : python -m fruit_editor note.fruit
```

*Fichier > Options du fruit* (Ctrl+E) règle le mot de passe, la péremption, l'étiquette et le séchage. *Affichage > Voir le fichier brut* (F5) montre le contenu tel qu'il sera écrit sur le disque.

## 5. Tests

```bash
python -m unittest discover -s tests -v
```

La suite inclut un aller-retour sur l'ensemble des valeurs scalaires Unicode et des tests de bout en bout de la ligne de commande. Les tests du bocal sont ignorés si `cryptography` n'est pas installé.

## 6. Considérations de sécurité

- Sans mot de passe, le format `.fruit` **n'offre aucune confidentialité**. L'encodage est trivialement réversible par toute personne disposant de la table de correspondance de la section 2.2. La somme de contrôle détecte les altérations accidentelles, pas les modifications malveillantes.
- Avec un mot de passe, la confidentialité et l'intégrité de la charge reposent sur ChaCha20-Poly1305 et sur la solidité du mot de passe. L'étiquette et la date de péremption ne sont **pas** chiffrées : ne pas y placer de secret.
- Sur un fichier non chiffré, la date de péremption est une convention : n'importe qui peut réencoder le fichier sans elle. Sur un fichier chiffré, elle est authentifiée et ne peut pas être modifiée sans le mot de passe, mais une personne qui le possède peut produire un nouveau fichier.
- Les fichiers `.fruit` ne sont pas comestibles. Les mainteneurs déclinent toute responsabilité en cas d'ingestion.
- Un fichier ouvert dans un éditeur de texte standard sera affiché sous la forme d'une salade de fruits. Ce comportement est conforme à la spécification.

## 7. Licence

MIT. Voir `LICENSE`.
