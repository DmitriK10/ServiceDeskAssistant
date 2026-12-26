-- ============================================================
-- NW02 v2 · Миграция 01 · Дедупликация обращений
-- Этап 1 брифа. Применяется к таблице service_requests (v1).
-- v1-данные и v1-воркфлоу не изменяются.
-- ============================================================

-- 1. Ключ идемпотентности обращения
ALTER TABLE service_requests ADD COLUMN IF NOT EXISTS dedup_hash text;

COMMENT ON COLUMN service_requests.dedup_hash IS
  'sha256(email|equipment|normalized_issue_text). Ключ идемпотентности.';

-- 2. Индекс под проверку дубля (hash + окно по времени)
CREATE INDEX IF NOT EXISTS idx_service_requests_dedup
  ON service_requests (dedup_hash, created_at);

-- 3. Атомарный барьер против гонки (найдено реальным прогоном, см. журнал v2).
--    Схема «SELECT, затем INSERT» из брифа не защищает от одновременной
--    отправки: обе заявки читают пустоту до вставки первой.
--    Активность записи в окне 24 ч обеспечивается флагом dedup_active
--    и частичным уникальным индексом: на один dedup_hash может быть
--    только одна активная запись.
ALTER TABLE service_requests
  ADD COLUMN IF NOT EXISTS dedup_active boolean NOT NULL DEFAULT true;

CREATE UNIQUE INDEX IF NOT EXISTS uq_service_requests_dedup_active
  ON service_requests (dedup_hash)
  WHERE dedup_active;

COMMENT ON COLUMN service_requests.dedup_active IS
  'true — запись участвует в окне дедупликации. По истечении 24 ч '
  'снимается (false), после чего тот же текст снова принимается как новая заявка.';

-- 4. Журнал заблокированных повторов.
-- Решение по опциональному полю duplicate_of (бриф, этап 1):
-- при дубле INSERT в service_requests НЕ выполняется (так требует бриф),
-- поэтому хранить ссылку на исходную запись в основной таблице негде.
-- Вместо этого каждая попытка повтора фиксируется в dedup_log.
CREATE TABLE IF NOT EXISTS dedup_log (
    id                    serial PRIMARY KEY,
    dedup_hash            text        NOT NULL,
    original_request_id   text        NOT NULL,
    attempted_email       text,
    attempted_equipment   text,
    attempted_issue_text  text,
    attempted_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_dedup_log_hash
  ON dedup_log (dedup_hash, attempted_at);

COMMENT ON TABLE dedup_log IS
  'Заблокированные повторные обращения: ссылка на исходную заявку и момент попытки.';

-- 5. Проверка результата миграции
SELECT column_name, data_type
FROM information_schema.columns
WHERE table_name = 'service_requests'
ORDER BY ordinal_position;

SELECT indexname FROM pg_indexes
WHERE tablename IN ('service_requests', 'dedup_log')
ORDER BY 1;

SELECT to_regclass('public.dedup_log') AS dedup_log_table;
