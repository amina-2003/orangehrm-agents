"""Démo de présentation : workflow multi-agents + tableau de bord HTML.

Le générateur est SIMULÉ : il « génère » en lisant les scripts prêts de `reference_tests/`.
Sont RÉELS : l'orchestrateur (LangGraph), l'Agent 1 (exploration), l'Agent 5 (exécution Playwright dans le
navigateur) et l'Évaluateur (métriques). Le tableau de bord indique pour chaque agent s'il est réel ou simulé.

    python -m demo_presentation                  # démo complète, ouvre le rapport à la fin
    python -m demo_presentation --pause          # s'arrête après chaque agent (pour commenter en direct)
    python -m demo_presentation --stability-runs 3   # mesure aussi la stabilité (plus long)
    python -m demo_presentation --dry-run        # répétition à blanc : sans navigateur ni OrangeHRM
    python -m demo_presentation --no-explore     # réutilise le dernier snapshot au lieu d'explorer
"""

from __future__ import annotations

import argparse
import base64
import difflib
import html
import json
import os
import re
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path

import config
import schemas
from evaluator.evaluator import Evaluator
from orchestrator.fakes import make_fake_agents
from orchestrator.graph import run_pipeline

REF = "reference_tests"
# test -> fonctionnalité (F1 liste, F2 recherche, F3 ajout, F4 modification)
FEATURE_OF = {"T1": "F1", "T2": "F1", "T3": "F2", "T4": "F2", "T5": "F2", "T6": "F2",
              "T7": "F3", "T8": "F3", "T9": "F3", "T10": "F4", "T11": "F4", "T12": "F2"}
HEAL = "T12"      # test au locator obsolète ; sa version réparée est `T12.r1.spec.ts`

# clé, numéro, nom, rôle (une ligne), couleur
AGENTS = {
    "explore": ("1", "Explorer", "Observe l'interface réelle : DOM, rôles ARIA, libellés", "#2563eb"),
    "analyze": ("2", "Analyste", "Choisit les fonctionnalités et les vérifications à tester", "#16a34a"),
    "generate": ("3", "Générateur", "Produit les scripts Playwright (.spec.ts)", "#7c3aed"),
    "validate": ("4", "Validateur", "Contrôle les scripts avant exécution", "#0d9488"),
    "execute": ("5", "Exécuteur", "Lance les scripts dans un vrai navigateur", "#ea580c"),
    "repair": ("6", "Réparateur", "Corrige un test cassé en gardant ses assertions", "#0891b2"),
    "evaluate": ("É", "Évaluateur", "Calcule les métriques (module déterministe, sans LLM)", "#4d7c0f"),
}
C = {"b": "\033[1m", "d": "\033[2m", "g": "\033[32m", "y": "\033[33m", "c": "\033[36m", "r": "\033[31m", "0": "\033[0m"}


# --------------------------------------------------------------------------- #
# Lecture des scripts prêts
# --------------------------------------------------------------------------- #
def read_ref(name: str) -> str:
    return (config.ROOT_DIR / REF / name).read_text(encoding="utf-8")


def title_of(test_id: str) -> str:
    m = re.search(r"test\('((?:[^'\\]|\\.)*)'", read_ref(f"{test_id}.spec.ts"))
    title = m.group(1).replace("\\'", "'") if m else test_id
    return re.sub(r"^T\d+:\s*", "", title)


