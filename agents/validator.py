"""Agent 4 : Validation.

Rôle (document d'architecture) : contrôler un script avant son exécution, sans LLM.
Cinq contrôles, un `ValidationCheck` chacun :

- structure  : fichier présent, import de Playwright, au moins un `test(...)` ;
- syntax     : compilation TypeScript (`tsc`), erreurs attribuées au bon fichier ;
- imports    : seules les importations autorisées (Playwright et l'aide de connexion) ;
- locators   : pas de XPath ni de `waitForTimeout`, et chaque nom utilisé dans
               `getByRole` / `getByPlaceholder` / `getByLabel` existe dans le snapshot de l'Agent 1 ;
- assertions : au moins une assertion « web-first », pas de expect(true), pas de test.skip.

NOTE : la règle « un script réparé ne peut pas perdre ou affaiblir une assertion de l'original »
sera rétablie quand l'Agent 6 (repairer) existera.

Un script refusé retourne un `ValidationReport` avec les erreurs : l'orchestrateur le
renvoie à l'Agent 3 (ou à l'Agent 6 s'il s'agit d'une réparation), qui les reçoit en retour.

Usage :
    python -m agents.validator generated_tests/T1.spec.ts [autres fichiers...]
"""

from __future__ import annotations

import argparse
import logging
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable

import config
from schemas import (
    ExplorationResult,
    GeneratedTest,
    ValidationCheck,
    ValidationReport,
    load_json,
)

log = logging.getLogger(__name__)

ALLOWED_IMPORTS = {"@playwright/test", "../tests_e2e/helpers"}

_IMPORT = re.compile(r"""(?:^|\n)\s*import\s+(?:[^'"\n;]*?\s+from\s+)?['"]([^'"]+)['"]""")
_REQUIRE = re.compile(r"""\brequire\(\s*['"]([^'"]+)['"]\s*\)""")
_DYNAMIC_IMPORT = re.compile(r"\bimport\s*\(")
_TEST_CALL = re.compile(r"\btest(?:\.describe)?\s*\(")
_PW_IMPORT = re.compile(r"""import\s*\{[^}]*\btest\b[^}]*\}\s*from\s*['"]@playwright/test['"]""")
_ROLE_NAME = re.compile(r"""getByRole\(\s*['"][\w-]+['"]\s*,\s*\{[^}]*?\bname:\s*(['"])(.*?)(?<!\\)\1""")
_BY_TEXT_ATTR = re.compile(r"""getBy(?:Placeholder|Label)\(\s*(['"])(.*?)(?<!\\)\1""")
_FORBIDDEN = [
    (re.compile(r"waitForTimeout"), "waitForTimeout interdit : attendre une condition (assertion web-first)"),
    (re.compile(r"""locator\(\s*['"](?:xpath=|//)"""), "XPath interdit : utiliser getByRole / getByPlaceholder / getByLabel"),
    (re.compile(r"\bpage\.\$\$?\("), "page.$ / page.$$ interdits : utiliser les locators"),
    (re.compile(r"expect\(\s*await\b"), "expect(await ...) n'attend pas : utiliser une assertion web-first"),
    (re.compile(r"expect\(\s*(?:true|false|1|0)\s*\)"), "assertion sans valeur : expect(true) ne vérifie rien"),
    (re.compile(r"test\.(?:skip|fixme)|\.skip\("), "test ignoré (skip/fixme) : un test ignoré ne vérifie rien"),
]

# Erreurs récurrentes des scripts générés par un LLM sur OrangeHRM (chacune a fait échouer un vrai test)
_BAD_GOTO = re.compile(r"""page\.goto\(\s*['"](?!web/index\.php/|https?:)""")
_BARE_ROW = re.compile(r"""(?<!oxd-table-body )\.oxd-table-row\b""")
_INPUT_TEXT = re.compile(r"""expect\(\s*page\.getBy(?:Placeholder|Label)\([^)]*\)\s*\)\s*\.toHaveText\(""")
_ACCENT_IN_CHECK = re.compile(r"""(?:expect\(|getByText\(|toHaveText\(|toContainText\()[^\n]*[À-ÿ]""")
_UPGRADE = re.compile(r"""name:\s*['"]Upgrade""")
_QUALITY = [
    (_BAD_GOTO, "URL invalide : toute URL commence par 'web/index.php/' (ex. page.goto('web/index.php/pim/viewEmployeeList'))"),
    (_BARE_ROW, "locator('.oxd-table-row') désigne aussi la ligne d'en-tête : utiliser '.oxd-table-body .oxd-table-row'"),
    (_INPUT_TEXT, "un champ de saisie se vérifie avec toHaveValue, pas toHaveText"),
    (_ACCENT_IN_CHECK, "texte français dans une vérification : l'interface d'OrangeHRM est en anglais"),
    (_UPGRADE, "le bouton « Upgrade » est une publicité, pas une fonctionnalité à tester"),
]

