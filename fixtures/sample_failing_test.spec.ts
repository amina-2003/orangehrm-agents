import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';

test('Ajouter un employé de test', async ({ page }) => {
  await login(page);
  const firstName = 'Test' + Date.now();
  await page.goto('web/index.php/pim/addEmployee');
  await page.getByPlaceholder('First Name').fill(firstName);
  await page.getByPlaceholder('Last Name').fill('Employee');
  await page.getByRole('button', { name: 'Submit' }).click();
  await expect(page).toHaveURL(/viewPersonalDetails/);
  await expect(page.locator('input[name="firstName"]')).toHaveValue(firstName);
});
