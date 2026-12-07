"""Client LLM unique pour tous les agents.

Les agents n'appellent jamais un SDK directement : ils passent par `call_llm`
(texte) ou `call_llm_json` (sortie validée par un modèle Pydantic). Changer de
fournisseur ou de modèle ne demande donc qu'une modification du fichier `.env` :

    LLM_PROVIDER=anthropic | openai
    LLM_MODEL=<nom du modèle>
    LLM_API_KEY=<clé>
    LLM_BASE_URL=<optionnel : API compatible OpenAI, ex. Ollama, Mistral, Gemini>
"""

from __future__ import annotations

import json
import logging
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

import config

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """Erreur d'appel au LLM ou réponse inexploitable."""

def _with_rate_limit_retry(call, max_attempts=6):
    """Réessaie après un 429 (limite de tokens par minute) en attendant le délai indiqué par l'API."""
    import re
    import time

    import openai

    for attempt in range(1, max_attempts + 1):
        try:
            return call()
        except openai.RateLimitError as exc:
            if attempt == max_attempts:
                raise
            m = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", str(exc))
            wait = (int(m.group(1) or 0) * 60 + float(m.group(2))) if m else 20.0
            wait = min(wait + 2, 90)
            print(f"  Limite de débit atteinte (429) : attente de {wait:.0f} s (essai {attempt}/{max_attempts})", flush=True)
            time.sleep(wait)
# --------------------------------------------------------------------------- #
# Appel brut
# --------------------------------------------------------------------------- #
def call_llm(system: str, prompt: str, *, max_tokens: int | None = None) -> str:
    """Envoie un prompt au LLM configuré et retourne le texte de la réponse."""
    config.require_llm()
    max_tokens = max_tokens or config.LLM_MAX_TOKENS

    if config.LLM_PROVIDER == "anthropic":
        return _call_anthropic(system, prompt, max_tokens)
    if config.LLM_PROVIDER == "openai":
        return _with_rate_limit_retry(lambda: _call_openai(system, prompt, max_tokens))
    if config.LLM_PROVIDER == "ollama":
        return _call_ollama(system, prompt, max_tokens)
    raise LLMError(
        f"LLM_PROVIDER inconnu : {config.LLM_PROVIDER!r} (attendu : anthropic ou openai)"
    )


def _call_anthropic(system: str, prompt: str, max_tokens: int) -> str:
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
    return "".join(b.text for b in response.content if getattr(b, "type", "") == "text")


def _call_openai(system: str, prompt: str, max_tokens: int) -> str:
    """API OpenAI ou tout serveur compatible (Ollama, Mistral, Gemini...)."""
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
    return response.choices[0].message.content or ""
def _call_ollama(system: str, prompt: str, max_tokens: int) -> str:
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

        return response.choices[0].message.content or ""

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
    d'erreur (jusqu'à `retries` fois) avant de lever `LLMError`.
    """
    current_prompt = prompt
    last_error = ""
    for attempt in range(retries + 1):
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
