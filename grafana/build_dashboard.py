"""Génère `dashboards/agents-consumption.json`. À relancer après toute modification des panneaux :

    python grafana/build_dashboard.py

Les requêtes lisent `data/metrics.db` (tables runs, llm_calls, agent_runs) via le plugin
Grafana « SQLite » (frser-sqlite-datasource). La plage de temps de Grafana s'applique grâce
aux variables intégrées $__from et $__to (en millisecondes).
"""

import json
from pathlib import Path

DS = {"type": "frser-sqlite-datasource", "uid": "agents-sqlite"}
FROM = "FROM llm_calls c JOIN runs r ON r.run_id = c.run_id"
WHERE = "WHERE r.label IN (${label:singlequote}) AND c.ts >= $__from/1000.0 AND c.ts <= $__to/1000.0"
panels, next_id = [], [1]


def target(sql, kind="table", time_columns=None):
    t = {"refId": "A", "datasource": DS, "queryType": kind, "queryText": sql, "rawQueryText": sql}
    if time_columns:
        t["timeColumns"] = time_columns
    return t


def panel(kind, title, sql, x, y, w, h, description="", query_kind="table", time_columns=None, options=None,
          unit=None, **extra):
    p = {"id": next_id[0], "type": kind, "title": title, "description": description, "datasource": DS,
         "gridPos": {"x": x, "y": y, "w": w, "h": h}, "targets": [target(sql, query_kind, time_columns)],
         "fieldConfig": {"defaults": {**({"unit": unit} if unit else {})}, "overrides": []}, "options": options or {}}
    p.update(extra)
    next_id[0] += 1
    panels.append(p)


stat_opts = {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}, "colorMode": "value",
             "graphMode": "none", "textMode": "auto"}
stats = [
    ("Appels LLM", f'SELECT COUNT(*) AS "Appels LLM" {FROM} {WHERE}', None, "Nombre d'appels au LLM sur la période"),
    ("Tokens d'entrée", f'SELECT COALESCE(SUM(c.input_tokens), 0) AS "Tokens d\'entrée" {FROM} {WHERE}', None,
     "Tokens envoyés au LLM (prompt). Estimés (1 token ≈ 4 caractères) si le fournisseur ne les communique pas."),
    ("Tokens de sortie", f'SELECT COALESCE(SUM(c.output_tokens), 0) AS "Tokens de sortie" {FROM} {WHERE}', None,
     "Tokens générés par le LLM"),
    ("Succès des appels", f'SELECT ROUND(100.0 * AVG(c.success), 1) AS "Succès" {FROM} {WHERE}', "percent",
     "Part des appels sans erreur (hors JSON invalide, voir « Relances »)"),
    ("Durée moyenne d'un appel", f'SELECT ROUND(AVG(c.duration_ms) / 1000.0, 2) AS "Durée" {FROM} {WHERE}', "s", ""),
    ("Coût estimé", f'SELECT ROUND(COALESCE(SUM(c.est_cost), 0), 4) AS "Coût" {FROM} {WHERE}', None,
     "Nécessite LLM_PRICE_IN_PER_MTOK et LLM_PRICE_OUT_PER_MTOK dans .env. 0 pour un modèle local (Ollama)."),
]
for i, (title, sql, unit, desc) in enumerate(stats):
    panel("stat", title, sql, i * 4, 0, 4, 4, desc, options=stat_opts, unit=unit)

bar = {"orientation": "horizontal", "xField": "agent", "stacking": "normal", "legend": {"showLegend": True}}
panel("barchart", "Tokens par agent", f'SELECT c.agent AS agent, SUM(c.input_tokens) AS "Entrée", '
      f'SUM(c.output_tokens) AS "Sortie" {FROM} {WHERE} GROUP BY c.agent ORDER BY agent', 0, 4, 8, 9, options=bar)
panel("barchart", "Temps passé par agent (s)", "SELECT a.agent AS agent, ROUND(SUM(a.duration_ms) / 1000.0, 1) AS \"Durée (s)\" "
      "FROM agent_runs a JOIN runs r ON r.run_id = a.run_id WHERE r.label IN (${label:singlequote}) "
      "AND a.ts >= $__from/1000.0 AND a.ts <= $__to/1000.0 GROUP BY a.agent ORDER BY agent", 8, 4, 8, 9,
      "Inclut les agents sans LLM : exploration, validation, exécution Playwright.", options=bar)