# Détection des assertions (remplace temporairement agents.repairer.assertion_signature)
_COMMENTS = re.compile(r"(?<!:)//[^\n]*|/\*.*?\*/", re.DOTALL)
_ASSERTION = re.compile(r"\bexpect(?:\.soft|\.poll)?\s*\([^;]*?\)\s*\.\s*(?:not\s*\.\s*)?to[A-Z]\w*\s*\(")_FILL_ON_TEXT = re.compile(
    r"getByText\([^)]*\)(?:\.\w+\([^)]*\))*\s*\.\s*(?:fill|pressSequentially|type|selectOption|check)\(")

def assertion_signature(code: str) -> list[str]:
    """Liste des assertions `expect(...).toXxx(` du script, commentaires ignorés."""
    clean = _COMMENTS.sub("", code)
    return [" ".join(m.group(0).split()) for m in _ASSERTION.finditer(clean)]


class ValidatorSetupError(RuntimeError):
    """tsc est introuvable ou inutilisable : l'environnement Node n'est pas prêt."""


def _norm(text: str) -> str:
    return " ".join(text.replace("\\'", "'").replace('\\"', '"').lower().split())


def _names_in_snapshot(exploration: ExplorationResult | None) -> set[str]:
    if exploration is None:
        return set()
    names = set()
    for page in exploration.pages:
        names.update(_norm(h) for h in page.headings)
        for el in page.elements:
            names.add(_norm(el.name))
            if el.attributes.get("placeholder"):
                names.add(_norm(el.attributes["placeholder"]))
    return {n for n in names if n}


def _known(name: str, names: set[str]) -> bool:
    """Playwright cherche le texte demandé DANS le nom accessible : `n in k`, pas l'inverse."""
    n = _norm(name)
    return not n or any(n in k for k in names)


def _placeholders_in_snapshot(exploration: ExplorationResult | None) -> set[str]:
    if exploration is None:
        return set()
    return {_norm(el.attributes["placeholder"]) for page in exploration.pages for el in page.elements
            if el.attributes.get("placeholder")}


