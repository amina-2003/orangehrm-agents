import { test, expect } from '@playwright/test';
import { login, searchById } from '../tests_e2e/helpers';

test('T5: la recherche d\'un employe inexistant affiche une liste vide', async ({ page }) => {
  await login(page);
  await searchById(page, '00000000');
  await expect(page.getByText('No Records Found').first()).toBeVisible();
  await expect(page.locator('.oxd-table-body .oxd-table-row')).toHaveCount(0);
});
