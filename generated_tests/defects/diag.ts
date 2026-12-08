import type { Page } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';

export interface Watcher {
  failedRequests: string[];
  consoleErrors: string[];
  pageErrors: string[];
}

function short(url: string): string {
  try {
    const u = new URL(url);
    return u.pathname + (u.search ? '?...' : '');
  } catch {
    return url.slice(0, 120);
  }
}

/** Observe la page : requêtes en échec, erreurs console, exceptions JavaScript. */
export function watch(page: Page): Watcher {
  const w: Watcher = { failedRequests: [], consoleErrors: [], pageErrors: [] };
  page.on('response', (r) => {
    if (r.status() >= 400) {
      w.failedRequests.push(`${r.request().method()} ${short(r.url())} -> HTTP ${r.status()}`);
    }
  });
  page.on('console', (m) => {
    if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) {
      w.consoleErrors.push(m.text().slice(0, 200));
    }
  });
  page.on('pageerror', (e) => w.pageErrors.push(String(e.message).slice(0, 200)));
  return w;
}

export function unique(items: string[]): string[] {
  return Array.from(new Set(items));
}

/** Écrit les preuves lues ensuite par run_defects.py (artifacts/dev_evidence/<id>.json). */
export function writeEvidence(id: string, data: Record<string, unknown>): void {
  const dir = path.resolve(__dirname, '../../artifacts/dev_evidence');
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, `${id}.json`), JSON.stringify(data, null, 2), 'utf-8');
}