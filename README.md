# payments-service

Асинхронный сервис процессинга платежей: принимает запросы на оплату через HTTP API,
обрабатывает их через эмулятор платёжного шлюза и уведомляет клиента о результате через webhook.

## Архитектура

```
POST /api/v1/payments
  └─ одна транзакция: INSERT payments (ON CONFLICT DO NOTHING) + INSERT outbox
                     │
outbox-relay (отдельный процесс)
  └─ SELECT … FOR UPDATE SKIP LOCKED → publish в payments.new (confirm) → published_at
                     │
consumer (FastStream, один обработчик)
  ├─ pending → эмуляция шлюза (2–5 c, 90% успех) вне транзакции → условный UPDATE статуса
  ├─ webhook не доставлен → отправка → webhook_delivered_at
  └─ ошибка → retry-очереди с TTL (2с, 4с) → после 3-й попытки → DLQ
```

Ключевые решения:

- **Transactional outbox** — событие о платеже пишется в той же транзакции, что и сам платёж;
  отдельный процесс `outbox-relay` публикует его в RabbitMQ.
- **Идемпотентность** — уникальный индекс по `idempotency_key` + `ON CONFLICT DO NOTHING`.
  Повтор с тем же ключом и телом → `202` с заголовком `Idempotent-Replayed: true`;
  с другим телом → `409` (сравнение SHA-256 нормализованного тела).
- **Retry** — 3 попытки с экспоненциальной задержкой (2с, 4с), затем DLQ.
  Невалидные сообщения и «постоянные» ошибки — сразу в DLQ.
- **Отказ шлюза (10%)** — бизнес-исход (`failed` + webhook), а не техническая ошибка:
  retry не нужен, повтор означал бы второе списание.
- **Consumer идемпотентен** при повторной доставке: шлюз вызывается только для `pending`,
  webhook не отправляется второй раз.
- **Деньги** — `NUMERIC(18,2)`, строго > 0, в JSON передаются строкой;
  событие «тонкое» (только `payment_id`), источник истины — БД.

## Стек

- Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 (async) + asyncpg
- Alembic (async-миграции)
- FastStream + aio-pika (RabbitMQ, quorum-очереди)
- uv — управление зависимостями
- pytest, testcontainers (интеграционные тесты), ruff, mypy (strict), deptry

## Быстрый старт

```bash
cp .env.example .env   # при необходимости поправить
docker compose up -d --build
```

Поднимаются сервисы:

| Сервис | Назначение | Порт |
|---|---|---|
| `postgres` | PostgreSQL 17 | 5432 |
| `rabbitmq` | RabbitMQ 4.1 (+ management UI) | 5672 / 15672 |
| `migrate` | `alembic upgrade head`, одноразово | — |
| `api` | HTTP API | 8000 |
| `outbox-relay` | публикация событий из outbox | — |
| `consumer` | обработка платежей | — |
| `webhook-sink` | демо-приёмник webhook'ов | 9000 |

## API

Все ручки `/api/v1/*` требуют заголовок `X-API-Key` (по умолчанию `dev-api-key`).

### Создание платежа

```bash
curl -i -X POST http://localhost:8000/api/v1/payments \
  -H "X-API-Key: dev-api-key" \
  -H "Idempotency-Key: order-42" \
  -H "Content-Type: application/json" \
  -d '{
    "amount": "100.50",
    "currency": "RUB",
    "description": "order #42",
    "metadata": {"order_id": "42"},
    "webhook_url": "http://webhook-sink:9000/payments"
  }'
```

Ответ — `202 Accepted`:

```json
{
  "payment_id": "0f0e9a55-…",
  "status": "pending",
  "created_at": "2026-11-26T12:00:00Z"
}
```

- Повтор с тем же `Idempotency-Key` и тем же телом → `202` + `Idempotent-Replayed: true`.
- Повтор с тем же ключом и **другим** телом → `409 Conflict`.
- Невалидная сумма (`<= 0`, больше 2 знаков после запятой) → `422`.

