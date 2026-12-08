"""Tests de défauts : exécution, preuves et rapport pour les développeurs.

    python run_defects.py          # tous les tests de generated_tests/defects
    python run_defects.py D1 D2    # certains seulement

Utilisé aussi par l'interface d'audit (app_audit.py).
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path

import config
from show_tests import hint_for, parse, run_executor

DEFECT_DIR = Path(config.GENERATED_DIR) / "defects"
EVIDENCE_DIR = Path(config.ARTIFACTS_DIR) / "dev_evidence"
REPORT = Path(config.ARTIFACTS_DIR) / "dev_report.md"

VERDICTS = {
    "APP_DEFECT": "DÉFAUT APPLICATIF DÉTECTÉ",
    "OK": "CONFORME",
    None: "INDÉTERMINÉ (le test n'a pas pu conclure : défaut du test ou de l'environnement)",
}
STATUS = {"PASSED": "réussi", "FAILED": "échec", "ERROR": "erreur", None: "non exécuté"}


def id_of(path: Path) -> str:
    return path.name.split("_")[0]


def defect_files(wanted: set[str] | None = None) -> list[Path]:
    files = sorted(DEFECT_DIR.glob("*.spec.ts"))
    if wanted:
        files = [f for f in files if id_of(f).upper() in {w.upper() for w in wanted}]
    return files


def read_evidence(test_id: str) -> dict | None:
    path = EVIDENCE_DIR / f"{test_id}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except Exception:  # noqa: BLE001
        return None


def run_one(path: Path, headed: bool = False) -> dict:
    """Exécute un test de défaut et retourne son résultat avec les preuves qu'il a écrites."""
    test_id = id_of(path)
    (EVIDENCE_DIR / f"{test_id}.json").unlink(missing_ok=True)   # évite de relire un résultat périmé
    t0 = time.time()
    proc = run_executor(path, headed)
    status, ms, error = parse(proc.stdout or "")
    if status is None:
        error = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[-1500:]
    return {"id": test_id, "file": path.name, "status": status, "ms": ms, "error": error,
            "evidence": read_evidence(test_id), "t0": t0, "saved_at": None}


def load_saved() -> list[dict]:
    """Preuves déjà écrites par un lancement précédent (sans relancer les tests)."""
    records = []
    for f in defect_files():
        test_id = id_of(f)
        ev = read_evidence(test_id)
        if ev is None:
            continue
        saved_at = datetime.fromtimestamp((EVIDENCE_DIR / f"{test_id}.json").stat().st_mtime)
        records.append({"id": test_id, "file": f.name, "status": None, "ms": 0, "error": "",
                        "evidence": ev, "t0": None, "saved_at": f"{saved_at:%Y-%m-%d %H:%M:%S}"})
    return records


def build_report(records: list[dict]) -> str:
    lines = [
        "# Rapport pour les développeurs",
        "",
        f"Généré le {datetime.now():%Y-%m-%d %H:%M:%S} — application testée : {config.ORANGEHRM_URL}",
        "",
        "| Test | Verdict | Origine | Exécution |",
        "|---|---|---|---|",
    ]
    for r in records:
        ev = r["evidence"] or {}
        lines.append(f"| {r['id']} | {VERDICTS[ev.get('verdict')]} | {ev.get('origin', '-')} | {STATUS[r['status']]} |")
    lines.append("")
    for r in records:
        ev = r["evidence"]
        lines += [f"## {r['id']} — {(ev or {}).get('title', r['file'])}", ""]
        if ev is None:
            lines += [
                "Le test n'a pas produit de preuve : il s'est arrêté avant de conclure.",
                "Ce n'est pas, à ce stade, un défaut de l'application (script, locator ou environnement à vérifier).",
                "",
                "```text",
                (r["error"] or "(aucun message)")[:1500],
                "```",
                f"Indice : {hint_for(r['error'] or '')}",
                "",
            ]
            continue
        evidence_lines = [f"- {e}" for e in ev.get("evidence", [])] or ["- (aucune)"]
        lines += [
            f"- **Verdict :** {VERDICTS[ev.get('verdict')]}",
            f"- **Origine :** {ev.get('origin', '-')}",
            f"- **Observé :** {ev.get('observed', '-')}",
            "",
            "**Preuves**",
            "",
            *evidence_lines,
            "",
        ]
        if ev.get("verdict") == "APP_DEFECT":
            lines += [
                f"**Pourquoi c'est un problème :** {ev.get('explanation', '')}",
                "",
                f"**Piste de correction :** {ev.get('suggestion', '')}",
                "",
            ]
    return "\n".join(lines)


def write_report(records: list[dict]) -> Path:
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(build_report(records), encoding="utf-8")
    return REPORT


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    wanted = {a.upper() for a in sys.argv[1:]}
    files = defect_files(wanted or None)
    if not files:
        print(f"Aucun test de défaut dans {DEFECT_DIR}")
        return 2
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    records = []
    for f in files:
        print(f"Exécution de {id_of(f)} ...")
        r = run_one(f)
        records.append(r)
        verdict = VERDICTS[(r["evidence"] or {}).get("verdict")]
        print(f"  -> {verdict} (exécution : {STATUS[r['status']]}, {r['ms'] / 1000:.1f} s)")
    print(f"\nRapport écrit : {write_report(records)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())