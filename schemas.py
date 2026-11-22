"""Contrats de données entre les composants du système.

Flux : Entrée -> Agent 1 -> Agent 2 -> Agent 3 -> Agent 4 -> Agent 5
       -> (Agent 6 -> Agent 4 -> Agent 5)* -> Évaluateur

Ce fichier est partagé : toute modification passe par une pull request relue
par l'autre membre du binôme.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# =========================================================================== #
# Entrée utilisateur
# =========================================================================== #
class TestRequest(BaseModel):
    """URL OrangeHRM, module à explorer et paramètres de test."""

    base_url: str
    module: str = "PIM"
    # Fonctionnalités retenues pour le périmètre (sert au calcul de la couverture)
    scope: list[str] = Field(
        default_factory=lambda: [
            "Consulter la liste des employés",
            "Rechercher un employé",
            "Ajouter un employé de test",
            "Modifier un employé de test",
        ]
    )
    max_repair_attempts: int = 2
    stability_runs: int = 3  # nombre d'exécutions pour mesurer la stabilité
    use_rag: bool = True


# =========================================================================== #
# Agent 1 : Exploration  (sortie -> Agent 2)
# =========================================================================== #
class UIElement(BaseModel):
    """Élément d'interface observé : rôle ARIA, libellé, champ, bouton, lien..."""

    role: str                                # button, textbox, link, combobox...
    name: str = ""                           # nom accessible / libellé
    tag: str = ""                            # balise HTML
    input_type: str | None = None            # text, password, date...
    required: bool = False
    visible: bool = True
    enabled: bool = True
    locator_hint: str = ""                   # ex: get_by_role("button", name="Save")
    attributes: dict[str, str] = Field(default_factory=dict)  # id, name, placeholder...


class PageSnapshot(BaseModel):
    url: str
    title: str
    module: str = "PIM"
    captured_at: str = Field(default_factory=_now)
    headings: list[str] = Field(default_factory=list)
    aria_snapshot: str | None = None         # arbre d'accessibilité (texte)
    elements: list[UIElement] = Field(default_factory=list)
    screenshot_path: str | None = None


class ExplorationResult(BaseModel):
    pages: list[PageSnapshot]


# =========================================================================== #
# Agent 2 : Analyse  (sortie -> Agent 3)
# =========================================================================== #
class Feature(BaseModel):
    """Fonctionnalité retenue du périmètre (base de la couverture)."""

    id: str                                  # ex: F1
    name: str
    description: str = ""


class Verification(BaseModel):
    """Vérification observable possible, déduite de l'interface."""

    id: str                                  # ex: V1
    feature_id: str
    title: str
    steps: list[str]                         # actions à réaliser
    expected: str                            # résultat observable attendu
    target_elements: list[str] = Field(default_factory=list)  # noms d'éléments utilisés
    priority: Literal["high", "medium", "low"] = "medium"


class AnalysisResult(BaseModel):
    features: list[Feature]
    verifications: list[Verification]
    rag_sources: list[str] = Field(default_factory=list)  # passages récupérés (traçabilité)


# =========================================================================== #
# Agent 3 : Génération  (sortie -> Agent 4)
# =========================================================================== #
class GeneratedTest(BaseModel):
    test_id: str                             # ex: T1
    verification_id: str
    feature_id: str
    file_path: str                           # generated_tests/xxx.spec.ts
    prompt_version: str = "v1"               # prompts versionnés
    rag_used: bool = False
    attempt: int = 0                         # 0 = génération initiale, n = n-ième réparation


# =========================================================================== #
# Agent 4 : Validation  (sortie -> Agent 5 ou retour Agent 3 / Agent 6)
# =========================================================================== #
class ValidationCheck(BaseModel):
    name: Literal["structure", "syntax", "imports", "locators", "assertions"]
    passed: bool
    detail: str = ""


class ValidationReport(BaseModel):
    test_id: str
    file_path: str
    valid: bool
    checks: list[ValidationCheck] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    assertion_count: int = 0                 # sert à détecter un affaiblissement après réparation


# =========================================================================== #
# Agent 5 : Exécution  (sortie -> Évaluateur / Agent 6)
# =========================================================================== #
class TestStatus(str, Enum):
    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"                          # erreur d'exécution hors assertion (timeout, crash)


