"""Agent 1 : Exploration de l'interface.

Rôle (document d'architecture) : ouvrir OrangeHRM avec Playwright et collecter la
structure DOM utile : rôles ARIA, libellés, champs, boutons, liens et éléments
visibles. Cet agent n'utilise PAS de LLM : il observe, il n'interprète pas.

Entrée : configuration (`config.py`) et identifiants (`.env`).
Sortie : `ExplorationResult` écrit dans `artifacts/pim_snapshot.json`.

Usage :
    python -m agents.explorer            # navigateur invisible
    python -m agents.explorer --headed   # navigateur visible (pour déboguer)
"""

from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass
from pathlib import Path

import config
from schemas import ExplorationResult, PageSnapshot, UIElement, save_json

log = logging.getLogger(__name__)

MAX_ELEMENTS_PER_PAGE = 300


class ExplorationError(RuntimeError):
    """L'exploration n'a pas pu aboutir (connexion, page introuvable...)."""


# --------------------------------------------------------------------------- #
# Collecte dans le navigateur
# --------------------------------------------------------------------------- #
# Script exécuté dans la page : il retourne une liste de dictionnaires bruts, que
# la partie Python convertit ensuite en `UIElement`. Il est générique (HTML/ARIA) et
# ajoute le traitement des composants spécifiques d'OrangeHRM (listes déroulantes
# personnalisées `.oxd-select-text`, libellés non liés aux champs).
JS_COLLECT = r"""
() => {
  const ROLE_BY_TAG = {A: 'link', BUTTON: 'button', SELECT: 'combobox', TEXTAREA: 'textbox'};
  const ROLE_BY_TYPE = {text: 'textbox', password: 'textbox', email: 'textbox', tel: 'textbox',
    url: 'textbox', date: 'textbox', search: 'searchbox', number: 'spinbutton',
    checkbox: 'checkbox', radio: 'radio', submit: 'button', button: 'button',
    reset: 'button', file: 'file'};
  const SELECTOR = [
    'input:not([type=hidden])', 'select', 'textarea', 'button', 'a[href]',
    '[role=button]', '[role=link]', '[role=combobox]', '[role=checkbox]', '[role=radio]',
    '[role=tab]', '[role=switch]', '[role=menuitem]', '.oxd-select-text'
  ].join(',');

  const txt = s => (s || '').replace(/\s+/g, ' ').trim();
  const isVisible = el => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
  };
  const labelOf = el => {
    const aria = el.getAttribute('aria-label');
    if (aria) return txt(aria);
    const by = el.getAttribute('aria-labelledby');
    if (by) {
      const t = by.split(' ').map(i => document.getElementById(i)).filter(Boolean)
        .map(n => n.textContent).join(' ');
      if (txt(t)) return txt(t);
    }
    if (el.id) {
      const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
      if (l) return txt(l.textContent);
    }
    const wrap = el.closest('label');
    return wrap ? txt(wrap.textContent) : '';
  };
  // Libellé voisin : on remonte tant que l'ancêtre ne contient qu'un seul <label>.
  const nearLabel = el => {
    let p = el.parentElement;
    for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
      const labels = p.querySelectorAll('label');
      if (labels.length > 1) break;
      if (labels.length === 1 && !labels[0].contains(el)) return txt(labels[0].textContent);
    }
    return '';
  };

  const seen = new Set();
  const out = [];
  document.querySelectorAll(SELECTOR).forEach(el => {
    if (seen.has(el)) return;
    seen.add(el);

    const tag = el.tagName;
    const type = (el.getAttribute('type') || '').toLowerCase();
    const customSelect = el.classList.contains('oxd-select-text');
    const choice = type === 'checkbox' || type === 'radio';
    const shown = isVisible(el) || (choice && isVisible(el.closest('label') || el.parentElement));
    if (!shown) return;

    let role = el.getAttribute('role');
    if (!role) {
      role = customSelect ? 'combobox'
        : tag === 'INPUT' ? (ROLE_BY_TYPE[type || 'text'] || 'textbox')
        : (ROLE_BY_TAG[tag] || tag.toLowerCase());
    }

    const isField = tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA' || customSelect;
    const own = txt(el.textContent).slice(0, 80);
    let name = labelOf(el);
    if (!name && isField) name = nearLabel(el);
    if (!name && !isField) name = own || txt(el.getAttribute('title'));
    if (!name && isField) name = el.getAttribute('placeholder') || '';
    if (!name) return;                      // élément sans nom : inexploitable

    const required = !!el.required || el.getAttribute('aria-required') === 'true'
      || (isField && /\*/.test(nearLabel(el) + labelOf(el)));

    out.push({
      tag: tag.toLowerCase(),
      role,
      name: name.replace(/\s*\*\s*$/, ''),
      type,
      placeholder: el.getAttribute('placeholder') || '',
      id: el.id || '',
      nameAttr: el.getAttribute('name') || '',
      href: tag === 'A' ? (el.getAttribute('href') || '') : '',
      text: customSelect ? own : '',
      customSelect,
      required,
      enabled: !el.disabled && el.getAttribute('aria-disabled') !== 'true'
    });
  });
  return out;
}
"""

