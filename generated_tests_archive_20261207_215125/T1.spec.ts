import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';
test('V1: Vérifier l\'affichage de la liste des employés', async ({ page }) => {
  await login(page);
  await page.goto('web/index.php/pim/viewEmployeeList');

  await expect(page.getByPlaceholder('Search')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Reset', exact: true })).toBeVisible();

  const row = page.locator('.oxd-table-body .oxd-table-row').first();
  await expect(row).toBeVisible();
});
