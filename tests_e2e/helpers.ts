import { Page } from '@playwright/test';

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
