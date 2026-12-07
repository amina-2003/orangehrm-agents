import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';

test('T8: le prenom et le nom sont obligatoires a l\'ajout', async ({ page }) => {
  await login(page);
  await page.goto('web/index.php/pim/addEmployee');
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page.locator('.oxd-input-field-error-message')).toHaveText(['Required', 'Required']);
  await expect(page).toHaveURL(/addEmployee/);
});
