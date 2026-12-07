"""Interface d'audit : exécution réelle du pipeline et des tests, résultats réels.

    streamlit run app_audit.py

Rien n'est simulé : chaque résultat vient de `orchestrator.run`, de `agents.executor`
ou des fichiers écrits dans artifacts/.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import streamlit as st

st.set_page_config(page_title="Audit des tests E2E", layout="wide")

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

CONFIG_ERROR = None
try:
    import config
    ARTIFACTS = Path(config.ARTIFACTS_DIR)
    GENERATED = Path(config.GENERATED_DIR)
    ORANGEHRM_URL = str(config.ORANGEHRM_URL)
    LLM_PROVIDER = str(getattr(config, "LLM_PROVIDER", "?"))
    LLM_MODEL = str(getattr(config, "LLM_MODEL", "?"))
except Exception as exc:  # noqa: BLE001
    CONFIG_ERROR = str(exc)
    ARTIFACTS, GENERATED = ROOT / "artifacts", ROOT / "generated_tests"
    ORANGEHRM_URL, LLM_PROVIDER, LLM_MODEL = "", "?", "?"

from show_tests import FILE_NAME, hint_for, parse, run_executor, test_title  # noqa: E402

STAGES = ["explore", "analyze", "generate", "validate", "execute", "evaluate"]
STAGE_LABELS = {
    "explore": "Exploration (Agent 1)", "analyze": "Analyse (Agent 2)", "generate": "Génération (Agent 3)",
    "validate": "Validation (Agent 4)", "execute": "Exécution (Agent 5)", "evaluate": "Évaluation",
}
STATUS_LABELS = {"PASSED": "RÉUSSI", "FAILED": "ÉCHEC (assertion fausse)", "ERROR": "ERREUR (test non terminé)"}
META_PATH = ARTIFACTS / "audit_last_run.json"


# --------------------------------------------------------------------------- #
# Utilitaires
# --------------------------------------------------------------------------- #
def test_files() -> list[Path]:
    files = [f for f in GENERATED.glob("T*.spec.ts") if FILE_NAME.match(f.name)]
    return sorted(files, key=lambda f: int(FILE_NAME.match(f.name).group(1)))


def orangehrm_reachable() -> bool:
    if not ORANGEHRM_URL:
        return False
    try:
        url = ORANGEHRM_URL.rstrip("/") + "/web/index.php/auth/login"
        with urllib.request.urlopen(url, timeout=3) as r:
            return 200 <= r.status < 400
    except Exception:  # noqa: BLE001
        return False


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except Exception:  # noqa: BLE001
        return None


def find_screenshots(test_id: str, since: float) -> list[Path]:
    rx = re.compile(rf"(?<![A-Za-z0-9]){test_id}(?![0-9])", re.I)
    found = []
    for base in (ARTIFACTS, ROOT / "test-results"):
        if base.exists():
            for p in base.rglob("*.png"):
                if p.stat().st_mtime >= since - 2 and rx.search(str(p.relative_to(base))):
                    found.append(p)
    return sorted(found, key=lambda p: p.stat().st_mtime)[-3:]


def archive_generated_tests() -> int:
    files = list(GENERATED.glob("*.spec.ts"))
    if not files:
        return 0
    target = ROOT / f"generated_tests_archive_{datetime.now():%Y%m%d_%H%M%S}"
    target.mkdir()
    for f in files:
        shutil.move(str(f), str(target / f.name))
    return len(files)


# --------------------------------------------------------------------------- #
# Pipeline réel
# --------------------------------------------------------------------------- #
def run_pipeline(args: list[str]) -> tuple[int, list[str]]:
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    proc = subprocess.Popen([sys.executable, "-m", "orchestrator.run", *args], cwd=ROOT,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", bufsize=1, env=env)
    progress = st.progress(0.0, text="Démarrage du pipeline...")
    stage_box, log_box = st.empty(), st.empty()
    lines, done = [], []

    def render_stages():
        out = []
        for s in STAGES:
            if s in done:
                out.append(f"- ✅ {STAGE_LABELS[s]} : terminée")
            elif len(done) < len(STAGES) and s == STAGES[len(done)]:
                out.append(f"- ⏳ {STAGE_LABELS[s]} : en cours")
            else:
                out.append(f"- ▫️ {STAGE_LABELS[s]}")
        stage_box.markdown("\n".join(out))

    render_stages()
    for raw in proc.stdout:  # type: ignore[union-attr]
        line = raw.rstrip()
        lines.append(line)
        m = re.match(r"^→ (\w+)$", line.strip())
        if m and m.group(1) in STAGES and m.group(1) not in done:
            done.append(m.group(1))
            progress.progress(len(done) / len(STAGES), text=f"{len(done)}/{len(STAGES)} étapes terminées")
            render_stages()
        log_box.code("\n".join(lines[-60:]), language="text")
    code = proc.wait()
    progress.progress(1.0 if code == 0 else len(done) / len(STAGES),
                      text="Pipeline terminé" if code == 0 else f"Pipeline interrompu (code {code})")
    return code, lines


# --------------------------------------------------------------------------- #
# Rapport (lu dans les fichiers du dernier lancement)
# --------------------------------------------------------------------------- #
def report_text() -> str | None:
    saved = ARTIFACTS / "evaluation_report.json"
    if not saved.exists():
        return None
    try:
        from evaluator.evaluator import format_report
        from evaluator.metrics import EvaluationReport
        return format_report(EvaluationReport.model_validate_json(saved.read_text(encoding="utf-8")))
    except Exception as exc:  # noqa: BLE001
        return f"(rapport illisible : {exc})"


METRIC = re.compile(r"^(?P<name>.+?)\s{2,}(?P<val>\d+%|n/a)\s*(?:\((?P<n>\d+)/(?P<d>\d+)\))?\s*$")


def parse_metrics(text: str) -> list[tuple[str, str, str]]:
    out = []
    for line in text.splitlines():
        if line.startswith("TEST"):
            break
        m = METRIC.match(line.strip())
        if m:
            detail = f"{m.group('n')}/{m.group('d')}" if m.group("n") else ""
            out.append((m.group("name").strip(), m.group("val"), detail))
    return out


def has_repair_agent() -> bool:
    p = ROOT / "agents" / "repairer.py"
    return p.exists() and "class Repairer" in p.read_text(encoding="utf-8", errors="replace")


def failure_detail(result: dict) -> str:
    for key in ("error", "error_message", "message", "failure", "details"):
        if result.get(key):
            return str(result[key])
    return ""


def show_report():
    text = report_text()
    state = read_json(ARTIFACTS / "run_state.json")
    if text is None or state is None:
        st.info("Aucun rapport : lancez d'abord le pipeline.")
        return

    meta = read_json(META_PATH)
    if meta:
        st.caption(f"Lancement lancé depuis cette interface le {meta.get('started')} — modèle : "
                   f"{meta.get('provider')} / {meta.get('model')} — fournisseur : {meta.get('base_host')} — "
                   f"durée : {meta.get('duration_s')} s")
    else:
        st.caption("Ces fichiers viennent d'un lancement fait hors de l'interface : le modèle utilisé n'est pas enregistré.")
    st.subheader(text.splitlines()[0] if text else "Métriques")

    metrics = parse_metrics(text)
    if metrics:
        cols = st.columns(len(metrics))
        for col, (name, val, detail) in zip(cols, metrics):
            col.metric(name, val, help=detail or None)
            if detail:
                col.caption(detail)
    if not has_repair_agent():
        st.warning("L'Agent 6 n'est pas branché : « Réparation validée » n'a pas de sens ici, ne la citez pas.")

    results, vals = state.get("results", []), {v["test_id"]: v for v in state.get("validations", [])}
    generated = {g["test_id"]: g for g in state.get("generated", [])}
    order = sorted(generated, key=lambda s: int(re.sub(r"\D", "", s) or 0))
    rows = []
    for tid in order:
        rs = [r for r in results if r.get("test_id") == tid]
        v = vals.get(tid)
        rows.append({
            "Test": tid,
            "Validation": ("valide" if v.get("valid") else "refusé") if v else "-",
            "1re exécution": rs[0].get("status", "?") if rs else "non exécuté",
            "Finale": rs[-1].get("status", "?") if rs else "non exécuté",
            "Régénérations": state.get("regen_attempts", {}).get(tid, 0),
            "Raisons de refus": " ; ".join(v.get("errors", []))[:200] if v else "",
        })
    st.markdown("**Résultat par test (lancement le plus récent)**")
    st.dataframe(rows, use_container_width=True, hide_index=True)

    failed = [r for r in results if str(r.get("status", "")).lower() not in ("passed", "")]
    for r in failed:
        with st.expander(f"{r.get('test_id')} — {r.get('status')}"):
            detail = failure_detail(r)
            if detail:
                st.code(detail, language="text")
                st.info(hint_for(detail))
            else:
                st.write("Message non stocké dans l'état : voir l'onglet « Exécuter les tests un par un ».")
            with st.expander("Données brutes du résultat"):
                st.json(r)

    extra = [f.name for f in test_files() if f.name.split(".")[0] not in generated]
    if extra:
        st.warning("Fichiers présents dans generated_tests/ mais absents de ce lancement (anciens lancements) : "
                   + ", ".join(extra))
    with st.expander("Rapport texte de l'évaluateur"):
        st.code(text, language="text")
    st.caption(f"Parcours du graphe : {' → '.join(state.get('trace', []))}")


# --------------------------------------------------------------------------- #
# Interface
# --------------------------------------------------------------------------- #
st.title("Audit des tests E2E — exécution réelle")
if CONFIG_ERROR:
    st.error(f"config.py illisible : {CONFIG_ERROR}")

with st.sidebar:
    st.header("Environnement")
    base_host = urlparse(os.getenv("OPENAI_BASE_URL") or "").netloc or "(valeur par défaut du client)"
    st.write(f"**Modèle :** {LLM_MODEL}")
    st.write(f"**Fournisseur :** {LLM_PROVIDER}")
    st.write(f"**Hôte API :** {base_host}")
    st.write("**Clé API :** " + ("renseignée" if os.getenv("LLM_API_KEY") else "MANQUANTE"))
    ok = orangehrm_reachable()
    st.write(f"**OrangeHRM :** {'joignable' if ok else 'INJOIGNABLE'}  \n`{ORANGEHRM_URL}`")
    if not ok:
        st.error("OrangeHRM ne répond pas : démarrez Apache/MySQL puis rechargez la page.")
    st.divider()
    st.header("Options du lancement")
    label = st.text_input("Étiquette", value="audit")
    use_rag = st.checkbox("Activer le RAG", value=False,
                          help="Nécessite une base ingérée (python -m rag.ingest)")
    stability = st.number_input("Exécutions pour la stabilité", min_value=1, max_value=5, value=1,
                                help="1 = pas de mesure de stabilité ; 3 = mesure finale")
    archive = st.checkbox("Archiver les anciens tests avant le lancement", value=True,
                          help="Déplace generated_tests/*.spec.ts vers un dossier d'archive (rien n'est supprimé)")

tab_run, tab_exec, tab_report = st.tabs(["Lancer le pipeline", "Exécuter les tests un par un", "Dernier rapport"])

with tab_run:
    st.write("Lance `orchestrator.run` pour de vrai : exploration d'OrangeHRM, appels au modèle, génération, "
             "validation, exécution dans un navigateur et évaluation. La durée dépend du modèle.")
    if st.button("Lancer le pipeline réel", type="primary", disabled=not ok):
        if archive:
            n = archive_generated_tests()
            if n:
                st.info(f"{n} ancien(s) test(s) archivé(s).")
        args = ["--label", label, "--stability-runs", str(int(stability))] + ([] if use_rag else ["--no-rag"])
        st.code("python -m orchestrator.run " + " ".join(args), language="powershell")
        started = datetime.now()
        t0 = time.time()
        code, lines = run_pipeline(args)
        duration = round(time.time() - t0)
        META_PATH.parent.mkdir(exist_ok=True)
        META_PATH.write_text(json.dumps({
            "started": f"{started:%Y-%m-%d %H:%M:%S}", "duration_s": duration, "returncode": code,
            "label": label, "provider": LLM_PROVIDER, "model": LLM_MODEL, "base_host": base_host, "args": args,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        if code == 0:
            st.success(f"Pipeline terminé en {duration} s.")
            show_report()
        else:
            st.error(f"Le pipeline s'est arrêté avec le code {code}. Dernières lignes ci-dessus.")

with tab_exec:
    files = test_files()
    if not files:
        st.info(f"Aucun test dans {GENERATED}.")
    else:
        names = [f.name.split(".")[0] for f in files]
        chosen = st.multiselect("Tests à exécuter", names, default=names)
        headed = st.checkbox("Afficher le navigateur pendant l'exécution", value=False)
        if st.button("Exécuter les tests sélectionnés", disabled=not ok):
            summary = []
            start_all = time.time()
            for f in files:
                tid = f.name.split(".")[0]
                if tid not in chosen:
                    continue
                with st.container(border=True):
                    st.markdown(f"**{tid}** — {test_title(f)}")
                    with st.spinner(f"Exécution de {tid}..."):
                        t_start = time.time()
                        proc = run_executor(f, headed)
                        status, ms, error = parse(proc.stdout or "")
                    if status is None:
                        st.error("Résultat illisible : l'exécuteur a planté avant de produire un résultat.")
                        st.code(((proc.stdout or "") + "\n" + (proc.stderr or ""))[-1500:], language="text")
                        summary.append({"Test": tid, "Résultat": "ILLISIBLE", "Durée (s)": 0})
                        continue
                    msg = f"{STATUS_LABELS[status]} en {ms / 1000:.1f} s"
                    (st.success if status == "PASSED" else st.error if status == "FAILED" else st.warning)(msg)
                    if status != "PASSED":
                        st.markdown("**Pourquoi :**")
                        st.code(error[:2500], language="text")
                        st.info(hint_for(error))
                        shots = find_screenshots(tid, t_start)
                        if shots:
                            st.image([str(p) for p in shots], caption=[p.name for p in shots], width=420)
                        else:
                            st.caption("Aucune capture d'écran retrouvée pour ce test.")
                    with st.expander("Voir le script exécuté"):
                        st.code(f.read_text(encoding="utf-8", errors="replace"), language="typescript")
                    summary.append({"Test": tid, "Résultat": status, "Durée (s)": round(ms / 1000, 1)})
            if summary:
                st.subheader("Récapitulatif")
                st.dataframe(summary, use_container_width=True, hide_index=True)
                passed = sum(1 for r in summary if r["Résultat"] == "PASSED")
                st.metric("Tests réussis", f"{passed}/{len(summary)}")
                st.caption(f"Durée totale : {round(time.time() - start_all)} s. "
                           "Cette exécution relance les scripts : elle ne modifie pas les métriques du pipeline.")

with tab_report:
    show_report()