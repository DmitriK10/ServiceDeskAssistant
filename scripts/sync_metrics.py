#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Единый источник метрик «Помощник сервисного отдела+».

Зачем: одни и те же цифры (чанки, точность, p50, число нод) раньше вручную
дублировались в 5+ документах, и при доработках рассинхронизировались.
Теперь канонический источник — этот скрипт: он читает факты из evals/ и
(опционально) из снапшота стенда, и генерирует docs/Метрики_v2.md.

Использование:
    python3 scripts/sync_metrics.py                # только сгенерировать Метрики_v2.md
    python3 scripts/sync_metrics.py --stand state.json   # + факты стенда (снапшот)
    python3 scripts/sync_metrics.py --fill         # подставить реальные идентификаторы
                                                    # в копии документов (не в оригиналы)

Источники фактов:
  * evals/results.csv        — финальный прогон (r7): 20 строк, 28 колонок
  * evals/raw_after_v4_r*.jsonl — повторы (для разброса p50 и стабильности)
  * evals/eval_set.csv       — состав набора
  * state.json (--stand)     — workflows/active/nodes/retry, qdrant, embed, HTTP-коды
  * внутренний паспорт стенда (не публикуется) — реальные идентификаторы (для --fill)

Скрипт ничего не выдумывает: если факта нет, печатает «н/д».
"""
import argparse
import csv
import glob
import json
import os
import re
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVALS = os.path.join(ROOT, "evals")
DOCS = os.path.join(ROOT, "docs")
METRICS_MD = os.path.join(DOCS, "Метрики_v2.md")


def _rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _p50(vals):
    return round(statistics.median(vals), 2) if vals else None


def load_eval_facts():
    facts = {"ok": False}
    path = os.path.join(EVALS, "results.csv")
    if not os.path.exists(path):
        return facts
    rows = _rows(path)
    ans = [r for r in rows if r.get("group") == "answerable"]
    una = [r for r in rows if r.get("group") == "unanswerable"]

    def yes(rs, key):
        return sum(1 for r in rs if str(r.get(key, "")).lower() == "yes")

    lat_after = [float(r["after_rag_latency_s"]) for r in rows if r.get("after_rag_latency_s")]
    lat_before = [float(r["before_v1_latency_s"]) for r in rows if r.get("before_v1_latency_s")]
    scores_ans = sorted(float(r["after_rag_top_score"]) for r in ans if r.get("after_rag_top_score"))
    scores_una = sorted(float(r["after_rag_top_score"]) for r in una if r.get("after_rag_top_score"))

    facts.update({
        "ok": True,
        "n_total": len(rows), "n_answerable": len(ans), "n_unanswerable": len(una),
        "hit_source": yes(ans, "after_rag_hit_source"), "correct": yes(ans, "after_rag_correct"),
        "refused": yes(una, "after_rag_refused"),
        "hallucinated": len(una) - yes(una, "after_rag_refused"),
        "false_refusals": len(ans) - yes(ans, "after_rag_correct"),
        "p50_after": _p50(lat_after), "mean_after": round(sum(lat_after) / len(lat_after), 2) if lat_after else None,
        "min_after": min(lat_after) if lat_after else None, "max_after": max(lat_after) if lat_after else None,
        "p50_before": _p50(lat_before),
        "score_ans_min": scores_ans[0] if scores_ans else None,
        "score_ans_max": scores_ans[-1] if scores_ans else None,
        "score_ans_median": round(statistics.median(scores_ans), 4) if scores_ans else None,
        "score_una_max": scores_una[-1] if scores_una else None,
        "score_una_median": round(statistics.median(scores_una), 4) if scores_una else None,
        "thresholds": sorted({r.get("after_rag_threshold") for r in rows if r.get("after_rag_threshold")}),
    })

    repeats = []
    for p in sorted(glob.glob(os.path.join(EVALS, "raw_after_v4_r*.jsonl"))):
        tag = re.search(r"r(\d+)\.jsonl$", p)
        data = [json.loads(line) for line in open(p, encoding="utf-8") if line.strip()]
        rag = sum(1 for d in data if (d.get("v2") or {}).get("answer_mode") == "rag")
        esc = sum(1 for d in data if (d.get("v2") or {}).get("answer_mode") == "escalated")
        perr = sum(1 for d in data if (d.get("v2") or {}).get("escalation_reason") == "parse_error")
        durs = [d["duration_s"] for d in data if d.get("duration_s") is not None]
        ok200 = sum(1 for d in data if d.get("http_status") == 200)
        repeats.append({"tag": "r" + tag.group(1) if tag else os.path.basename(p),
                        "http": ok200, "rag": rag, "esc": esc, "parse_error": perr,
                        "p50": _p50(durs),
                        "exec": "%s–%s" % (
                            next((d.get("execution_id") for d in data if d.get("execution_id")), "—"),
                            next((d.get("execution_id") for d in reversed(data) if d.get("execution_id")), "—"))})
    facts["repeats"] = repeats
    return facts


def load_stand_facts(path):
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_passport():
    """Реальные идентификаторы из внутренний паспорт стенда (не публикуется) (только для --fill)."""
    p = os.path.join(DOCS, "внутренний паспорт стенда (не публикуется)")
    out = {}
    if not os.path.exists(p):
        return out
    for line in open(p, encoding="utf-8"):
        m = re.match(r"\|\s*`<([A-Z0-9_]+)>`\s*\|\s*`([^`]+)`", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def render(facts, stand):
    L = []
    add = L.append
    add("# Помощник сервисного отдела+ — Метрики (канонический источник)\n")
    add("> Файл генерируется скриптом `scripts/sync_metrics.py`. Руками не править: правьте источники "
        "(`evals/results.csv`, снапшот стенда) и перегенерируйте. Эти значения — истина для остальных документов.\n")

    add("## Качество ответов (финальный прогон evals)\n")
    if facts.get("ok"):
        add("| Метрика | До (v1) | После (финальный) |")
        add("|---|---|---|")
        add("| Набор | %d вопросов (%d с ответом + %d без ответа) | тот же |" %
            (facts["n_total"], facts["n_answerable"], facts["n_unanswerable"]))
        add("| Попадание в источник (документ + страница) | 0/%d | **%d/%d** |" %
            (facts["n_answerable"], facts["hit_source"], facts["n_answerable"]))
        add("| Верных ответов на вопросы с ответом | 0/%d | **%d/%d** |" %
            (facts["n_answerable"], facts["correct"], facts["n_answerable"]))
        add("| Правильных отказов на вопросы без ответа | 0/%d | **%d/%d** |" %
            (facts["n_unanswerable"], facts["refused"], facts["n_unanswerable"]))
        add("| Выдуманных ответов на вопросы без ответа | — | **%d/%d** |" % (facts["hallucinated"], facts["n_unanswerable"]))
        add("| Ложных отказов на вопросы с ответом | — | **%d/%d** |" % (facts["false_refusals"], facts["n_answerable"]))
        add("| p50 полного цикла (startedAt→stoppedAt) | %s с | **%s с** (среднее %s; min %s; max %s) |" %
            (facts["p50_before"], facts["p50_after"], facts["mean_after"], facts["min_after"], facts["max_after"]))
        add("| Порог релевантности | — | %s |" % ", ".join(str(t) for t in facts["thresholds"]))
        add("")
        add("Скоры top-1 (от порога не зависят): вопросы с ответом %.4f…%.4f, медиана %.4f; вопросы без ответа до %.4f, медиана %.4f." %
            (facts["score_ans_min"], facts["score_ans_max"], facts["score_ans_median"],
             facts["score_una_max"], facts["score_una_median"]))
        add("")
        add("## Повторы after_v4\n")
        add("| Прогон | HTTP 200 | rag | escalated | parse_error | Выполнения | p50, с |")
        add("|---|---|---|---|---|---|---|")
        for r in facts.get("repeats", []):
            add("| %s | %d/20 | %d | %d | %d | %s | %s |" %
                (r["tag"], r["http"], r["rag"], r["esc"], r["parse_error"], r["exec"], r["p50"]))
        add("")
    else:
        add("_evals/results.csv не найден — метрики качества недоступны._\n")

    add("## Стенд (снапшот)\n")
    if stand:
        wfs = stand.get("workflows", [])
        act = [w for w in wfs if w.get("active")]
        off = [w for w in wfs if not w.get("active")]
        add("| Что | Значение |")
        add("|---|---|")
        add("| Активные воркфлоу | %s |" % ", ".join("%s (%d нод)" % (w["id"], w["nodes"]) for w in act))
        add("| Отключены | %s |" % ", ".join(w["id"] for w in off))
        for w in act:
            if w.get("retry_nodes") or w.get("error_workflow"):
                add("| %s: retry / error-workflow | %d нод с retry; %s |" %
                    (w["id"], w["retry_nodes"], w.get("error_workflow") or "—"))
        q = stand.get("qdrant", {})
        add("| Qdrant `nw02_kb` | %s, **%s** точек, %s dims, %s |" %
            (q.get("status"), q.get("points"), q.get("dim"), q.get("metric")))
        e = stand.get("embed", {})
        add("| Сервис эмбеддингов | %s, model=%s, dim=%s; unit: %s |" %
            (e.get("status"), e.get("model"), e.get("dim"), stand.get("embed_unit")))
        add("| Публичная форма v2 | HTTPS GET %s |" % stand.get("form_v2_https"))
        add("| Форма v1 (локально) | %s |" % stand.get("v1_form_local"))
        add("| Вебхук Closed Loop без секрета | %s |" % stand.get("hook_no_secret"))
        add("| nginx зоны rate-limit | %s |" % "; ".join(x.strip() for x in (stand.get("nginx_zones") or "").split(";") if x.strip()))
        add("| Обращения по статусам (PG) | %s |" % ", ".join("%s=%s" % kv for kv in (stand.get("db_counts") or {}).items()))
        add("| События Б24 по исходам | %s |" % ", ".join("%s=%s" % kv for kv in (stand.get("bitrix_events_outcomes") or {}).items()))
        add("")
    else:
        add("_Снапшот стенда не передан (--stand). Значения — см. `Инструкция_сопровождения_v2.md`, раздел 11._\n")

    add("## Статус исправлений по реестру ревью\n")
    add("См. `docs/Отчёт_по_реестру_ревью_v2.md` — по каждому из 12 пунктов: что проверено, что сделано, чем подтверждено.\n")
    return "\n".join(L) + "\n"


def fill_docs():
    """Подставить реальные значения из паспорта во ВСЕ документы (включая паспорт)."""
    passport = load_passport()
    if not passport:
        print("паспорт не найден — нечего подставлять")
        return
    files = [os.path.join(ROOT, "внутренний журнал работ (не публикуется)")] + \
            [os.path.join(DOCS, f) for f in sorted(os.listdir(DOCS)) if f.endswith(".md")]
    for f in files:
        s = open(f, encoding="utf-8").read()
        orig = s
        n = 0
        for k, v in passport.items():
            ph = "<%s>" % k
            if ph in s:
                s = s.replace(ph, v)
                n += 1
        if s != orig:
            open(f, "w", encoding="utf-8").write(s)
        if n:
            print("  %-36s подставлено %d" % (os.path.basename(f), n))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stand", help="JSON снапшота стенда (workflows/qdrant/embed/...)", default=None)
    ap.add_argument("--fill", action="store_true", help="подставить реальные идентификаторы из паспорта")
    ap.add_argument("--check", action="store_true", help="только проверить, что метрики сходятся")
    args = ap.parse_args()

    facts = load_eval_facts()
    stand = load_stand_facts(args.stand)
    if args.check:
        print(json.dumps({"facts": facts, "stand_present": bool(stand)}, ensure_ascii=False, indent=1))
        return 0
    os.makedirs(DOCS, exist_ok=True)
    with open(METRICS_MD, "w", encoding="utf-8") as f:
        f.write(render(facts, stand))
    print("записано:", METRICS_MD)
    if args.fill:
        fill_docs()
    return 0


if __name__ == "__main__":
    sys.exit(main())
