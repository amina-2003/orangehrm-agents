import { test, expect } from '@playwright/test';
import { login, uniqueId, deleteEmployeeById } from '../tests_e2e/helpers';
test('V3: Ajouter un employé de test', async ({ page }) => {
  await login(page);

  const id = uniqueId();
  const firstName = 'TestFirst';
  const middleName = 'TestMiddle';
  const lastName = 'TestLast';

  try {
    await page.goto('web/index.php/pim/addEmployee');

    await page.getByPlaceholder('First Name').fill(firstName);
    await page.getByPlaceholder('Middle Name').fill(middleName);
    await page.getByPlaceholder('Last Name').fill(lastName);
    await page.getByText('Employee Id').fill(id);

    await page.getByRole('button', { name: 'Save', exact: true }).click();

    await expect(page).toHaveURL(/viewEmployeeList/);
  } finally {
    await deleteEmployeeById(page, id);
  }
});
