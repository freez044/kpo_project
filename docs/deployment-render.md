# Деплой на Render

В корне проекта добавлен `render.yaml`. В Render выберите **New → Blueprint** и укажите репозиторий. Blueprint создаёт PostgreSQL и отдельные сервисы backend, AI, ОРИОКС и frontend.

Для работы модели после создания Blueprint откройте настройки `planner-ai` и задайте секретные переменные:

```text
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=openai/gpt-oss-120b
LLM_API_KEY=<секретный ключ провайдера>
```

Проект использует OpenAI-совместимый API. Подойдут Groq, OpenRouter и другие провайдеры с поддержкой `chat.completions` и JSON mode. Ключ хранится только в Render Environment Groups или Secret Environment Variables.

После первого деплоя проверьте `/api/v1/health` у backend. Миграции выполняются при старте backend через Alembic. Если имя frontend-сервиса изменено, обновите `AUTH_ALLOWED_ORIGINS` и `API_BACKEND` в Blueprint.
