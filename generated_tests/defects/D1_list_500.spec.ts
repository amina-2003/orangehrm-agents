import { test, expect } from '@playwright/test';
import { login } from '../../tests_e2e/helpers';
import { watch, writeEvidence } from './diag';

test('D1: erreur serveur 500 sur la liste des employés (panne injectée)', async ({ page }) => {
  await login(page);
  const diag = watch(page);
  await page.route(/\/api\/v2\/pim\/employees(\?|$)/, (route) =>
    route.fulfill({
      status: 500,
      contentType: 'application/json',
      body: JSON.stringify({ error: { status: '500', message: 'Internal Server Error (injected)' } }),
    }),
  );
  await page.goto('web/index.php/pim/viewEmployeeList');

  const feedback = page.locator('.oxd-toast, .oxd-alert').first();
  const shown = await feedback
    .waitFor({ state: 'visible', timeout: 6000 })
    .then(() => true)
    .catch(() => false);
  const feedbackText = shown ? (await feedback.innerText()).replace(/\s+/g, ' ').trim() : '';
  const noRecords = await page.getByText('No Records Found').first().isVisible().catch(() => false);

  writeEvidence('D1', {
    id: 'D1',
    title: "Erreur serveur sur la liste des employés",
    origin: "panne injectée (simulée) ; la réaction de l'interface est réelle",
    verdict: shown ? 'OK' : 'APP_DEFECT',
    observed: shown
      ? `L'interface prévient l'utilisateur : « ${feedbackText} ».`
      : "L'interface n'affiche aucun message d'erreur quand la liste ne peut pas être chargée.",
    evidence: [
      'Réponse simulée : GET /api/v2/pim/employees -> HTTP 500',
      `Message d'erreur visible pour l'utilisateur : ${shown ? 'oui' : 'non'}`,
      `Texte « No Records Found » affiché : ${noRecords ? 'oui' : 'non'}`,
      ...diag.failedRequests,
    ],
    explanation:
      "Quand le serveur échoue, l'utilisateur doit être informé. Sans message, il croit que la page est " +
      'simplement vide' +
      (noRecords
        ? ", et « No Records Found » lui laisse même croire qu'il n'existe aucun employé alors que les données n'ont pas pu être chargées."
        : '.'),
    suggestion:
      "Gérer l'échec de GET /api/v2/pim/employees côté interface : afficher un message d'erreur (toast) " +
      'et ne pas afficher « No Records Found » dans ce cas.',
  });
  expect(shown, "DEFECT-D1: aucun message d'erreur quand le serveur répond 500 sur la liste").toBe(true);
});