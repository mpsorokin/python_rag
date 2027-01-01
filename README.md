# KnowledgeHub AI

Сервис вопросов и ответов по корпоративной документации: пользователь загружает документы в свой workspace и получает ответы со ссылками на источники.

Реализованы регистрация, управление сессиями, пространствами и ролями участников. Загрузка документов и ответы по ним пока в разработке.

## Запуск

Нужен Docker.

```bash
cp .env.example .env
docker compose up -d --build --wait api
```

Сервис `init` применяет миграции Alembic и создаёт bucket в S3 до старта API. При обновлении существующего `.env` добавьте `JWT_SECRET`. Сгенерировать случайное значение можно командой `python -c "import secrets; print(secrets.token_urlsafe(48))"`. В production ключ из примера запрещён.

- Документация API: http://localhost:8000/docs
- Состояние зависимостей: http://localhost:8000/health/ready

Если порт занят, поменяйте `API_PORT`, `POSTGRES_PORT`, `REDIS_PORT` или `S3_PORT` в `.env`. Вместе с `S3_PORT` меняется и `S3_ENDPOINT_URL`.

## Первый вход и создание пространства

Откройте [Swagger UI](http://localhost:8000/docs). Все пути ниже указаны относительно `/api/v1`.

1. Вызовите `POST /auth/register`, затем `POST /auth/login` с тем же JSON. Пароль должен содержать от 8 до 256 символов.

   ```json
   {"email": "alice@example.com", "password": "replace-this-demo-password"}
   ```

2. В **Authorize** вставьте значение `access_token`. Проверьте профиль через `GET /auth/me`. Вне Swagger передавайте заголовок `Authorization: Bearer <access_token>`.
3. Создайте пространство через `POST /workspaces` с телом `{"name": "Engineering"}`. Создатель получает роль `owner`. Сохраните `id` из ответа.
4. Зарегистрируйте второго пользователя. Вызовите `POST /workspaces/{workspace_id}/members` с телом `{"email": "bob@example.com", "role": "member"}`. Зарегистрированный пользователь получает доступ сразу. Почтовые приглашения не отправляются.

### Сессии

Access-токен действует до 15 минут. Для `POST /auth/refresh` и `POST /auth/logout` передайте `{"refresh_token": "..."}`. Каждое обновление возвращает новую пару токенов. Срок всей цепочки составляет 30 дней с момента входа.

Используется строгая ротация. Повторный refresh со старым токеном отзывает всю цепочку, включая уже выпущенные access-токены, как и logout. Другие входы того же пользователя остаются активными. Клиенту нужно согласовывать обновление между вкладками. Если две вкладки одновременно отправят один refresh-токен, потребуется новый вход.

### Права и настройки

- Все участники видят своё пространство. Для посторонних API возвращает `404`. Участник с недостаточными правами получает `403`.
- `admin` и `owner` видят список участников и управляют ими. Для смены роли и удаления используйте `PATCH` и `DELETE /workspaces/{workspace_id}/members/{user_id}`. Допустимые роли — `viewer`, `member`, `admin`, `owner`.
- Только `owner` меняет настройки, удаляет пространство, назначает и снимает владельцев. Попытка понизить или удалить последнего владельца вернёт `409`.
- `PATCH /workspaces/{workspace_id}` принимает частичные изменения, например `{"settings":{"chunk_size":256,"chunk_overlap":32}}`. Сервер проверяет результат после объединения с текущими настройками. Перекрытие должно быть меньше размера фрагмента, а `context_top_k` не может превышать `retrieval_top_k`. Модель embeddings и версия индекса доступны только для чтения.
- Списки пространств и участников принимают `page` и `page_size`. По умолчанию выдаётся первая страница из 20 элементов, максимум 100 на страницу. Ответ содержит `items`, `total`, `page` и `page_size`.

## Разработка

Нужен [uv](https://docs.astral.sh/uv/). Python 3.12 он установит сам.

```bash
uv sync
docker compose up -d --wait postgres redis s3
uv run alembic upgrade head
uv run python -m scripts.init_storage
uv run uvicorn app.main:create_app --factory --reload
```

Для запуска проверок используйте следующие команды.

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest                        # Requires PostgreSQL, Redis and S3
uv run pytest -m "not integration"   # Runs without external services
uv run pre-commit install            # Run checks before each commit
```

Интеграционные тесты создают отдельную временную БД и применяют миграции один раз за прогон. Нужны права `CREATEDB` и возможность установить `vector`, доступные в локальном Compose. Обычные тесты откатывают транзакцию после каждого сценария. Для проверок конкурентных запросов нужны независимые транзакции, поэтому они работают на одноразовых копиях тестовой БД.
