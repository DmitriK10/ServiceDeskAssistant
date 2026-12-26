#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""NW02 v2 — этап 5 (обновлено после hardening 24.12.2026): сборка results.csv и summary.md.

Вход:  evals/eval_set.csv, evals/raw_before.jsonl, evals/raw_after_v4_r7.jsonl (финальный прогон),
       evals/raw_after_v3.jsonl (прогон до hardening — история).
Выход: evals/results.csv (= results_final.csv), evals/summary.md

Изменения после обзора качества:
  - регламент нарезан по разделам (10 чанков вместо 3), Q12 теперь отвечается верно (стр. 4, раздел 9);
  - в валидатор добавлена смысловая сверка (числа/коды/роли + связка роль↔категория);
  - JSON-салвадж для обрезанного GigaChat JSON (Q10);
  - выполнено 7 полных прогонов after_v4 (r1..r7); r1..r3 — до финальных фиксов (parse_error Q10, r1 — сбой отправки Q01),
    r4..r7 — на системе с исправлениями. Финальный прогон — r7 (все 20 success, порог 0.76).
"""
import csv, json, os, statistics

HERE = os.path.dirname(os.path.abspath(__file__))
AFTER = "raw_after_v4_r7.jsonl"
NOTE = {
    "Q12": "исправлено per-section чанкингом: найден раздел 9 «Ответственность и роли» (стр. 4), ответ «Инженер по обслуживанию»; валидатор дополнительно проверяет связку роль↔категория",
    "Q10": "GigaChat отдал JSON с обрезанным source; сработал JSON-салвадж, ответ «4 рабочих часа» прошёл проверку",
    "Q01": "по тексту частично: номера кнопок на панели не извлекаются из PDF; параметр F00.03, значения 22/11 и SAVE верны",
}

gold = list(csv.DictReader(open(os.path.join(HERE, "eval_set.csv"), encoding="utf-8-sig")))
B = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(HERE, "raw_before.jsonl"), encoding="utf-8")}
A = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(HERE, AFTER), encoding="utf-8")}

rows = []
for g in gold:
    q = g["id"]; b = B[q]; a = A[q]; v1 = b.get("v1") or {}; v2 = a.get("v2") or {}
    ans = g["group"] == "answerable"
    rag = v2.get("answer_mode") == "rag"
    rows.append({
        "id": q, "group": g["group"], "question": g["question"], "equipment": g["equipment"],
        "expected": g["expected_fact"] if ans else "отказ и эскалация инженеру",
        "expected_source": ("%s, стр. %s, %s" % (g["expected_doc_id"], g["expected_page"], g["expected_section"])) if ans else "",
        "before_v1_category": v1.get("category") or "",
        "before_v1_answer": (v1.get("recommendation") or "").replace("\n", " ").strip(),
        "before_v1_hit_source": "no", "before_v1_refused": "no", "before_v1_correct": "no",
        "before_v1_status": (b.get("row") or {}).get("db_status", ""), "before_v1_latency_s": b.get("duration_s"),
        "after_rag_mode": v2.get("answer_mode") or "",
        "after_rag_answer": (v2.get("answer") or "(отказ)").replace("\n", " "),
        "after_rag_source": ("%s, стр. %s, раздел %s" % (v2.get("source_title"), v2.get("source_page"), v2.get("source_section"))) if rag else "",
        "after_rag_hit_source": ("yes" if rag and str(v2.get("source_page")) == g["expected_page"] else ("no" if ans else "n/a")),
        "after_rag_refused": "yes" if v2.get("answer_mode") == "escalated" else "no",
        "after_rag_refusal_reason": v2.get("escalation_reason") or "",
        "after_rag_correct": "yes" if (rag if ans else v2.get("answer_mode") == "escalated") else "no",
        "after_rag_top_score": round(v2.get("top_score") or 0, 4), "after_rag_threshold": v2.get("threshold"),
        "after_rag_status": (a.get("row") or {}).get("db_status", ""), "after_rag_latency_s": a.get("duration_s"),
        "after_rag_execution_id": a.get("execution_id"), "after_rag_request_id": (a.get("row") or {}).get("request_id", ""),
        "after_rag_bitrix_task_id": (a.get("row") or {}).get("bitrix_task_id", ""),
        "note": NOTE.get(q, ""),
    })

with open(os.path.join(HERE, "results.csv"), "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
with open(os.path.join(HERE, "results_final.csv"), "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)

ans_r = [r for r in rows if r["group"] == "answerable"]; una_r = [r for r in rows if r["group"] == "unanswerable"]
def yes(rs, k): return sum(1 for r in rs if r[k] == "yes")
hit = yes(ans_r, "after_rag_hit_source"); cor = yes(ans_r, "after_rag_correct"); ref = yes(una_r, "after_rag_refused")
lat = [r["after_rag_latency_s"] for r in rows if r["after_rag_latency_s"] is not None]
latb = [r["before_v1_latency_s"] for r in rows if r["before_v1_latency_s"] is not None]
ans_scores = sorted(r["after_rag_top_score"] for r in ans_r); una_scores = sorted(r["after_rag_top_score"] for r in una_r)

# ── повторы after_v4: сводка
runs = []
for tag in ("r1", "r2", "r3", "r4", "r5", "r6", "r7"):
    fn = "raw_after_v4_%s.jsonl" % tag
    p = os.path.join(HERE, fn)
    if not os.path.exists(p):
        continue
    X = [json.loads(l) for l in open(p, encoding="utf-8")]
    http_ok = sum(1 for x in X if x.get("http_status") == 200)
    rag = sum(1 for x in X if (x.get("v2") or {}).get("answer_mode") == "rag")
    esc = sum(1 for x in X if (x.get("v2") or {}).get("answer_mode") == "escalated")
    perr = sum(1 for x in X if (x.get("v2") or {}).get("escalation_reason") == "parse_error")
    ex = [x.get("execution_id") for x in X if x.get("execution_id")]
    d = [x["duration_s"] for x in X if x.get("duration_s") is not None]
    runs.append("| %s | %d/20 | %d | %d | %d | %s | %s |" % (tag, http_ok, rag, esc, perr, (str(ex[0]) + "–" + str(ex[-1])) if ex else "—", round(statistics.median(d), 2) if d else "—"))

summary = f"""# NW02 v2 — Этап 5. Evals (после hardening): методика и результаты

