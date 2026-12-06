import config
import schemas
from agents import generator as G
from llm import LLMError
from rag.retriever import RetrievedChunk

GOOD = """```typescript
import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';

test('V1: Ajout', async ({ page }) => {
  await login(page);
  await page.goto('web/index.php/pim/addEmployee');
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeVisible();
});
```"""


def verification(i=1, **kw):
    base = dict(id=f"V{i}", feature_id="F1", title="Ajout", steps=["Ouvrir le formulaire", "Cliquer sur Save"],
                expected="Le bouton Save est visible", target_elements=["Save"])
    return schemas.Verification(**{**base, **kw})


def analysis(*verifs):
    return schemas.AnalysisResult(features=[schemas.Feature(id="F1", name="Ajouter un employé")],
                                  verifications=list(verifs))


class FakeRetriever:
    def retrieve(self, collection, query, k=None):
        assert collection == config.RAG_COLLECTION_PLAYWRIGHT
        return [RetrievedChunk("Prefer getByRole locators.", "playwright_best_practices.md", "Locators", 0.1)]


def make(tmp_path, exploration, llm, **kw):
    return G.Generator(exploration_provider=lambda: exploration, llm=llm, generated_dir=tmp_path,
                       retriever=FakeRetriever(), **kw)


def test_extract_code_variants():
    assert G.extract_code("Voici :\n```ts\nconst a = 1;\n```\nfin") == "const a = 1;"
    assert G.extract_code("```typescript\nx\n```") == "x"
    assert G.extract_code("  import x;  ") == "import x;"


def test_normalize_script_adds_missing_imports_only():
    out = G.normalize_script("test('x', async ({ page }) => { await login(page); });")
    assert out.startswith(G.PW_IMPORT) and G.HELPER_IMPORT in out
    complete = "import { test, expect } from '@playwright/test';\ntest('x', async () => {});"
    assert G.normalize_script(complete) == complete + "\n"


def test_test_id_convention_matches_orchestrator():
    from orchestrator.graph import test_id_for

    for i in (1, 2, 12):
        assert G.test_id_for(verification(i)) == test_id_for(verification(i))


def test_relative_url_strips_base_and_leading_slash(monkeypatch):
    monkeypatch.setattr(config, "ORANGEHRM_URL", "http://localhost/orangehrm")
    assert G.relative_url("http://localhost/orangehrm/web/index.php/pim/addEmployee") == "web/index.php/pim/addEmployee"


def test_select_elements_prefers_targets_and_pads(exploration):
    chosen = G.select_elements(exploration, ["Save"], minimum=3)
    assert chosen[0].name == "Save" and len(chosen) >= 3
    assert all(e.role != "link" for e in chosen[1:])
    assert G.select_elements(None, ["Save"]) == []


def test_generate_writes_one_file_per_verification(tmp_path, exploration, request_obj):
    prompts = []
    agent = make(tmp_path, exploration, lambda s, p: prompts.append(p) or GOOD)
    tests = agent.generate(analysis(verification(1), verification(2)), request_obj, [verification(1), verification(2)])

    assert [t.test_id for t in tests] == ["T1", "T2"] and all(t.attempt == 0 for t in tests)
    assert (tmp_path / "T1.spec.ts").read_text(encoding="utf-8").startswith("import { test, expect }")
    assert 'button "Save" ->' in prompts[0] and "Ajouter un employé" in prompts[0]
    assert "Prefer getByRole locators." in prompts[0] and tests[0].rag_used


def test_rag_disabled(tmp_path, exploration, request_obj):
    request_obj.use_rag = False
    prompts = []
    agent = make(tmp_path, exploration, lambda s, p: prompts.append(p) or GOOD)
    (t,) = agent.generate(analysis(verification()), request_obj, [verification()])
    assert "Prefer getByRole" not in prompts[0] and not t.rag_used


def test_llm_failure_still_returns_a_test_marked_failed(tmp_path, exploration, request_obj):
    def boom(system, prompt):
        raise LLMError("hors service")

    (t,) = make(tmp_path, exploration, boom).generate(analysis(verification()), request_obj, [verification()])
    assert t.test_id == "T1" and "GENERATION FAILED" in (tmp_path / "T1.spec.ts").read_text(encoding="utf-8")


def test_regeneration_receives_validator_feedback_and_previous_version(tmp_path, exploration, request_obj):
    (tmp_path / "T1.spec.ts").write_text("// ancienne version\n", encoding="utf-8")
    prompts = []
    agent = make(tmp_path, exploration, lambda s, p: prompts.append(p) or GOOD,
                 feedback=lambda tid: ["[syntax] ligne 4 TS2322"] if tid == "T1" else [])
    agent.generate(analysis(verification()), request_obj, [verification()])
    assert "refused by the validator" in prompts[0] and "TS2322" in prompts[0] and "ancienne version" in prompts[0]


def test_first_generation_has_no_feedback_section(tmp_path, exploration, request_obj):
    prompts = []
    make(tmp_path, exploration, lambda s, p: prompts.append(p) or GOOD).generate(
        analysis(verification()), request_obj, [verification()])
    assert "refused by the validator" not in prompts[0]


def test_missing_snapshot_is_tolerated(tmp_path, request_obj):
    agent = make(tmp_path, None, lambda s, p: GOOD)
    (t,) = agent.generate(analysis(verification()), request_obj, [verification()])
    assert t.test_id == "T1"