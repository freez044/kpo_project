param([switch]$Demo)
$ErrorActionPreference='Stop'
$backend=$PSScriptRoot
$python=Join-Path $backend '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Не найден Python проекта в backend\.venv. Укажите локальное окружение с pytest и зависимостями backend.' }
$deps=Join-Path $backend '.deps'
$oldPythonPath=$env:PYTHONPATH
$oldBytecode=$env:PYTHONDONTWRITEBYTECODE
$oldEncoding=$env:PYTHONIOENCODING
$stamp=Get-Date -Format 'yyyyMMdd_HHmmss_fff'
$run=Join-Path (Split-Path $backend) ('docs\lab5\runs\'+$stamp)
New-Item -ItemType Directory -Path $run -Force | Out-Null
try {
 if (Test-Path -LiteralPath $deps) { $env:PYTHONPATH=$deps+[System.IO.Path]::PathSeparator+$oldPythonPath }
 $env:PYTHONDONTWRITEBYTECODE='1'
 $env:PYTHONIOENCODING='utf-8'
 Push-Location -LiteralPath $backend
 try {
  $options=@('-B','-m','pytest','auth_tests','-v','-p','no:cacheprovider','--tb=short',('--basetemp='+ (Join-Path $run 'temporary-databases')),('--case-report='+ (Join-Path $run 'api-results.json')),('--junitxml='+ (Join-Path $run 'api-junit.xml')))
  if ($Demo) { $options+=@('-k','tc_auth_01 or tc_task_01 or tc_goal_01 or tc_file_01 or tc_plan_01 or tc_des_01 or tc_des_06') }
  & $python @options
  $testExit=$LASTEXITCODE
  & $python -B (Join-Path $backend 'tools\case_report.py') --results (Join-Path $run 'api-results.json') --output $run
  Write-Host ('Отчёт запуска: '+$run)
  exit $testExit
 } finally { Pop-Location }
} finally {
 $env:PYTHONPATH=$oldPythonPath
 $env:PYTHONDONTWRITEBYTECODE=$oldBytecode
 $env:PYTHONIOENCODING=$oldEncoding
}
