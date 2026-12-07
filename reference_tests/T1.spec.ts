import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';

test('T1: la liste affiche les colonnes attendues et le nombre d\'enregistrements', async ({ page }) => {
  await login(page);
  await page.goto('web/index.php/pim/viewEmployeeList');
  await expect(page.getByRole('heading', { name: 'Employee Information' })).toBeVisible();
  const header = page.locator('.oxd-table-header');
  for (const column of ['Id', 'First (& Middle) Name', 'Last Name', 'Job Title', 'Employment Status', 'Sub Unit', 'Supervisor']) {
    await expect(header).toContainText(column);
  }
  await expect(page.getByText(/\(\d+\) Records? Found/)).toBeVisible();
  await expect(page.locator('.oxd-table-body .oxd-table-row').first()).toBeVisible();
});
