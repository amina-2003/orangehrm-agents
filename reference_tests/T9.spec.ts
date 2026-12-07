import { test, expect } from '@playwright/test';
import { login, uniqueId, createEmployee, deleteEmployeeById, employeeIdInput } from '../tests_e2e/helpers';

test('T9: un identifiant d\'employe deja utilise est refuse', async ({ page }) => {
  const id = uniqueId();
  await login(page);
  await createEmployee(page, 'Demo' + id, 'Original', id);
  try {
    await page.goto('web/index.php/pim/addEmployee');
    await page.getByPlaceholder('First Name').fill('Other' + id);
    await page.getByPlaceholder('Last Name').fill('Duplicate');
    await employeeIdInput(page).fill(id);
    await page.getByRole('button', { name: 'Save', exact: true }).click();
    await expect(page.getByText('Employee Id already exists')).toBeVisible();
    await expect(page).toHaveURL(/addEmployee/);
  } finally {
    await deleteEmployeeById(page, id);
  }
});
