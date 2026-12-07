import { test, expect } from '@playwright/test';
import { login, uniqueId, createEmployee, deleteEmployeeById } from '../tests_e2e/helpers';
test('V2: Vérifier la recherche d\'un employé par nom', async ({ page }) => {
  await login(page);

  const id = uniqueId();
  const firstName = 'TestEmployee';
  const lastName = 'Demo';

  await createEmployee(page, firstName, lastName, id);

  try {
    await page.goto('web/index.php/pim/viewEmployeeList');

    const employeeNameInput = page.getByPlaceholder('Type for hints...').first();
    await employeeNameInput.fill(firstName);

    await page.getByRole('button', { name: 'Search', exact: true }).click();

    const row = page.locator('.oxd-table-body .oxd-table-row').filter({ hasText: firstName });
    await expect(row).toHaveCount(1);
  } finally {
    await deleteEmployeeById(page, id);
  }
});