class Validator:
    def __init__(self, *, e2e_dir: Path | None = None, generated_dir: Path | None = None,
                 exploration_provider: Callable[[], ExplorationResult | None] | None = None,
                 tsc_runner: Callable[[], dict[str, list[str]]] | None = None):
        self.e2e_dir = Path(e2e_dir or config.E2E_DIR)
        self.generated_dir = Path(generated_dir or config.GENERATED_DIR)
        self._exploration_provider = exploration_provider
        self._tsc_runner = tsc_runner or self._run_tsc
        self.errors: dict[str, list[str]] = {}   # test_id -> erreurs du dernier contrôle (retour vers l'Agent 3)
        self._placeholders: set[str] = set()

    # -- API orchestrateur ----------------------------------------------------- #
    def validate(self, tests: list[GeneratedTest]) -> list[ValidationReport]:
        if not tests:
            return []
        exploration = self._exploration()
        names = _names_in_snapshot(exploration)
        self._placeholders = _placeholders_in_snapshot(exploration)
        tsc_errors = self._tsc_runner() if any(self._resolve(t.file_path).exists() for t in tests) else {}

        reports = []
        for test in tests:
            report = self._validate_one(test, names, exploration is not None, tsc_errors)
            self.errors[test.test_id] = report.errors
            reports.append(report)
            log.info("Validation %s : %s", test.test_id, "OK" if report.valid else f"refusé ({len(report.errors)} erreur(s))")
        return reports

    # -- contrôles ------------------------------------------------------------- #
    def _resolve(self, path: str) -> Path:
        p = Path(path)
        return p if p.is_absolute() else config.ROOT_DIR / p

    def _exploration(self) -> ExplorationResult | None:
        try:
            if self._exploration_provider:
                return self._exploration_provider()
            if config.SNAPSHOT_PATH.exists():
                return load_json(ExplorationResult, config.SNAPSHOT_PATH)
        except Exception as exc:
            log.warning("Snapshot illisible (%s) : contrôle des locators allégé", exc)
        return None

    def _validate_one(self, test: GeneratedTest, names: set[str], has_snapshot: bool,
                      tsc_errors: dict[str, list[str]]) -> ValidationReport:
        path = self._resolve(test.file_path)
        code = path.read_text(encoding="utf-8") if path.exists() else None

        checks = [self._structure(code),
                  self._syntax(path, code, tsc_errors),
                  self._imports(code),
                  self._locators(code, names, has_snapshot),
                  self._assertions(code)]
        errors = [f"[{c.name}] {c.detail}" for c in checks if not c.passed]
        return ValidationReport(
            test_id=test.test_id, file_path=test.file_path, valid=not errors, checks=checks,
            errors=errors, assertion_count=len(assertion_signature(code)) if code else 0)

    @staticmethod
    def _check(name: str, problems: list[str]) -> ValidationCheck:
        return ValidationCheck(name=name, passed=not problems, detail=" ; ".join(problems))

    def _structure(self, code: str | None) -> ValidationCheck:
        if code is None:
            return self._check("structure", ["fichier introuvable"])
        problems = []
        if not code.strip():
            problems.append("fichier vide")
        if "GENERATION FAILED" in code:
            problems.append("la génération a échoué : " + code.strip().splitlines()[0][:150])
        if not _PW_IMPORT.search(code):
            problems.append("import { test, expect } from '@playwright/test' manquant")
        if not _TEST_CALL.search(code):
            problems.append("aucun test(...) trouvé")
        return self._check("structure", problems)

    def _syntax(self, path: Path, code: str | None, tsc_errors: dict[str, list[str]]) -> ValidationCheck:
        if code is None:
            return self._check("syntax", ["fichier introuvable"])
        return self._check("syntax", tsc_errors.get(path.name, [])[:5])

    def _imports(self, code: str | None) -> ValidationCheck:
        if code is None:
            return self._check("imports", ["fichier introuvable"])
        modules = _IMPORT.findall(code) + _REQUIRE.findall(code)
        problems = [f"importation non autorisée : {m}" for m in modules if m not in ALLOWED_IMPORTS]
        if _DYNAMIC_IMPORT.search(code):
            problems.append("import() dynamique non autorisé")
        return self._check("imports", problems)

    def _locators(self, code: str | None, names: set[str], has_snapshot: bool) -> ValidationCheck:
        if code is None:
            return self._check("locators", ["fichier introuvable"])
        problems = [message for pattern, message in _FORBIDDEN[:3] if pattern.search(code)]
        problems += [message for pattern, message in _QUALITY if pattern.search(code)]
        if has_snapshot:
            roles = [m.group(2) for m in _ROLE_NAME.finditer(code)]
            labels = [m.group(2) for m in _BY_TEXT_ATTR.finditer(code) if not m.group(0).startswith("getByPlaceholder")]
            holders = [m.group(2) for m in _BY_TEXT_ATTR.finditer(code) if m.group(0).startswith("getByPlaceholder")]
            problems += [f"locator absent du snapshot de l'interface : {u!r}"
                         for u in dict.fromkeys(roles + labels) if not _known(u, names)]
            problems += [f"getByPlaceholder({u!r}) : aucun champ n'a ce placeholder (voir la liste des éléments de la page)"
                         for u in dict.fromkeys(holders) if not _known(u, self._placeholders)]
        return self._check("locators", problems)

    def _assertions(self, code: str | None) -> ValidationCheck:
        if code is None:
            return self._check("assertions", ["fichier introuvable"])
        problems = [message for pattern, message in _FORBIDDEN[3:] if pattern.search(code)]
        if not assertion_signature(code):
            problems.append("aucune assertion : le test ne vérifie rien")
        # TODO (Agent 6) : pour un script réparé (test.attempt > 0), comparer avec l'original
        # et refuser toute assertion supprimée ou affaiblie.
        return self._check("assertions", problems)

    # -- tsc ----------------------------------------------------------------------- #
    def _run_tsc(self) -> dict[str, list[str]]:
        """Compile tout `generated_tests/` et retourne les erreurs par nom de fichier."""
        npx = shutil.which("npx")
        if npx is None:
            raise ValidatorSetupError("npx introuvable : installez Node.js (LTS) puis `npm install` dans tests_e2e")
        proc = subprocess.run([npx, "--no-install", "tsc", "-p", "tsconfig.json"], cwd=self.e2e_dir,
                              capture_output=True, text=True, timeout=180, encoding="utf-8", errors="replace")
        errors: dict[str, list[str]] = {}
        for line in (proc.stdout or "").splitlines():
            m = re.match(r"^(.+?)\((\d+),(\d+)\): error (TS\d+): (.*)$", line)
            if m:
                errors.setdefault(Path(m.group(1)).name, []).append(f"ligne {m.group(2)} {m.group(4)} : {m.group(5)}")
        if proc.returncode != 0 and not errors:
            tail = ((proc.stdout or "") + (proc.stderr or "")).strip()[-400:]
            raise ValidatorSetupError(
                f"tsc inutilisable dans {self.e2e_dir} (avez-vous lancé `npm install` ?) : {tail}")
        return errors


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    p = argparse.ArgumentParser(description="Agent 4 : valider des scripts .spec.ts")
    p.add_argument("files", nargs="+", type=Path)
    args = p.parse_args()
    tests = [GeneratedTest(test_id=f.name.split(".")[0], verification_id="V", feature_id="F", file_path=str(f),
                           attempt=1 if re.search(r"\.r\d+\.spec\.ts$", f.name) else 0) for f in args.files]
    failed = 0
    for report in Validator().validate(tests):
        print(f"{report.test_id}: {'VALIDE' if report.valid else 'REFUSÉ'}  ({report.assertion_count} assertion(s))")
        for error in report.errors:
            print("   ", error)
        failed += not report.valid
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()