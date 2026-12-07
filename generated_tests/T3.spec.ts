import { test, expect } from '@playwright/test';
import { login, uniqueId, searchById, deleteEmployeeById } from '../tests_e2e/helpers';
test('V3: Ajout d\'un employé de test', async ({ page }) => {
  await login(page);

  const id = uniqueId();
  const firstName = 'Test';
  const middleName = 'Test';
  const lastName = 'Employee';

  await page.goto('web/index.php/pim/addEmployee');

  await expect(page.getByPlaceholder('First Name')).toBeVisible();
  await page.getByPlaceholder('First Name').fill(firstName);
  await page.getByPlaceholder('Middle Name').fill(middleName);
  await page.getByPlaceholder('Last Name').fill(lastName);
  await expect(page.getByText('Employee Id')).toBeVisible();
  await page.getByText('Employee Id').fill(id);

  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page).toHaveURL(/pim\/viewEmployeeList/);

  try {
    await searchById(page, id);
    const row = page.locator('.oxd-table-body .oxd-table-row').filter({ hasText: id });
    await expect(row).toHaveCount(1);
  } finally {
    await deleteEmployeeById(page, id);
  }
});
