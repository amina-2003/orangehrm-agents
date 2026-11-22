# OrangeHRM Multi-Agents : tests E2E et RAG

Système multi-agents qui explore le module **PIM** d'OrangeHRM, génère des tests Playwright (TypeScript), les valide, les exécute et répare automatiquement ceux qui échouent après une modification de l'interface (self-healing). Certains agents enrichissent leur prompt par **RAG** (récupération de passages pertinents dans une base vectorielle locale).

> Projet réalisé en binôme : _Prénom Nom_ et _Prénom Nom_.

## Architecture

| # | Agent | Rôle | RAG |
|---|---|---|---|
| 1 | Exploration | Parcourt le module PIM et produit un snapshot (DOM, rôles ARIA, champs, boutons) | Non |
| 2 | Analyse | Identifie les vérifications possibles à partir du snapshot | Oui (documentation OrangeHRM) |
| 3 | Génération | Produit les fichiers `.spec.ts` Playwright | Oui (documentation Playwright) |
| 4 | Validation | Contrôles déterministes (compilation `tsc`, imports, assertions) | Non |
| 5 | Exécution | Lance les tests, collecte résultats, traces et captures | Non |
| 6 | Diagnostic et réparation | Analyse les échecs et propose une correction | Oui (historique des échecs) |

Un **orchestrateur LangGraph** enchaîne les agents, avec une limite de reprises. Un **évaluateur déterministe** en Python calcule les métriques à partir des résultats, sans LLM.

## Structure du dépôt

```
orangehrm-agents/
├── agents/            # un fichier par agent
├── evaluator/         # métriques déterministes
├── orchestrator/      # graphe LangGraph
├── rag/               # ingestion et récupération (base vectorielle)
├── generated_tests/   # fichiers .spec.ts produits
├── artifacts/         # snapshots, traces, rapports JSON (ignoré par Git)
├── tests_e2e/         # configuration Playwright TypeScript
├── data/              # historique SQLite (ignoré par Git)
├── schemas.py         # contrats JSON communs (Pydantic)
├── config.py
├── docker-compose.yml # instance locale d'OrangeHRM
├── requirements.txt
└── .env.example
```

## Prérequis

- Windows, Python 3.10 ou supérieur (3.11 ou 3.12 recommandé)
- Node.js LTS (20 ou 22)
- Git
- Docker Desktop

## Installation

### 1. Cloner le dépôt

```powershell
git clone <url-du-depot>
cd orangehrm-agents
```

### 2. Lancer OrangeHRM en local

```powershell
docker compose up -d
```

Ouvrir `http://localhost:8080` et suivre l'assistant d'installation :

- hôte de la base de données : `db`
- utilisateur : `orangehrm`
- mot de passe : `changeme`
- compte administrateur : **à définir ensemble dans le binôme** (même identifiant sur les deux machines)

Chaque membre du binôme a sa propre instance : les volumes Docker ne sont pas partagés par Git.

### 3. Configurer les variables d'environnement

```powershell
Copy-Item .env.example .env
```

Renseigner dans `.env` le mot de passe admin d'OrangeHRM et la clé d'API du LLM. Ce fichier n'est **jamais** commité.

### 4. Environnement Python

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
```

Si PowerShell bloque l'activation : `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

### 5. Environnement Playwright TypeScript

```powershell
cd tests_e2e
npm install
npx playwright install chromium
cd ..
```

### 6. Test de fumée

```powershell
python smoke_login.py
```

Le script se connecte à OrangeHRM et atteint le module PIM. Il doit afficher `OK`.

## Utilisation

_À compléter au fil de l'avancement._

```powershell
# Exemple prévu : lancer le flux complet
python -m orchestrator.run
```

## Évaluation

L'évaluateur calcule des métriques déterministes à partir des artefacts : taux de tests valides, taux de réussite, taux de réparation validée, couverture. Le RAG est évalué par comparaison **avec et sans RAG** sur les mêmes métriques.

## Workflow Git

- Ne jamais pousser directement sur `main`.
- Une branche par fonctionnalité : `feat/agent1-explorer`, `feat/rag-ingestion`, etc.
- Commits courts avec préfixe : `feat:`, `fix:`, `docs:`, `chore:`.
- `git pull` avant chaque session de travail.
- Relecture de la Pull Request par l'autre membre avant fusion.
- Après l'ajout d'une dépendance : mettre à jour `requirements.txt` (`pip freeze`) et prévenir le binôme.

## Répartition du travail

| Membre | Responsabilités |
|---|---|
| _Prénom Nom_ | Agents 1 et 2, module `rag/` |
| _Prénom Nom_ | Agents 3, 4, 5, évaluateur |
| Les deux | Orchestrateur LangGraph, Agent 6 |

## Avancement

- [ ] Étape 0 : environnement et squelette
- [ ] Étape 1 : Agent 1 (exploration)
- [ ] Étape 2 : module RAG
- [ ] Étape 3 : Agent 2 (analyse)
- [ ] Étape 4 : Agent 3 (génération)
- [ ] Étape 5 : Agents 4 et 5 (validation, exécution)
- [ ] Étape 6 : évaluateur
- [ ] Étape 7 : orchestrateur LangGraph
- [ ] Étape 8 : Agent 6 (réparation)
