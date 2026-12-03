from agents.explorer import (
    build_locator_hint,
    disambiguate_names,
    element_from_raw,
    elements_from_raw,
)


def raw(**kw):
    base = dict(tag="input", role="textbox", name="", type="", placeholder="", id="",
                nameAttr="", href="", text="", customSelect=False, required=False, enabled=True)
    return {**base, **kw}


def test_hint_prefers_placeholder_for_inputs():
    assert build_locator_hint(raw(name="Username", placeholder="Username")) == \
        "page.getByPlaceholder('Username')"


def test_hint_uses_name_attribute_without_placeholder():
    assert build_locator_hint(raw(name="Employee Id", nameAttr="empId")) == \
        "page.locator('input[name=\"empId\"]')"


def test_hint_role_for_buttons_and_links():
    assert build_locator_hint(raw(tag="button", role="button", name="Save")) == \
        "page.getByRole('button', { name: 'Save', exact: true })"
    assert "getByRole('link'" in build_locator_hint(raw(tag="a", role="link", name="PIM"))


def test_hint_custom_select():
    hint = build_locator_hint(raw(tag="div", role="combobox", name="Job Title", customSelect=True))
    assert "hasText: 'Job Title'" in hint and ".oxd-select-text" in hint


def test_hint_escapes_quotes():
    assert "\\'" in build_locator_hint(raw(tag="button", role="button", name="Driver's License"))


def test_element_from_raw_fields():
    el = element_from_raw(raw(name="First Name", placeholder="First Name", nameAttr="firstName",
                              required=True, type="text"))
    assert el.required and el.visible and el.input_type == "text"
    assert el.attributes["name"] == "firstName"


def test_elements_are_deduplicated_and_bounded():
    items = [raw(tag="button", role="button", name="Save")] * 3 + \
            [raw(tag="button", role="button", name=f"B{i}") for i in range(10)]
    assert len(elements_from_raw(items)) == 11
    assert len(elements_from_raw(items, limit=5)) == 5


def test_disambiguate_shared_labels():
    items = [raw(name="Employee Full Name", placeholder=p) for p in ("First Name", "Last Name")]
    assert [i["name"] for i in disambiguate_names(items)] == \
        ["Employee Full Name (First Name)", "Employee Full Name (Last Name)"]


def test_disambiguate_leaves_unique_labels_alone():
    items = [raw(name="Username", placeholder="Username"), raw(name="Password", placeholder="Password")]
    assert [i["name"] for i in disambiguate_names(items)] == ["Username", "Password"]
