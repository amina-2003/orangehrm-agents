import { test, expect } from '@playwright/test';
import { login, uniqueId, createEmployee, deleteEmployeeById } from '../tests_e2e/helpers';

test('T4: la recherche par nom retourne l\'employe correspondant', async ({ page }) => {
  const id = uniqueId();
  const firstName = 'Demo' + id;
  await login(page);
  await createEmployee(page, firstName, 'ByName', id);
  try {
    await page.goto('web/index.php/pim/viewEmployeeList');
    await page.getByPlaceholder('Type for hints...').first().fill(firstName);
    await page.getByRole('button', { name: 'Search', exact: true }).click();
    const row = page.locator('.oxd-table-body .oxd-table-row');
    await expect(row).toHaveCount(1);
    await expect(row).toContainText(firstName);
    await expect(row).toContainText(id);
  } finally {
    await deleteEmployeeById(page, id);
  }
});
