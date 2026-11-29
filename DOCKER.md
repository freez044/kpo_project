# Запуск Adaptive AI Planner в Docker

Настройки публичного HTTPS, ежедневного копирования и проверочного восстановления приведены в [инструкции развёртывания v12](docs/deployment-v12.md).

## Основной режим PostgreSQL

`compose.yaml` запускает PostgreSQL 16, миграции Alembic, Planner API, ИИ-сервис, шлюз ОРИОКС и веб-интерфейс. Compose публикует только сайт на `127.0.0.1:8080`. Миграции используют отдельного владельца базы. Planner API подключается ролью `planner_backend`, которой выданы права `planner_app`. ИИ-сервис находится в своей сети и получает ключ провайдера из переменной `LLM_API_KEY`.

В корневом `.env` задайте два разных пароля `KPO_POSTGRES_PASSWORD` и `KPO_POSTGRES_APP_PASSWORD`. Для URL подключения используйте шестнадцатеричные строки без специальных символов. Их можно сгенерировать локально командой `python -c "import secrets; print(secrets.token_hex(32))"`. Пароли применяются PostgreSQL при первой инициализации тома. Для планирования задайте отдельный `AI_SERVICE_TOKEN`. По умолчанию ИИ работает в режиме `mock`. Для режима `llm` добавьте `LLM_BASE_URL`, `LLM_MODEL` и `LLM_API_KEY`.

Для ОРИОКС задайте отдельный случайный `AUTH_ORIOKS_SERVICE_TOKEN`. Planner API обращается к шлюзу по внутренней сети `orioks_link`. Шлюз выходит к ОРИОКС через отдельную сеть и не получает адрес базы, учётные данные PostgreSQL или ключ модели. При пустом токене шлюз отклоняет запросы, остальные функции Planner API доступны.

Запустите из корня проекта.

```powershell
docker compose config --quiet
docker compose up --build -d --wait
docker compose ps -a
```

Для восстановления пароля задайте переменные `AUTH_SMTP_*` по [инструкции SMTP](MAIL_SETUP.md). Откройте <http://127.0.0.1:8080>. Сквозной сценарий от создания задачи до проверки календаря описан в [инструкции frontend](frontend/README.md#проверка-расписания). `GET /api/v1/health` должен вернуть `accountsStorage: postgresql`. Для диагностики выполните `docker compose logs --tail=100 migrate backend ai`. Чтобы изменить внешний порт, задайте `FRONTEND_PORT`. Миграции должны успешно завершиться до старта Planner API.

`postgres_data` хранит PostgreSQL. `postgres_planner_files` хранит ключ подписи сеансов, `/data/orioks.key` и вложения. Оба тома сохраняются после обычного `docker compose down`. Для восстановления зашифрованных подключений нужна резервная копия `orioks.key` вместе с базой. SQLite-аккаунты, задачи и токены автоматически в PostgreSQL не переносятся. Версия PostgreSQL в Compose остаётся 16, существующий том сохраняет совместимость.

## Локальный режим SQLite

`compose.local.yaml` запускает двухконтейнерную локальную версию под отдельным именем проекта `kpo-planner-sqlite`. Она использует том `kpo-planner_planner_data`, чтобы сохранить совместимость с предыдущим запуском. Если том называется иначе, задайте `SQLITE_DATA_VOLUME`. Для одновременного запуска двух конфигураций укажите разные порты сайта.

```powershell
docker compose -f compose.local.yaml up --build -d --wait
docker compose -f compose.local.yaml ps
```

Для импорта существующих данных с хоста используйте пустой том и выполните импорт до запуска локального backend.

```powershell
docker compose -f compose.local.yaml --profile tools run --build --rm --no-deps data-import
docker compose -f compose.local.yaml up --build -d --wait
```

Папка `backend/data` монтируется для чтения. Импорт переносит `accounts.sqlite3`, `jwt.key` и `orioks.key` при наличии. Для сохранённого подключения ОРИОКС нужен исходный ключ. Импорт использует SQLite Backup API и отказывается заменять данные в заполненном томе. В локальном режиме продолжают работать [восстановление пароля](MAIL_SETUP.md) и [ОРИОКС](ORIOKS_SETUP.md). Если используется HTTP-шлюз ОРИОКС, задайте доступный из контейнера адрес `COMPOSE_SQLITE_ORIOKS_URL` и служебный токен.

Обе конфигурации пропускают в контейнеры только нужные им переменные. Backend и Nginx работают без root. Подготовка файловых томов требует сохранения серверных ключей и данных при смене конфигурации.

## Проверка на отдельных томах

Укажите отдельные тестовые пароли и служебный токен. Запустите основной проект под специальным именем и на свободном порту.

```powershell
$env:AI_MODE = 'mock'
$env:FRONTEND_PORT = '18080'
docker compose -p planner-schedule-check config --quiet
docker compose -p planner-schedule-check up --build -d --wait
```

Для SQLite задайте отдельное имя тома явно. По умолчанию локальная конфигурация открывает существующий SQLite-том.

```powershell
$env:FRONTEND_PORT = '18081'
$env:SQLITE_DATA_VOLUME = 'planner-sqlite-check-data'
docker compose -p planner-sqlite-check -f compose.local.yaml config --quiet
docker compose -p planner-sqlite-check -f compose.local.yaml up --build -d --wait
```