JS_HEADINGS = r"""
() => Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,h6'))
  .filter(h => h.getBoundingClientRect().width > 0)
  .map(h => h.textContent.replace(/\s+/g, ' ').trim())
  .filter(Boolean)
"""


# --------------------------------------------------------------------------- #
# Conversion des données brutes (fonctions pures, testables sans navigateur)
# --------------------------------------------------------------------------- #
def _ts(value: str) -> str:
    """Échappe une chaîne pour un littéral TypeScript entre apostrophes."""
    return value.replace("\\", "\\\\").replace("'", "\\'")


def build_locator_hint(raw: dict) -> str:
    """Propose un locator Playwright TypeScript (indicatif : l'Agent 3 décide du final).

    Les libellés d'OrangeHRM ne sont pas toujours reliés à leurs champs : pour les
    champs de saisie on préfère le placeholder ou l'attribut `name` au rôle + nom.
    """
    tag, role, name = raw.get("tag", ""), raw.get("role", ""), raw.get("name", "")
    if raw.get("customSelect"):
        return (f"page.locator('.oxd-input-group').filter({{ hasText: '{_ts(name)}' }})"
                ".locator('.oxd-select-text')")
    if tag in ("input", "textarea") and raw.get("placeholder"):
        return f"page.getByPlaceholder('{_ts(raw['placeholder'])}')"
    if tag in ("input", "textarea", "select") and raw.get("nameAttr"):
        return f"page.locator('{tag}[name=\"{_ts(raw['nameAttr'])}\"]')"
    if role in ("button", "link", "checkbox", "radio", "tab", "switch", "menuitem") and name:
        return f"page.getByRole('{role}', {{ name: '{_ts(name)}', exact: true }})"
    return f"page.getByText('{_ts(name)}')"


def element_from_raw(raw: dict) -> UIElement:
    attributes = {
        key: value
        for key, value in {
            "id": raw.get("id"),
            "name": raw.get("nameAttr"),
            "placeholder": raw.get("placeholder"),
            "type": raw.get("type"),
            "href": raw.get("href"),
            "value_text": raw.get("text"),
        }.items()
        if value
    }
    return UIElement(
        role=raw.get("role", ""),
        name=raw.get("name", ""),
        tag=raw.get("tag", ""),
        input_type=raw.get("type") or None,
        required=bool(raw.get("required")),
        visible=True,  # le script ne retourne que des éléments visibles
        enabled=bool(raw.get("enabled", True)),
        locator_hint=build_locator_hint(raw),
        attributes=attributes,
    )


