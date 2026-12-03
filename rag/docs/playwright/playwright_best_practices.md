# Playwright Test best practices (TypeScript)

> Team notes summarizing well-known Playwright practices. Complement them with pages copied from
> the official documentation (https://playwright.dev/docs/intro).

## File structure
A test file ends with `.spec.ts` and starts with the import
`import { test, expect } from '@playwright/test';`.
Group related tests with `test.describe('Group name', () => { ... })` and give each test a
descriptive title. Use `test.beforeEach` for shared setup such as logging in.

## Locators
Prefer user-facing locators, in this order:
1. `page.getByRole('button', { name: 'Save' })`
2. `page.getByLabel('Username')`
3. `page.getByPlaceholder('Username')`
4. `page.getByText('Successfully Saved')`
5. `page.getByTestId('id')` when the application defines test ids
Use CSS or XPath selectors only as a last resort. Narrow a locator with `locator.filter({ hasText: '...' })`
or by chaining from a parent locator. Locators are strict: if one matches several elements,
actions fail, so make them specific.

## Assertions
Use web-first assertions, which retry until the condition is met or the timeout expires:
`await expect(locator).toBeVisible();`
`await expect(locator).toHaveText('...');`
`await expect(locator).toHaveValue('...');`
`await expect(page).toHaveURL(/viewPersonalDetails/);`
Every test must contain at least one assertion verifying the expected outcome.
Do not assert with `expect(await locator.isVisible()).toBe(true)`: it does not retry.

## Waiting
Playwright waits automatically for elements to be actionable before clicking or filling.
Never use `page.waitForTimeout(...)`: it makes tests slow and flaky. Wait for a condition instead,
for example `await expect(locator).toBeVisible()` or `await page.waitForURL('**/pim/**')`.

## Actions
`await locator.fill('text')`, `await locator.click()`, `await locator.selectOption('value')`,
`await locator.check()`. Every action returns a promise and must be awaited.

## Test data and isolation
Each test must be independent. Generate unique fictitious data, for example
`const firstName = 'Test' + Date.now();`, and never depend on data created by another test.
Read configuration (base URL, credentials) from environment variables instead of hardcoding them.

## Reporting
Configure `trace: 'retain-on-failure'` and `screenshot: 'only-on-failure'` in `playwright.config.ts`
so failures can be diagnosed and repaired.
