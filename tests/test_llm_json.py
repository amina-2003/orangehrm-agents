import pytest
from pydantic import BaseModel

import llm


class Answer(BaseModel):
    value: int


def test_extract_json_plain_and_fenced():
    assert llm.extract_json('{"value": 1}') == '{"value": 1}'
    assert llm.extract_json('```json\n{"value": 1}\n```') == '{"value": 1}'
    assert llm.extract_json('Voici :\n{"value": 1}\nMerci') == '{"value": 1}'


def test_extract_json_without_object():
    with pytest.raises(llm.LLMError):
        llm.extract_json("pas de json ici")


def test_call_llm_json_retries_then_succeeds(monkeypatch):
    responses = iter(["n'importe quoi", '{"value": "abc"}', '{"value": 3}'])
    prompts = []

    def fake(system, prompt, max_tokens=None):
        prompts.append(prompt)
        return next(responses)

    monkeypatch.setattr(llm, "call_llm", fake)
    assert llm.call_llm_json("sys", "question", Answer).value == 3
    assert "invalide" in prompts[1]  # l'erreur est renvoyée au LLM


def test_call_llm_json_gives_up(monkeypatch):
    monkeypatch.setattr(llm, "call_llm", lambda *a, **k: "rien")
    with pytest.raises(llm.LLMError):
        llm.call_llm_json("sys", "q", Answer, retries=1)


def test_unknown_provider(monkeypatch):
    import config

    monkeypatch.setattr(config, "LLM_PROVIDER", "inconnu")
    monkeypatch.setattr(config, "LLM_MODEL", "m")
    monkeypatch.setattr(config, "LLM_API_KEY", "k")
    with pytest.raises(llm.LLMError):
        llm.call_llm("s", "p")
