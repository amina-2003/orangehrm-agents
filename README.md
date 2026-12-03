# OrangeHRM Multi-Agents : tests E2E générés, réparés et évalués avec RAG

Système multi-agents qui **explore** le module PIM d'OrangeHRM, **génère** des tests Playwright (TypeScript), les **valide**, les **exécute**, **répare** automatiquement ceux qui échouent après un changement d'interface (self-healing) et **mesure** le résultat avec des métriques déterministes. Un **RAG** (ChromaDB) enrichit les agents qui s'appuient sur un LLM.

![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![Playwright](https://img.shields.io/badge/Playwright-Python%20%2B%20TypeScript-green)
![LangGraph](https://img.shields.io/badge/Orchestration-LangGraph-orange)
![RAG](https://img.shields.io/badge/RAG-ChromaDB-teal)

> Projet réalisé en binôme : _Prénom Nom_ et _Prénom Nom_ · Encadrant : _Nom_

---

## Sommaire

1. [Objectif et périmètre](#1-objectif-et-périmètre)
2. [Architecture](#2-architecture)
3. [Structure du dépôt](#3-structure-du-dépôt)
4. [Reproduire le projet sur un autre PC](#4-reproduire-le-projet-sur-un-autre-pc)
5. [Configuration du LLM](#5-configuration-du-llm)
6. [Référence des variables `.env`](#6-référence-des-variables-env)
7. [Utilisation](#7-utilisation)
8. [Tests et évaluation](#8-tests-et-évaluation)
9. [Dépannage](#9-dépannage)
10. [Workflow Git](#10-workflow-git)
11. [Avancement](#11-avancement)

---

## 1. Objectif et périmètre

Les tests end-to-end sont longs à écrire et fragiles : un libellé ou un champ modifié casse les locators sans qu'il y ait de vrai bug. Ce projet automatise tout le cycle : explorer l'interface, produire des tests, les contrôler, les exécuter, réparer les échecs et calculer des métriques reproductibles.

- **Application testée** : OrangeHRM 5 (open source), module **PIM**.
- **Fonctionnalités couvertes** : consulter la liste des employés, rechercher un employé, ajouter un employé de test, modifier un employé de test.
- **Hors périmètre** : tests unitaires, tests de sécurité.

## 2. Architecture

### Vue d'ensemble

```mermaid
flowchart LR
    IN(["Entrée<br/>URL · module · périmètre"]) --> A1["1 · Explorer<br/>Playwright Python"]
    A1 -->|PageSnapshot| A2["2 · Analyser<br/>LLM + RAG"]
    A2 -->|Verification| A3["3 · Générer<br/>LLM + RAG"]
    A3 -->|.spec.ts| A4["4 · Valider<br/>tsc · locators · assertions"]
    A4 -->|rejeté| A3
    A4 -->|valide| A5["5 · Exécuter<br/>Playwright Test"]
    A5 -->|TestResult| EV["Évaluateur<br/>5 métriques, sans LLM"]
    A5 -->|échec| A6["6 · Réparer<br/>LLM + RAG"]
    A6 -->|script corrigé| A4
    RAG[("ChromaDB<br/>RAG")] -.-> A2
    RAG -.-> A3
    RAG -.-> A6
```

Un **orchestrateur LangGraph** pilote le flux : il route selon les résultats (script refusé, test échoué, limite de reprises atteinte), conserve l'état partagé et borne le nombre de tentatives. Les agents ne s'appellent jamais entre eux.

### Les agents

| # | Agent | Rôle | LLM | RAG |
|---|---|---|---|---|
| 1 | **Explorer** | Ouvre OrangeHRM, collecte DOM, rôles ARIA, libellés, champs et boutons | Non | Non |
| 2 | **Analyser** | Déduit les vérifications observables du périmètre | Oui | Documentation OrangeHRM |
| 3 | **Générer** | Produit les scripts `.spec.ts` | Oui | Bonnes pratiques Playwright |
| 4 | **Valider** | Contrôle structure, syntaxe (`tsc`), imports, locators, assertions | Non | Non |
| 5 | **Exécuter** | Lance les tests, collecte statuts, traces et captures | Non | Non |
| 6 | **Réparer** | Diagnostique l'échec, corrige le locator, sans affaiblir les assertions | Oui | Historique des échecs |

**Principe de conception : le LLM propose, le code déterministe vérifie.** Les agents 1, 4, 5 et l'évaluateur n'utilisent aucun LLM. Les sorties du LLM sont validées par Pydantic et corrigées par du code (par exemple, les éléments cités qui n'existent pas dans le snapshot sont retirés).

### Contrats de données

Les agents échangent des objets JSON validés par [Pydantic](https://docs.pydantic.dev/), définis dans `schemas.py`. Chaque maillon lit un fichier et écrit le suivant dans `artifacts/` :

```
TestRequest ─► pim_snapshot.json ─► test_intents.json ─► generated_tests/*.spec.ts
   (entrée)      ExplorationResult      AnalysisResult        GeneratedTest
                                                                   │
        metrics.json ◄─ test_results.json ◄─ validation_report.json ◄┘
          Metrics          TestResult          ValidationReport
```

Grâce à ces contrats, chaque agent se développe et se teste seul, avec les fichiers d'exemple de `fixtures/`.

### RAG (Retrieval-Augmented Generation)

Le RAG est un **outil interne** des agents 2, 3 et 6 : il ne modifie pas le flux.

| Collection ChromaDB | Source (`rag/docs/`) | Utilisée par |
|---|---|---|
| `orangehrm_docs` | Notes sur le module PIM (champs, messages, comportements) | Agent 2 |
| `playwright_docs` | Bonnes pratiques Playwright (locators, assertions) | Agent 3 |
| `repair_history` | Historique des échecs et réparations (SQLite, indexé) | Agent 6 |

Chaque document est découpé par titre (`rag/chunking.py`), transformé en embeddings et indexé (`rag/ingest.py`). À chaque appel, l'agent récupère les `k` passages les plus proches (`rag/retriever.py`) et les ajoute à son prompt. Si la base est absente ou vide, l'agent continue sans contexte, et `rag_sources` reste vide : la comparaison avec et sans RAG est donc traçable.

### Évaluation

Un évaluateur en Python, **sans LLM**, calcule cinq métriques à partir des fichiers JSON :

| Métrique | Formule |
|---|---|
| Tests valides | scripts valides / scripts générés |
| Réussite | tests réussis / tests exécutés |
| Réparation validée | tests réparés qui passent, sans assertion affaiblie / tests à réparer |
| Stabilité | tests au résultat identique sur N exécutions / tests |
| Couverture | fonctionnalités vérifiées par au moins un test valide / fonctionnalités retenues |

**Comparaison avec / sans RAG** : même instance, mêmes fonctionnalités, un seul paramètre qui change (`RAG_ENABLED`), plusieurs exécutions par configuration pour limiter la variabilité du LLM.

## 3. Structure du dépôt

```
orangehrm-agents/
├── agents/
│   ├── explorer.py        # Agent 1 : exploration (Playwright Python)
│   └── analyst.py         # Agent 2 : analyse (LLM + RAG)
├── rag/
│   ├── docs/orangehrm/    # corpus de l'Agent 2
│   ├── docs/playwright/   # corpus de l'Agent 3
│   ├── chunking.py        # découpage des documents
│   ├── store.py           # client ChromaDB et embeddings
│   ├── ingest.py          # indexation (python -m rag.ingest)
│   └── retriever.py       # récupération des passages
├── evaluator/             # métriques déterministes
├── orchestrator/          # graphe LangGraph
├── generated_tests/       # scripts .spec.ts produits
├── tests_e2e/             # projet Playwright TypeScript
├── tests/                 # tests unitaires (pytest)
├── fixtures/              # données d'exemple (pim_snapshot.json...)
├── artifacts/             # snapshots, rapports, captures (ignoré par Git)
├── data/                  # historique SQLite (ignoré par Git)
├── chroma_db/             # base vectorielle (ignoré par Git)
├── config.py              # configuration centrale
├── schemas.py             # contrats Pydantic entre agents
├── llm.py                 # client LLM unique (anthropic | openai | ollama)
├── smoke_login.py         # test de fumée : connexion + accès au PIM
├── pytest.ini
├── requirements.txt
└── .env.example
```

---

## 4. Reproduire le projet sur un autre PC

Cette procédure part d'un PC propre. Elle est donnée pour Windows (PowerShell) ; sous Linux ou macOS, remplacez l'activation du venv par `source .venv/bin/activate`.

> **Ce que Git ne contient pas** et qu'il faut recréer sur chaque machine : le fichier `.env`, l'environnement virtuel `.venv`, la base vectorielle `chroma_db/`, les `artifacts/` et l'instance OrangeHRM avec ses données.

### 4.1 Prérequis

| Outil | Version | Remarque |
|---|---|---|
| Python | 3.10 ou plus (3.11 / 3.12 recommandé) | Cocher « Add to PATH » à l'installation |
| Node.js | LTS (20 ou 22) | Pour les tests Playwright TypeScript |
| Git | récent | |
| OrangeHRM 5 | voir 4.4 | XAMPP ou Docker |
| Ollama | optionnel | Pour un LLM local, voir [section 5](#5-configuration-du-llm) |

### 4.2 Récupérer le code

```powershell
git clone <url-du-depot>
cd orangehrm-agents
# ou, si le dépôt est déjà cloné :
git pull
```

### 4.3 Environnement Python et Playwright

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium

cd tests_e2e
npm install
npx playwright install chromium
cd ..
```

Si PowerShell bloque l'activation du venv : `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

### 4.4 Installer OrangeHRM

Les tests ont besoin d'une instance OrangeHRM locale. Choisissez **l'une** des deux options.

**Option A : XAMPP (Windows)**

1. Installer XAMPP, démarrer **Apache** et **MySQL**.
2. Télécharger OrangeHRM 5 (open source), le placer dans `C:\xampp\htdocs\orangehrm`.
3. Ouvrir `http://localhost/orangehrm` et suivre l'assistant d'installation.
4. L'assistant exige les extensions PHP **cURL** et **LDAP** : les activer dans `C:\xampp\php\php.ini` (`extension=curl`, `extension=ldap`), puis redémarrer Apache. En cas d'échec de cURL, voir le [dépannage](#9-dépannage).

**Option B : Docker**

```powershell
docker compose up -d
```

Ouvrir `http://localhost:8080` et suivre l'assistant (hôte de base de données : `db`).

<details>
<summary>Exemple de <code>docker-compose.yml</code> (à vérifier contre la page Docker Hub d'OrangeHRM)</summary>

```yaml
services:
  orangehrm:
    image: orangehrm/orangehrm:latest
    ports: ["8080:80"]
    environment:
      ORANGEHRM_DATABASE_HOST: db
      ORANGEHRM_DATABASE_USER: orangehrm
      ORANGEHRM_DATABASE_PASSWORD: changeme
      ORANGEHRM_DATABASE_NAME: orangehrm
    depends_on: [db]
  db:
    image: mysql:8.0
    environment:
      MYSQL_ROOT_PASSWORD: rootpass
      MYSQL_DATABASE: orangehrm
      MYSQL_USER: orangehrm
      MYSQL_PASSWORD: changeme
```

</details>

### 4.5 Préparer les données de l'instance

À faire **une seule fois par instance** :

1. Créer un compte **administrateur** pendant l'installation (même identifiant sur les deux machines du binôme).
2. Passer l'interface en **anglais** : *Admin → Configuration → Localization → Language : English (United States)*. Le corpus du RAG et les prompts utilisent les libellés anglais (`Save`, `First Name`, `Add Employee`).
3. Créer **au moins un employé** dans le module PIM : l'Agent 1 explore la fiche du premier employé de la liste.

### 4.6 Configurer `.env`

```powershell
Copy-Item .env.example .env
```

Renseigner les valeurs (voir [section 6](#6-référence-des-variables-env)) :

```dotenv
ORANGEHRM_URL=http://localhost/orangehrm
ORANGEHRM_USER=<identifiant admin>
ORANGEHRM_PASSWORD=<mot de passe admin>
LLM_PROVIDER=ollama
LLM_MODEL=llama3.1:8b
RAG_ENABLED=true
MAX_REPAIR_ATTEMPTS=2
EXPLORER_TIMEOUT_MS=60000
```

Le fichier `.env` est ignoré par Git : **ne le commitez jamais** (il contient des identifiants et, selon le fournisseur, une clé d'API).

### 4.7 Préparer le LLM et la base vectorielle

```powershell
# Si LLM_PROVIDER=ollama
ollama pull llama3.1:8b

# Indexer les documents du RAG (le premier lancement télécharge un petit modèle d'embeddings)
python -m rag.ingest
```

### 4.8 Vérifier l'installation

Dans l'ordre, chaque commande doit réussir avant de passer à la suivante :

```powershell
python config.py             # affiche l'URL, l'utilisateur et le LLM configurés
python smoke_login.py        # connexion à OrangeHRM + accès au PIM : doit afficher OK
python -m pytest             # tests unitaires
python -m agents.explorer    # Agent 1 : écrit artifacts\pim_snapshot.json
python -m rag.retriever "required fields when adding an employee"
python -m agents.analyst     # Agent 2 : écrit artifacts\test_intents.json
```

Pour tester l'Agent 2 sans OrangeHRM ni Agent 1 : `python -m agents.analyst --fixture`.

> Pendant `python -m agents.explorer --headed`, **ne touchez pas à la fenêtre du navigateur** : le script la pilote et un clic de votre part peut le faire échouer.

---

## 5. Configuration du LLM

Tous les agents passent par `llm.py` (`call_llm`, `call_llm_json`). **Changer de fournisseur ou de modèle ne demande que la modification de `.env`**, sans toucher au code. La sortie du LLM est validée par Pydantic, et relancée avec le message d'erreur si le JSON est invalide.

Fournisseurs pris en charge : `ollama`, `anthropic`, `openai` (ou tout serveur compatible OpenAI).

### Ollama (local, gratuit)

```dotenv
LLM_PROVIDER=ollama
LLM_MODEL=llama3.1:8b
OLLAMA_BASE_URL=http://localhost:11434   # valeur par défaut
```

```powershell
ollama pull llama3.1:8b
```

Aucune clé d'API n'est nécessaire. **Point d'attention : la fenêtre de contexte.** Par défaut, Ollama utilise un contexte court et tronque silencieusement les longs prompts (snapshot de l'interface + extraits du RAG). Pour l'Agent 2, créez un modèle dérivé avec un contexte plus grand :

```powershell
@"
FROM llama3.1:8b
PARAMETER num_ctx 8192
"@ | Out-File -Encoding ascii Modelfile
ollama create llama3.1-8k -f Modelfile
```

puis `LLM_MODEL=llama3.1-8k`. Un petit modèle local produit moins souvent un JSON conforme qu'un modèle hébergé ; `call_llm_json` relance jusqu'à 2 fois avant d'échouer.

### Anthropic (Claude)

```dotenv
LLM_PROVIDER=anthropic
LLM_MODEL=<nom du modèle Claude>
LLM_API_KEY=<clé API Anthropic>
```

```powershell
pip install anthropic
```

### OpenAI ou serveur compatible (Mistral, Gemini, LM Studio...)

```dotenv
LLM_PROVIDER=openai
LLM_MODEL=<nom du modèle>
LLM_API_KEY=<clé API>
LLM_BASE_URL=<optionnel : URL de l'API compatible OpenAI>
```

```powershell
pip install openai
```

### Bonnes pratiques

- **Même modèle des deux côtés du binôme** pour que les mesures soient comparables ; notez-le dans le rapport.
- Gardez `LLM_TEMPERATURE=0` pour limiter la variabilité.
- Une clé d'API n'est requise que pour `anthropic` et `openai` ; elle n'a aucun effet avec `ollama`.

---

## 6. Référence des variables `.env`

| Variable | Défaut | Rôle |
|---|---|---|
| `ORANGEHRM_URL` | `http://localhost/orangehrm` | Adresse de l'instance (`http://localhost:8080` avec Docker) |
| `ORANGEHRM_USER` | | Identifiant administrateur |
| `ORANGEHRM_PASSWORD` | | Mot de passe administrateur |
| `LLM_PROVIDER` | `ollama` | `ollama`, `anthropic` ou `openai` |
| `LLM_MODEL` | | Nom du modèle chez le fournisseur choisi |
| `LLM_API_KEY` | | Clé d'API (`anthropic`, `openai`) |
| `LLM_BASE_URL` | | URL d'une API compatible OpenAI |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Adresse du serveur Ollama |
| `LLM_TEMPERATURE` | `0` | Température d'échantillonnage |
| `LLM_MAX_TOKENS` | `4096` | Longueur maximale d'une réponse |
| `RAG_ENABLED` | `true` | Active le RAG (`false` pour la comparaison sans RAG) |
| `RAG_TOP_K` | `4` | Nombre de passages récupérés |
| `RAG_EMBEDDING` | `default` | `default` (ONNX, sans PyTorch) ou `st:<modèle sentence-transformers>` |
| `MAX_REPAIR_ATTEMPTS` | `2` | Limite de réparations par test |
| `TEST_TIMEOUT_MS` | `30000` | Délai maximal d'un test |
| `EXPLORER_HEADLESS` | `true` | `false` pour voir le navigateur |
| `EXPLORER_TIMEOUT_MS` | `60000` | Délai des opérations de l'Agent 1 (à augmenter si l'instance est lente) |

---

## 7. Utilisation

État actuel : les agents 1 et 2 s'exécutent individuellement. L'orchestrateur complet est en cours de développement.

```powershell
# Agent 1 : explorer le PIM (navigateur visible avec --headed)
python -m agents.explorer
python -m agents.explorer --headed

# RAG : indexer puis interroger
python -m rag.ingest
python -m rag.retriever "search employee by id" --collection orangehrm_docs

# Agent 2 : analyser le snapshot
python -m agents.analyst
python -m agents.analyst --no-rag       # sans RAG
python -m agents.analyst --fixture      # depuis fixtures/pim_snapshot.json
```

Sorties : `artifacts/pim_snapshot.json`, `artifacts/screenshots/`, `artifacts/test_intents.json`.

## 8. Tests et évaluation

```powershell
python -m pytest            # tests unitaires
python -m pytest -v         # détail par test
```

Les tests unitaires n'ont besoin ni d'OrangeHRM ni d'un LLM : ils utilisent des fixtures, de faux embeddings et un faux LLM. Les tests du collecteur navigateur nécessitent Chromium (`playwright install chromium`) et sont ignorés s'il est absent.

## 9. Dépannage

| Symptôme | Cause probable et solution |
|---|---|
| `Connexion impossible (URL atteinte : ...)` | L'URL ou les identifiants du `.env` sont faux, ou vous avez touché au navigateur pendant `--headed`. Consulter `artifacts/screenshots/login_error.png`. |
| L'assistant d'installation d'OrangeHRM bloque sur **cURL** | Activer `extension=curl` dans `C:\xampp\php\php.ini`, ajouter `C:\xampp\php` au PATH Windows, **fermer complètement** le panneau XAMPP, le rouvrir et redémarrer Apache. |
| Libellés en français (`Enregistrer`, `GIP`) | Passer l'interface en anglais (voir 4.5), puis relancer l'Agent 1. |
| `pip freeze` produit un fichier illisible | Utiliser `pip freeze \| Out-File -Encoding utf8 requirements.txt` (PowerShell 5 écrit en UTF-16 avec `>`). |
| `RAG activé mais aucun passage récupéré` | Lancer `python -m rag.ingest`. |
| L'ingestion échoue au téléchargement du modèle | Le premier lancement a besoin d'Internet pour récupérer le modèle d'embeddings. |
| Ollama : réponse vide, JSON incomplet ou hors sujet | Contexte trop court : créer un modèle avec `num_ctx` plus grand (voir section 5). |
| Ollama : `Erreur lors de l'appel à Ollama` | Vérifier qu'Ollama tourne (`ollama list`) et que `LLM_MODEL` correspond à un modèle installé. |
| `LLM_MODEL doit être défini` | Renseigner `LLM_MODEL` dans `.env`. |
| `Set-ExecutionPolicy` / activation du venv refusée | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |

## 10. Workflow Git

- Ne jamais pousser directement sur `main` : une branche par fonctionnalité (`feat/agent3-generator`).
- Commits courts avec préfixe : `feat:`, `fix:`, `docs:`, `chore:`, `test:`.
- `git pull` avant chaque session ; pull request relue par l'autre membre avant fusion.
- `schemas.py` et `config.py` ne sont modifiés que par pull request relue : ce sont les contrats communs.
- Après l'ajout d'une dépendance : régénérer `requirements.txt` et prévenir le binôme.
- Ne jamais commiter `.env`, `chroma_db/`, `artifacts/` ni `data/*.db`. Si un secret est poussé par erreur, **révoquer la clé immédiatement**.

## 11. Avancement

- [x] Environnement OrangeHRM, Playwright, dépôt partagé
- [x] Contrats Pydantic (`schemas.py`), configuration (`config.py`), client LLM (`llm.py`)
- [x] Agent 1 : exploration
- [x] Module RAG : découpage, ingestion, récupération
- [x] Agent 2 : analyse
- [ ] Agent 3 : génération
- [ ] Agents 4 et 5 : validation, exécution
- [ ] Évaluateur de métriques
- [ ] Orchestrateur LangGraph
- [ ] Agent 6 : réparation et historique des échecs
- [ ] Expériences : comparaison avec / sans RAG, test de self-healing

## Équipe

| Membre | Responsabilités |
|---|---|
| _Prénom Nom_ | Agents 1 et 2, module RAG, historique des réparations |
| _Prénom Nom_ | Agents 3, 4, 5, évaluateur |
| Les deux | Orchestrateur LangGraph, Agent 6, expériences |

## Licence

_À préciser (par exemple MIT) avant publication._