import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';
test('V4: Modifier le prénom d\'un employé', async ({ page }) => {
  await login(page);

  await page.goto('web/index.php/pim/viewPersonalDetails/empNumber/43');

  const firstNameInput = page.getByPlaceholder('First Name');
  await expect(firstNameInput).toBeVisible();

  await firstNameInput.fill('ModifiedFirstName123');

  await page.getByRole('button', { name: 'Save', exact: true }).click();

  await expect(firstNameInput).toHaveValue('ModifiedFirstName123');
});
