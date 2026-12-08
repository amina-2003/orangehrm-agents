import { test, expect } from '@playwright/test';
import { login } from '../../tests_e2e/helpers';
import { watch, unique, writeEvidence } from './diag';

const PAGES = [
  'web/index.php/pim/viewEmployeeList',
  'web/index.php/pim/addEmployee',
  'web/index.php/pim/viewPersonalDetails/empNumber/1',
];

test('H1: parcourir le module PIM ne produit aucune erreur technique', async ({ page }) => {
  await login(page);
  const diag = watch(page);
  for (const p of PAGES) {
    await page.goto(p);
    await page.waitForLoadState('networkidle');
  }
  const problems = unique([
    ...diag.failedRequests.map((x) => `Requête en échec : ${x}`),
    ...diag.pageErrors.map((x) => `Exception JavaScript : ${x}`),
    ...diag.consoleErrors.map((x) => `Erreur console : ${x}`),
  ]);
  writeEvidence('H1', {
    id: 'H1',
    title: 'Santé technique du module PIM',
    origin: 'comportement réel',
    verdict: problems.length ? 'APP_DEFECT' : 'OK',
    observed: `${PAGES.length} pages parcourues : ${problems.length} erreur(s) technique(s) relevée(s).`,
    evidence: problems,
    explanation:
      "Ces erreurs apparaissent pendant l'usage normal : requêtes refusées ou introuvables côté serveur " +
      "(4xx/5xx) ou exceptions JavaScript. Elles ne bloquent pas forcément l'utilisateur, mais elles " +
      'révèlent une ressource manquante, une route défaillante ou un code interface fragile.',
    suggestion:
      "Ouvrir la page concernée avec les outils développeur du navigateur (F12, onglets Réseau et Console), " +
      "reproduire la navigation et corriger la requête ou l'exception listée dans les preuves.",
  });
  expect(problems, `DEFECT-H1: ${problems.length} erreur(s) technique(s) en parcourant le module PIM`).toEqual([]);
});