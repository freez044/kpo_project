# UML текущей реализации Adaptive AI Planner

Срез кода: 30.11.2026, `D:\kpo_project_latest`. Комплект создан и отрисован локально установленным PlantUML 1.2024.3. Сетевые сервисы генерации не использовались; файлы не публиковались.

## Что открыть

- `index.html` — локальная галерея всех диаграмм.
- `UML_current.pdf` — 28 страниц, одна диаграмма на страницу, с закладками. Размер страниц подбирается под диаграмму, чтобы не обрезать её.
- `puml/` — редактируемые исходники и общий стиль.
- `svg/` — векторные изображения для увеличения и вставки в документы.
- `png/` — растровые изображения.

## Границы модели

Описан действующий backend `app.main:create_app` и подключённые React-страницы. Сценарии HTTP относятся к режиму `VITE_API_MODE=real`. На CD-01 отдельно показан режим mock, выбранный клиентом по умолчанию. Существующие вызовы внешних ОРИОКС и SMTP показаны как компоненты приложения; при подготовке диаграмм эти сервисы не вызывались.

Здесь показаны SQLite, BLOB-вложения задач, расчёт прогресса на frontend, ротация refresh в той же сессии, отдельный импорт расписания и preview/apply. Фактические особенности, включая дефолт PLANNED и сохранение sort_order после удаления цели, отмечены непосредственно на схемах. Это описание состояния кода, а не заявление о выполнении всего ТЗ v12.

ИИ, офлайн-кеш, ZIP-экспорт, личные события и интервалы не изображены как работающие функции. Экран ИИ остаётся заглушкой. PostgreSQL-модели и репозитории существуют отдельно, но не подключены к действующему HTTP-пути.

Нумерация этого комплекта самостоятельная. Названия и смысл ряда SD/AD изменены по сравнению с целевыми UML. Старый каталог `docs/uml` сохранён без изменений. CL-01 и CL-03 вместе описывают все 14 таблиц создаваемой локальной БД; знак `?` обозначает возможность NULL. Сигнатуры методов на CL-02 сокращены.

## Состав

