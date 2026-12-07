import { test, expect } from '@playwright/test';
import { login, searchById } from '../tests_e2e/helpers';

test('T6: Reset reinitialise le filtre et reaffiche les employes', async ({ page }) => {
  await login(page);
  await searchById(page, '00000000');
  await expect(page.locator('.oxd-table-body .oxd-table-row')).toHaveCount(0);
  await page.getByRole('button', { name: 'Reset', exact: true }).click();
  await expect(page.locator('.oxd-table-body .oxd-table-row').first()).toBeVisible();
  await expect(page.getByText(/\(\d+\) Records? Found/)).toBeVisible();
});