### Статус платежа

```bash
curl http://localhost:8000/api/v1/payments/<payment_id> \
  -H "X-API-Key: dev-api-key"
```

Возвращает статус (`pending` / `succeeded` / `failed`), сумму строкой,
`processed_at`, `webhook_delivered_at` и пр.

### Health

```bash
curl http://localhost:8000/health
```

## Webhook

После обработки платежа consumer отправляет `POST <webhook_url>`:

```json
{
  "event": "payment.succeeded",
  "payment_id": "0f0e9a55-…",
  "status": "succeeded"
}
```

Заголовок `X-Webhook-Id` — `<payment_id>:<status>`.

Если задан `WEBHOOK_SECRET`, запрос подписывается:

- `X-Webhook-Timestamp` — unix-время;
- `X-Webhook-Signature` — `sha256=HMAC_SHA256(secret, "{timestamp}.{body}")`.

Посмотреть полученные webhook'и демо-приёмника:

```bash
curl http://localhost:9000/webhooks
```

## RabbitMQ-топология

- exchange `payments` (direct) → quorum-очередь `payments.new`
- DLX `payments.dlx` → `payments.new.dlq`
- retry-очереди `payments.new.retry.{delay}ms` с `x-message-ttl`
  и dead-lettering обратно в `payments.new`; номер попытки — в заголовке `x-attempt`

Management UI: http://localhost:15672 (guest/guest).

Демо retry/DLQ: остановить `consumer` (`docker compose stop consumer`) и отправить платёж —
сообщение пройдёт retry-очереди и упадёт в `payments.new.dlq`.

## Конфигурация

Переменные окружения (см. `.env.example`):

| Переменная | По умолчанию |
|---|---|
| `API_KEY` | `change-me` |
| `DATABASE_URL` | `postgresql+asyncpg://…@localhost:5432/payments` |
| `RABBITMQ_URL` | `amqp://guest:guest@localhost:5672/` |
| `RETRY_MAX_ATTEMPTS` | `3` |
| `RETRY_BASE_DELAY_SECONDS` | `2` |
| `CONSUMER_PREFETCH_COUNT` | `20` |
| `GATEWAY_MIN_DELAY_SECONDS` / `GATEWAY_MAX_DELAY_SECONDS` | `2` / `5` |
| `GATEWAY_SUCCESS_RATE` | `0.9` |
| `WEBHOOK_TIMEOUT_SECONDS` | `5` |
| `WEBHOOK_SECRET` | — |
| `OUTBOX_POLL_INTERVAL_SECONDS` | `0.5` |
| `OUTBOX_BATCH_SIZE` | `100` |
| `OUTBOX_MAX_BACKOFF_SECONDS` | `30` |

## Разработка

```bash
uv sync              # установка зависимостей (.venv)

make test            # pytest + coverage, параллельно (-n 5)
make lint            # ruff format/check + mypy + deptry
make fix             # автоисправление format/ruff
make ci              # lint + test
make clean           # очистка кэшей
```

Миграции локально:

```bash
uv run alembic upgrade head
```

### Тесты

- `tests/unit` — схемы, retry-политика, подпись webhook;
- `tests/integration` — API, идемпотентность, гонка, relay, обработчик
  (Postgres поднимается через testcontainers).

## Структура

```
app/
  api/            # фабрика FastAPI, зависимость X-API-Key, роуты v1
  services/       # payments.py (создание + outbox), processing.py
  db/             # модели, репозитории, сессии
  messaging/      # топология RabbitMQ, контракт события
  outbox/         # relay.py — отдельный процесс публикации
  consumer/       # FastStream-приложение, retry/DLQ-политика
  integrations/   # эмулятор шлюза, webhook-клиент (HMAC)
  domain/         # enum'ы, доменные исключения
migrations/       # Alembic (async)
tests/            # unit/, integration/
tools/            # webhook-sink (демо-приёмник)
```
