import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';

test('V2: La recherche fonctionne', async ({ page }) => {
  await login(page);
  await page.goto('web/index.php/pim/viewEmployeeList');

  const searchInput = page.getByPlaceholder('Search');
  await searchInput.fill('TestEmployee');

  const searchButton = page.getByRole('button', { name: 'Search', exact: true });
  await searchButton.click();

  await expect(page.locator('.oxd-table-row')).toBeVisible();
  await expect(page.locator('.oxd-table-row')).toHaveText('TestEmployee');
});
