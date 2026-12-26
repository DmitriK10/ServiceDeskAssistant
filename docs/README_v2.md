# Помощник сервисного отдела+ — README v2

Проект «Помощник сервисного отдела+» — развитие сданного проекта v1 (n8n + PostgreSQL + GigaChat + Битрикс24): защита от дублей, Telegram-уведомление инженеру, замкнутый цикл заявки через вебхук Битрикс24, RAG-контур на Qdrant с ответами по реальным PDF-руководствам. Отчёт и артефакты v1 не изменялись и лежат в папке `NW02` (исходное сданное имя); в этой документации проект называется «Помощник сервисного отдела+» (кратко «Помощник+»), а технические идентификаторы воркфлоу/переменных (`Nw02…`, `NW02_…`) — исторические имена стенда, они не переименовывались, чтобы не ломать развёрнутую конфигурацию.

**Статус на 24.12.2026 (после hardening):** этапы 1–5 брифа закрыты реальными прогонами; этап 6 (пакет v2) собран; замечания ревью закрыты — см. `docs/Протокол_тестирования_v2.md` и `docs/Отчёт_v2.md`. Канонические метрики — `docs/Метрики_v2.md` (генерируется скриптом).

## Что где лежит

| Путь | Что это |
|---|---|
| `docs/Протокол_тестирования_v2.md` | Сводка всех прогонов по этапам 1–5 и hardening |
| `workflows/01-service-desk-v2.json` | Основной сценарий, id `Nw02ServiceDesk02` (46 нод, активен) |
| `workflows/02-closed-loop.json` | Закрытие заявки по вебхуку Битрикс24, id `Nw02ClosedLoop01` (**19 нод**, активен) |
| `workflows/03-rag-indexing.json` | Пайплайн индексации PDF в Qdrant, id `Nw02RagIndex01` (13 нод, активен) |
| `workflows/04-sla-control-v1.json` | SLA-контроль v1 (10 нод, активен, не изменялся) |
| `sql/v2_migration_01.sql` | Дедупликация: `dedup_hash`, `dedup_active`, частичный уникальный индекс, `dedup_log` |
| `sql/v2_migration_02.sql` | Closed Loop: `bitrix_task_id`, `completed_at`, `bitrix_events`, индекс |
| `evidence/` | Выгрузки фактов со стенда (`stage1…stage5`, `stage6` — hardening) |
| `screenshots/` | 53 PNG: этапы 1–3 (интерфейс n8n, таблицы, письма, Telegram), 35–50 этап 4, 51–53 этап 5 |
| `docs/` | Документация пакета v2; `docs/infra/` — конфиги без секретов; внутренний паспорт стенда — не публикуется |
| `evals/` | Набор вопросов, результаты (`results.csv` = финальный r7), `summary.md`, сырые прогоны, тесты |
| `rag/` | Код локального сервиса эмбеддингов, `requirements.txt`, собственный регламент; руководства ОВЕН — по ссылкам ниже |

Внутренний паспорт стенда с реальными значениями идентификаторов не предназначен для публикации; в публичной версии документов и воркфлоу — только плейсхолдеры.

## Стенд

