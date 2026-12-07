# Demo : tests Playwright generes par IA pour OrangeHRM (etape par etape, sans l'orchestrateur)
# Usage :  .\demo.ps1            (RAG desactive)
$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"

Write-Host "`n=== 1. Agent 1 - Exploration de l'interface web ===" -ForegroundColor Cyan
python -m agents.explorer

Write-Host "`n=== 2. Agent 2 - Analyse : que faut-il tester ? (LLM) ===" -ForegroundColor Cyan
python -m agents.analyst --no-rag

Write-Host "`n=== 3. Agent 3 - Generation des scripts Playwright (LLM) ===" -ForegroundColor Cyan
python -m agents.generator --no-rag

Write-Host "`n=== 4. Agent 4 - Validation statique des scripts ===" -ForegroundColor Cyan
$specs = Get-ChildItem generated_tests\T*.spec.ts | ForEach-Object { $_.FullName }
python -m agents.validator $specs

Write-Host "`n=== 5. Agent 5 - Execution reelle dans le navigateur ===" -ForegroundColor Cyan
python -m agents.executor $specs --headed --save

Write-Host "`nResultats detailles : artifacts\test_results.json" -ForegroundColor Green