# --------------------------------------------------------------------------- #
# Suivi des agents : narration dans le terminal + données pour le tableau de bord
# --------------------------------------------------------------------------- #
class Recorder:
    def __init__(self, modes: dict[str, str], pause: bool):
        self.modes, self.pause = modes, pause
        self.events: list[dict] = []
        self.results: list[schemas.TestResult] = []
        self.calls: dict[str, int] = {}

    def wrap(self, key: str, fn, summarize):
        num, name, role, _ = AGENTS[key]

        def inner(*args, **kwargs):
            self.calls[key] = self.calls.get(key, 0) + 1
            mode = self.modes[key]
            tag = f"{C['g']}RÉEL{C['0']}" if mode == "réel" else f"{C['y']}{mode.upper()}{C['0']}"
            again = f" {C['d']}(passage {self.calls[key]}){C['0']}" if self.calls[key] > 1 else ""
            print(f"\n{C['b']}{C['c']}▶ Agent {num} — {name}{C['0']} [{tag}]{again}\n  {C['d']}{role}{C['0']}")
            t0 = time.perf_counter()
            out = fn(*args, **kwargs)
            duration = time.perf_counter() - t0
            summary = summarize(out)
            self.events.append({"key": key, "mode": self.modes[key], "duration": duration, "summary": summary,
                                "pass": self.calls[key]})
            print(f"  {C['g']}✔{C['0']} {summary}  {C['d']}({duration:.1f} s){C['0']}")
            if self.pause:
                input(f"  {C['d']}⏎ Entrée pour continuer…{C['0']}")
            return out
        return inner


def count_status(results) -> str:
    n = {s: sum(1 for r in results if r.status.value == s) for s in ("passed", "failed", "error")}
    return f"{n['passed']} réussi(s), {n['failed']} échoué(s), {n['error']} en erreur"


# --------------------------------------------------------------------------- #
# Agents simulés
# --------------------------------------------------------------------------- #
def make_agents(args, recorder: Recorder, label: str):
    agents = make_fake_agents()

    def explore(request):
        if args.no_explore or args.dry_run:
            snap = config.ARTIFACTS_DIR / "pim_snapshot.json"
            snap = snap if snap.exists() else config.ROOT_DIR / "fixtures" / "pim_snapshot.json"
            return schemas.ExplorationResult.model_validate(json.loads(snap.read_text(encoding="utf-8-sig")))
        from agents.explorer import run_exploration
        return run_exploration()

    def analyze(exploration, request):
        features = [schemas.Feature(id=f"F{i}", name=n) for i, n in enumerate(request.scope, 1)]
        verifs = [schemas.Verification(id="V" + t[1:], feature_id=f, title=title_of(t), steps=["voir le script"],
                                       expected="voir le script") for t, f in FEATURE_OF.items()]
        return schemas.AnalysisResult(features=features, verifications=verifs)

    def generate(analysis, request, todo):
        return [schemas.GeneratedTest(test_id="T" + v.id[1:], verification_id=v.id, feature_id=v.feature_id,
                                      file_path=f"{REF}/T{v.id[1:]}.spec.ts", attempt=0) for v in todo]

    def validate(tests):
        return [schemas.ValidationReport(test_id=t.test_id, file_path=t.file_path, valid=True, errors=[])
                for t in tests]

    def repair(failures, tests):
        """Réparation simulée : T12 reçoit sa version corrigée (seul le locator change) ; les autres sont relancés."""
        out = []
        for f in failures:
            t = tests[f.test_id]
            update = {"attempt": t.attempt + 1}
            if f.test_id == HEAL and t.attempt == 0:
                update["file_path"] = f"{REF}/{HEAL}.r1.spec.ts"
            out.append(t.model_copy(update=update))
        return out

    if args.dry_run:
        def raw_execute(tests):
            out = []
            for t in tests:
                broken = t.test_id == HEAL and t.attempt == 0
                out.append(schemas.TestResult(
                    test_id=t.test_id, file_path=t.file_path, attempt=t.attempt,
                    status=schemas.TestStatus.ERROR if broken else schemas.TestStatus.PASSED,
                    duration_ms=10000 if broken else 3000 + 400 * len(t.test_id),
                    error_message=("Test timeout of 10000ms exceeded.\nCall log:\n  - waiting for "
                                   "getByRole('button', { name: 'Find', exact: true })") if broken else None))
            return out
    else:
        from agents.executor import Executor
        raw_execute = Executor().execute

    def execute(tests):
        results = raw_execute(tests)
        recorder.results.extend(r for r in results if r.run_index == 0)
        for r in results:
            if r.run_index == 0:
                color = {"passed": C["g"], "failed": C["r"], "error": C["y"]}[r.status.value]
                print(f"    {r.test_id:<4} {color}{r.status.value:<7}{C['0']} {r.duration_ms / 1000:5.1f} s"
                      f"  {C['d']}{title_of(r.test_id)}{C['0']}")
        return results

    # Affectation par NOM : l'ordre des champs d'AgentSet peut varier selon la version du projet.
    w = recorder.wrap
    agents.explore = w("explore", explore, lambda r: f"{len(r.pages)} pages, {sum(len(p.elements) for p in r.pages)} éléments")
    agents.analyze = w("analyze", analyze, lambda r: f"{len(r.features)} fonctionnalités, {len(r.verifications)} vérifications")
    agents.generate = w("generate", generate, lambda r: f"{len(r)} scripts prêts à l'emploi")
    agents.validate = w("validate", validate, lambda r: f"{sum(1 for v in r if v.valid)}/{len(r)} scripts valides")
    agents.execute = w("execute", execute, count_status)
    agents.repair = w("repair", repair, lambda r: f"{len(r)} script(s) à réexécuter ({', '.join(t.test_id for t in r)})")
    evaluator = Evaluator(label=label, execute=raw_execute, stability_runs=args.stability_runs,
                          generated_dir=config.ROOT_DIR / REF)
    agents.evaluate = w("evaluate", evaluator.evaluate,
                        lambda m: (f"1re exéc. {m.success_rate.value:.0%} · réparation {m.repair_rate.value:.0%} · "
                               f"couverture {m.coverage.value:.0%}" if m.repair_rate.value is not None else
                               f"1re exéc. {m.success_rate.value:.0%} · couverture {m.coverage.value:.0%}"))
    return agents