| Компонент | Факт |
|---|---|
| n8n | 2.27.5, контейнер `n8n-lab`, `127.0.0.1:5678`, данные `/var/lib/docker/volumes/n8n-lab-n8n-data/_data/` |
| PostgreSQL | 16, контейнер `npr03-pg`, БД `npr03`; `service_requests`, `knowledge_base`, `dedup_log`, `bitrix_events` |
| Qdrant | 1.20.0, контейнер `qdrant-lab`, `:6333`; коллекция `nw02_kb` — 384 dims, Cosine, **450 точек** (регламент — 10 чанков по разделам) |
| GigaChat | Sber API, OAuth + `/api/v1/chat/completions`; credential `<GIGACHAT_CREDENTIAL_ID>` |
| Битрикс24 | портал `<PORTAL_HOST>`, входящий вебхук со scope `task`; URL вебхука (с токеном) — в n8n-credential `Битрикс24 — входящий вебхук (tasks)` типа `bitrixWebhookApi`; в env и JSON токена нет |
| Telegram | бот `<BOT_NAME>`, chat_id `<CHAT_ID>`; credential `<TELEGRAM_CREDENTIAL_ID>` |
| Почта | Mailpit (тестовый SMTP), `127.0.0.1:8025`; credential `<SMTP_CREDENTIAL_ID>` |
| Эмбеддинги | локальный сервис на хосте `http://172.18.0.1:8770` (из сети `n8n-lab`), fastembed/ONNX, модель `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, 384 dims; **systemd-юнит `nw02-embed.service`**, `Restart=always` |
| Публичный вход | только две точки через nginx: форма v2 `/form/<FORM_UUID>` (rate-limit 20 r/m) и вебхук Closed Loop `/nw02-hook/webhook/nw02-bitrix-loop-…` (заголовок `X-NW02-Secret`, rate-limit 30 r/m) |

### Почему эмбеддинги локальные

В плане этапа 4 использовался облачный эмбеддинг через credential `Эмбеддинги ProxyAPI (RAG)` (`text-embedding-3-small`, 1536 dims). 24.12.2026 ProxyAPI вернул **402 Payment required — Insufficient balance**; нативная модель эмбеддингов GigaChat по тому же ключу — тоже 402. Поднят локальный OpenAI-совместимый endpoint (`rag/embed_service.py`, fastembed + ONNX Runtime) с русско-английской моделью MiniLM; коллекция `nw02_kb` создана под 384 измерения. Учётная запись ProxyAPI остаётся в credentials n8n на случай пополнения баланса (возврат — см. Инструкцию сопровождения).

Обслуживание сервиса: systemd-юнит `nw02-embed.service` (`/etc/systemd/system/nw02-embed.service`, копия `docs/infra/nw02-embed.service`), лог `/root/nw02_v2/rag/embed_service.log`, health `http://172.18.0.1:8770/health`. Правило ufw открывает порт 8770 только сети `172.18.0.0/16`.

## Переменные окружения n8n

> **Обновление 25.12.2026:** `NW02_BITRIX_REST` больше не используется — токен Б24 перенесён в n8n-credential `Битрикс24 — входящий вебхук (tasks)` (`bitrixWebhookApi`). Действующих env-переменных — 7 (см. таблицу).

| Переменная | Значение по умолчанию | Где задаётся | Если не задана |
|---|---|---|---|
| `NW02_RAG_THRESHOLD` | `0.76` | compose | в коде дефолт 0.75 (стартовое значение брифа) |
| `NW02_LOOP_SECRET` | `<WEBHOOK_SECRET>` (48 hex) | compose; тот же в nginx | `secret_ok=false` → все события Closed Loop уходят в `unauthorized`, ничего не закрывается |
| `NW02_EMBED_URL` | `http://172.18.0.1:8770` | compose | в выражении нет дефолта → эмбеддинг-нода падает/onError → ветка fallback |
| `NW02_QDRANT_URL` | `http://qdrant-lab:6333` | compose | поиск/индексация падают → fallback / ошибка индексации |
| `NW02_EMBED_MODEL` | `paraphrase-multilingual-MiniLM-L12-v2` | compose | в выражении дефолт — то же имя модели |
| `N8N_RESTRICT_FILE_ACCESS_TO` | `/home/node/rag/pdf` | compose | Read PDF/Extract → «Access to the file is not allowed» |
| `N8N_ENCRYPTION_KEY` | (секрет) | compose | credentials не расшифруются |

В JSON воркфлоу адреса и модель не зашиты — только выражения `$env.NW02_EMBED_URL`, `$env.NW02_QDRANT_URL`, `$env.NW02_EMBED_MODEL`; токена Б24 и ключей в JSON нет.

## Сценарии

### 1. `Nw02ServiceDesk02` — основной (46 нод)

Форма → проверка полноты → снятие истёкших → проверка дубля по `dedup_hash` (окно 24 ч, частичный уникальный индекс как барьер гонки) → сохранение заявки → GigaChat: классификация → **RAG-контур**:

1. запрос = `issue_text`;
2. локальная модель эмбеддингов → вектор 384;
3. Qdrant `nw02_kb` top-10 по косинусу;
4. гибридный реранк: `score = dense + 0.12·доля значимых слов запроса в тексте + 0.05·доля в разделе + 0.07·бонус модели оборудования` (ПЧВ0/ПЧВ1/ПЧВ3/Регламент из поля equipment);
5. порог `$env.NW02_RAG_THRESHOLD` = **0.76** (откалиброван на evals), в контекст — топ-3;
6. GigaChat генерирует JSON `{answer_available, answer, source}` только по контексту (при обрезанном JSON работает салвадж полей);
7. **проверка цитаты**: документ, страница в диапазоне чанка и раздел совпадают с найденным фрагментом (раздел — канонический из payload);
8. **смысловая сверка**: числа, коды параметров, обозначения разъёмов и роли из ответа должны быть в тексте фрагмента; для ролей — связка «роль ↔ категория»;
9. исходы:
   - подтверждено → `answer_mode = rag`, клиенту и в задачу Б24 — ответ + `Источник: документ, стр. N, раздел …`;
   - score ниже порога → `low_relevance` (GigaChat не вызывается);
   - модель ответила `answer_available=false` → `model_no_answer`;
   - цитата не подтверждена → `source_not_in_context`;
   - сущности/роль не подтверждены фрагментом → `answer_not_grounded`;
   - некорректный JSON → `parse_error`; нет ответа GigaChat → `llm_unavailable`;
   - любой отказ → статус `in_progress`, задача «Требуется инженер», письмо «ответ в базе знаний не найден… передано инженеру»;
   - Qdrant или эмбеддинг недоступны → **fallback** на табличную `knowledge_base` по категории (пометка «резервный режим, проверит инженер»);
