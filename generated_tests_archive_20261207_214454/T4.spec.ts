import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';
test('V4: Modifier un employé de test', async ({ page }) => {
  await login(page);

  // Go to the employee's personal details page
  await page.goto('web/index.php/pim/viewPersonalDetails/empNumber/31');

  // Ensure the form is loaded
  const firstNameField = page.getByPlaceholder('First Name');
  const middleNameField = page.getByPlaceholder('Middle Name');
  const lastNameField = page.getByPlaceholder('Last Name');
  await expect(firstNameField).toBeVisible();
  await expect(middleNameField).toBeVisible();
  await expect(lastNameField).toBeVisible();

  // Modify the name fields
  await firstNameField.fill('ModifiedFirst');
  await middleNameField.fill('ModifiedMiddle');
  await lastNameField.fill('ModifiedLast');

  // Save changes
  await page.getByRole('button', { name: 'Save', exact: true }).click();

  // Verify success toast
  await expect(page.getByText('Successfully Updated').first()).toBeVisible();

  // Verify the URL still contains the personal details path
  await expect(page).toHaveURL(/viewPersonalDetails/);

  // Verify the fields contain the updated values
  await expect(firstNameField).toHaveValue('ModifiedFirst');
  await expect(middleNameField).toHaveValue('ModifiedMiddle');
  await expect(lastNameField).toHaveValue('ModifiedLast');
});
