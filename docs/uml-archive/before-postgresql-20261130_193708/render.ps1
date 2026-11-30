$ErrorActionPreference='Stop'
$jar=Join-Path $env:USERPROFILE '.vscode\extensions\jebbs.plantuml-2.18.1\plantuml.jar'
if (-not (Test-Path -LiteralPath $jar)) { throw 'Укажите путь к локальному plantuml.jar. Загрузка из сети не выполняется.' }
$pattern=Join-Path $PSScriptRoot 'puml\*.puml'
& java '-Dfile.encoding=UTF-8' '-DPLANTUML_LIMIT_SIZE=8192' -jar $jar -charset UTF-8 -checkonly $pattern
if ($LASTEXITCODE -ne 0) { throw 'Ошибка синтаксиса PlantUML' }
& java '-Dfile.encoding=UTF-8' '-DPLANTUML_LIMIT_SIZE=8192' -jar $jar -charset UTF-8 -tpng -o ../png $pattern
if ($LASTEXITCODE -ne 0) { throw 'Ошибка генерации PNG' }
& java '-Dfile.encoding=UTF-8' '-DPLANTUML_LIMIT_SIZE=8192' -jar $jar -charset UTF-8 -tsvg -o ../svg $pattern
if ($LASTEXITCODE -ne 0) { throw 'Ошибка генерации SVG' }
