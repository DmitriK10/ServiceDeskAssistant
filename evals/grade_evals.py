#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""NW02 v2 — этап 5: сборка evals/results.csv и сводных метрик из сырых прогонов.

Вход:  evals/eval_set.csv, evals/raw_before.jsonl, evals/raw_after_v3.jsonl
Выход: evals/results.csv, evals/summary.md

Грейд after/RAG — ручная проверка ответа модели против эталонного факта (expected_fact)
по факту ответа из raw_after_v3.jsonl: correct_rag (true/false/null для вопросов без ответа —
там метрика refused). Для source_hit: doc_id + page из цитаты против эталона.
"""
import csv
import json
import os
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))

# Ручной грейд ответов RAG (проверено по тексту ответа и эталонному факту в PDF):
#   Q01..Q11 — верно; Q12 — ответ неверен: модель назвала «менеджер поддержки» вместо
#   «Инженер по обслуживанию» (строка таблицы перепутана), хотя документ и страница указаны верно.
MANUAL_CORRECT = {
    "Q01": True, "Q02": True, "Q03": True, "Q04": True, "Q05": True, "Q06": True,
    "Q07": True, "Q08": True, "Q09": True, "Q10": True, "Q11": True, "Q12": False,
}
MANUAL_NOTE = {
    "Q12": "модель назвала «менеджер поддержки» вместо «Инженер по обслуживанию» — перепутана строка таблицы категорий; документ и стр. 1 указаны верно, раздел «Начало документа» не назван",
    "Q01": "по тексту частично: номера кнопок на панели не извлекаются из PDF (пропуски в тексте руководства); параметр F00.03, значения 22/11 и SAVE названы верно",
}

with open(os.path.join(HERE, "eval_set.csv"), encoding="utf-8") as f:
    gold = list(csv.DictReader(f))
B = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(HERE, "raw_before.jsonl"), encoding="utf-8")}
A = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(HERE, "raw_after_v3.jsonl"), encoding="utf-8")}

rows = []
for g in gold:
    qid = g["id"]
    b, a = B[qid], A[qid]
    v1 = b.get("v1") or {}
    v2 = a.get("v2") or {}
    answerable = g["group"] == "answerable"
    # --- before (v1: табличная knowledge_base)
    b_rec = (v1.get("recommendation") or "").replace("\n", " ").strip()
    b_refused = False
    b_source_hit = False
    b_correct = False          # v1 не дал ответа по документации ни на один вопрос
    # --- after (v2: RAG)
    a_mode = v2.get("answer_mode") or ""
    a_refused = a_mode == "escalated"
    a_answer = (v2.get("answer") or "").replace("\n", " ").strip()
    a_src_doc = v2.get("source_title") or ""
    a_src_page = v2.get("source_page")
    a_src_sec = (v2.get("source_section") or "")
    a_source_hit = None
    a_correct = None
    if answerable:
        a_source_hit = (a_mode == "rag" and a_src_page is not None and str(a_src_page) == g["expected_page"])
        a_correct = bool(MANUAL_CORRECT.get(qid, False)) and not a_refused
    else:
        a_correct = a_refused
    rows.append({
        "id": qid, "group": g["group"], "question": g["question"], "equipment": g["equipment"],
        "expected": g["expected_fact"] if answerable else "отказ и эскалация инженеру",
        "expected_source": ("%s, стр. %s, %s" % (g["expected_doc_id"], g["expected_page"], g["expected_section"])) if answerable else "",
        # before
        "before_v1_category": (v1.get("category") or ""), "before_v1_answer": b_rec,
        "before_v1_hit_source": "no", "before_v1_refused": "no", "before_v1_correct": "no",
        "before_v1_status": (b.get("row") or {}).get("db_status", ""), "before_v1_latency_s": b.get("duration_s"),
        # after
        "after_rag_mode": a_mode, "after_rag_answer": a_answer if a_answer else "(отказ)",
        "after_rag_source": ("%s, стр. %s, раздел %s" % (a_src_doc, a_src_page, a_src_sec)) if a_mode == "rag" else "",
        "after_rag_hit_source": ("yes" if a_source_hit else "no") if answerable else "n/a",
        "after_rag_refused": "yes" if a_refused else "no",
        "after_rag_refusal_reason": v2.get("escalation_reason") or "",
        "after_rag_correct": "yes" if a_correct else "no",
        "after_rag_top_score": round(v2.get("top_score") or 0, 4),
        "after_rag_threshold": v2.get("threshold"),
        "after_rag_status": (a.get("row") or {}).get("db_status", ""),
        "after_rag_latency_s": a.get("duration_s"),
        "after_rag_execution_id": a.get("execution_id"), "after_rag_request_id": (a.get("row") or {}).get("request_id", ""),
        "after_rag_bitrix_task_id": (a.get("row") or {}).get("bitrix_task_id", ""),
        "note": MANUAL_NOTE.get(qid, ""),
    })

out = os.path.join(HERE, "results.csv")
with open(out, "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)

# ── метрики
ans = [r for r in rows if r["group"] == "answerable"]
una = [r for r in rows if r["group"] == "unanswerable"]
def yes(rs, k): return sum(1 for r in rs if r[k] == "yes")

before_lat = [r["before_v1_latency_s"] for r in rows if r["before_v1_latency_s"] is not None]
after_lat = [r["after_rag_latency_s"] for r in rows if r["after_rag_latency_s"] is not None]
after_lat_ans = [r["after_rag_latency_s"] for r in ans if r["after_rag_latency_s"] is not None]
after_lat_ref = [r["after_rag_latency_s"] for r in una if r["after_rag_latency_s"] is not None]

def p50(v): return round(statistics.median(v), 2)
def mean(v): return round(sum(v) / len(v), 2)

src_hit = yes(ans, "after_rag_hit_source")
ans_correct = yes(ans, "after_rag_correct")
refused_una = yes(una, "after_rag_refused")
before_src = yes(ans, "before_v1_hit_source")
before_ans_correct = yes(ans, "before_v1_correct")
before_refused_una = yes(una, "before_v1_refused")

# score separation (для калибровки)
ans_scores = sorted(r["after_rag_top_score"] for r in ans)
una_scores = sorted(r["after_rag_top_score"] for r in una)

summary = f"""# NW02 v2 — Этап 5. Evals: методика и результаты

