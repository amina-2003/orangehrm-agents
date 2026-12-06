import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';

test('T3: la liste des employes contient au moins une ligne de donnees', async ({ page }) => {
  await login(page);
  await page.goto('web/index.php/pim/viewEmployeeList');
  await expect(page).toHaveURL(/viewEmployeeList/);
  await expect(page.locator('.oxd-table-body .oxd-table-row').first()).toContainText('0001');
});
