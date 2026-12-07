"""Agent 5 : Exécution.

Rôle (document d'architecture) : lancer les scripts validés avec Playwright Test et
collecter statut, durée, erreur, capture d'écran et trace. Aucun LLM : l'agent
observe, il ne juge pas.

Chaque script est lancé séparément : l'échec ou le plantage de l'un n'affecte pas les autres.
Le rapport JSON de Playwright est converti en `TestResult` :

    passed                      -> PASSED
    échec d'une assertion       -> FAILED   (message contenant expect(...))
    timeout, locator introuvable,
    plantage, test ignoré       -> ERROR

FAILED et ERROR déclenchent tous deux la réparation (Agent 6).

Usage :
    python -m agents.executor generated_tests/T1.spec.ts [--headed] [--save]
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable

import config
from schemas import GeneratedTest, TestResult, TestStatus, save_json

log = logging.getLogger(__name__)

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
Runner = Callable[[list[str], dict, Path, int], "subprocess.CompletedProcess[str]"]


def _default_runner(cmd: list[str], env: dict, cwd: Path, timeout: int):
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True,
                          timeout=timeout, encoding="utf-8", errors="replace")


def _clean(text: str | None, limit: int = 2000) -> str:
    return _ANSI.sub("", text or "").strip()[:limit]


def _walk_tests(suites: list[dict]):
    """Parcourt récursivement le rapport Playwright et produit chaque test."""
    for suite in suites or []:
        for spec in suite.get("specs", []):
            yield from spec.get("tests", [])
        yield from _walk_tests(suite.get("suites", []))


def _messages(result: dict) -> list[str]:
    """Tous les messages d'erreur d'un résultat, sans doublon. Playwright répartit l'information :
    pour un timeout, `errors[0]` dit seulement « Test timeout » et `errors[1]` donne le locator attendu
    (`waiting for getByRole(...)`), précieux pour l'Agent 6."""
    raw = [(result.get("error") or {}).get("message")] + [e.get("message") for e in result.get("errors", [])]
    seen: list[str] = []
    for m in (_clean(x, 4000) for x in raw if x):
        if m and m not in seen:
            seen.append(m)
    # `error` et `errors[0]` répètent souvent le même texte, le second avec l'extrait de code en plus :
    # on ne garde que la version la plus complète (sinon le message est doublé pour l'Agent 6).
    return [m for m in seen if not any(o != m and o.startswith(m) for o in seen)]


def _is_assertion(message: str) -> bool:
    """Échec d'assertion : la PREMIÈRE ligne commence par expect(...). On ne regarde pas le reste,
    car l'extrait de code qui suit un timeout peut contenir un expect(...) sans rapport."""
    first_line = message.strip().splitlines()[0] if message.strip() else ""
    return bool(re.match(r"(?:Error:\s*)?expect(?:\.\w+)?\(", first_line))


def _is_locator_error(message: str) -> bool:
    """Un expect(...) dont le locator est ambigu (« strict mode violation ») n'est pas un vrai échec
    d'assertion : le script est mal écrit, la valeur attendue n'a même pas été comparée -> ERROR."""
    return "strict mode violation" in message


def parse_report(report: dict, test: GeneratedTest, *, rel=lambda p: p) -> TestResult:
    """Convertit le rapport JSON de Playwright en `TestResult` pour un script."""
    base = dict(test_id=test.test_id, file_path=test.file_path, attempt=test.attempt)

    if report.get("errors"):                                   # erreur globale : compilation, config...
        return TestResult(**base, status=TestStatus.ERROR,
                          error_message=_clean(report["errors"][0].get("message")))

    results = [(t, t.get("results", [])[-1]) for t in _walk_tests(report.get("suites", [])) if t.get("results")]
    if not results:
        return TestResult(**base, status=TestStatus.ERROR, error_message="aucun test exécuté (fichier non trouvé ?)")

    duration = sum(int(r.get("duration", 0)) for _, r in results)
    failing = [r for _, r in results if r.get("status") != "passed"]
    screenshot = trace = None
    for _, r in results:
        for att in r.get("attachments", []):
            if att.get("path") and att.get("name") == "screenshot":
                screenshot = rel(att["path"])
            if att.get("path") and att.get("name") == "trace":
                trace = rel(att["path"])

    if not failing:
        return TestResult(**base, status=TestStatus.PASSED, duration_ms=duration)

    first = failing[0]
    messages = _messages(first)
    message = _clean("\n".join(messages))
    if first.get("status") == "skipped":
        status, message = TestStatus.ERROR, message or "test ignoré (skipped) : il ne vérifie rien"
    elif first.get("status") in ("timedOut", "interrupted"):
        status = TestStatus.ERROR
    else:                                                      # "failed" : assertion ou erreur d'action
        status = TestStatus.FAILED if any(_is_assertion(m) and not _is_locator_error(m) for m in messages) \
            else TestStatus.ERROR
    return TestResult(**base, status=status, duration_ms=duration, error_message=message or "échec sans message",
                      screenshot_path=screenshot, trace_path=trace)


