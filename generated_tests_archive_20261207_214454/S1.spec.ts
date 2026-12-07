import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';

test('S1: la liste des employes est affichee', async ({ page }) => {
  await login(page);
  await page.goto('web/index.php/pim/viewEmployeeList');
  await expect(page.getByRole('heading', { name: 'Employee Information' })).toBeVisible();
});
