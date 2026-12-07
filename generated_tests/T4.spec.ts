import { test, expect } from '@playwright/test';
import { login, uniqueId, createEmployee, deleteEmployeeById, employeeIdInput } from '../tests_e2e/helpers';
test('V4: Modification d\'un employé de test', async ({ page }) => {
  await login(page);

  const id = uniqueId();
  const firstName = 'Demo' + id;
  const lastName = 'Last' + id;

  await createEmployee(page, firstName, lastName, id);

  const employeeId = await employeeIdInput(page).inputValue();

  try {
    const lastNameField = page.getByPlaceholder('Last Name');
    await expect(lastNameField).toHaveValue(lastName);

    await lastNameField.fill('ModifiedLastName');
    await page.getByRole('button', { name: 'Save', exact: true }).click();

    await expect(page.getByText('Successfully Updated').first()).toBeVisible();
    await expect(lastNameField).toHaveValue('ModifiedLastName');
  } finally {
    await deleteEmployeeById(page, employeeId);
  }
});
