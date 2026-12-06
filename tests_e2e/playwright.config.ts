import { defineConfig } from '@playwright/test';
import * as path from 'path';

// L'adresse de base doit finir par « / » : les tests utilisent des chemins relatifs
// sans « / » initial (ex. page.goto('web/index.php/pim/addEmployee')), ce qui fonctionne
// aussi quand OrangeHRM est dans un sous-dossier (http://localhost/orangehrm/).
const baseURL = (process.env.ORANGEHRM_URL ?? 'http://localhost/orangehrm').replace(/\/+$/, '') + '/';

export default defineConfig({
  testDir: process.env.PW_TEST_DIR ?? path.resolve(__dirname, '../generated_tests'),
  testMatch: '**/*.spec.ts',
  timeout: Number(process.env.TEST_TIMEOUT_MS ?? 30000),
  retries: 0,
  workers: 1,
  fullyParallel: false,
  reporter: [['json']],
  use: {
    baseURL,
    headless: process.env.PW_HEADED !== '1',
    viewport: { width: 1440, height: 900 },
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    // Optionnel : utiliser un Chrome/Chromium déjà installé
    launchOptions: { executablePath: process.env.PW_EXECUTABLE_PATH || undefined },
  },
});
