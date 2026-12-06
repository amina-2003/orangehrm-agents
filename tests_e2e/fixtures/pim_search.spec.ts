import { test, expect } from '@playwright/test';

test('PIM : recherche d\'un employé', async ({ page }) => {
  await page.goto('http://localhost/web/index.php/auth/login');
  await page.getByPlaceholder('Username').fill('Admin');
  await page.getByPlaceholder('Password').fill('admin123');
  await page.getByRole('button', { name: 'Login' }).click();
  await page.getByRole('link', { name: 'PIM' }).click();
  await page.getByRole('button', { name: 'Search' }).click();
  await expect(page.getByRole('heading', { name: 'Employee Information' })).toBeVisible();
});