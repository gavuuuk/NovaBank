# NovaBank

Учебный backend REST API вымышленного банка. Пользователи регистрируются, открывают виртуальные счета, пополняют их и переводят деньги друг другу. Фронтенда нет: API проверяется через Swagger.

## Технологии

Python 3.13, FastAPI, PostgreSQL, SQLAlchemy (async), Alembic, Redis, Celery, Docker Compose, JWT, pytest, ruff.

## Запуск

1. Создайте файл с настройками и заполните значения:

   ```bash
   cp .env.example .env
   ```

   - `SECRET_KEY`: случайная строка, например `python -c "import secrets; print(secrets.token_hex(32))"`.
   - Пароль в `DATABASE_URL` должен совпадать с `POSTGRES_PASSWORD`.

2. Поднимите сервисы (`backend`, `postgres`, `redis`, `celery_worker`):

   ```bash
   docker compose up -d --build
   ```

3. Примените миграции:

   ```bash
   docker compose exec backend alembic upgrade head
   ```

4. Откройте документацию: http://localhost:8000/docs

Для запросов с авторизацией: `POST /users/login`, скопируйте `access_token`, нажмите **Authorize** и вставьте токен.

## Возможности

| Раздел | Ручки |
|---|---|
| Пользователи | `POST /users/register`, `POST /users/login`, `GET /users/me`, `GET /users/search?q=` |
| Счета | `POST /accounts`, `GET /accounts`, `GET /accounts/{id}`, `POST /accounts/{id}/deposit` |
| Переводы | `POST /transactions/transfer` |
| История | `GET /transactions` (фильтры `type`, `date_from`, `date_to`, постраничный вывод `limit` и `offset`) |
| Поиск | `GET /transactions/search?q=` (по описанию операций), `GET /users/search?q=` (по имени, фамилии, логину) |
| Уведомления | `GET /notifications` |
| Статистика | `GET /stats` (требует авторизации): число запросов, среднее время, разбивка по кодам ответов и эндпоинтам |

## Как устроено

- **Деньги** хранятся целыми числами в копейках (`150000` это 1500,00 ₽). В базе стоят ограничения `balance >= 0` и `amount > 0`.
- **Перевод атомарный.** Строки обоих счетов блокируются (`SELECT ... FOR UPDATE`) в порядке возрастания id, остаток проверяется уже под блокировкой, списание, зачисление и запись операции фиксируются одной транзакцией. Одновременные переводы не приводят к двойному списанию, а встречные не блокируют друг друга.
- **Аутентификация:** JWT (HS256), срок жизни задаётся `ACCESS_TOKEN_EXPIRE_MINUTES`. Пароли хранятся как хеш argon2.
- **Redis:** список счетов пользователя кешируется на 60 секунд (ключ `accounts:{user_id}`) и сбрасывается после создания счёта, пополнения и перевода (у обоих участников). Если Redis недоступен, приложение работает напрямую с базой.
- **Celery:** после успешного перевода в очередь отправляется задача, которая создаёт уведомления отправителю и получателю. Задача безопасна при повторном запуске.
- **Поиск** использует `ILIKE` (без учёта регистра), служебные символы `%` и `_` в запросе экранируются.
- **Миграции:** Alembic, схема создаётся командой `alembic upgrade head`.
## Middleware

Все слои подключены в `src/middleware.py`. Порядок обработки запроса: время, логирование, статистика, блокировка IP, технические работы, лимит запросов.

| Что делает | Как работает |
|---|---|
| Время запроса | Заголовок ответа `X-Process-Time-Ms` |
| Логирование | Каждый запрос пишется в лог: метод, путь, статус, время, IP |
| Статистика | Счётчики в Redis (ключ `stats:requests`), результат в `GET /stats` |
| Блокировка IP | Адреса из множества Redis `blocked_ips` получают 403 |
| Технические работы | Пока в Redis есть ключ `maintenance`, все ручки отвечают 503. Исключения: `/docs`, `/redoc`, `/openapi.json`, `/echo` |
| Лимит запросов | Не более 2 запросов в секунду с одного IP, дальше 429 |

Если Redis недоступен, блокировка IP и техработы отключаются, а приложение продолжает работать.

### Управление

```bash
# включить / выключить технические работы
docker compose exec redis redis-cli set maintenance 1
docker compose exec redis redis-cli del maintenance

# заблокировать / разблокировать IP
docker compose exec redis redis-cli sadd blocked_ips 1.2.3.4
docker compose exec redis redis-cli srem blocked_ips 1.2.3.4
```

Свой IP смотри в логах (`docker compose logs backend`, поле `ip=`). Docker Desktop показывает адрес шлюза, а не адрес компьютера, поэтому блокировка этого адреса закроет доступ всем, включая тебя.

## Структура проекта

```
src/
  main.py            приложение FastAPI
  config.py          настройки из переменных окружения
  db.py              асинхронная сессия SQLAlchemy
  db_sync.py         синхронная сессия для Celery
  celery_app.py      приложение Celery
  redis_client.py    клиент Redis
  models/            таблицы: users, accounts, transactions, notifications
  users/             регистрация, вход, профиль, поиск пользователей
  accounts/          счета, пополнение, кеш
  transactions/      переводы, история, поиск операций
  notifications/     задача Celery и список уведомлений
  middleware.py      слои: время, логи, статистика, блокировка IP, техработы, лимит
  stats/             сбор статистики запросов и ручка GET /stats
alembic/             миграции
tests/               тесты
```

## Тесты и линтер

```bash
docker compose exec backend pytest -v
docker compose exec backend ruff check .
```

Тесты используют отдельную базу `<имя_базы>_test`, которая создаётся автоматически. Redis и Celery в тестах заменены заглушками.

В GitHub Actions (`.github/workflows/ci-cd.yml`) при каждом пуше в `main` запускаются линтер, миграции и тесты.
