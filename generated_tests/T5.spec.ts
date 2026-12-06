import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';

test('V5: Le champ Employee Full Name (First Name) est requis', async ({ page }) => {
  await login(page);
  await page.goto('web/index.php/pim/addEmployee');

  const firstName = 'Test' + Date.now();
  await page.getByPlaceholder('First Name').fill(firstName);

  await page.getByRole('button', { name: 'Save', exact: true }).click();

  await expect(page.getByPlaceholder('First Name')).toBeVisible();
  await expect(page.getByPlaceholder('First Name')).toHaveText(firstName);
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toHaveText('Save');
  await expect(page.getByText('Error: First Name is required')).toBeVisible();
});
