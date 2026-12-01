# UML объединённой реализации

Комплект: 41 диаграмма; основной обзор — `index.html`, единый документ — `UML_current.pdf`.
Редактируемые источники: `puml/`, векторные изображения: `svg/`, растровые: `png/`.

Состояние исходников и различия режимов описаны в `CHANGES.txt`. Предыдущий набор архивируется отдельно.
Не включает утверждений о проверке живых внешних сервисов или автоматическом переносе данных.

| ID | Название | Режим |
|---|---|---|
| UC-01 | [UC-01. Учётная запись и личный планировщик](puml/UC-01_zadachi_i_akkaunt.puml) | Оба режима |
| UC-02 | [UC-02. ОРИОКС, календарь и помощь](puml/UC-02_orioks_i_kalendar.puml) | Оба режима |
| UC-03 | [UC-03. ИИ, заметки и работа без сети](puml/UC-03_integrated.puml) | PostgreSQL |
| CL-01 | [CL-01. Основные данные PostgreSQL](puml/CL-01_osnovnye_dannye.puml) | PostgreSQL |
| CL-02 | [CL-02. Реальные классы и модули backend](puml/CL-02_klassy_i_moduli.puml) | Оба режима |
| CL-03 | [CL-03. Служебные данные PostgreSQL](puml/CL-03_sluzhebnye_dannye.puml) | PostgreSQL |
| CL-04 | [CL-04. Данные сохранённого SQLite-режима](puml/CL-04_integrated.puml) | SQLite |
| CL-05 | [CL-05. Календарь и файлы PostgreSQL](puml/CL-05_integrated.puml) | PostgreSQL |
| CD-01 | [CD-01. Компоненты объединённой реализации](puml/CD-01_komponenty.puml) | Оба режима |
| LD-01 | [LD-01. Поток вызовов и выбор хранилища](puml/LD-01_potok_vyzovov.puml) | Оба режима |
| DD-01 | [DD-01. Развёртывание PostgreSQL через Compose](puml/DD-01_integrated.puml) | Развёртывание |
| SD-01 | [SD-01. Регистрация и вход PostgreSQL](puml/SD-01_registraciya_vhod.puml) | PostgreSQL |
| SD-02 | [SD-02. Создание задачи и фоновое предложение](puml/SD-02_sozdanie_zadachi.puml) | PostgreSQL |
| SD-03 | [SD-03. Удаление задачи, интервалов и файлов](puml/SD-03_udalenie_zadachi.puml) | PostgreSQL |
| SD-04 | [SD-04. Статус канбана и completedAt](puml/SD-04_kanban_status.puml) | PostgreSQL |
| SD-05 | [SD-05. Цель, задачи и прогресс](puml/SD-05_celi_i_svyazi.puml) | PostgreSQL |
| SD-06 | [SD-06. Получение расписания лабораторных](puml/SD-06_raspisanie_laboratornyh.puml) | PostgreSQL |
| SD-07 | [SD-07. Восстановление и отзыв сеанса](puml/SD-07_vosstanovlenie_seansa.puml) | Оба режима |
| SD-08 | [SD-08. Восстановление пароля через код](puml/SD-08_vosstanovlenie_parolya.puml) | Оба режима |
| SD-09 | [SD-09. Главная и аналитика задач](puml/SD-09_glavnaya_i_statistika.puml) | PostgreSQL |
| SD-10 | [SD-10. Предпросмотр и применение импорта ОРИОКС](puml/SD-10_preview_i_import_orioks.puml) | PostgreSQL |
| SD-11 | [SD-11. Удаление цели с сохранением задач](puml/SD-11_udalenie_celi.puml) | PostgreSQL |
| SD-12 | [SD-12. Файлы задачи и наследование файлов цели](puml/SD-12_fajly_zadachi.puml) | PostgreSQL |
| SD-13 | [SD-13. Подключение ОРИОКС через сервисный шлюз](puml/SD-13_podklyuchenie_orioks.puml) | PostgreSQL |
| SD-14 | [SD-14. Категории и общее состояние интерфейса](puml/SD-14_kategorii.puml) | PostgreSQL |
| SD-15 | [SD-15. Обратная связь сохраняется в хранилище](puml/SD-15_obratnaya_svyaz.puml) | Оба режима |
| SD-16 | [SD-16. Календарь, события и интервалы задач](puml/SD-16_integrated.puml) | PostgreSQL |
| SD-17 | [SD-17. ИИ-планирование: предложение и применение](puml/SD-17_integrated.puml) | PostgreSQL |
| SD-18 | [SD-18. Офлайн-снимок и восстановление связи](puml/SD-18_integrated.puml) | PostgreSQL |
| SD-19 | [SD-19. Заметки пользователя](puml/SD-19_integrated.puml) | PostgreSQL |
| SD-20 | [SD-20. API оптимистической синхронизации](puml/SD-20_integrated.puml) | PostgreSQL |
| SD-21 | [SD-21. Профиль, смена учётных данных и ZIP-экспорт](puml/SD-21_integrated.puml) | PostgreSQL |
| SD-22 | [SD-22. Команда ИИ и декомпозиция цели](puml/SD-22_integrated.puml) | PostgreSQL |
| AD-01 | [AD-01. Цель и связанные задачи](puml/AD-01_cel_i_zadachi.puml) | Оба режима |
| AD-02 | [AD-02. Жизненный цикл задачи без выдуманной FSM](puml/AD-02_zhizn_zadachi.puml) | Оба режима |
| AD-03 | [AD-03. Загрузка и нормализация расписания](puml/AD-03_import_raspisaniya.puml) | Оба режима |
| AD-04 | [AD-04. Подтверждение импорта учебных задач](puml/AD-04_podtverzhdenie_importa.puml) | Оба режима |
| AD-05 | [AD-05. Удаление аккаунта PostgreSQL](puml/AD-05_udalenie_akkaunta.puml) | PostgreSQL |
| AD-06 | [AD-06. Подтверждение кода восстановления](puml/AD-06_kod_vosstanovleniya.puml) | Оба режима |
| AD-07 | [AD-07. Решение по предложению ИИ](puml/AD-07_integrated.puml) | PostgreSQL |
| AD-08 | [AD-08. Офлайн-режим только для чтения](puml/AD-08_integrated.puml) | PostgreSQL |