10. задача в Битрикс24 → сохранение `bitrix_task_id` → Telegram инженеру при высоком приоритете → письмо клиенту → статус `processed` / `in_progress`.

Надёжность: `retryOnFail` (4 попытки, 2 с) на 7 нодах (Токен GigaChat, Классификация ИИ, Задача в Битрикс24, Telegram инженеру, Письмо клиенту, Письмо о дубле, Письмо о дубле (гонка)); `errorWorkflow = <ERROR_WORKFLOW_ID>` (алерт «Сбой автоматизации» на `<OWNER_EMAIL>`).

### 2. `Nw02ClosedLoop01` — Closed Loop (19 нод)

`POST /nw02-hook/webhook/<LOOP_WEBHOOK_ID>` на `<VPS_DOMAIN>` (nginx → `127.0.0.1:5678/webhook/`). Без заголовка `X-NW02-Secret` nginx отвечает 403; запрос, дошедший до n8n напрямую без секрета, логируется как `unauthorized` и не меняет данные. С секретом: разбор `ONTASKUPDATE` (JSON или form-urlencoded с плоскими ключами `data[FIELDS_AFTER][ID]`) → поиск обращения по `bitrix_task_id` → `tasks.task.get` → `STATUS = 5` («Завершена») → атомарный `UPDATE … SET status='completed', completed_at=now() WHERE completed_at IS NULL AND status <> 'completed'` → письмо «Ваша заявка … закрыта — всё ли работает?» → запись в `bitrix_events`. Повтор → `already_completed` без письма; чужой task_id → `unknown_task`; незавершённая → `not_completed`; не `ONTASKUPDATE` → `ignored_event`. `retryOnFail` на «Получить задачу Б24» и письме о закрытии; error-workflow привязан.

### 3. `Nw02RagIndex01` — индексация базы знаний (13 нод)

`POST /webhook/<REINDEX_WEBHOOK_ID>` → создание коллекции `nw02_kb` (384, Cosine) → реестр документов (4 PDF) → Read PDF из `/home/node/rag/pdf` → Extract from File (pdfjs, постранично) → чанкинг → батчи по бюджету токенов → эмбеддинги → upsert в Qdrant. Руководства: чанки по разделам/предложениям; **регламент — один раздел = один чанк** (10 чанков). Последняя переиндексация — выполнение **7265** (16:23:46–16:24:50 UTC), success, **450 точек**, dim 384, маркеры `[стр. N]` в начале каждой страницы.

### 4. Сценарии v1

`Nw02ServiceDesk01` — **выведен из эксплуатации** (деактивирован, форма `e214a8ac-…` отдаёт 404). `Nw02SlaControl01` (расписание контроля просрочек, 10 нод) остаётся активным — v1 не изменялся. Учебные тестовые воркфлоу `Nw02GcTest00001`, `Nw02GcTest00002`, `Nw02V2CryptoTest` **деактивированы**.

## База знаний

4 PDF-документа, **450 чанков**:

| doc_id | Документ | Стр. | Чанков | Происхождение |
|---|---|---|---|---|
| `owen-pchv1-re` | ОВЕН ПЧВ1 [М01]. Руководство по эксплуатации, ред. 09.2026, версия 1.17 | 150 | 124 | Производитель ОВЕН, https://owen.ru/downloads/re_pchv1_m01.pdf |
| `owen-pchv0-re` | ОВЕН ПЧВ0. Руководство по эксплуатации, ред. 06.2026, версия 1.1 | 139 | 120 | https://owen.ru/downloads/re_pchv0.pdf |
| `owen-pchv3-re` | ОВЕН ПЧВ3. Руководство по эксплуатации, ред. 02.2026, версия 1.23 | 249 | 196 | https://owen.ru/downloads/re_pchv3_m01.pdf |
| `svc-reglament-v2` | Регламент сервисного отдела, редакция 2.0 | 4 | **10** | Внутренний документ проекта, PDF |