class TestResult(BaseModel):
    test_id: str
    file_path: str
    status: TestStatus
    duration_ms: int = 0
    error_message: str | None = None
    screenshot_path: str | None = None
    trace_path: str | None = None
    run_index: int = 0                       # numéro d'exécution (stabilité)
    attempt: int = 0                         # 0 = test original, n = après n-ième réparation


# =========================================================================== #
# Agent 6 : Diagnostic et réparation  (sortie -> Agent 4 puis Agent 5)
# =========================================================================== #
class FailureCategory(str, Enum):
    LOCATOR_OBSOLETE = "locator_obsolete"    # l'interface a changé
    TIMING = "timing"                        # attente insuffisante
    DATA = "data"                            # données de test invalides
    APP_BEHAVIOR_CHANGED = "app_behavior_changed"
    OTHER = "other"


class LocatorChange(BaseModel):
    old: str
    new: str


class Diagnosis(BaseModel):
    test_id: str
    category: FailureCategory
    analysis: str                            # explication de la cause
    current_ui_checked: bool = False         # l'état actuel de l'interface a été consulté


class RepairProposal(BaseModel):
    test_id: str
    attempt: int                             # numéro de tentative (1..max_repair_attempts)
    original_file: str
    repaired_file: str
    changes: list[LocatorChange] = Field(default_factory=list)
    assertions_preserved: bool = True        # vérifié de façon déterministe par l'Agent 4
    rag_used: bool = False


class RepairRecord(BaseModel):
    """Entrée d'historique (SQLite), source du RAG de l'Agent 6."""

    test_id: str
    failure_category: FailureCategory
    error_message: str
    diagnosis: str
    changes: list[LocatorChange]
    success: bool
    created_at: str = Field(default_factory=_now)


# =========================================================================== #
# Évaluateur déterministe  (aucun LLM)
# =========================================================================== #
class MetricValue(BaseModel):
    numerator: int
    denominator: int
    value: float | None                      # None si dénominateur = 0

    @classmethod
    def of(cls, num: int, den: int) -> "MetricValue":
        return cls(numerator=num, denominator=den, value=(num / den) if den else None)


class Metrics(BaseModel):
    valid_rate: MetricValue                  # scripts valides / scripts générés
    success_rate: MetricValue                # tests réussis / tests exécutés
    repair_rate: MetricValue                 # réparés réussis sans affaiblir / tests à réparer
    stability: float | None                  # part de tests au résultat identique sur N exécutions
    coverage: MetricValue                    # fonctionnalités vérifiées par >= 1 test valide / retenues
    rag_enabled: bool = True                 # pour la comparaison avec / sans RAG
    computed_at: str = Field(default_factory=_now)


# =========================================================================== #
# État partagé de l'orchestrateur (LangGraph)
# =========================================================================== #
class PipelineState(BaseModel):
    request: TestRequest
    exploration: ExplorationResult | None = None
    analysis: AnalysisResult | None = None
    generated: list[GeneratedTest] = Field(default_factory=list)
    validations: list[ValidationReport] = Field(default_factory=list)
    results: list[TestResult] = Field(default_factory=list)
    diagnoses: list[Diagnosis] = Field(default_factory=list)
    repairs: list[RepairProposal] = Field(default_factory=list)
    metrics: Metrics | None = None
    repair_attempts: dict[str, int] = Field(default_factory=dict)  # test_id -> tentatives


# =========================================================================== #
# Lecture / écriture JSON (échanges entre composants)
# =========================================================================== #
def save_json(obj: BaseModel | list[BaseModel], path: str | Path) -> Path:
    """Écrit un modèle (ou une liste de modèles) en JSON UTF-8."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(obj, list):
        data = TypeAdapter(list[type(obj[0])]).dump_json(obj, indent=2) if obj else b"[]"
        path.write_bytes(data)
    else:
        path.write_text(obj.model_dump_json(indent=2), encoding="utf-8")
    return path


def load_json(model: type[BaseModel], path: str | Path) -> BaseModel:
    return model.model_validate_json(Path(path).read_text(encoding="utf-8"))


def load_json_list(model: type[BaseModel], path: str | Path) -> list:
    return TypeAdapter(list[model]).validate_json(Path(path).read_text(encoding="utf-8"))