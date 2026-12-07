import { test, expect } from '@playwright/test';
import { login, uniqueId, createEmployee, deleteEmployeeById } from '../tests_e2e/helpers';
test('V4: Modifier le prénom d\'un employé de test', async ({ page }) => {
  await login(page);

  const id = uniqueId();
  const firstName = 'Demo' + id;
  const lastName = 'Test';

  await createEmployee(page, firstName, lastName, id);

  try {
    const firstNameInput = page.getByPlaceholder('First Name');

    // Ensure the original value is loaded before editing
    await expect(firstNameInput).toHaveValue(firstName);

    // Modify the first name
    await firstNameInput.fill('ModifiedFirst');

    // Save changes
    await page.getByRole('button', { name: 'Save', exact: true }).click();

    // Verify success toast
    await expect(page.getByText('Successfully Updated').first()).toBeVisible();

    // Verify the field now contains the updated value
    await expect(firstNameInput).toHaveValue('ModifiedFirst');
  } finally {
    await deleteEmployeeById(page, id);
  }
});