| ID | Диаграмма | Основные исходники |
|---|---|---|
| UC-01 | [UC-01. Учётная запись, задачи, цели и файлы](puml/UC-01_zadachi_i_akkaunt.puml) | `frontend/src/App.tsx`, `backend/app/accounts.py`, `backend/app/local_tasks.py`, `backend/app/goals.py`, `backend/app/categories.py`, `backend/app/attachments.py` |
| UC-02 | [UC-02. ОРИОКС, календарь задач и помощь](puml/UC-02_orioks_i_kalendar.puml) | `frontend/src/pages/OrioksPage.tsx`, `frontend/src/OrioksPlanning.tsx`, `frontend/src/pages/Calendar.tsx`, `frontend/src/components/LabSchedule.tsx`, `backend/app/orioks_planner.py`, `backend/app/feedback.py` |
| CL-01 | [CL-01. Основные данные локальной SQLite](puml/CL-01_osnovnye_dannye.puml) | `backend/app/accounts.py`, `backend/app/local_tasks.py`, `backend/app/goals.py`, `backend/app/categories.py`, `backend/app/attachments.py` |
| CL-02 | [CL-02. Классы и модули действующего backend](puml/CL-02_klassy_i_moduli.puml) | `backend/app/main.py`, `backend/app/accounts.py`, `backend/app/local_tasks.py`, `backend/app/orioks.py`, `backend/app/orioks_planner.py`, `backend/app/password_reset.py`, `backend/app/feedback.py` |
| CL-03 | [CL-03. Служебные таблицы SQLite](puml/CL-03_sluzhebnye_dannye.puml) | `backend/app/orioks.py`, `backend/app/orioks_planner.py`, `backend/app/password_reset.py`, `backend/app/feedback.py` |
| CD-01 | [CD-01. Компоненты действующего приложения](puml/CD-01_komponenty.puml) | `frontend/src/api/client.ts`, `frontend/src/App.tsx`, `backend/app/main.py`, `compose.yaml`, `frontend/docker/nginx.conf` |
| LD-01 | [LD-01. Фактическое распределение ответственности](puml/LD-01_potok_vyzovov.puml) | `frontend/src/goals/helpers.ts`, `frontend/src/pages/Dashboard.tsx`, `backend/app/main.py`, `backend/app/accounts.py`, `backend/app/local_tasks.py` |
| SD-01 | [SD-01. Регистрация, вход и ротация refresh](puml/SD-01_registraciya_vhod.puml) | `backend/app/accounts.py`, `frontend/src/api/client.ts` |
| SD-02 | [SD-02. Создание личной задачи](puml/SD-02_sozdanie_zadachi.puml) | `backend/app/local_tasks.py`, `frontend/src/components/NewTaskModal.tsx`, `frontend/src/tasks/TasksContext.tsx` |
| SD-03 | [SD-03. Подтверждённое удаление задачи](puml/SD-03_udalenie_zadachi.puml) | `backend/app/local_tasks.py`, `backend/app/attachments.py`, `frontend/src/components/DeleteTaskButton.tsx` |
| SD-04 | [SD-04. Смена статуса задачи на канбане](puml/SD-04_kanban_status.puml) | `backend/app/local_tasks.py`, `frontend/src/pages/Kanban.tsx`, `frontend/src/goals/helpers.ts` |
| SD-05 | [SD-05. Цели, связи с задачами и прогресс](puml/SD-05_celi_i_svyazi.puml) | `backend/app/goals.py`, `backend/app/local_tasks.py`, `frontend/src/pages/Goals.tsx`, `frontend/src/goals/helpers.ts` |
| SD-06 | [SD-06. Импорт расписания лабораторных](puml/SD-06_raspisanie_laboratornyh.puml) | `backend/app/orioks_planner.py`, `frontend/src/api/orioks.ts`, `frontend/src/components/LabSchedule.tsx`, `frontend/src/lib/schedule.ts` |
| SD-07 | [SD-07. Загрузка страницы и восстановление сеанса](puml/SD-07_vosstanovlenie_seansa.puml) | `frontend/src/auth/AuthContext.tsx`, `frontend/src/api/client.ts`, `backend/app/accounts.py` |
| SD-08 | [SD-08. Восстановление пароля по коду](puml/SD-08_vosstanovlenie_parolya.puml) | `backend/app/password_reset.py`, `frontend/src/pages/PasswordRecovery.tsx` |
| SD-09 | [SD-09. Главная страница и статистика задач](puml/SD-09_glavnaya_i_statistika.puml) | `backend/app/local_tasks.py`, `frontend/src/pages/Dashboard.tsx`, `frontend/src/pages/Analytics.tsx` |
| SD-10 | [SD-10. Расчёт и подтверждённый импорт ОРИОКС](puml/SD-10_preview_i_import_orioks.puml) | `backend/app/orioks_planner.py`, `frontend/src/OrioksPlanning.tsx` |
| SD-11 | [SD-11. Удаление цели с сохранением задач](puml/SD-11_udalenie_celi.puml) | `backend/app/goals.py`, `frontend/src/pages/Goals.tsx`, `frontend/src/goals/GoalsContext.tsx` |
| SD-12 | [SD-12. Вложения существующей задачи](puml/SD-12_fajly_zadachi.puml) | `backend/app/attachments.py`, `frontend/src/components/TaskAttachments.tsx` |
| SD-13 | [SD-13. Подключение и отключение ОРИОКС](puml/SD-13_podklyuchenie_orioks.puml) | `backend/app/orioks.py`, `frontend/src/pages/OrioksPage.tsx` |
| SD-14 | [SD-14. Категории и связанные задачи](puml/SD-14_kategorii.puml) | `backend/app/categories.py`, `frontend/src/pages/Categories.tsx` |
| SD-15 | [SD-15. Сохранение обращения в разделе помощи](puml/SD-15_obratnaya_svyaz.puml) | `backend/app/feedback.py`, `frontend/src/pages/Feedback.tsx` |
| AD-01 | [AD-01. Работа с целью и её задачами](puml/AD-01_cel_i_zadachi.puml) | `frontend/src/pages/Goals.tsx`, `frontend/src/goals/helpers.ts`, `backend/app/goals.py`, `backend/app/local_tasks.py` |
| AD-02 | [AD-02. Создание и изменение статуса задачи](puml/AD-02_zhizn_zadachi.puml) | `backend/app/local_tasks.py`, `frontend/src/pages/Kanban.tsx` |
| AD-03 | [AD-03. Получение лабораторных из ОРИОКС](puml/AD-03_import_raspisaniya.puml) | `backend/app/orioks_planner.py`, `frontend/src/lib/schedule.ts`, `frontend/src/components/LabSchedule.tsx` |
| AD-04 | [AD-04. Предварительный расчёт и импорт задач ОРИОКС](puml/AD-04_podtverzhdenie_importa.puml) | `backend/app/orioks_planner.py`, `frontend/src/OrioksPlanning.tsx` |
| AD-05 | [AD-05. Удаление локального аккаунта](puml/AD-05_udalenie_akkaunta.puml) | `backend/app/accounts.py`, `backend/app/orioks.py`, `frontend/src/pages/Profile.tsx` |
| AD-06 | [AD-06. Проверка одноразового кода восстановления](puml/AD-06_kod_vosstanovleniya.puml) | `backend/app/password_reset.py`, `frontend/src/pages/PasswordRecovery.tsx` |

## Повторная локальная генерация

В папке `puml` открыть нужный `.puml` расширением PlantUML в VS Code с локальным рендером. Для пакетного рендера использовать локальный `plantuml.jar`, параметры `-charset UTF-8 -tpng -o ../png` или `-tsvg -o ../svg`. В `render.ps1` зафиксирован путь к установленному jar, без загрузки из сети.

`source-manifest.json` содержит SHA-256 только файлов-оснований; рабочих БД, ключей и `.env` в комплекте нет. `catalog.json` даёт машиночитаемую связь диаграмм и исходников.
