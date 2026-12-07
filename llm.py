"""Client LLM unique pour tous les agents.

Les agents n'appellent jamais un SDK directement : ils passent par `call_llm`
(texte) ou `call_llm_json` (sortie validée par un modèle Pydantic). Changer de
fournisseur ou de modèle ne demande donc qu'une modification du fichier `.env` :

    LLM_PROVIDER=anthropic | openai | ollama
    LLM_MODEL=<nom du modèle>
    LLM_API_KEY=<clé>
    LLM_BASE_URL=<optionnel : API compatible OpenAI, ex. Mistral, Gemini>
    OLLAMA_BASE_URL=<adresse du serveur Ollama>

Chaque appel est mesuré (tokens, durée, succès) par `observability.metrics`, sans jamais
bloquer l'appel si la mesure échoue.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import TypeVar

from pydantic import BaseModel, ValidationError

import config
from observability import metrics

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """Erreur d'appel au LLM ou réponse inexploitable."""


@dataclass
class LLMResult:
    text: str
    input_tokens: int | None = None    # None : le fournisseur ne les a pas communiqués (estimation)
    output_tokens: int | None = None


# --------------------------------------------------------------------------- #
# Appel brut
# --------------------------------------------------------------------------- #
def call_llm(system: str, prompt: str, *, max_tokens: int | None = None) -> str:
    """Envoie un prompt au LLM configuré et retourne le texte de la réponse."""
    config.require_llm()
    max_tokens = max_tokens or config.LLM_MAX_TOKENS

    start = time.perf_counter()
    try:
        result = _dispatch(system, prompt, max_tokens)
    except Exception as exc:
        metrics.record_llm_call(input_tokens=None, output_tokens=None, input_chars=len(system) + len(prompt),
                                output_chars=0, duration_ms=int((time.perf_counter() - start) * 1000),
                                success=False, error=f"{type(exc).__name__}: {exc}")
        raise
    metrics.record_llm_call(input_tokens=result.input_tokens, output_tokens=result.output_tokens,
                            input_chars=len(system) + len(prompt), output_chars=len(result.text),
                            duration_ms=int((time.perf_counter() - start) * 1000), success=True)
    return result.text


def _dispatch(system: str, prompt: str, max_tokens: int) -> LLMResult:
    if config.LLM_PROVIDER == "anthropic":
        return _call_anthropic(system, prompt, max_tokens)
    if config.LLM_PROVIDER == "openai":
        return _call_openai(system, prompt, max_tokens)
    if config.LLM_PROVIDER == "ollama":
        return _call_ollama(system, prompt, max_tokens)
    raise LLMError(
        f"LLM_PROVIDER inconnu : {config.LLM_PROVIDER!r} (attendu : anthropic, openai ou ollama)"
    )


def _usage(response, in_name: str, out_name: str) -> tuple[int | None, int | None]:
    usage = getattr(response, "usage", None)
    return getattr(usage, in_name, None), getattr(usage, out_name, None)


def _call_anthropic(system: str, prompt: str, max_tokens: int) -> LLMResult:
    try:
        import anthropic
    except ImportError as exc:  # pragma: no cover
        raise LLMError("Paquet manquant : pip install anthropic") from exc

    client = anthropic.Anthropic(api_key=config.LLM_API_KEY)
    response = client.messages.create(
        model=config.LLM_MODEL,
        max_tokens=max_tokens,
        temperature=config.LLM_TEMPERATURE,
        system=system,
        messages=[{"role": "user", "content": prompt}],
    )
    text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text")
    return LLMResult(text, *_usage(response, "input_tokens", "output_tokens"))


def _call_openai(system: str, prompt: str, max_tokens: int) -> LLMResult:
    """API OpenAI ou tout serveur compatible (Mistral, Gemini...)."""
    try:
        from openai import OpenAI
    except ImportError as exc:  # pragma: no cover
        raise LLMError("Paquet manquant : pip install openai") from exc

    client = OpenAI(
        api_key=config.LLM_API_KEY or "not-needed",
        base_url=config.LLM_BASE_URL or None,
    )
    response = client.chat.completions.create(
        model=config.LLM_MODEL,
        temperature=config.LLM_TEMPERATURE,
        max_tokens=max_tokens,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
    )
    return LLMResult(response.choices[0].message.content or "",
                     *_usage(response, "prompt_tokens", "completion_tokens"))


def _call_ollama(system: str, prompt: str, max_tokens: int) -> LLMResult:
    """Appelle un modèle local via le serveur Ollama."""

    try:
        from openai import OpenAI
    except ImportError as exc:
        raise LLMError("Paquet manquant : pip install openai") from exc

    try:
        client = OpenAI(
            base_url=f"{config.OLLAMA_BASE_URL.rstrip('/')}/v1",
            api_key="ollama",
        )

        response = client.chat.completions.create(
            model=config.LLM_MODEL,
            temperature=config.LLM_TEMPERATURE,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        )

        return LLMResult(response.choices[0].message.content or "",
                         *_usage(response, "prompt_tokens", "completion_tokens"))

    except Exception as exc:
        raise LLMError(f"Erreur lors de l'appel à Ollama : {exc}") from exc


# --------------------------------------------------------------------------- #
# Sortie structurée
# --------------------------------------------------------------------------- #
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def extract_json(text: str) -> str:
    """Isole l'objet JSON d'une réponse (retire les clôtures ``` et le texte autour)."""
    cleaned = _FENCE.sub("", text.strip())
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise LLMError("Aucun objet JSON trouvé dans la réponse du LLM")
    return cleaned[start : end + 1]


def call_llm_json(
    system: str,
    prompt: str,
    model: type[T],
    *,
    retries: int = 2,
    max_tokens: int | None = None,
) -> T:
    """Appelle le LLM et valide la réponse avec `model`.

    En cas de JSON invalide ou non conforme, le LLM est relancé avec le message
    d'erreur (jusqu'à `retries` fois) avant de lever `LLMError`. Le numéro de tentative
    est transmis aux mesures : les relances coûteuses deviennent visibles dans Grafana.
    """
    current_prompt = prompt
    last_error = ""
    for attempt in range(retries + 1):
        with metrics.attempt_scope(attempt):
            raw = call_llm(system, current_prompt, max_tokens=max_tokens)
        try:
            return model.model_validate_json(extract_json(raw))
        except (LLMError, ValidationError, json.JSONDecodeError) as exc:
            last_error = str(exc)
            log.warning("Réponse LLM invalide (tentative %d/%d) : %s",
                        attempt + 1, retries + 1, last_error[:300])
            current_prompt = (
                f"{prompt}\n\nTa réponse précédente était invalide :\n{last_error[:800]}\n"
                "Réponds uniquement avec l'objet JSON corrigé, sans texte autour."
            )
    raise LLMError(f"Réponse LLM invalide après {retries + 1} tentatives : {last_error[:300]}")