import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';
test('V104: La recherche d\'un nom inexistant affiche une liste vide', async ({ page }) => {
  await login(page);
  await page.goto('web/index.php/pim/viewEmployeeList');

  // Type a non‑existent employee name
  await page.getByPlaceholder('Type for hints...').first().type('zzzzqqqq');

  // Click the Search button
  await page.getByRole('button', { name: 'Search', exact: true }).click();

  // Verify that the "No Records Found" message is displayed
  await expect(page.getByText('No Records Found').first()).toBeVisible();
});
