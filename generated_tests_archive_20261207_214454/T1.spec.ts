import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';
test('V1: Vérifier l’affichage de la liste des employés', async ({ page }) => {
  await login(page);

  await page.goto('web/index.php/pim/viewEmployeeList');

  const searchField = page.getByPlaceholder('Search');
  const employeeNameField = page.getByPlaceholder('Type for hints...').first();
  const employeeIdField = page.getByText('Employee Id');

  await expect(searchField).toBeVisible();
  await expect(employeeNameField).toBeVisible();
  await expect(employeeIdField).toBeVisible();
});
