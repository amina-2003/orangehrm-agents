"""Agent 4 : validation déterministe d'un .spec.ts (aucun LLM)."""
import json
import re
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS_E2E = ROOT / "tests_e2e"
ARTIFACTS = ROOT / "artifacts"

ALLOWED_IMPORTS = {"@playwright/test"}
ASSERTION_RE = re.compile(r"\bexpect\s*\(")
TEST_RE = re.compile(r"\btest\s*(\.\w+)?\s*\(")
IMPORT_RE = re.compile(r"""(?:import\s[^;]*?from\s+|require\()\s*['"]([^'"]+)['"]""")


def check_imports(code: str) -> list[str]:
    errors = []
    modules = IMPORT_RE.findall(code)
    if "@playwright/test" not in modules:
        errors.append("Import manquant : '@playwright/test'")
    for m in modules:
        if m not in ALLOWED_IMPORTS:
            errors.append(f"Import non autorisé : '{m}'")
    return errors


def check_structure(code: str) -> list[str]:
    errors = []
    if not TEST_RE.search(code):
        errors.append("Aucun bloc test(...) trouvé")
    if not ASSERTION_RE.search(code):
        errors.append("Aucune assertion expect(...) trouvée")
    if re.search(r"waitForTimeout\s*\(", code):
        errors.append("waitForTimeout interdit (tests fragiles)")
    return errors


def check_tsc(spec_path: Path) -> list[str]:
    """Compile le fichier avec un tsconfig temporaire (compatible TS 5 et TS 6)."""
    tsc = TESTS_E2E / "node_modules" / ".bin" / ("tsc.cmd" if sys.platform == "win32" else "tsc")
    if not tsc.exists():
        return [f"tsc introuvable : {tsc} (lancer 'npm install' dans tests_e2e)"]

    options = {
        "target": "ES2022",
        "module": "esnext",
        "moduleResolution": "bundler",
        "strict": True,
        "esModuleInterop": True,
        "skipLibCheck": True,
        "noEmit": True,
    }
    if (TESTS_E2E / "node_modules" / "@types" / "node").exists():
        options["types"] = ["node"]

    tmp_cfg = TESTS_E2E / f"tsconfig.validate.{uuid.uuid4().hex[:8]}.json"
    tmp_cfg.write_text(
        json.dumps({"compilerOptions": options, "files": [str(spec_path.resolve())]}),
        encoding="utf-8",
    )
    try:
        proc = subprocess.run(
            [str(tsc), "-p", str(tmp_cfg)],
            cwd=TESTS_E2E, capture_output=True, text=True,
        )
    finally:
        tmp_cfg.unlink(missing_ok=True)

    if proc.returncode == 0:
        return []
    return [l for l in (proc.stdout + proc.stderr).splitlines() if l.strip()]


def validate_spec(spec_path) -> dict:
    spec_path = Path(spec_path)
    code = spec_path.read_text(encoding="utf-8")
    errors = {
        "imports": check_imports(code),
        "structure": check_structure(code),
        "tsc": check_tsc(spec_path),
    }
    return {
        "spec_path": str(spec_path),
        "valid": not any(errors.values()),
        "errors": errors,
    }


def validate_all(directory, report_name: str = "validation_report.json") -> list[dict]:
    reports = [validate_spec(p) for p in sorted(Path(directory).glob("*.spec.ts"))]
    ARTIFACTS.mkdir(exist_ok=True)
    (ARTIFACTS / report_name).write_text(
        json.dumps(reports, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return reports


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else TESTS_E2E / "fixtures")
    if not target.exists():
        print(f"Dossier introuvable : {target.resolve()}")
        sys.exit(2)
    reports = validate_all(target)
    if not reports:
        print(f"Aucun fichier *.spec.ts trouvé dans : {target.resolve()}")
        sys.exit(2)
    for r in reports:
        print(("OK  " if r["valid"] else "FAIL"), r["spec_path"])
        for kind, errs in r["errors"].items():
            for e in errs:
                print(f"   [{kind}] {e}")
    sys.exit(0 if all(r["valid"] for r in reports) else 1)