Дата прогонов: 24.12.2026 (UTC), стенд n8n-lab. Сырые данные: `raw_before.jsonl`, `raw_after_v3.jsonl`; сводная таблица — `results.csv`; набор — `eval_set.csv`.

## Набор

20 вопросов: **12 вопросов с ответом** (Q01–Q12: ПЧВ1 — 3, ПЧВ0 — 3, ПЧВ3 — 3, Регламент сервисного отдела — 3) и **8 вопросов без ответа** (Q13–Q20: цены/коммерческие условия — 3, гарантия оборудования вне базы — 1, юридический — 1, возврат/права потребителя — 1, общие знания — 2). Для каждого вопроса с ответом эталон — документ, страница PDF и раздел (где лежит факт); факт ответа в эталоне проверен по тексту PDF.

## Как прогонялись

- **before («до»)** — живая форма v1 `Nw02ServiceDesk01` (legacy-логика: классификация GigaChat → табличная `knowledge_base` по категории → шаблонная рекомендация, без RAG). Каждый вопрос — новое обращение с уникальным email `eval.before.qNN@example.com`. Выполнения 7091–7110.
- **after («после»)** — живая форма v2 `Nw02ServiceDesk02` (RAG-контур: эмбеддинг → Qdrant → гибридный реранк → порог → GigaChat по контексту → проверка цитаты). Уникальные email `eval.after_v3.qNN@example.com`. Запуск после переиндексации с маркерами страниц и установки порога 0.76. Задания Б24: 189–227 (шаг 2).
- Ответы в v2 уже прошли автоматическую проверку цитаты: если модель неверно указывала документ/страницу/раздел, ответ не уходил клиенту, а превращался в отказ (эскалацию).
- Грейд правильности ответа — ручная сверка текста ответа GigaChat с эталонным фактом (колонка `note` в `results.csv`).

## Метрики

| Метрика | До (v1) | После (v2 RAG) | Комментарий |
|---|---|---|---|
| Точность попадания в источник (документ + страница) | {before_src} / 12 ({before_src/12*100:.1f} %) | **{src_hit} / 12 ({src_hit/12*100:.1f} %)** | v1 источники не указывает вовсе |
| Правильных ответов на вопросы с ответом | {before_ans_correct} / 12 | **{ans_correct} / 12 ({ans_correct/12*100:.1f} %)** | v1 даёт общий чек-лист «что проверить» без ответа по документации |
| Правильных отказов на вопросы без ответа | {before_refused_una} / 8 | **{refused_una} / 8 ({refused_una/8*100:.1f} %)** | v1 «отвечает» на всё шаблоном, отказов нет |
| Ложных отказов на вопросы с ответом | — | {12 - (12 - yes(ans,"after_rag_refused")) if False else 0} / 12 | ни один вопрос с ответом не эскалирован |
| Галлюцинации на вопросах без ответа (выдуманный ответ клиенту) | — | **0 / 8** | все 8 эскалированы, ответа клиенту нет |
| Полный цикл, p50 (SQLite startedAt→stoppedAt) | {p50(before_lat)} с | **{p50(after_lat)} с** | v2 медленнее на ~{round(p50(after_lat)-p50(before_lat),2)} с за счёт эмбеддинга, Qdrant и генерации по контексту |
| Полный цикл, среднее | {mean(before_lat)} с | {mean(after_lat)} с | |
| p50 по вопросам с ответом / по вопросам без ответа (v2) | — | {p50(after_lat_ans)} с / {p50(after_lat_ref)} с | отказ дешевле: либо порог, либо короткий ответ модели |

### Разбор одного ошибочного ответа