# --------------------------------------------------------------------------- #
# Tableau de bord HTML
# --------------------------------------------------------------------------- #
CSS = """
:root{--bg:#f4f6fb;--card:#fff;--ink:#0f172a;--muted:#64748b;--line:#e2e8f0;--ok:#16a34a;--ko:#dc2626;--warn:#ea580c}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:"Segoe UI",system-ui,sans-serif}
header{background:#0f2a4a;color:#fff;padding:28px 40px}header h1{margin:0 0 6px;font-size:26px}
header p{margin:0;color:#cbd5e1;font-size:14px}
main{max-width:1240px;margin:0 auto;padding:8px 40px 60px}
h2{font-size:19px;margin:34px 0 12px;display:flex;align-items:center;gap:10px}
h2 small{font-weight:400;color:var(--muted);font-size:13px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(176px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.card .v{font-size:30px;font-weight:700;line-height:1.1}.card .l{color:var(--muted);font-size:13px;margin-top:4px}
.card .n{color:var(--muted);font-size:12px}.card.big{border-width:2px}
.orch{background:#0f2a4a;color:#fff;border-radius:12px;padding:12px 18px;margin-bottom:12px;font-size:14px;display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
.flow{display:flex;flex-wrap:wrap;gap:8px;align-items:stretch}.arrow{align-self:center;color:#94a3b8;font-size:20px}
.node{flex:1 1 150px;background:var(--card);border:1px solid var(--line);border-top:5px solid var(--c);border-radius:10px;padding:12px}
.node .t{font-weight:700;font-size:15px}.node .r{color:var(--muted);font-size:12px;margin:4px 0 8px;min-height:32px}
.node .s{font-size:13px}.node .m{color:var(--muted);font-size:12px;margin-top:6px}
.badge{display:inline-block;font-size:11px;font-weight:700;padding:2px 8px;border-radius:99px;margin-left:6px}
.badge.réel{background:#dcfce7;color:#166534}.badge.simulé,.badge.snapshot{background:#fef3c7;color:#92400e}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}
th,td{padding:9px 12px;text-align:left;border-bottom:1px solid var(--line);font-size:14px;vertical-align:top}
th{background:#f1f5f9;font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
tr.feat td{background:#eef2ff;font-weight:700;color:#3730a3}
.pill{display:inline-block;padding:2px 10px;border-radius:99px;font-size:12px;font-weight:700;color:#fff}
.passed{background:var(--ok)}.failed{background:var(--ko)}.error{background:var(--warn)}.none{background:#94a3b8}
details{margin-top:6px}summary{cursor:pointer;color:#2563eb;font-size:13px}
pre{background:#0f172a;color:#e2e8f0;padding:12px 14px;border-radius:8px;overflow:auto;font-size:12.5px;margin:8px 0;white-space:pre-wrap}
pre.diff{background:#fff;color:var(--ink);border:1px solid var(--line)}
.add{background:#dcfce7;display:block}.del{background:#fee2e2;display:block}.ctx{display:block;color:#475569}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:16px}@media(max-width:900px){.cols{grid-template-columns:1fr}}
.panel{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}
.panel img{max-width:100%;border:1px solid var(--line);border-radius:8px}
.note{background:#fffbeb;border:1px solid #fde68a;border-radius:10px;padding:12px 16px;font-size:13px;color:#78350f;margin-top:30px}
.ok{color:var(--ok);font-weight:700}.muted{color:var(--muted)}
"""


