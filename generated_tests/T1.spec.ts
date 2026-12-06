import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';

test('T1: la liste des employes affiche un employe', async ({ page }) => {
  await login(page);
  await page.goto('web/index.php/pim/viewEmployeeList');
  await expect(page.getByRole('row').filter({ hasText: 'GHAZZA GHORBEL' }).first()).toBeVisible();
  await expect(page.getByRole('row').filter({ hasText: '0001' }).first()).toContainText('GHAZZA GHORBEL');
});
