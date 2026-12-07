import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';
test('V1: Affichage de la liste des employés', async ({ page }) => {
  await login(page);
  await page.goto('web/index.php/pim/viewEmployeeList');
  await expect(page.getByText('Employee Information')).toBeVisible();
});
