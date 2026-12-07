import { test, expect } from '@playwright/test';
import { login, uniqueId, createEmployee, searchById, deleteEmployeeById } from '../tests_e2e/helpers';

test('T2: un employe ajoute apparait dans la liste avec ses donnees', async ({ page }) => {
  const id = uniqueId();
  const firstName = 'Demo' + id;
  const lastName = 'Listed';
  await login(page);
  await createEmployee(page, firstName, lastName, id);
  try {
    await searchById(page, id);
    const row = page.locator('.oxd-table-body .oxd-table-row').filter({ hasText: id });
    await expect(row).toHaveCount(1);
    await expect(row).toContainText(firstName);
    await expect(row).toContainText(lastName);
  } finally {
    await deleteEmployeeById(page, id);
  }
});
