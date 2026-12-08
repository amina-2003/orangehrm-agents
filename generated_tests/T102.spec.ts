import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';
test('V102: Un prénom de plus de 30 caractères est refusé', async ({ page }) => {
  await login(page);

  await page.goto('web/index.php/pim/addEmployee');

  const longFirstName = 'a'.repeat(31);
  await page.getByPlaceholder('First Name').fill(longFirstName);
  await page.getByPlaceholder('Last Name').fill('Test');

  await page.getByRole('button', { name: 'Save', exact: true }).click();

  // Verify the validation message appears
  await expect(page.locator('.oxd-input-field-error-message').first()).toHaveText(
    'Should not exceed 30 characters'
  );

  // Verify we are still on the add employee page
  await expect(page).toHaveURL(/addEmployee/);
});