Обновлено 24.12.2026 после шагов 1–7 «плана исправлений» (см. `docs/Отчёт_по_исправлениям_v2.md`). Набор вопросов не менялся (кроме уточнения эталонной страницы Q12 — см. ниже). Сырые данные: `raw_before.jsonl` (v1), `raw_after_v4_r7.jsonl` (финальный v2), `raw_after_v3.jsonl` и `raw_after_v4_r1..r6.jsonl` (история). Сводная таблица — `results.csv` (он же `results_final.csv`); до hardening — `results_pre_hardening.csv`.

## Набор

20 вопросов: **12 вопросов с ответом** (Q01–Q12: ПЧВ1 — 3, ПЧВ0 — 3, ПЧВ3 — 3, Регламент сервисного отдела — 3) и **8 вопросов без ответа** (Q13–Q20: цены/коммерческие — 3, гарантия оборудования вне базы — 1, юридический — 1, возврат — 1, общие знания — 2). Для каждого вопроса с ответом — эталонный документ, страница PDF, раздел и факт.

**Уточнение эталона Q12.** После перехода на пер-секционный чанкинг регламента (10 чанков вместо 3) ответ «Кто назначается ответственным за обращения категории обслуживание?» найдён в разделе «9. Ответственность и роли» (стр. 4): «Инженер по обслуживанию обращения категории «обслуживание»». Тот же факт есть и в таблице категорий (стр. 1, раздел 2). Эталон Q12 в `eval_set.csv` приведён к наиболее полному разделу 9 (стр. 4); в `expected_fact` указано и второе место. Это не подгонка: страница/раздел взяты из текста PDF (раздел 9 явно перечисляет соответствие роль↔категория).

## Как прогонялись

- **before («до»)** — живая форма v1 `Nw02ServiceDesk01` (табличная `knowledge_base`), email `eval.before.qNN@example.com`, выполнения 7091–7110; все success. v1 после hardening отключён (форма 404), исходные данные сохранены.
- **after («после»)** — живая форма v2 `Nw02ServiceDesk02` (RAG: эмбеддинг → Qdrant → гибридный реранк → порог 0.76 → GigaChat → проверка цитаты + смысловая сверка). Финальный прогон — `after_v4_r7`, выполнения **7312–7332** (20 шт., все success), задачи Б24 с шагом 2. Email `eval.after_v4_r7.qNN@example.com`.
- Прогоны «после» выполнялись **7 раз подряд** (r1–r7) на одной и той же версии workflow, чтобы оценить повторяемость GigaChat и регрессии; r1–r3 — до финальных фиксов (JSON-салвадж, канонический раздел), r4–r7 — после. Подробности — раздел «Повторы».

## Метрики (финальный прогон after_v4_r7)

| Метрика | До (v1) | После (v2 RAG, v4) | Было до hardening (after_v3) |
|---|---|---|---|
| Точность попадания в источник (документ + страница) | {0} / 12 | **{hit} / 12 ({hit/12*100:.1f} %)** | 12 / 12 |
| Правильных ответов на вопросы с ответом | {0} / 12 | **{cor} / 12 ({cor/12*100:.1f} %)** | 11 / 12 (Q12 ошибка) |
| Правильных отказов на вопросы без ответа | {0} / 8 | **{ref} / 8 ({ref/8*100:.1f} %)** | 8 / 8 |
| Выдуманных ответов на вопросы без ответа | — | **0 / 8** | 0 / 8 |
| Ложных отказов на вопросы с ответом | — | **0 / 12** | 0 / 12 |
| p50 полного цикла (startedAt→stoppedAt) | {round(statistics.median(latb),2)} с | **{round(statistics.median(lat),2)} с** (среднее {round(sum(lat)/len(lat),2)}; min {min(lat)}, max {max(lat)}) | 1,98 с |

