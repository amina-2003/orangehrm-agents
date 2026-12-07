import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';
test('V2: Vérifier la disponibilité du champ de recherche d’employé', async ({ page }) => {
  await login(page);

  await page.goto('web/index.php/pim/viewEmployeeList');

  const employeeNameField = page.getByPlaceholder('Type for hints...').first();
  const searchButton = page.getByRole('button', { name: 'Search', exact: true });

  await expect(employeeNameField).toBeVisible();
  await expect(searchButton).toBeVisible();
});
