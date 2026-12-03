import schemas
from agents import analyst
from rag.retriever import RetrievedChunk


def verification(**kw):
    base = dict(id="X", feature_id="F1", title="Titre", steps=["étape"], expected="résultat",
                target_elements=["Search"], priority="medium")
    return schemas.Verification(**{**base, **kw})


class FakeRetriever:
    def retrieve(self, collection, query, k=None):
        return [RetrievedChunk("Required fields...", "pim_add_employee.md", "Fields", 0.1)]


def make_llm(items):
    def llm_json(system, prompt, model):
        llm_json.prompt = prompt
        return model(verifications=items)
    return llm_json


def test_features_are_numbered_from_scope(request_obj):
    features = analyst.build_features(request_obj)
    assert [f.id for f in features] == ["F1", "F2", "F3", "F4"]
    assert features[0].name == request_obj.scope[0]


def test_render_snapshot_is_compact(exploration):
    text = analyst.render_snapshot(exploration)
    assert "Add Employee" in text and 'textbox "Employee Full Name (First Name)"' in text
    assert "required" in text and "(+" not in text
    assert "(+ " in analyst.render_snapshot(exploration, max_elements=3)


def test_analyze_end_to_end_with_fake_llm(exploration, request_obj):
    llm = make_llm([
        verification(feature_id="F1", title="Liste visible", target_elements=["Search"]),
        verification(feature_id="F3", title="Ajout", target_elements=["Save", "Bouton inventé"]),
    ])
    result = analyst.analyze(exploration, request_obj, retriever=FakeRetriever(), llm_json=llm)

    assert [v.id for v in result.verifications] == ["V1", "V2"]
    assert result.verifications[1].target_elements == ["Save"]   # élément inventé retiré
    assert result.rag_sources and result.rag_sources[0] == "pim_add_employee.md > Fields"
    assert "Required fields..." in llm.prompt                     # contexte RAG injecté
    assert len(result.features) == 4


def test_postprocess_drops_unknown_feature_duplicates_and_empty(exploration, request_obj):
    features = analyst.build_features(request_obj)
    raw = [
        verification(feature_id="F9", title="Fonctionnalité inconnue"),
        verification(feature_id="F1", title="Doublon"),
        verification(feature_id="f1", title="doublon"),
        verification(feature_id="F2", title="Sans étapes", steps=[]),
        verification(feature_id=features[1].name, title="Rattaché par le nom"),
    ]
    out = analyst.postprocess(raw, features, exploration)
    assert [(v.id, v.feature_id) for v in out] == [("V1", "F1"), ("V2", "F2")]


def test_no_rag_when_disabled(exploration, request_obj):
    request_obj.use_rag = False
    llm = make_llm([verification()])
    result = analyst.analyze(exploration, request_obj, retriever=FakeRetriever(), llm_json=llm)
    assert result.rag_sources == []
    assert "(none)" in llm.prompt


def test_error_when_nothing_usable(exploration, request_obj):
    import pytest

    llm = make_llm([verification(feature_id="F9")])
    with pytest.raises(analyst.AnalysisError):
        analyst.analyze(exploration, request_obj, retriever=FakeRetriever(), llm_json=llm)


def test_uncovered_features(request_obj):
    features = analyst.build_features(request_obj)
    missing = analyst.uncovered_features(features, [verification(feature_id="F1")])
    assert [f.id for f in missing] == ["F2", "F3", "F4"]