def disambiguate_names(raw_items: list[dict]) -> list[dict]:
    """Distingue des champs qui partagent le même libellé (ex. Prénom / Nom sous
    « Employee Full Name ») en ajoutant leur placeholder : « Employee Full Name (First Name) »."""
    groups: dict[tuple, list[dict]] = {}
    for raw in raw_items:
        if raw.get("tag") in ("input", "textarea"):
            groups.setdefault((raw.get("role"), raw.get("name")), []).append(raw)

    result = []
    for raw in raw_items:
        group = groups.get((raw.get("role"), raw.get("name")), [])
        placeholders = [g.get("placeholder") for g in group]
        if (len(group) > 1 and all(placeholders) and len(set(placeholders)) == len(group)
                and raw.get("placeholder") != raw.get("name")):
            raw = {**raw, "name": f"{raw['name']} ({raw['placeholder']})"}
        result.append(raw)
    return result


def elements_from_raw(raw_items: list[dict], limit: int = MAX_ELEMENTS_PER_PAGE) -> list[UIElement]:
    """Convertit, dédoublonne et borne la liste d'éléments bruts."""
    elements, seen = [], set()
    for raw in disambiguate_names(raw_items):
        key = (raw.get("role"), raw.get("name"), raw.get("tag"), raw.get("nameAttr"),
               raw.get("placeholder"), raw.get("href"))
        if key in seen:
            continue
        seen.add(key)
        elements.append(element_from_raw(raw))
        if len(elements) >= limit:
            break
    return elements


# --------------------------------------------------------------------------- #
# Exploration
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class PageSpec:
    key: str   # sert à nommer la capture d'écran
    path: str  # chemin relatif à l'URL de base


PIM_PAGES = [
    PageSpec("employee_list", "/web/index.php/pim/viewEmployeeList"),
    PageSpec("add_employee", "/web/index.php/pim/addEmployee"),
]


