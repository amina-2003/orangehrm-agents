import { test, expect } from '@playwright/test';
import { login, createEmployee, deleteEmployeeById } from '../tests_e2e/helpers';
test('V3: Ajouter un employé de test', async ({ page }) => {
  await login(page);

  const id = 'TST123';
  const firstName = 'TestFirst';
  const lastName = 'TestLast';

  try {
    await createEmployee(page, firstName, lastName, id);

    // Verify redirection to Personal Details page
    await expect(page).toHaveURL(/viewPersonalDetails/);
    await expect(page.getByRole('link', { name: 'Personal Details', exact: true })).toBeVisible();
  } finally {
    await deleteEmployeeById(page, id);
  }
});
