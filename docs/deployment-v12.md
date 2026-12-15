# Развёртывание и контрольный запуск v12

Поддерживаемая основная версия PostgreSQL для Compose, миграций и финальных тестов — **16**. `compose.yaml` использует `postgres:16`, а тесты с Testcontainers — `postgres:16-alpine`. PostgreSQL 16.16 проверен в Docker и на отдельном кластере вне контейнеров. Существующий том PostgreSQL 16 открывайте той же основной версией. Переход на новую основную версию выполняется отдельной проверенной процедурой миграции.

## Запуск

Скопируйте `.env.example` в локальный `.env`, задайте разные значения `KPO_POSTGRES_PASSWORD`, `KPO_POSTGRES_APP_PASSWORD`, `AI_SERVICE_TOKEN` и `AUTH_ORIOKS_SERVICE_TOKEN`. Для тестового стенда используйте `AI_MODE=mock`. Запустите из корня репозитория.

```powershell
docker compose config --quiet
docker compose up --build -d --wait
docker compose ps -a
```

Откройте `http://127.0.0.1:8080`. `/api/v1/health` возвращает `accountsStorage: postgresql`. Контейнер `migrate` должен завершиться с кодом 0, backend работает под `planner_backend`, а владелец БД применяется только миграциями. Сервисы ИИ и ОРИОКС отвечают `/health` внутри своих сетей. `ready` в теле означает наличие конфигурации. Ошибка внешнего провайдера не должна выключать Planner API.

Для локального SQLite используйте отдельный Compose-файл. При одновременном запуске задайте другой `FRONTEND_PORT`.

```powershell
docker compose -f compose.local.yaml up --build -d --wait
docker compose -f compose.local.yaml ps
```

Для запуска без контейнеров используйте [инструкцию PostgreSQL](backend-postgresql.md) и [инструкцию сервисов](service-launch.md). Браузерная офлайн-перезагрузка проверяется на production-сборке `VITE_API_MODE=real` после первой онлайн-авторизации.

## Публичный доступ

Порт веб-контейнера привязан к `127.0.0.1`. Для публичного запуска поставьте TLS-прокси перед ним, установите сертификат домена, перенаправление HTTP на HTTPS и добавьте публичный origin в `AUTH_ALLOWED_ORIGINS`. Установите `AUTH_COOKIE_SECURE=true` и проверьте флаг Secure у refresh-cookie. Проксируйте и SPA, и `/api` через один origin. Внешний прокси должен пропускать multipart с запасом до 11 МиБ для файлов задач и целей. Planner API проверяет фактический предел 10 МиБ. Для терминатора TLS используйте закрытый интерфейс между ним и портом приложения.

PostgreSQL использует закрытую сеть. Шлюз ОРИОКС не получает URL базы и ключ модели. Готовность PostgreSQL и миграций проверяется до старта Planner API. У веб-контейнера, Planner API, ИИ и шлюза есть проверки живости. Перед приёмкой проверьте на целевом сервере публичный сертификат, права доступа к секретам и размещение данных по ТЗ.

## Копирование и восстановление

Ежедневная копия состоит из логического дампа PostgreSQL и копии постоянного каталога `/data` Planner API. В нём находятся вложения, `jwt.key` и `orioks.key`. Ограничьте доступ к архивам и срок их хранения. Копируйте файлы и БД в согласованное окно без записей. На время копирования остановите Planner API на сервере с разрешения оператора, сохранив контейнер и том.

Пример команд выполняется из корня проекта с отдельным защищённым каталогом копий. `docker compose cp` сохраняет бинарный дамп без преобразования PowerShell.

```powershell
New-Item -ItemType Directory -Path ./private-backup -Force
docker compose stop backend
docker compose exec -T postgres pg_dump -U planner_owner -d planner -Fc -f /tmp/planner.dump
docker compose cp postgres:/tmp/planner.dump ./private-backup/planner.dump
docker compose cp backend:/data/. ./private-backup/planner-data
docker compose start backend
```

Перед восстановлением поднимите отдельный Compose-проект с PostgreSQL 16 и отдельными томами, например `kpo-restore-test`. Создайте роли штатным запуском `postgres` и `migrate`, затем создайте пустую БД `planner_restore_test` в этом кластере. Восстановите дамп через `pg_restore --exit-on-error --no-owner -U planner_owner -d planner_restore_test /tmp/planner.dump`, предварительно скопировав его в тестовый контейнер. Восстановите `/data` в отдельное файловое хранилище и проверьте доступ владельца процесса к ключам и вложениям. Для просмотра через Planner API укажите адрес именно восстановленной БД и тестовое файловое хранилище. Сверьте ревизию Alembic, владельцев задач, доступ `planner_backend`, скачивание вложений и чтение тестовых подключений. Восстанавливайте только на пустой согласованной цели.

Логический дамп и проверочное восстановление PostgreSQL выполнены в двух временных БД. Восстановление из копии целевых томов и регулярное выполнение задания резервного копирования проверяются при сдаче стенда.

## Приёмочный набор

- `backend`: `uv run pytest tests auth_tests -q`. Для запуска без Docker задайте `TEST_DATABASE_URL` пустой отдельной БД PostgreSQL 16. Тесты применяют и откатывают миграции.
- Корень проекта: `python -m pytest services/ai services/orioks -q`. Для регрессии используйте `AI_MODE=mock` и подставной шлюз.
- `frontend`: `npm.cmd run build`, `npm.cmd run test:goals`, `npm.cmd run test:schedule`. Сценарии Edge используют URL из `PLANNER_TEST_UI_URL` и `playwright-core` в тестовом окружении. `npm.cmd run test:schedule-browser` проверяет ИИ-планирование, `npm.cmd run test:acceptance-browser` проверяет production-сборку, IndexedDB, вложения, офлайн-перезагрузку и восстановление связи.
- SQL-сценарий `database/postgresql/tests/test_schema.sql` запускается только на тестовой БД после миграций. Прототип IndexedDB из `docs/storage` проверяется отдельно от рабочей офлайн-копии. [Матрица требований](requirements-v12-matrix.md)
