import { test, expect } from '@playwright/test';
import { login, uniqueId, createEmployee, deleteEmployeeById } from '../tests_e2e/helpers';
test('V3: Ajouter un employé de test', async ({ page }) => {
  await login(page);

  const id = uniqueId();
  const firstName = 'Demo' + id;
  const lastName = 'Demo' + id;

  await createEmployee(page, firstName, lastName, id);

  try {
    // Verify we are on the personal details page
    await expect(page).toHaveURL(/viewPersonalDetails/);

    // Verify the Employee Id field displays the correct value
    await expect(page.getByText('Employee Id')).toHaveValue(id);
  } finally {
    // Clean up: delete the employee that was created
    await deleteEmployeeById(page, id);
  }
});
