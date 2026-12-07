import { test, expect } from '@playwright/test';
import { login, uniqueId, createEmployee, deleteEmployeeById } from '../tests_e2e/helpers';

test('T10: la modification du nom est conservee apres rechargement', async ({ page }) => {
  const id = uniqueId();
  const newLastName = 'Edited' + id;
  await login(page);
  await createEmployee(page, 'Demo' + id, 'Before', id);
  try {
    await page.getByPlaceholder('Last Name').fill(newLastName);
    await page.getByRole('button', { name: 'Save' }).first().click();
    await expect(page.getByText('Successfully Updated').first()).toBeVisible();
    await page.reload();
    await expect(page.getByPlaceholder('Last Name')).toHaveValue(newLastName);
  } finally {
    await deleteEmployeeById(page, id);
  }
});
