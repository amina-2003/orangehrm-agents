"""Teste le script de collecte JavaScript de l'Agent 1 sur une page locale (sans OrangeHRM).
Ignoré automatiquement si Chromium n'est pas installé."""

import pytest

pytest.importorskip("playwright")

from agents.explorer import JS_COLLECT, JS_HEADINGS, elements_from_raw

HTML = """
<h6>Add Employee</h6>
<form>
  <div class="oxd-input-group">
    <label class="oxd-label">Employee Full Name</label>
    <input name="firstName" placeholder="First Name">
    <input name="lastName" placeholder="Last Name">
  </div>
  <div class="oxd-input-group">
    <label>Job Title <span>*</span></label>
    <div class="oxd-select-text" tabindex="0"><div class="oxd-select-text-input">-- Select --</div></div>
  </div>
  <label><input type="checkbox" style="opacity:0;width:0;height:0"><span>Create Login Details</span></label>
  <input type="hidden" name="csrf">
  <div style="display:none"><button>Caché</button></div>
  <button type="button">Cancel</button>
  <button type="submit">Save</button>
  <a href="/pim">PIM</a>
</form>
"""


@pytest.fixture(scope="module")
def page():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as exc:
            pytest.skip(f"Chromium indisponible : {exc}")
        page = browser.new_page()
        yield page
        browser.close()


@pytest.mark.browser
def test_collector_extracts_expected_elements(page):
    page.set_content(HTML)
    elements = elements_from_raw(page.evaluate(JS_COLLECT))
    by_name = {e.name: e for e in elements}

    assert page.evaluate(JS_HEADINGS) == ["Add Employee"]
    assert "Employee Full Name (First Name)" in by_name
    assert "Employee Full Name (Last Name)" in by_name
    assert by_name["Job Title"].role == "combobox" and by_name["Job Title"].required
    assert by_name["Create Login Details"].role == "checkbox"   # case à cocher masquée visuellement
    assert by_name["Save"].role == "button" and by_name["PIM"].role == "link"
    assert "Caché" not in by_name and "csrf" not in {e.attributes.get("name") for e in elements}
