"""Éditeur de texte graphique (Tkinter) pour fichiers .fruit.

L'éditeur ne connaît rien du format : toute la lecture/écriture passe par la
bibliothèque `fruit`. Les options (mot de passe, péremption, étiquette,
séchage) sont facultatives et se règlent dans Fichier > Options du fruit.
"""

from __future__ import annotations

import sys
import tkinter as tk
from datetime import date, datetime
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import fruit

APP_NAME = "Fruit Editor"
FILETYPES = [("Fichiers fruit", "*.fruit"), ("Tous les fichiers", "*.*")]


def _options_par_defaut() -> dict:
    return {"mot_de_passe": None, "peremption": None, "etiquette": {}, "sec": True}


def _join_surrogates(text: str) -> str:
    """Recolle les paires de substituts UTF-16 que certaines versions de Tcl/Tk
    renvoient pour les caractères hors BMP (emojis, idéogrammes rares...)."""
    try:
        return text.encode("utf-16", "surrogatepass").decode("utf-16")
    except UnicodeError:
        return text


def _date_texte(valeur) -> str:
    if isinstance(valeur, datetime):
        return valeur.date().isoformat()
    if isinstance(valeur, date):
        return valeur.isoformat()
    return ""


class OptionsDialog(tk.Toplevel):
    """Fenêtre modale des options du fruit. `result` vaut None si annulée."""

    def __init__(self, parent: tk.Misc, options: dict) -> None:
        super().__init__(parent)
        self.title("Options du fruit")
        self.transient(parent)
        self.resizable(False, False)
        self.result: dict | None = None
        self._initial = options
        self._peremption_initiale = _date_texte(options.get("peremption"))
        etiquette = options.get("etiquette") or {}
        bocal_ok = fruit.bocal_disponible()

        self.var_mdp = tk.StringVar(value=options.get("mot_de_passe") or "")
        self.var_mdp2 = tk.StringVar(value=options.get("mot_de_passe") or "")
        self.var_per = tk.StringVar(value=self._peremption_initiale)
        self.var_titre = tk.StringVar(value=etiquette.get("titre", ""))
        self.var_auteur = tk.StringVar(value=etiquette.get("auteur", ""))
        self.var_sec = tk.BooleanVar(value=options.get("sec", True))

        frame = ttk.Frame(self, padding=12)
        frame.grid()
        champs = [
            ("Mot de passe (facultatif)", self.var_mdp, "*" if bocal_ok else None),
            ("Confirmer le mot de passe", self.var_mdp2, "*" if bocal_ok else None),
            ("Date de péremption (AAAA-MM-JJ, facultatif)", self.var_per, ""),
            ("Titre (facultatif)", self.var_titre, ""),
            ("Auteur (facultatif)", self.var_auteur, ""),
        ]
        for ligne, (libelle, var, masque) in enumerate(champs):
            ttk.Label(frame, text=libelle).grid(row=ligne, column=0, sticky="w", pady=3, padx=(0, 10))
            entree = ttk.Entry(frame, textvariable=var, width=28, show=masque or "")
            if masque is None:  # chiffrement indisponible
                entree.state(["disabled"])
            entree.grid(row=ligne, column=1, pady=3)
        if not bocal_ok:
            ttk.Label(
                frame,
                text="Mot de passe indisponible : pip install 'fruit-format[bocal]'",
                foreground="gray",
            ).grid(row=len(champs), column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(frame, text="Sécher le contenu (compression)", variable=self.var_sec).grid(
            row=len(champs) + 1, column=0, columnspan=2, sticky="w", pady=(8, 0)
        )
        boutons = ttk.Frame(frame)
        boutons.grid(row=len(champs) + 2, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(boutons, text="Annuler", command=self.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(boutons, text="OK", command=self._valider).pack(side="right")

        self.bind("<Return>", lambda _e: self._valider())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.grab_set()

    def _erreur(self, message: str) -> None:
        messagebox.showerror("Options du fruit", message, parent=self)

    def _valider(self) -> None:
        mot_de_passe = self.var_mdp.get()
        if mot_de_passe != self.var_mdp2.get():
            self._erreur("Les deux mots de passe sont différents.")
            return

        texte = self.var_per.get().strip()
        if texte == self._peremption_initiale:
            peremption = self._initial.get("peremption")  # inchangée : on garde l'heure exacte
        elif not texte:
            peremption = None
        else:
            try:
                peremption = date.fromisoformat(texte)
            except ValueError:
                self._erreur("Date invalide : utilise le format AAAA-MM-JJ (ex. 2027-03-15).")
                return

        etiquette = dict(self._initial.get("etiquette") or {})
        for cle, var in (("titre", self.var_titre), ("auteur", self.var_auteur)):
            valeur = var.get().strip()
            if valeur:
                etiquette[cle] = valeur
            else:
                etiquette.pop(cle, None)

        self.result = {
            "mot_de_passe": mot_de_passe or None,
            "peremption": peremption,
            "etiquette": etiquette,
            "sec": self.var_sec.get(),
        }
        self.destroy()


class FruitEditor(tk.Tk):
    def __init__(self, path: str | Path | None = None) -> None:
        super().__init__()
        self.path: Path | None = None
        self.options = _options_par_defaut()
        self.geometry("900x600")
        self._build_menu()
        self._build_text()
        self.protocol("WM_DELETE_WINDOW", self.quit_app)
        self._refresh_title()
        if path:
            self._load_path(Path(path))

    # ---------- construction de l'interface ----------

    def _build_menu(self) -> None:
        bar = tk.Menu(self)

        file_menu = tk.Menu(bar, tearoff=False)
        file_menu.add_command(label="Nouveau", accelerator="Ctrl+N", command=self.new)
        file_menu.add_command(label="Ouvrir…", accelerator="Ctrl+O", command=self.open)
        file_menu.add_command(label="Enregistrer", accelerator="Ctrl+S", command=self.save)
        file_menu.add_command(
            label="Enregistrer sous…", accelerator="Ctrl+Maj+S", command=self.save_as
        )
        file_menu.add_separator()
        file_menu.add_command(label="Options du fruit…", accelerator="Ctrl+E", command=self.edit_options)
        file_menu.add_separator()
        file_menu.add_command(label="Quitter", accelerator="Ctrl+Q", command=self.quit_app)
        bar.add_cascade(label="Fichier", menu=file_menu)

        edit_menu = tk.Menu(bar, tearoff=False)
        edit_menu.add_command(label="Annuler", accelerator="Ctrl+Z", command=self._undo)
        edit_menu.add_command(label="Rétablir", accelerator="Ctrl+Y", command=self._redo)
        bar.add_cascade(label="Édition", menu=edit_menu)

        view_menu = tk.Menu(bar, tearoff=False)
        view_menu.add_command(
            label="Voir le fichier brut (la salade de fruits)", accelerator="F5", command=self.show_raw
        )
        bar.add_cascade(label="Affichage", menu=view_menu)

        self.config(menu=bar)

    def _build_text(self) -> None:
        frame = tk.Frame(self)
        frame.pack(fill="both", expand=True)
        scroll = tk.Scrollbar(frame)
        scroll.pack(side="right", fill="y")
        self.text = tk.Text(
            frame, wrap="word", undo=True, font="TkFixedFont", yscrollcommand=scroll.set
        )
        self.text.pack(side="left", fill="both", expand=True)
        scroll.config(command=self.text.yview)
        self.text.bind("<<Modified>>", lambda _e: self._refresh_title())

        def bind(sequence: str, func) -> None:
            self.text.bind(sequence, lambda _e: (func(), "break")[1])

        bind("<Control-n>", self.new)
        bind("<Control-o>", self.open)
        bind("<Control-s>", self.save)
        bind("<Control-Shift-S>", self.save_as)
        bind("<Control-e>", self.edit_options)
        bind("<Control-q>", self.quit_app)
        bind("<F5>", self.show_raw)
        self.text.focus_set()

    # ---------- état du document ----------

    @property
    def modified(self) -> bool:
        return bool(self.text.edit_modified())

    def _refresh_title(self) -> None:
        name = self.path.name if self.path else "Sans titre"
        titre = self.options.get("etiquette", {}).get("titre")
        suffixe = f" — {titre}" if titre else ""
        self.title(f"{'*' if self.modified else ''}{name}{suffixe} — {APP_NAME}")

    def get_text(self) -> str:
        return _join_surrogates(self.text.get("1.0", "end-1c"))

    def _set_text(self, content: str) -> None:
        self.text.delete("1.0", "end")
        # Tk travaille avec des fins de ligne \n : on normalise \r\n pour l'édition.
        self.text.insert("1.0", content.replace("\r\n", "\n"))
        self.text.edit_reset()
        self.text.edit_modified(False)
        self._refresh_title()

    def _undo(self) -> None:
        try:
            self.text.edit_undo()
        except tk.TclError:
            pass

    def _redo(self) -> None:
        try:
            self.text.edit_redo()
        except tk.TclError:
            pass

    # ---------- actions ----------

    def _confirm_discard(self) -> bool:
        if not self.modified:
            return True
        answer = messagebox.askyesnocancel(
            APP_NAME, "Le document a été modifié. L'enregistrer avant de continuer ?"
        )
        if answer is None:
            return False
        if answer:
            return self.save()
        return True

    def new(self) -> None:
        if not self._confirm_discard():
            return
        self.path = None
        self.options = _options_par_defaut()
        self._set_text("")

    def open(self) -> None:
        if not self._confirm_discard():
            return
        chosen = filedialog.askopenfilename(filetypes=FILETYPES)
        if chosen:
            self._load_path(Path(chosen))

    def edit_options(self) -> None:
        dialog = OptionsDialog(self, self.options)
        self.wait_window(dialog)
        if dialog.result is not None:
            self.options = dialog.result
            self.text.edit_modified(True)  # il faudra réenregistrer
            self._refresh_title()

    def _load_path(self, path: Path) -> None:
        try:
            document = fruit.cueillir_brut(path)
            info = fruit.inspecter(document)
            accepter_perime = False
            if fruit.verifier_fraicheur(document) is fruit.Fraicheur.PERIME:
                if not messagebox.askyesno(
                    APP_NAME,
                    f"« {path.name} » est périmé depuis le {info.peremption:%d/%m/%Y}.\n"
                    "L'ouvrir quand même ?",
                ):
                    return
                accepter_perime = True
            mot_de_passe = None
            while True:
                if info.en_bocal:
                    mot_de_passe = simpledialog.askstring(
                        APP_NAME, f"Mot de passe de « {path.name} » :", show="*", parent=self
                    )
                    if mot_de_passe is None:
                        return
                try:
                    content = fruit.eplucher(document, mot_de_passe, accepter_perime=accepter_perime)
                    break
                except fruit.BocalVerrouille:
                    if not messagebox.askretrycancel(APP_NAME, "Mot de passe incorrect."):
                        return
        except (fruit.ErreurFruit, OSError) as exc:
            messagebox.showerror(APP_NAME, f"Impossible d'ouvrir « {path.name} » :\n\n{exc}")
            return
        self.path = path
        self.options = {
            "mot_de_passe": mot_de_passe,
            "peremption": info.peremption,
            "etiquette": info.etiquette,
            "sec": info.sec,
        }
        self._set_text(content)

    def save(self) -> bool:
        if self.path is None:
            return self.save_as()
        return self._write(self.path)

    def save_as(self) -> bool:
        chosen = filedialog.asksaveasfilename(defaultextension=".fruit", filetypes=FILETYPES)
        if not chosen:
            return False
        return self._write(Path(chosen))

    def _write(self, path: Path) -> bool:
        try:
            fruit.planter(path, self.get_text(), **self.options)
        except (fruit.ErreurFruit, OSError) as exc:
            messagebox.showerror(APP_NAME, f"Impossible d'enregistrer « {path.name} » :\n\n{exc}")
            return False
        self.path = path
        self.text.edit_modified(False)
        self._refresh_title()
        return True

    def show_raw(self) -> None:
        try:
            raw = fruit.presser(self.get_text(), **self.options)
        except fruit.ErreurFruit as exc:
            messagebox.showerror(APP_NAME, str(exc))
            return
        win = tk.Toplevel(self)
        win.title("Fichier brut — la salade de fruits")
        win.geometry("720x480")
        scroll = tk.Scrollbar(win)
        scroll.pack(side="right", fill="y")
        view = tk.Text(win, wrap="char", font="TkFixedFont", yscrollcommand=scroll.set)
        view.pack(side="left", fill="both", expand=True)
        scroll.config(command=view.yview)
        view.insert("1.0", raw)
        view.config(state="disabled")

    def quit_app(self) -> None:
        if self._confirm_discard():
            self.destroy()


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else None
    FruitEditor(path).mainloop()


if __name__ == "__main__":
    main()
