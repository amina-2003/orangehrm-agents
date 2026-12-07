import { test, expect } from '@playwright/test';
import { login, uniqueId, createEmployee, searchById, deleteEmployeeById } from '../tests_e2e/helpers';

test('T3: la recherche par identifiant retourne exactement un employe', async ({ page }) => {
  const id = uniqueId();
  await login(page);
  await createEmployee(page, 'Demo' + id, 'ById', id);
  try {
    await searchById(page, id);
    await expect(page.locator('.oxd-table-body .oxd-table-row')).toHaveCount(1);
    await expect(page.getByText('(1) Record Found')).toBeVisible();
  } finally {
    await deleteEmployeeById(page, id);
  }
});
