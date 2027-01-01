# KnowledgeHub AI

Сервис вопросов и ответов по корпоративной документации: пользователь загружает документы в свой workspace и получает ответы со ссылками на источники.

Проект в разработке. Сейчас готов каркас: API, PostgreSQL с pgvector, Redis, S3-хранилище.

## Запуск

Нужен Docker.

```bash
cp .env.example .env
docker compose up -d --build --wait api
```

- Документация API: http://localhost:8000/docs
- Состояние зависимостей: http://localhost:8000/health/ready

Если порт занят, поменяйте `API_PORT`, `POSTGRES_PORT`, `REDIS_PORT` или `S3_PORT` в `.env`. Вместе с `S3_PORT` меняется и `S3_ENDPOINT_URL`.

## Разработка

Нужен [uv](https://docs.astral.sh/uv/). Python 3.12 он установит сам.

```bash
uv sync
docker compose up -d --wait postgres redis s3
uv run python -m scripts.init_storage
uv run uvicorn app.main:create_app --factory --reload
```

Проверки, те же, что в CI:

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest                        # все тесты, нужны запущенные сервисы
uv run pytest -m "not integration"   # без сервисов
uv run pre-commit install            # проверки перед каждым коммитом
```
