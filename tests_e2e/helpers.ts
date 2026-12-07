import { Page, expect } from '@playwright/test';

/** Connexion à OrangeHRM avec les identifiants du fichier .env (variables d'environnement). */
export async function login(page: Page): Promise<void> {
  const user = process.env.ORANGEHRM_USER;
  const password = process.env.ORANGEHRM_PASSWORD;
  if (!user || !password) {
    throw new Error('ORANGEHRM_USER and ORANGEHRM_PASSWORD must be set');
  }
  await page.goto('web/index.php/auth/login');
  await page.getByPlaceholder('Username').fill(user);
  await page.getByPlaceholder('Password').fill(password);
  await page.getByRole('button', { name: 'Login' }).click();
  await page.waitForURL((url) => !url.pathname.includes('/auth/'));
}

/** Identifiant fictif unique (8 chiffres) : ne peut pas entrer en collision avec des données existantes. */
export function uniqueId(): string {
  return String(Date.now()).slice(-8);
}

/** Champ « Employee Id » (formulaire d'ajout ou filtre de la liste). */
export function employeeIdInput(page: Page) {
  return page.locator('.oxd-input-group').filter({ hasText: 'Employee Id' }).locator('input');
}

/** Crée un employé fictif par l'interface et attend la fiche « Personal Details ». */
export async function createEmployee(page: Page, firstName: string, lastName: string, empId: string): Promise<void> {
  await page.goto('web/index.php/pim/addEmployee');
  await page.getByPlaceholder('First Name').fill(firstName);
  await page.getByPlaceholder('Last Name').fill(lastName);
  await employeeIdInput(page).fill(empId);
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page).toHaveURL(/viewPersonalDetails/);
  // La fiche s'ouvre vide puis se remplit : on attend les données chargées, sinon une saisie faite
  // trop tôt est écrasée par le chargement (course test / page).
  await expect(page.getByPlaceholder('First Name')).toHaveValue(firstName);
  await expect(page.getByPlaceholder('Last Name')).toHaveValue(lastName);
}

/** Ouvre la liste et filtre sur l'identifiant d'employé. */
export async function searchById(page: Page, empId: string): Promise<void> {
  await page.goto('web/index.php/pim/viewEmployeeList');
  await employeeIdInput(page).fill(empId);
  await page.getByRole('button', { name: 'Search', exact: true }).click();
}

/** Supprime l'employé fictif créé par un test (nettoyage : le test laisse la base comme il l'a trouvée). */
export async function deleteEmployeeById(page: Page, empId: string): Promise<void> {
  await searchById(page, empId);
  const row = page.locator('.oxd-table-body .oxd-table-row').filter({ hasText: empId });
  await expect(row).toHaveCount(1);
  await row.locator('.bi-trash').click();
  await page.getByRole('button', { name: 'Yes, Delete' }).click();
  await expect(page.getByText('Successfully Deleted').first()).toBeVisible();
}