# Suivi de la consommation des agents avec Grafana

Le pipeline écrit ses mesures (appels LLM, tokens, durées, erreurs) dans `data/metrics.db`.
Grafana lit ce fichier en **lecture seule** et affiche le tableau de bord « Consommation des agents ».

```
agents ──► llm.py / orchestrateur ──► data/metrics.db ──► Grafana (http://localhost:3000)
```

Seuls des compteurs et des durées sont enregistrés : **jamais le contenu** des prompts ni des réponses.

## Démarrage

1. Docker Desktop doit être lancé.
2. Depuis la racine du projet :

   ```powershell
   cd grafana
   docker compose up -d
   ```

3. Ouvrir http://localhost:3000 (identifiant `admin`, mot de passe `admin` par défaut ; changez-le avec
   la variable `GRAFANA_PASSWORD` avant le premier lancement).
4. Menu **Dashboards → Agents → Consommation des agents**.

Au premier lancement, Grafana télécharge le plugin SQLite (`frser-sqlite-datasource`) : Internet est requis.

## Voir le tableau de bord avant d'avoir de vraies mesures

```powershell
python -m observability.demo          # ajoute 14 lancements SYNTHÉTIQUES (étiquette « demo »)
python -m observability.demo --clean  # les supprime
```

Ces données sont inventées. Dans le tableau de bord, la liste **Étiquette** permet de les écarter.

## Produire de vraies mesures

```powershell
python -m orchestrator.run --label avec-rag
python -m orchestrator.run --no-rag --label sans-rag
python -m observability.report                  # même synthèse en ligne de commande
```

L'étiquette identifie chaque lancement dans Grafana. Le panneau « Comparaison avec / sans RAG » chiffre
le coût du RAG en tokens et en temps. Plusieurs lancements par configuration donnent une moyenne fiable.

## Ce que montre le tableau de bord

| Panneau | Question à laquelle il répond |
|---|---|
| Appels LLM, tokens d'entrée et de sortie, succès, durée moyenne, coût | Combien consomme le système sur la période ? |
| Tokens par agent | Quel agent est le plus gourmand ? |
| Temps passé par agent | Où va le temps (LLM, mais aussi exploration, validation, Playwright) ? |
| Appels, échecs et relances par agent | Quel agent fait des réponses invalides ? Une relance double le coût de l'étape. |
| Tokens par lancement, par agent | Un lancement est-il anormalement coûteux ? |
| Avec / sans RAG | Le RAG vaut-il son coût ? |
| Appels les plus lents | Lequel ralentit le pipeline ? |

**Tokens estimés** : si le fournisseur ne les communique pas, ils sont estimés (1 token ≈ 4 caractères) et
marqués `estimated = 1` dans la base.

**Coût** : renseignez les prix de votre fournisseur dans `.env` (par million de tokens) :

```dotenv
LLM_PRICE_IN_PER_MTOK=
LLM_PRICE_OUT_PER_MTOK=
```

Avec un modèle local (Ollama), le coût est 0 : seuls les tokens et les durées comptent.

## Réglages (`.env`)

| Variable | Défaut | Rôle |
|---|---|---|
| `METRICS_ENABLED` | `true` | `false` désactive toute mesure |
| `METRICS_DB_PATH` | `data/metrics.db` | Emplacement de la base |
| `RUN_LABEL` | `run` | Étiquette par défaut d'un lancement |
| `LLM_PRICE_IN_PER_MTOK`, `LLM_PRICE_OUT_PER_MTOK` | `0` | Prix pour l'estimation du coût |

Une panne de mesure (base verrouillée, disque plein) est journalisée puis ignorée : elle ne casse jamais le pipeline.

## Dépannage

| Symptôme | Piste |
|---|---|
| Panneaux vides (« No data ») | Plage de temps trop courte (essayez « 7 derniers jours »), liste **Étiquette** sur une valeur sans données, ou `data/metrics.db` encore inexistant (lancez `python -m observability.demo`). |
| Erreur de source de données | Dans Grafana : *Connections → Data sources → Agents (SQLite) → Save & test*. Le chemin `/data/metrics.db` suppose que le dossier `data/` du projet est monté sur `/data` (voir `docker-compose.yml`). |
| Plugin introuvable | Consulter `docker compose logs grafana` ; vérifier la connexion Internet au premier lancement. |
| Panneau en erreur de requête | Chaque requête est testée sur des données de démonstration (`tests/test_dashboard.py`), mais pas dans Grafana lui-même : copiez la requête du panneau dans `python -m sqlite3` pour isoler le problème. |

## Modifier le tableau de bord

Éditez `build_dashboard.py` puis relancez-le : il régénère `dashboards/agents-consumption.json`.

```powershell
python grafana/build_dashboard.py
```

## Pourquoi SQLite et pas Prometheus ?

Les agents sont des traitements ponctuels, pas un service qui tourne en continu : Prometheus, qui vient
« interroger » une application active, demanderait une brique de plus (Pushgateway). Un fichier SQLite
conserve l'historique de tous les lancements, se compare facilement (avec / sans RAG) et ne demande aucun serveur.