def pct(m) -> str:
    return "n/a" if not m or m.get("value") is None else f"{m['value'] * 100:.0f} %"


def frac(m) -> str:
    return f"{m['numerator']}/{m['denominator']}" if m else ""


def esc(x) -> str:
    return html.escape(str(x))


def image_tag(path: str | None) -> str:
    if not path:
        return ""
    p = config.ROOT_DIR / path
    if not p.exists():
        return ""
    return f'<img alt="capture" src="data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}">'


def diff_html(before: str, after: str) -> str:
    lines = []
    for line in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=1):
        if line.startswith(("---", "+++", "@@")):
            continue
        cls = {"+": "add", "-": "del"}.get(line[:1], "ctx")
        lines.append(f'<span class="{cls}">{esc(line)}</span>')
    return "<pre class='diff'>" + "".join(lines) + "</pre>"


def expects(code: str) -> list[str]:
    return [l.strip() for l in code.splitlines() if "expect(" in l]


def render(rec: Recorder, report: dict, label: str, total_s: float) -> str:
    m, per = report["metrics"], report["per_test"]
    first = {}                                      # 1re exécution de chaque test
    for r in rec.results:
        if r.attempt == 0:
            first.setdefault(r.test_id, r)
    reached = {t["test_id"]: t for t in per}
    scope = schemas.TestRequest(base_url="").scope

    # --- bandeau des métriques
    cards = [("Scripts valides", m["valid_rate"]), ("Réussite (1re exécution)", m["success_rate"]),
             ("Réparation validée", m["repair_rate"]), ("Couverture du périmètre", m["coverage"])]
    html_cards = "".join(
        f'<div class="card"><div class="v">{pct(v)}</div><div class="l">{n}</div><div class="n">{frac(v)}</div></div>'
        for n, v in cards)
    stab = m.get("stability")
    html_cards += (f'<div class="card"><div class="v">{"n/a" if stab is None else f"{stab * 100:.0f} %"}</div>'
                   f'<div class="l">Stabilité</div><div class="n">{"non mesurée" if stab is None else "résultats identiques"}</div></div>')
    big = (f'<div class="card big" style="border-color:var(--ok)"><div class="v ok">{pct(report["final_success"])}</div>'
           f'<div class="l">Réussite finale (après réparation)</div><div class="n">{frac(report["final_success"])}</div></div>'
           f'<div class="card big" style="border-color:var(--ok)"><div class="v ok">{pct(report["coverage_passing"])}</div>'
           f'<div class="l">Couverture réussie</div><div class="n">{frac(report["coverage_passing"])}</div></div>')

    # --- workflow
    nodes = []
    order = ["explore", "analyze", "generate", "validate", "execute", "repair", "evaluate"]
    for i, key in enumerate(order):
        num, name, role, color = AGENTS[key]
        evs = [e for e in rec.events if e["key"] == key]
        mode = rec.modes[key]
        if evs:
            summ = esc(evs[-1]["summary"]) if key != "execute" else esc(evs[0]["summary"])
            meta = f'{len(evs)} passage(s) · {sum(e["duration"] for e in evs):.1f} s'
        else:
            summ, meta = '<span class="muted">non sollicité</span>', ""
        nodes.append(f'<div class="node" style="--c:{color}"><div class="t">{num} · {name}'
                     f'<span class="badge {mode.split()[0]}">{mode.upper()}</span></div>'
                     f'<div class="r">{esc(role)}</div><div class="s">{summ}</div><div class="m">{meta}</div></div>')
        if i < len(order) - 1:
            nodes.append('<div class="arrow">→</div>')
    loops = rec.calls.get("repair", 0)
    orch = (f'<div class="orch"><span><b>Orchestrateur (LangGraph)</b> — enchaîne les agents, borne les reprises '
            f'(max {config.MAX_REPAIR_ATTEMPTS if hasattr(config, "MAX_REPAIR_ATTEMPTS") else 2} réparations)</span>'
            f'<span>Parcours : {" → ".join(e["key"] for e in rec.events)}</span></div>')
    flow = orch + f'<div class="flow">{"".join(nodes)}</div>'
    if loops:
        flow += (f'<p class="muted">Boucle de réparation parcourue {loops} fois : échec → réparer → '
                 f'valider → réexécuter, jusqu\'au succès ou à la limite de tentatives.</p>')

    # --- tableau des tests par fonctionnalité
    rows = []
    for fid in sorted({f for f in FEATURE_OF.values()}):
        rows.append(f'<tr class="feat"><td colspan="6">{fid} — {esc(scope[int(fid[1:]) - 1])}</td></tr>')
        for tid in sorted((t for t, f in FEATURE_OF.items() if f == fid), key=lambda t: int(t[1:])):
            info = reached.get(tid, {})
            r0 = first.get(tid)
            ini, fin = info.get("initial", "none"), info.get("final", "none")
            err = ""
            if r0 and r0.error_message:
                err = (f'<details><summary>Voir l\'erreur</summary><pre>{esc(r0.error_message[:1500])}</pre>'
                       f'{image_tag(r0.screenshot_path)}</details>')
            stable = info.get("stable")
            rows.append(
                f'<tr><td><b>{tid}</b></td><td>{esc(title_of(tid))}{err}</td>'
                f'<td><span class="pill {ini}">{ini}</span></td><td><span class="pill {fin}">{fin}</span></td>'
                f'<td>{info.get("repairs", 0)}</td>'
                f'<td>{"" if not r0 else f"{r0.duration_ms / 1000:.1f} s"}{"" if stable is None else (" · stable" if stable else " · instable")}</td></tr>')
    table = ("<table><tr><th>Test</th><th>Scénario vérifié</th><th>1re exéc.</th><th>Finale</th>"
             "<th>Réparations</th><th>Durée</th></tr>" + "".join(rows) + "</table>")

    # --- auto-réparation
    heal = ""
    if HEAL in first:
        before, after = read_ref(f"{HEAL}.spec.ts"), read_ref(f"{HEAL}.r1.spec.ts")
        kept = expects(before) == expects(after)
        r0 = first[HEAL]
        heal = (f'<h2>Auto-réparation <small>Agent 6 : le test {HEAL} casse après un changement d\'interface</small></h2>'
                f'<div class="cols"><div class="panel"><b>1. L\'exécuteur détecte l\'échec</b>'
                f'<p class="muted">Le bouton « Find » n\'existe plus dans l\'interface (renommé « Search »).</p>'
                f'<pre>{esc((r0.error_message or "")[:700])}</pre>{image_tag(r0.screenshot_path)}</div>'
                f'<div class="panel"><b>2. Le réparateur corrige uniquement le locator</b>{diff_html(before, after)}'
                f'<p>Assertions conservées : <span class="ok">{"oui ✔" if kept else "NON ✘"}</span> '
                f'({len(expects(after))} sur {len(expects(before))}) — la réparation ne doit jamais « affaiblir » le test.</p>'
                f'<p><b>3. Revalidé, réexécuté → <span class="pill {reached.get(HEAL, {}).get("final", "none")}">'
                f'{reached.get(HEAL, {}).get("final", "none")}</span></b></p></div></div>')

    # --- chronologie
    tl = "".join(
        f'<tr><td>{i}</td><td>{AGENTS[e["key"]][0]} · {AGENTS[e["key"]][1]}</td>'
        f'<td><span class="badge {e["mode"].split()[0]}" style="margin:0">{e["mode"].upper()}</span></td>'
        f'<td>{esc(e["summary"])}</td><td>{e["duration"]:.1f} s</td></tr>' for i, e in enumerate(rec.events, 1))
    timeline = f"<table><tr><th>#</th><th>Agent</th><th>Mode</th><th>Résultat</th><th>Durée</th></tr>{tl}</table>"

    simulated = [AGENTS[k][1] for k in AGENTS if rec.modes[k] != "réel"]
    note = (f'<div class="note"><b>Transparence.</b> Agents simulés pour cette démo : {", ".join(simulated)}. '
            f'Le générateur lit des scripts prêts (<code>{REF}/</code>) au lieu d\'appeler un LLM ; la réparation de '
            f'{HEAL} applique une correction préparée. Les exécutions Playwright, le navigateur et les métriques '
            f'sont réels.</div>')

    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Démo — tests E2E multi-agents</title>
