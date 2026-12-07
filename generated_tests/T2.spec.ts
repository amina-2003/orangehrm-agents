import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';
test('V2: Effectuer une recherche d\'employé par nom', async ({ page }) => {
  await login(page);

  await page.goto('web/index.php/pim/viewEmployeeList');

  const employeeNameInput = page.getByPlaceholder('Type for hints...').first();
  await expect(employeeNameInput).toBeVisible();

  await employeeNameInput.fill('TestEmployee');

  const searchButton = page.getByRole('button', { name: 'Search', exact: true });
  await expect(searchButton).toBeVisible();
  await searchButton.click();

  await expect(employeeNameInput).toHaveValue('TestEmployee');
});
