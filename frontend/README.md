# Интерфейс Adaptive AI Planner

Интерфейс на React, TypeScript и Vite использует Planner API через тот же origin. Для основного запуска с PostgreSQL и ИИ-сервисом см. [инструкцию Docker](../DOCKER.md).

## Запуск Vite

Из каталога `frontend` выполните команды в PowerShell. Для режима `real` Planner API должен слушать порт 8000. Vite проксирует к нему `/api`.

```powershell
npm ci
$env:VITE_API_MODE = 'real'
npm run dev
```

Откройте `http://127.0.0.1:5173`. Режим `mock` запускает локальную демонстрацию браузерного API. Для SQLite и ОРИОКС используйте [инструкцию локального запуска](../LOCAL_START.md).

## Проверка расписания

1. Войдите и создайте задачу с длительностью. Если каталог уже содержит категории, выберите одну из списка.
2. Откройте «AI-помощник». Введите начало и конец периода в часовом поясе профиля и нажмите «Составить расписание». Фоновые предложения после создания задачи или цели видны в списке предложений. Кнопка «Обновить список» загружает свежие результаты.
3. Проверьте интервалы и причины, по которым часть задач осталась без времени. Отклонение сохраняет решение. Подтверждение применяет интервалы, а ссылка «Открыть в календаре» показывает нужную неделю.
4. Для проверки конфликта измените длительность одной из предложенных задач после генерации и попробуйте подтвердить прежний черновик. Интерфейс покажет ошибку и позволит запросить новое предложение.

## Тесты

```powershell
npm run build
npm run test:goals
npm run test:schedule
```

Для браузерного теста используйте отдельную PostgreSQL и тестовый Planner API, работающий с ИИ-сервисом в `AI_MODE=mock`. На тестовой БД примените миграции и запустите backend и сервис по [инструкции](../docs/service-launch.md), затем запустите Vite в `real`. Тест создаёт синтетические аккаунты и записи в этой базе. Установите Playwright Core во временную папку и укажите путь к локальному Chrome.

```powershell
$browserTestTools = Join-Path $env:TEMP ('planner-browser-tests-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $browserTestTools | Out-Null
npm install --prefix $browserTestTools --no-audit --no-fund playwright-core
$env:NODE_PATH = Join-Path $browserTestTools 'node_modules'
$env:PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
$env:PLANNER_TEST_UI_URL = 'http://127.0.0.1:5173'
$env:PLANNER_TEST_AI_URL = 'http://127.0.0.1:8001'
npm run test:schedule-browser
```