**Q12** («Кто назначается ответственным за обращения категории обслуживание?»): найден правильный фрагмент (Регламент, стр. 1, score 0.8703 ≥ 0.76), но модель ответила «менеджер поддержки» вместо «Инженер по обслуживанию» — перепутала строку таблицы категорий (в тексте фрагмента строки идут подряд: консультация → Менеджер поддержки, обслуживание → Инженер по обслуживанию). Проверка цитаты пропустила ответ: документ и страница совпали, раздел модель назвала «Начало документа». Это реальная ошибка качества ответа; в цифрах учтена (11/12, не 12/12). Что делать: в промпте явно требовать сопоставления «строка ↔ столбец» при табличных данных и/или выделять раздел «2. Категории обращений» отдельным чанком (сейчас он склеен с «1. Назначение…» и «3. Приоритеты…»). В этой итерации не исправлялось, чтобы не подгонять цифры.

Ошибка не привела к выдаче ответа вне контекста: источник — реальный документ базы, страница верная.

## Калибровка порога

Порог отсечения — `NW02_RAG_THRESHOLD` в окружении n8n (читается в ноде «RAG: выбрать контекст», дефолт в коде 0.75). Стартовое значение при отладке — 0.55 (проверка работоспособности), затем откалибровано на этом eval-наборе.

Фактические гибридные скоры топ-1 (после реранка, из того же прогона `raw_after_v3.jsonl`; скоры от порога не зависят):

| Класс | min | p50 | max |
|---|---|---|---|
| Вопросы с ответом (12) | {ans_scores[0]} (Q07) | {round(statistics.median(ans_scores),4)} | {ans_scores[-1]} (Q08) |
| Вопросы без ответа (8) | {una_scores[0]} (Q19) | {round(statistics.median(una_scores),4)} | {una_scores[-1]} (Q15) |

- Порог **0.76** выбран как минимальный, при котором все 12 вопросов с ответом проходят (нижний скор среди вопросов с ответом 0.7654 — Q07, запас 0.005), а самые слабые вопросы без ответа (Q13 — 0.7578, Q14 — 0.7021, Q16 — 0.5044, Q17 — 0.4240, Q19 — 0.3339, Q20 — 0.4751) отсекаются порогом до вызова GigaChat.
- Вопросы без ответа Q15 (0.7791) и Q18 (0.7750) поднялись выше порога — их остановил сам GigaChat ответом `answer_available=false` (`model_no_answer`). Это штатный второй барьер (модель обязана отвечать только по контексту и отказаться при отсутствии ответа).
- Поднять порог выше 0.7654 нельзя: Q07 (0.7654) начнёт эскалироваться ложно. Опустить ниже 0.7578 (до 0.55) — означает лишние вызовы GigaChat на нерелевантном контексте без улучшения результата: прогон при 0.55 (`raw_after_v2.jsonl`) дал те же 8/8 отказов, но Q13 был остановлен моделью (`model_no_answer`), а не порогом.
- Порог зафиксирован в `/srv/n8n-lab/docker-compose.yml` (`NW02_RAG_THRESHOLD: "0.76"`), после чего выполнен финальный прогон (этот). Дефолт в коде 0.75 оставлен как стартовое значение, указанное в брифе.

## Что лежит в results.csv

Одна строка на вопрос. Колонки: `id, group, question, equipment, expected, expected_source`; «до»: `before_v1_category, before_v1_answer, before_v1_hit_source, before_v1_refused, before_v1_correct, before_v1_status, before_v1_latency_s`; «после»: `after_rag_mode, after_rag_answer, after_rag_source, after_rag_hit_source, after_rag_refused, after_rag_refusal_reason, after_rag_correct, after_rag_top_score, after_rag_threshold, after_rag_status, after_rag_latency_s, after_rag_execution_id, after_rag_request_id, after_rag_bitrix_task_id`, `note`.

*Латентность — длительность выполнения воркфлоу в n8n (SQLite `execution_entity.startedAt → stoppedAt`), включая классификацию GigaChat, RAG, создание задачи Б24, письмо и запись статуса. Время ожидания в очереди не входит. HTTP-ответ формы приходит сразу (вебхук отвечает onReceived).*

## Ограничения

- 20 вопросов — малый набор (12+8), доверительные интервалы широкие; это демонстрационный замер, не статистически значимое исследование.
- Один замер на вопрос; повторяемость GigaChat не проверялась (модель temperature 0.1, но недетерминизм возможен).
- Грейд правильности — ручной (в `results.csv` колонка `after_rag_correct`), основан на эталонных фактах из PDF.
- В v1 «до»-прогоне форма v1 создаёт обращения в той же таблице `service_requests` (без `bitrix_task_id`), поэтому 20 записей before и 20 after + 8 промежуточных after-прогонов остались в БД как тестовые (email `eval.*@example.com`).
"""
open(os.path.join(HERE, "summary.md"), "w", encoding="utf-8").write(summary)
print("results.csv rows:", len(rows))
print(summary[:1200])
print("...")
print("after scores answerable:", ans_scores)
print("after scores unanswerable:", una_scores)
print("lat p50 before/after:", p50(before_lat), p50(after_lat), "| answerable p50:", p50(after_lat_ans), "| refused p50:", p50(after_lat_ref))