<style>{CSS}</style></head><body>
<header><h1>Génération et auto-réparation de tests E2E — OrangeHRM / PIM</h1>
<p>Lancement « {esc(label)} » · {datetime.now():%d/%m/%Y %H:%M} · durée totale {total_s:.0f} s</p></header>
<main>
<h2>Résultats <small>calculés par l'évaluateur déterministe à partir des exécutions réelles</small></h2>
<div class="cards">{big}{html_cards}</div>
<h2>Workflow multi-agents <small>un orchestrateur, six agents, un évaluateur</small></h2>{flow}
<h2>Tests par fonctionnalité <small>statut à la 1re exécution puis après réparation</small></h2>{table}
{heal}
<h2>Chronologie du lancement</h2>{timeline}
{note}
</main></body></html>"""


# --------------------------------------------------------------------------- #
def main() -> None:
    os.system("")                                      # active les couleurs ANSI sous Windows
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    p = argparse.ArgumentParser(description="Démo de présentation du système multi-agents")
    p.add_argument("--label", default="demo")
    p.add_argument("--pause", action="store_true", help="attend Entrée après chaque agent")
    p.add_argument("--stability-runs", type=int, default=1)
    p.add_argument("--dry-run", action="store_true", help="répétition à blanc (sans navigateur ni OrangeHRM)")
    p.add_argument("--no-explore", action="store_true", help="réutilise le dernier snapshot")
    p.add_argument("--no-open", action="store_true", help="n'ouvre pas le rapport à la fin")
    args = p.parse_args()

    config.ensure_dirs()
    modes = {"explore": "snapshot" if (args.no_explore or args.dry_run) else "réel", "analyze": "simulé",
             "generate": "simulé", "validate": "simulé", "execute": "simulé" if args.dry_run else "réel",
             "repair": "simulé", "evaluate": "réel"}
    rec = Recorder(modes, args.pause)
    agents = make_agents(args, rec, args.label)
    request = schemas.TestRequest(base_url=config.ORANGEHRM_URL, use_rag=False, stability_runs=args.stability_runs)

    print(f"{C['b']}Orchestrateur (LangGraph){C['0']} : explore → analyze → generate → validate → execute → "
          f"[repair → validate → execute]* → evaluate")
    if args.pause:
        input(f"{C['d']}⏎ Entrée pour démarrer…{C['0']}")
    t0 = time.perf_counter()
    run_pipeline(agents, request)
    total = time.perf_counter() - t0

    report = json.loads((config.ARTIFACTS_DIR / "evaluation_report.json").read_text(encoding="utf-8"))
    out = config.ARTIFACTS_DIR / "demo_report.html"
    out.write_text(render(rec, report, args.label, total), encoding="utf-8")
    print(f"\n{C['b']}{C['g']}✔ Terminé en {total:.0f} s{C['0']} — tableau de bord : {out}")
    if not args.no_open:
        webbrowser.open(out.resolve().as_uri())


if __name__ == "__main__":
    main()