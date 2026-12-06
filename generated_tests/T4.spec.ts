import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';

test('V4: Le formulaire d\'ajout d\'employé est affiché', async ({ page }) => {
  await login(page);
  await page.goto('web/index.php/pim/addEmployee');

  await expect(page.getByRole('heading', { name: 'Add Employee' })).toBeVisible();
  await expect(page.getByPlaceholder('Type for hints...')).toBeVisible();
  await expect(page.getByText('Employee Id')).toBeVisible();
  await expect(page.locator('.oxd-input-group').filter({ hasText: 'Employment Status' }).locator('.oxd-select-text')).toBeVisible();
  await expect(page.locator('.oxd-input-group').filter({ hasText: 'Job Title' }).locator('.oxd-select-text')).toBeVisible();
  await expect(page.locator('.oxd-input-group').filter({ hasText: 'Sub Unit' }).locator('.oxd-select-text')).toBeVisible();
});
