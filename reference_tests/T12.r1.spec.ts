import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';

test('T12: la recherche d\'un identifiant inexistant affiche une liste vide', async ({ page }) => {
  await login(page);
  await page.goto('web/index.php/pim/viewEmployeeList');
  await page.locator('.oxd-input-group').filter({ hasText: 'Employee Id' }).locator('input').fill('00000000');
  await page.getByRole('button', { name: 'Search', exact: true }).click();
  await expect(page.getByText('No Records Found').first()).toBeVisible();
  await expect(page.locator('.oxd-table-body .oxd-table-row')).toHaveCount(0);
});
