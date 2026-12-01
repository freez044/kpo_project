param([switch]$Postgres,[string]$TestDatabaseUrl)
$ErrorActionPreference='Stop'
$backend=$PSScriptRoot
$python=Join-Path $backend '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Не найдено локальное окружение backend\.venv.' }
if ($Postgres -and $TestDatabaseUrl -notmatch '^postgresql(?:\+psycopg)?://[^/]+/(?:test_[a-zA-Z0-9_]+|[a-zA-Z0-9_]+_tests)(?:\?.*)?$') {
 throw 'Укажите отдельную пустую БД через -TestDatabaseUrl. Имя должно начинаться с test_ или заканчиваться на _tests: тесты удаляют свои схемы.'
}
$savedPath=$env:PYTHONPATH;$savedUrl=$env:TEST_DATABASE_URL;$savedDatabase=$env:DATABASE_URL
$savedBytecode=$env:PYTHONDONTWRITEBYTECODE;$savedEncoding=$env:PYTHONIOENCODING
$result=0
try {
 $env:PYTHONPATH=(Join-Path $backend '.deps')+[IO.Path]::PathSeparator+$savedPath
 $env:PYTHONDONTWRITEBYTECODE='1';$env:PYTHONIOENCODING='utf-8';$env:DATABASE_URL=''
 Push-Location -LiteralPath $backend
 try {
  if ($Postgres) { $env:TEST_DATABASE_URL=$TestDatabaseUrl; & $python -B -m pytest tests -q -p no:cacheprovider }
  else { & $python -B -m pytest auth_tests -q -p no:cacheprovider }
  $result=$LASTEXITCODE
 } finally { Pop-Location }
} finally {
 $env:PYTHONPATH=$savedPath;$env:TEST_DATABASE_URL=$savedUrl;$env:DATABASE_URL=$savedDatabase
 $env:PYTHONDONTWRITEBYTECODE=$savedBytecode;$env:PYTHONIOENCODING=$savedEncoding
}
exit $result
