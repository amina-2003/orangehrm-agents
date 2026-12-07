import { test, expect } from '@playwright/test';
import { login, uniqueId, createEmployee, deleteEmployeeById } from '../tests_e2e/helpers';

test('T11: un nom vide est refuse a la modification et rien n\'est enregistre', async ({ page }) => {
  const id = uniqueId();
  const lastName = 'Stable';
  await login(page);
  await createEmployee(page, 'Demo' + id, lastName, id);
  try {
    await expect(page.getByPlaceholder('Last Name')).toHaveValue(lastName);
    await page.getByPlaceholder('Last Name').fill('');
    await page.getByRole('button', { name: 'Save' }).first().click();
    await expect(page.locator('.oxd-input-field-error-message').first()).toHaveText('Required');
    await page.reload();
    await expect(page.getByPlaceholder('Last Name')).toHaveValue(lastName);
  } finally {
    await deleteEmployeeById(page, id);
  }
});
