import { test, expect } from '@playwright/test';
import { login, uniqueId, createEmployee, deleteEmployeeById } from '../tests_e2e/helpers';
test('V103: Un identifiant d\'employé déjà utilisé est refusé', async ({ page }) => {
  await login(page);

  const id = '0001';
  const firstName = 'Demo' + uniqueId();
  const lastName = 'Test' + uniqueId();

  await createEmployee(page, firstName, lastName, id);

  try {
    await page.goto('web/index.php/pim/addEmployee');

    await page.getByPlaceholder('First Name').fill('Another');
    await page.getByPlaceholder('Last Name').fill('Employee');
    await page.getByText('Employee Id').fill(id);

    await page.getByRole('button', { name: 'Save', exact: true }).click();

    await expect(page.getByText('Employee Id already exists')).toBeVisible();
    await expect(page).toHaveURL(/addEmployee/);
  } finally {
    await deleteEmployeeById(page, id);
  }
});