class Executor:
    def __init__(self, *, e2e_dir: Path | None = None, output_dir: Path | None = None,
                 runner: Runner = _default_runner, timeout_s: int | None = None,
                 headed: bool = False, extra_env: dict | None = None):
        self.e2e_dir = Path(e2e_dir or config.E2E_DIR)
        self.output_dir = Path(output_dir or config.ARTIFACTS_DIR / "playwright")
        self.runner = runner
        self.timeout_s = timeout_s or (config.TEST_TIMEOUT_MS // 1000 + 90)
        self.headed = headed
        self.extra_env = extra_env or {}

    # -- API orchestrateur -------------------------------------------------- #
    def execute(self, tests: list[GeneratedTest]) -> list[TestResult]:
        results = []
        for test in tests:
            result = self._run_one(test)
            log.info("Exécution %s (tentative %d) : %s en %d ms", test.test_id, test.attempt,
                     result.status.value, result.duration_ms)
            results.append(result)
        return results

    # -- interne ------------------------------------------------------------ #
    def _resolve(self, path: str) -> Path:
        p = Path(path)
        return p if p.is_absolute() else config.ROOT_DIR / p

    def _rel(self, path: str) -> str:
        p = Path(path)
        return str(p.relative_to(config.ROOT_DIR)) if p.is_absolute() and p.is_relative_to(config.ROOT_DIR) else str(p)

    def _env(self, spec_dir: Path) -> dict:
        env = dict(os.environ)
        modules = str(self.e2e_dir / "node_modules")
        env.update({
            "ORANGEHRM_URL": config.ORANGEHRM_URL,
            "ORANGEHRM_USER": config.ORANGEHRM_USER,
            "ORANGEHRM_PASSWORD": config.ORANGEHRM_PASSWORD,
            "TEST_TIMEOUT_MS": str(config.TEST_TIMEOUT_MS),
            "PW_TEST_DIR": str(spec_dir),
            # Les scripts vivent dans generated_tests/, les modules Node dans tests_e2e/
            "NODE_PATH": modules + (os.pathsep + env["NODE_PATH"] if env.get("NODE_PATH") else ""),
            "PW_HEADED": "1" if self.headed else "0",
        })
        env.update(self.extra_env)
        return env

    def _run_one(self, test: GeneratedTest) -> TestResult:
        spec = self._resolve(test.file_path)
        base = dict(test_id=test.test_id, file_path=test.file_path, attempt=test.attempt)
        if not spec.exists():
            return TestResult(**base, status=TestStatus.ERROR, error_message=f"script introuvable : {spec}")

        npx = shutil.which("npx")
        if npx is None:
            return TestResult(**base, status=TestStatus.ERROR,
                              error_message="npx introuvable : installez Node.js (LTS) puis `npm install` dans tests_e2e")

        out = self.output_dir / f"{test.test_id}.r{test.attempt}"
        cmd = [npx, "--no-install", "playwright", "test", re.escape(spec.name),
               "--config", "playwright.config.ts", "--reporter=json", f"--output={out}"]
        try:
            proc = self.runner(cmd, self._env(spec.parent), self.e2e_dir, self.timeout_s)
        except subprocess.TimeoutExpired:
            return TestResult(**base, status=TestStatus.ERROR, duration_ms=self.timeout_s * 1000,
                              error_message=f"délai dépassé ({self.timeout_s} s) : exécution interrompue")

        try:
            report = json.loads(proc.stdout)
        except (json.JSONDecodeError, TypeError):
            tail = _clean((proc.stderr or "") + (proc.stdout or ""), 600)
            return TestResult(**base, status=TestStatus.ERROR,
                              error_message=f"rapport Playwright illisible (code {proc.returncode}) : {tail}")
        return parse_report(report, test, rel=self._rel)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    p = argparse.ArgumentParser(description="Agent 5 : exécuter des scripts .spec.ts")
    p.add_argument("files", nargs="+", type=Path)
    p.add_argument("--headed", action="store_true", help="afficher le navigateur")
    p.add_argument("--save", action="store_true", help=f"écrire {config.RESULTS_PATH.name}")
    args = p.parse_args()

    config.ensure_dirs()
    tests = [GeneratedTest(test_id=f.name.split(".")[0], verification_id="V", feature_id="F", file_path=str(f),
                           attempt=int(m.group(1)) if (m := re.search(r"\.r(\d+)\.spec\.ts$", f.name)) else 0)
             for f in args.files]
    results = Executor(headed=args.headed).execute(tests)
    for r in results:
        print(f"{r.test_id}: {r.status.value.upper()} ({r.duration_ms} ms)" + (f"\n    {r.error_message[:300]}" if r.error_message else ""))
    if args.save:
        save_json(results, config.RESULTS_PATH)
    raise SystemExit(0 if all(r.status == TestStatus.PASSED for r in results) else 1)


if __name__ == "__main__":
    main()