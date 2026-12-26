-- ============================================================
-- NW02 v2 · Миграция 02 · Closed Loop (статус из Битрикс24)
-- Этап 3 брифа.
-- ============================================================

-- 1. Идентификатор задачи Битрикс24 для обратной связи
ALTER TABLE service_requests ADD COLUMN IF NOT EXISTS bitrix_task_id bigint;

COMMENT ON COLUMN service_requests.bitrix_task_id IS
  'ID задачи в Битрикс24 (result.task.id из tasks.task.add). '
  'По нему вебхук Б24 находит обращение при смене статуса задачи.';

CREATE INDEX IF NOT EXISTS idx_service_requests_bitrix_task
  ON service_requests (bitrix_task_id);

-- 2. Отметка о закрытии: когда и каким статусом пришёл вебхук
ALTER TABLE service_requests ADD COLUMN IF NOT EXISTS completed_at timestamptz;

COMMENT ON COLUMN service_requests.completed_at IS
  'Момент, когда вебхук Битрикс24 сообщил о завершении задачи. '
  'Заполняется один раз: повторный вебхук письмо не дублирует.';

-- 3. Журнал обратных событий из Битрикс24 (аудит Closed Loop)
CREATE TABLE IF NOT EXISTS bitrix_events (
    id             serial PRIMARY KEY,
    event          text,
    task_id        bigint,
    new_status     text,
    request_id     text,
    outcome        text,
    received_at    timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE bitrix_events IS
  'Входящие события Битрикс24: ONTASKUPDATE / задача завершена. '
  'outcome: completed | already_completed | unknown_task | ignored.';

-- 4. Проверка
SELECT column_name, data_type
FROM information_schema.columns
WHERE table_name = 'service_requests'
ORDER BY ordinal_position;

SELECT indexname FROM pg_indexes
WHERE tablename IN ('service_requests', 'bitrix_events')
ORDER BY 1;

SELECT to_regclass('public.bitrix_events') AS bitrix_events_table;