Чанкинг: оценка токенов = символы / 3.5. Руководства — 500–800 токенов (медиана 622–632, максимум 800), перекрытие ~100–150; короткие разделы (<300 токенов) — отдельными чанками. Регламент — по одному разделу на чанк (36–311 токенов, медиана 172), `section` — ровно один заголовок. Payload: `source_title`, `short_title`, `page`, `page_end`, `section`, `category`, `doc_id`, `doc_type`, `origin`, `chunk_index`, `tokens_est`, `text`.

## Переносимость и секреты

- Токен Битрикс24 — только в n8n-credential `Битрикс24 — входящий вебхук (tasks)` (тип `bitrixWebhookApi`, хранит URL входящего вебхука `https://<PORTAL_HOST>/rest/1/<token>/`); в env и JSON воркфлоу его нет. Ноды «Задача в Битрикс24» (main) и «Получить задачу Б24» (Closed Loop) — community-нода `n8n-nodes-bitrix.bitrix` v1.3.0 (пакет `n8n-nodes-bitrix@1.3.0` установлен в `/home/node/.n8n/nodes`), вызывают `tasks.task.add` / `tasks.task.get` как Custom API Method. Переменная `NW02_BITRIX_REST` из compose удалена (25.12.2026).
- Ключи GigaChat, Telegram, SMTP — только в credentials n8n.
- Секрет вебхука Closed Loop — `NW02_LOOP_SECRET` (env) и то же значение в nginx (`/etc/nginx/sites-available/kb`); в документации и JSON — только плейсхолдер.
- PDF подключены к контейнеру n8n read-only volume из `/var/lib/docker/volumes/n8n-lab-n8n-data/_data/rag` в `/home/node/rag`.
- Реальные значения идентификаторов стенда в публичную версию не включены; в документах — только плейсхолдеры.

## Быстрый старт на стенде

```bash
# состояние сценариев
sqlite3 /var/lib/docker/volumes/n8n-lab-n8n-data/_data/database.sqlite \
  "select id, active from workflow_entity where id like 'Nw02%';"
# коллекция Qdrant: ожидается green 450 384
curl -s http://127.0.0.1:6333/collections/nw02_kb | python3 -c "import sys,json; d=json.load(sys.stdin)['result']; print(d['status'], d['points_count'], d['config']['params']['vectors']['size'])"
# переиндексация (пересоздаёт точки upsert'ом, ~70–90 с)
curl -s -X POST http://127.0.0.1:5678/webhook/<REINDEX_WEBHOOK_ID> -H 'Content-Type: application/json' -d '{}'
# форма v2 (multipart/form-data, поля field-0…field-3): локально или публично
curl -s -X POST "https://<VPS_DOMAIN>/form/<FORM_UUID>" \
  -F 'field-0=Иван' -F 'field-1=ivan@example.com' -F 'field-2=ПЧВ1' -F 'field-3=…'
# сервис эмбеддингов
systemctl status nw02-embed.service --no-pager
```

## Состояние по этапам брифа

| Этап | Статус | Подтверждение |
|---|---|---|
| 1. Дедупликация | выполнен | 4 теста, барьер гонки, 13 скриншотов |
| 2. Telegram для срочных | выполнен | прогоны 6401–6403; message_id 43; для среднего/низкого нода не вызывается |
| 3. Closed Loop | выполнен | 6 тестов T3.1–T3.6 (7017–7028) + после hardening: 7164–7167 (unauthorized/ignored/completed/already_completed), secret/rate-limit |
| 4. RAG на Qdrant | выполнен | индексация 7265 (450 точек, регламент per-section, маркеры страниц); ответ со ссылкой 7059 / 7135 / 7312; fallback 7064; отказ 7066 |
| 5. Evals | выполнен | 7 прогонов after_v4; финальный r7 (7312–7332): источник 0→12/12, верных 0→12/12, отказов 0→8/8, галлюцинаций 0/8, p50 0,96→1,80 с; порог 0.76; `evals/results.csv`, `evals/summary.md` |
| 6. Пакет v2 | выполнен | docs/*, журнал, отчёт, портфолио; синхронизировано со стендом после hardening; реестр ревью закрыт (`docs/Протокол_тестирования_v2.md`) |
