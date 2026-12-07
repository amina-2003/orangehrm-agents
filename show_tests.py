"""Exécute chaque test généré séparément et affiche le résultat (et la cause en cas d'échec).

    python show_tests.py                  # tous les tests
    python show_tests.py T3 T4            # seulement T3 et T4
    python show_tests.py --headed T3      # avec le navigateur visible
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GENERATED = ROOT / "generated_tests"

STATUS = re.compile(r"^(T\d+): (PASSED|FAILED|ERROR) \((\d+) ms\)")
TITLE = re.compile(r"""test\(\s*(['"`])((?:\\.|(?!\1).)*)\1""")
FILE_NAME = re.compile(r"^T(\d+)\.spec\.ts$")

LABELS = {"PASSED": "RÉUSSI", "FAILED": "ÉCHEC (assertion fausse)", "ERROR": "ERREUR (le test n'a pas pu aller au bout)"}
# Première correspondance gagnante : de la cause la plus précise à la plus générale.
HINTS = [
    ("is not an <input>", "Le script écrit dans un élément qui n'est pas un champ de saisie (souvent un libellé trouvé avec getByText) : il faut cibler le champ lui-même, avec getByPlaceholder, getByLabel ou getByRole('textbox')."),
    ("strict mode violation", "Le locator désigne plusieurs éléments : il faut cibler un seul élément (getByRole, .first(), .nth())."),
    ("ERR_CONNECTION_REFUSED", "OrangeHRM n'est pas joignable : démarrer le serveur ou corriger l'URL du .env."),
    ("ORANGEHRM_USER", "Identifiants manquants : vérifier ORANGEHRM_USER et ORANGEHRM_PASSWORD dans le .env."),
    ("waiting for getBy", "Élément introuvable sur la page : mauvais nom, mauvaise page ou page non chargée."),
    ("waiting for locator", "Élément introuvable sur la page : mauvais sélecteur ou mauvaise page."),
    ("Test timeout", "Le test a dépassé 30 s : un élément attendu n'est jamais apparu."),
    ("toHaveCount", "Le nombre d'éléments trouvés diffère du nombre attendu (la ligne cherchée n'existe pas, ou la recherche n'a pas été lancée)."),
    ("toHaveURL", "L'URL obtenue ne correspond pas à l'URL attendue."),
    ("toHaveValue", "La valeur du champ diffère de la valeur attendue."),
    ("toHaveText", "Le texte affiché diffère du texte attendu (un champ de saisie a une valeur, pas un texte : utiliser toHaveValue)."),
    ("toContainText", "Le texte attendu n'apparaît pas dans l'élément."),
    ("toBeVisible", "L'élément attendu n'est pas visible."),
]


def hint_for(error: str) -> str:
    for needle, hint in HINTS:
        if needle in error:
            return hint
    return "Cause non reconnue : lire le message ci-dessus."


def test_title(path: Path) -> str:
    m = TITLE.search(path.read_text(encoding="utf-8", errors="replace"))
    return m.group(2).replace("\\'", "'") if m else "(titre introuvable)"


def run_executor(path: Path, headed: bool) -> subprocess.CompletedProcess:
    cmd = [sys.executable, "-m", "agents.executor", str(path)]
    if headed:
        cmd.append("--headed")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env)


def parse(stdout: str):
    """Retourne (statut, durée_ms, message d'erreur) à partir de la sortie de l'exécuteur."""
    lines = stdout.splitlines()
    for i, line in enumerate(lines):
        m = STATUS.match(line.strip())
        if m:
            error = "\n".join(l.rstrip() for l in lines[i + 1:] if not l.startswith("Exécution")).strip()
            return m.group(2), int(m.group(3)), error
    return None, 0, ""


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Exécuter chaque test généré et afficher le résultat")
    p.add_argument("ids", nargs="*", help="ex. T1 T3 (par défaut : tous)")
    p.add_argument("--headed", action="store_true", help="navigateur visible")
    p.add_argument("--max-lines", type=int, default=14, help="lignes d'erreur affichées par test")
    args = p.parse_args()

    files = sorted((f for f in GENERATED.glob("T*.spec.ts") if FILE_NAME.match(f.name)),
                   key=lambda f: int(FILE_NAME.match(f.name).group(1)))
    wanted = {i.upper() for i in args.ids}
    if wanted:
        files = [f for f in files if f.name.split(".")[0] in wanted]
    if not files:
        print(f"Aucun test trouvé dans {GENERATED}")
        return 2

    summary = []
    for f in files:
        test_id = f.name.split(".")[0]
        print("=" * 70)
        print(f"{test_id}  —  {test_title(f)}")
        print("=" * 70)
        proc = run_executor(f, args.headed)
        status, ms, error = parse(proc.stdout or "")
        if status is None:
            print("Résultat : IMPOSSIBLE À LIRE (l'exécuteur a planté avant de produire un résultat)")
            tail = "\n".join(((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()[-15:])
            print(tail)
            summary.append((test_id, "ERREUR", 0))
            continue
        print(f"Résultat : {LABELS[status]} en {ms / 1000:.1f} s")
        if status != "PASSED":
            shown = error.splitlines()[:args.max_lines]
            print("\nPourquoi :")
            print("\n".join("    " + l for l in shown))
            if len(error.splitlines()) > args.max_lines:
                print("    [...]")
            print(f"\nIndice : {hint_for(error)}")
        summary.append((test_id, status, ms))
        print()

    print("=" * 70)
    print("RÉCAPITULATIF")
    print("=" * 70)
    for test_id, status, ms in summary:
        mark = "OK " if status == "PASSED" else "KO "
        print(f"  {mark} {test_id:<5} {status:<7} {ms / 1000:>5.1f} s")
    passed = sum(1 for _, s, _ in summary if s == "PASSED")
    print(f"\n{passed}/{len(summary)} test(s) réussi(s)")
    return 0 if passed == len(summary) else 1


if __name__ == "__main__":
    raise SystemExit(main())