class PimExplorer:
    """Parcourt le module PIM et construit l'`ExplorationResult`."""

    def __init__(self, *, base_url: str | None = None, user: str | None = None,
                 password: str | None = None, headless: bool | None = None,
                 timeout_ms: int | None = None, screenshots_dir: Path | None = None):
        self.base_url = (base_url or config.ORANGEHRM_URL).rstrip("/")
        self.user = user or config.ORANGEHRM_USER
        self.password = password or config.ORANGEHRM_PASSWORD
        self.headless = config.EXPLORER_HEADLESS if headless is None else headless
        self.timeout_ms = timeout_ms or config.EXPLORER_TIMEOUT_MS
        self.screenshots_dir = Path(screenshots_dir or config.SCREENSHOTS_DIR)

    # -- étapes -------------------------------------------------------------- #
    def run(self) -> ExplorationResult:
        from playwright.sync_api import sync_playwright

        if not self.user or not self.password:
            raise ExplorationError("ORANGEHRM_USER et ORANGEHRM_PASSWORD doivent être définis dans .env")
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=self.headless)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.set_default_timeout(self.timeout_ms)
            try:
                self._login(page)
                pages = self._explore_pages(page)
            finally:
                browser.close()

        if not pages:
            raise ExplorationError("Aucune page explorée")
        return ExplorationResult(pages=pages)

    def _login(self, page) -> None:
        from playwright.sync_api import TimeoutError as PWTimeout

        log.info("Connexion à %s", self.base_url)
        try:
            page.goto(f"{self.base_url}/web/index.php/auth/login")
            page.get_by_placeholder("Username").fill(self.user)
            page.get_by_placeholder("Password").fill(self.password)
            page.get_by_role("button", name="Login").click()
            page.wait_for_url("**/dashboard/index")
        except PWTimeout as exc:
            shot = self.screenshots_dir / "login_error.png"
            page.screenshot(path=str(shot))
            raise ExplorationError(
                f"Connexion impossible (URL atteinte : {page.url}). Capture : {shot}. "
                "Vérifiez ORANGEHRM_URL, l'identifiant et le mot de passe dans .env."
            ) from exc
    

    def _explore_pages(self, page) -> list[PageSnapshot]:
        snapshots: list[PageSnapshot] = []

        # 1. Liste des employés, puis fiche du premier employé (fonction « modifier »)
        snapshots.append(self._visit(page, PIM_PAGES[0]))
        details = self._open_first_employee(page)
        if details:
            snapshots.append(details)

        # 2. Formulaire d'ajout
        snapshots.append(self._visit(page, PIM_PAGES[1]))
        return snapshots

    def _visit(self, page, spec: PageSpec) -> PageSnapshot:
        log.info("Exploration : %s", spec.path)
        page.goto(f"{self.base_url}{spec.path}")
        return self._capture(page, spec.key)

    def _open_first_employee(self, page) -> PageSnapshot | None:
        """Ouvre la fiche du premier employé de la liste. Retourne None s'il n'y en a pas."""
        from playwright.sync_api import TimeoutError as PWTimeout

        rows = page.locator(".oxd-table-body .oxd-table-card")
        if rows.count() == 0:
            log.warning("Aucun employé dans la liste : la fiche employé n'est pas explorée. "
                        "Créez au moins un employé dans OrangeHRM puis relancez.")
            return None
        try:
            rows.first.click()
            page.wait_for_url("**/pim/viewPersonalDetails/**")
        except PWTimeout:
            log.warning("Impossible d'ouvrir la fiche du premier employé")
            return None
        return self._capture(page, "employee_details")

    def _settle(self, page) -> None:
        """Attend que la page (application monopage) ait fini de charger ses données."""
        from playwright.sync_api import TimeoutError as PWTimeout

        for step in (lambda: page.wait_for_load_state("networkidle"),
                     lambda: page.locator(".oxd-form-loader, .oxd-loading-spinner")
                                 .first.wait_for(state="hidden", timeout=5000)):
            try:
                step()
            except PWTimeout:
                pass  # pas de loader visible, ou page déjà stable

    def _capture(self, page, key: str) -> PageSnapshot:
        self._settle(page)
        raw_elements = page.evaluate(JS_COLLECT)
        headings = page.evaluate(JS_HEADINGS)

        try:
            aria = page.locator("body").aria_snapshot()
        except Exception:  # Playwright ancien : aria_snapshot indisponible
            aria = None

        shot = self.screenshots_dir / f"{key}.png"
        page.screenshot(path=str(shot), full_page=True)

        elements = elements_from_raw(raw_elements)
        log.info("  %s : %d éléments, titres %s", key, len(elements), headings[:3])
        return PageSnapshot(
            url=page.url,
            title=page.title(),
            module="PIM",
            headings=headings,
            aria_snapshot=aria,
            elements=elements,
            screenshot_path=str(shot),
        )


# --------------------------------------------------------------------------- #
# Point d'entrée
# --------------------------------------------------------------------------- #
def run_exploration(*, headless: bool | None = None, output: Path | None = None) -> ExplorationResult:
    """Explore le PIM et écrit le résultat JSON (utilisé par l'orchestrateur)."""
    config.ensure_dirs()
    result = PimExplorer(headless=headless).run()
    save_json(result, output or config.SNAPSHOT_PATH)
    return result


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="Agent 1 : exploration du module PIM")
    parser.add_argument("--headed", action="store_true", help="afficher le navigateur")
    parser.add_argument("--out", type=Path, default=None, help="fichier JSON de sortie")
    args = parser.parse_args()

    try:
        result = run_exploration(headless=False if args.headed else None, output=args.out)
    except ExplorationError as exc:
        raise SystemExit(f"ÉCHEC : {exc}")
    total = sum(len(p.elements) for p in result.pages)
    print(f"OK : {len(result.pages)} pages, {total} éléments -> {args.out or config.SNAPSHOT_PATH}")


if __name__ == "__main__":
    main()
