import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';
test('V2: Recherche d\'un employé par nom', async ({ page }) => {
  await login(page);
  await page.goto('web/index.php/pim/viewEmployeeList');

  const employeeNameInput = page.getByPlaceholder('Type for hints...').first();
  await employeeNameInput.fill('John Doe');

  await page.getByRole('button', { name: 'Search', exact: true }).click();

  await expect(employeeNameInput).toHaveValue('John Doe');
});