panel("table", "Appels, échecs et relances par agent",
      f'SELECT c.agent AS "Agent", COUNT(*) AS "Appels", SUM(1 - c.success) AS "Échecs", SUM(c.attempt > 0) AS "Relances", '
      f'ROUND(AVG(c.duration_ms) / 1000.0, 1) AS "Durée moy. (s)" {FROM} {WHERE} GROUP BY c.agent ORDER BY "Appels" DESC',
      16, 4, 8, 9, "Une relance = nouvel appel après une réponse JSON invalide : elle double le coût de l'étape.")

pivot = ", ".join(f"SUM(CASE WHEN c.agent = '{a}' THEN c.input_tokens + c.output_tokens ELSE 0 END) AS {a}"
                 for a in ("analyst", "generator", "repairer"))
panel("timeseries", "Tokens par lancement du pipeline, par agent",
      f"SELECT r.started_at AS time, {pivot} FROM runs r JOIN llm_calls c ON c.run_id = r.run_id "
      "WHERE r.label IN (${label:singlequote}) AND r.started_at >= $__from/1000.0 AND r.started_at <= $__to/1000.0 "
      "GROUP BY r.run_id ORDER BY r.started_at", 0, 13, 16, 9, "Un point par lancement : repérez les lancements coûteux.",
      query_kind="time series", time_columns=["time"],
      options={"legend": {"showLegend": True, "displayMode": "list"}, "tooltip": {"mode": "multi"}})
panel("table", "Comparaison avec / sans RAG",
      "SELECT CASE r.rag_enabled WHEN 1 THEN 'Avec RAG' WHEN 0 THEN 'Sans RAG' ELSE 'Inconnu' END AS \"Configuration\", "
      "COUNT(DISTINCT r.run_id) AS \"Lancements\", ROUND(1.0 * SUM(c.input_tokens + c.output_tokens) / COUNT(DISTINCT r.run_id), 0) "
      "AS \"Tokens / lancement\", ROUND(SUM(c.duration_ms) / 1000.0 / COUNT(DISTINCT r.run_id), 1) AS \"Temps LLM / lancement (s)\" "
      f"{FROM} {WHERE} GROUP BY r.rag_enabled", 16, 13, 8, 9,
      "Le RAG ajoute du contexte aux prompts : ce tableau chiffre son coût en tokens et en temps.")
panel("table", "Appels LLM les plus lents",
      f'SELECT datetime(c.ts, \'unixepoch\', \'localtime\') AS "Heure", c.agent AS "Agent", c.model AS "Modèle", '
      f'ROUND(c.duration_ms / 1000.0, 1) AS "Durée (s)", c.input_tokens AS "Tokens in", c.output_tokens AS "Tokens out", '
      f'c.attempt AS "Tentative", COALESCE(c.error, \'\') AS "Erreur" {FROM} {WHERE} ORDER BY c.duration_ms DESC LIMIT 10',
      0, 22, 24, 9)

dashboard = {
    "uid": "agents-consumption", "title": "Consommation des agents", "tags": ["agents", "llm", "rag"],
    "timezone": "browser", "schemaVersion": 39, "version": 1, "editable": True, "refresh": "",
    "time": {"from": "now-7d", "to": "now"},
    "templating": {"list": [{
        "name": "label", "label": "Étiquette", "type": "query", "datasource": DS, "multi": True, "includeAll": True,
        "query": "SELECT DISTINCT label FROM runs ORDER BY label", "definition": "SELECT DISTINCT label FROM runs ORDER BY label",
        "refresh": 2, "current": {"selected": True, "text": "All", "value": "$__all"}}]},
    "panels": panels,
}
out = Path(__file__).parent / "dashboards" / "agents-consumption.json"
out.write_text(json.dumps(dashboard, indent=2, ensure_ascii=False), encoding="utf-8")
print(f"{len(panels)} panneaux -> {out}")