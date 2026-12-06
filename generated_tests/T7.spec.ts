import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';

test('V7: Le champ Employee Full Name (First Name) est mis à jour', async ({ page }) => {
  await login(page);
  await page.goto('pim/viewEmployeeList');
  await page.goto('pim/viewPersonalDetails/empNumber/1');
  const firstName = 'Test' + Date.now();
  await page.getByPlaceholder('First Name').fill(firstName);
  await page.getByRole('button', { name: 'Upgrade', exact: true }).click();
  await page.getByPlaceholder('First Name').fill(firstName);
  await page.getByRole('button', { name: 'Reset', exact: true }).click();
  await page.getByPlaceholder('First Name').fill(firstName);
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page.getByPlaceholder('First Name')).toHaveValue(firstName);
});
