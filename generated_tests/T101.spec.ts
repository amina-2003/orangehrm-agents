import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';
test('V101: Les champs prénom et nom sont obligatoires', async ({ page }) => {
  await login(page);

  await page.goto('web/index.php/pim/addEmployee');

  await page.getByRole('button', { name: 'Save', exact: true }).click();

  await expect(page.locator('.oxd-input-field-error-message')).toHaveCount(2);
  await expect(page).toHaveURL(/addEmployee/);
});