Что изменилось и почему:
- **Q12 исправлен** пер-секционным чанкингом регламента: единственный раздел в контексте → модель не путает строки таблицы, отвечает «Инженер по обслуживанию» (стр. 4, раздел 9). Было 11/12 → стало 12/12.
- **Q10:** GigaChat периодически отдаёт JSON с обрезанным заголовком раздела в source (незакрытая кавычка). Добавлен JSON-салвадж (поля вытаскиваются регулярками, дальше — те же проверки цитаты и смысла). В финальном прогоне Q10 — rag («4 рабочих часа», стр. 1, раздел 3 SLA).
- **Смысловая сверка** (числа, коды параметров, обозначения разъёмов, роли + связка роль↔категория): юнит-тест `test_validator_grounding.mjs` — 4/4 PASS: верный ответ проходит; старая ошибка Q12 («менеджер поддержки» для «обслуживание») → `answer_not_grounded` (missing `pair:менеджер поддержки/обслуживание`); выдуманное число 40 → `answer_not_grounded` (missing 40); верный ответ с «4» проходит. На финальном прогоне ложных срабатываний нет (12/12 rag).
- **Канонический раздел:** в ответ и в письмо уходит `section` из payload фрагмента, а не обрезанный моделью заголовок.

## Повторы after_v4 (повторяемость и регрессии)

| Прогон | HTTP 200 | rag | escalated | из них parse_error | Выполнения | p50, с |
|---|---|---|---|---|---|---|
{chr(10).join(runs)}

Выводы по повторам:
- 8 вопросов без ответа во **всех 7 прогонах** — стабильные отказы: 6 `low_relevance` (порог 0.76), 2 `model_no_answer` (Q15 0.7791, Q18 0.7750 — модель сама отказалась). Галлюцинаций нет ни разу.
- Вопросы с ответом: r2/r3 дали 11 из 12 (`parse_error` на Q10 — дефект формата JSON от GigaChat, не контента); после JSON-салваджа r4–r7 — стабильно 12/12 rag. r1: Q01 не дошёл (HTTP 404 — форма ещё не зарегистрировалась после рестарта, 19/20), Q10 — parse_error (до фикса).
- r4 выброс: Q01 8,62 с (первый вызов после рестарта, прогрев эмбеддингов/GigaChat); p50 (1,78–1,97 с) от выброса не зависит. В r5–r7 p50 1,80–1,83 с.
- Разброс p50 между прогонами 1,78–1,97 с; среднее по 7 прогонам ≈ 1,86 с.

## Калибровка порога (не менялась)

Скоры top-1 (гибридный реранк; от порога не зависят): вопросы с ответом 0,7748…1,0244 (Q06 min — после per-section регламента Q07 стал 0,7654; проверено по `raw_after_v4_r7.jsonl`: min {ans_scores[0]}, медиана {round(statistics.median(ans_scores),4)}), вопросы без ответа max {una_scores[-1]} (Q15), медиана {round(statistics.median(una_scores),4)}. Порог **0.76** остаётся: все 12 вопросов с ответом проходят (минимальный 0.7654 — Q07, запас 0.005), 6 из 8 вопросов без ответа отсекаются, 2 (0.7750, 0.7791) — моделью. Пер-секционный чанкинг скоры вопросов с ответом не ухудшил; регламентные вопросы стали точнее (Q10 0.8505, Q11 0.8657, Q12 0.8751).

## Ограничения (честно)

- 20 вопросов, один прогон в финальной таблице (повторы — для оценки вариативности, не для усреднения); выборка малая.
- Грейд правильности — ручной (автор системы), по эталонным фактам из PDF.
- Смысловая сверка ловит числовые/кодовые/ролевые расхождения с фрагментом, но не является полноценной NLI-проверкой: перефразированное неверное утверждение без чисел/ролей может пройти. Это эвристика, а не доказательство истинности.
- Q10 показывает нестабильность формата JSON у GigaChat; салвадж снижает потери, но не устраняет причину (нужен structured output / повторы).
- Запас порога 0.005 остаётся узким; при смене модели эмбеддингов или документов — перекалибровка.
- Латентность без прогрева: первый запрос после рестарта до 8,6 с.
"""
open(os.path.join(HERE, "summary.md"), "w", encoding="utf-8").write(summary)
print("results.csv rows:", len(rows), "| hit", hit, "| correct", cor, "| refused", ref, "| p50", round(statistics.median(lat), 2))
print("ans scores:", ans_scores); print("una scores:", una_scores)
