import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';
test('V1: Vérifier l\'affichage de la liste des employés', async ({ page }) => {
  await login(page);
  await page.goto('web/index.php/pim/viewEmployeeList');

  const employeeListLink = page.getByRole('link', { name: 'Employee List', exact: true });
  const searchField = page.getByPlaceholder('Search');

  await expect(employeeListLink).toBeVisible();
  await expect(searchField).toBeVisible();
});
