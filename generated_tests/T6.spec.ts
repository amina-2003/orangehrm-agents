import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';

test('V6: Le formulaire de modification d\'employé est affiché', async ({ page }) => {
  await login(page);
  await page.goto('viewEmployeeList');
  await page.getByRole('link', { name: 'Personal Details', exact: true }).click();
  await page.getByRole('tab', { name: 'Personal Details', exact: true }).click();
  const personalDetailsForm = page.getByRole('form', { name: 'Personal Details' });
  await expect(personalDetailsForm).toBeVisible();
  const employeeNameInput = page.getByPlaceholder('Type for hints...');
  await expect(employeeNameInput).toBeVisible();
  const employeeIdInput = page.getByText('Employee Id');
  await expect(employeeIdInput).toBeVisible();
  const employmentStatusInput = page.locator('.oxd-input-group').filter({ hasText: 'Employment Status' }).locator('.oxd-select-text');
  await expect(employmentStatusInput).toBeVisible();
  const jobTitleInput = page.locator('.oxd-input-group').filter({ hasText: 'Job Title' }).locator('.oxd-select-text');
  await expect(jobTitleInput).toBeVisible();
});
