$ErrorActionPreference='Stop'
$jar=Join-Path $env:USERPROFILE '.vscode\extensions\jebbs.plantuml-2.18.1\plantuml.jar'
$java='C:\Program Files\Eclipse Adoptium\jdk-17.0.21.10002-hotspot\bin\java.exe'
if (!(Test-Path -LiteralPath $jar)) { throw 'Укажите путь к локальному plantuml.jar.' }
if (!(Test-Path -LiteralPath $java)) { $java=(Get-Command java -ErrorAction Stop).Source }
$pattern=Join-Path $PSScriptRoot 'puml\*.puml'
& $java '-Xmx1024m' '-Djava.awt.headless=true' '-Dfile.encoding=UTF-8' '-DPLANTUML_LIMIT_SIZE=16000' -jar $jar -charset UTF-8 -checkonly $pattern
if ($LASTEXITCODE -ne 0) { throw 'Ошибка синтаксиса PlantUML' }
& $java '-Xmx1024m' '-Djava.awt.headless=true' '-Dfile.encoding=UTF-8' '-DPLANTUML_LIMIT_SIZE=16000' -jar $jar -charset UTF-8 -tpng -o ../png $pattern
if ($LASTEXITCODE -ne 0) { throw 'Не удалось отрисовать PNG' }
& $java '-Xmx1024m' '-Djava.awt.headless=true' '-Dfile.encoding=UTF-8' '-DPLANTUML_LIMIT_SIZE=16000' -jar $jar -charset UTF-8 -tsvg -o ../svg $pattern
if ($LASTEXITCODE -ne 0) { throw 'Не удалось отрисовать SVG' }
Write-Host 'PNG и SVG обновлены. Общий PDF является отдельным зафиксированным срезом.'
