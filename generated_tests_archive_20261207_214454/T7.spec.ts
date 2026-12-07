import { test, expect } from '@playwright/test';
import { login, uniqueId, deleteEmployeeById, employeeIdInput } from '../tests_e2e/helpers';

test('T7: l\'ajout d\'un employe valide enregistre les donnees saisies', async ({ page }) => {
  const id = uniqueId();
  const firstName = 'Demo' + id;
  const lastName = 'Added';
  await login(page);
  await page.goto('web/index.php/pim/addEmployee');
  await page.getByPlaceholder('First Name').fill(firstName);
  await page.getByPlaceholder('Last Name').fill(lastName);
  await employeeIdInput(page).fill(id);
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  try {
    await expect(page.getByText('Successfully Saved').first()).toBeVisible();
    await expect(page).toHaveURL(/viewPersonalDetails\/empNumber\/\d+/);
    await expect(page.getByPlaceholder('First Name')).toHaveValue(firstName);
    await expect(page.getByPlaceholder('Last Name')).toHaveValue(lastName);
    await expect(employeeIdInput(page)).toHaveValue(id);
  } finally {
    await deleteEmployeeById(page, id);
  }
});
