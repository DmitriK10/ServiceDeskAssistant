#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""NW02 v2 — прогон eval-набора (этап 5) через живые формы v1 и v2 на стенде.

Запуск на сервере:  python3 run_evals.py before|after
Пишет: evals/raw_<mode>.jsonl (по строке на вопрос) и печатает сводку.

before — живая v1-форма Nw02ServiceDesk01 (табличная knowledge_base, без RAG);
after  — живая v2-форма Nw02ServiceDesk02 (RAG-контур, Qdrant).
"""
import csv
import json
import os
import sqlite3
import subprocess
import sys
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
WF = "/var/lib/docker/volumes/n8n-lab-n8n-data/_data/database.sqlite"
FORM_V1 = "http://127.0.0.1:5678/form/e214a8ac-437d-5ac8-9a27-b981bf799a1d"
FORM_V2 = "http://127.0.0.1:5678/form/b7d3f0a1-5c2e-4d8a-9f43-2e6c1a8b7c02"
MODE = sys.argv[1] if len(sys.argv) > 1 else "after"
LIMIT = int(sys.argv[2]) if len(sys.argv) > 2 else 999
TAG = sys.argv[3] if len(sys.argv) > 3 else MODE
WORKFLOW = "Nw02ServiceDesk01" if MODE == "before" else "Nw02ServiceDesk02"
FORM = FORM_V1 if MODE == "before" else FORM_V2
OUT = os.path.join(HERE, "raw_%s.jsonl" % TAG)


def db():
    con = sqlite3.connect(WF, timeout=30)
    return con


def psql(sql):
    r = subprocess.run(["docker", "exec", "npr03-pg", "psql", "-U", "npr03", "-d", "npr03", "-t", "-A", "-c", sql],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[:300])
    return r.stdout


def max_exec():
    con = db()
    try:
        row = con.execute("select coalesce(max(id),0) from execution_entity where workflowId=?", (WORKFLOW,)).fetchone()
        return int(row[0])
    finally:
        con.close()


def wait_exec(after_id, timeout=240):
    """Ждём новое выполнение workflow с id > after_id; возвращаем (id, status, startedAt, stoppedAt)."""
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        con = db()
        try:
            row = con.execute(
                "select id, status, startedAt, stoppedAt from execution_entity where workflowId=? and id>? order by id desc limit 1",
                (WORKFLOW, after_id)).fetchone()
        finally:
            con.close()
        if row:
            eid, st, sa, so = row
            last = row
            if st not in ("running", "waiting", "new"):
                return row
        time.sleep(0.7)
    return last


def resolve(v, arr, d=0):
    if d > 80:
        return v
    if isinstance(v, str) and v.isdigit() and int(v) < len(arr):
        return resolve(arr[int(v)], arr, d + 1)
    if isinstance(v, dict):
        return {k: resolve(x, arr, d + 1) for k, x in v.items()}
    if isinstance(v, list):
        return [resolve(x, arr, d + 1) for x in v]
    return v


def load_run_data(exec_id):
    con = db()
    try:
        row = con.execute("select data from execution_data where executionId=?", (exec_id,)).fetchone()
    finally:
        con.close()
    if not row:
        return {}
    arr = json.loads(row[0])
    root = resolve(arr[0], arr) if arr else {}
    rd = (root.get("resultData") or {}).get("runData") or {}
    out = {}
    for name, runs in rd.items():
        if not runs:
            continue
        r = runs[-1] if len(runs) > 1 else runs[0]
        if r.get("error"):
            # в ветвях с onError=continueRegularOutput ошибка приходит в item как {error: ...}; это не падение сценария
            out[name] = {"__error__": str(r["error"].get("message"))[:300]}
            continue
        branches = (r.get("data") or {}).get("main") or []
        items = []
        for b in branches:
            for it in (b or []):
                items.append(it.get("json") or {})
        out[name] = items
    return out


def first(rd, name):
    v = rd.get(name)
    if isinstance(v, dict):
        return v
    if isinstance(v, list) and v:
        return v[0]
    return {}


def mail_for(email):
    try:
        lst = requests.get("http://127.0.0.1:8025/api/v1/messages?limit=300", timeout=10).json()
    except Exception as e:
        return {"error": str(e)}
    res = []
    for m in lst.get("messages", []):
        if email in [x.get("Address") for x in m.get("To", [])]:
            try:
                full = requests.get("http://127.0.0.1:8025/api/v1/message/" + m["ID"], timeout=10).json()
                res.append({"subject": m.get("Subject"), "date": m.get("Date"), "text": full.get("Text") or ""})
            except Exception as e:
                res.append({"subject": m.get("Subject"), "error": str(e)})
    return res


def run_one(q):
    qid = q["id"]
    email = "eval.%s.%s@example.com" % (TAG, qid.lower())
    name = "Eval %s %s" % (TAG, qid)
    fields = {"field-0": name, "field-1": email, "field-2": q["equipment"], "field-3": q["question"]}
    before = max_exec()
    t0 = time.time()
    try:
        r = requests.post(FORM, files={k: (None, v) for k, v in fields.items()}, timeout=120)
        http_status = r.status_code
        wall = round(time.time() - t0, 2)
    except Exception as e:
        http_status = "ERR:" + str(e)[:120]
        wall = round(time.time() - t0, 2)
    if MODE == "before":
        time.sleep(0.4)
    ex = wait_exec(before, timeout=240)
    if not ex:
        return {"id": qid, "email": email, "http_status": http_status, "wall_s": wall, "error": "no execution"}
    eid, status, sa, so = ex
    # SQLite datetime strings in UTC
    dur = None
    if sa and so:
        from datetime import datetime
        fmt = "%Y-%m-%d %H:%M:%S.%f"
        try:
            dur = round((datetime.strptime(so[:26], fmt) - datetime.strptime(sa[:26], fmt)).total_seconds(), 2)
        except Exception:
            dur = None
    rd = load_run_data(eid)
    row = {}
    try:
        out = psql("select request_id, category, priority, status, coalesce(bitrix_task_id::text,'') from service_requests where email='%s' order by created_at desc limit 1;" % email).strip()
        if out:
            parts = out.split("|")
            row = {"request_id": parts[0], "category": parts[1] if len(parts) > 1 else "", "priority": parts[2] if len(parts) > 2 else "",
                   "db_status": parts[3] if len(parts) > 3 else "", "bitrix_task_id": parts[4] if len(parts) > 4 else ""}
        rec = psql("select recommendation from service_requests where email='%s' order by created_at desc limit 1;" % email).strip()
        row["recommendation"] = rec
    except Exception as e:
        row = {"error": str(e)[:200]}
    res = {"id": qid, "mode": MODE, "email": email, "http_status": http_status, "wall_s": wall,
           "execution_id": eid, "exec_status": status, "started": sa, "stopped": so, "duration_s": dur,
           "row": row, "mail": mail_for(email)}
    if MODE == "before":
        rec = first(rd, "Рекомендация и ответственный")
        kb = first(rd, "Найти инструкцию")
        res["v1"] = {"category": rec.get("category"), "priority": rec.get("priority"), "recommendation": rec.get("recommendation"),
                     "kb_category": kb.get("category"), "kb_instruction": kb.get("instruction_text")}
    else:
        val = first(rd, "RAG: проверка ответа")
        sel = first(rd, "RAG: выбрать контекст")
        esc = first(rd, "RAG: эскалация инженеру")
        recn = first(rd, "RAG: рекомендация")
        fb = first(rd, "Fallback: рекомендация (таблица)")
        prep = first(rd, "Подготовка задачи")
        hits = sel.get("hits") or []
        res["v2"] = {
            "answer_mode": fb.get("answer_mode") if fb else (recn.get("answer_mode") or esc.get("answer_mode") or val.get("answer_mode")),
            "escalate": val.get("escalate") if val else None,
            "escalation_reason": val.get("escalation_reason") if val else None,
            "answer": val.get("answer") if val else None,
            "source_title": val.get("source_title") if val else None,
            "source_page": val.get("source_page") if val else None,
            "source_page_start": val.get("source_page_start") if val else None,
            "source_page_end": val.get("source_page_end") if val else None,
            "source_section": val.get("source_section") if val else None,
            "top_score": sel.get("best_score"),
            "threshold": sel.get("threshold"),
            "found": sel.get("found"),
            "hits": [{"doc_id": h.get("doc_id"), "page": h.get("page"), "page_end": h.get("page_end"),
                      "section": h.get("section"), "score": round(h.get("score") or 0, 4),
                      "dense_score": round(h.get("dense_score") or 0, 4)} for h in hits],
            "final_status": prep.get("final_status"),
            "answer_mode_prep": prep.get("answer_mode"),
        }
    return res


def main():
    with open(os.path.join(HERE, "eval_set.csv"), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    done = set()
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            for line in f:
                try:
                    done.add(json.loads(line)["id"])
                except Exception:
                    pass
    for q in rows[:LIMIT]:
        if q["id"] in done:
            print(q["id"], "skip (done)")
            continue
        res = run_one(q)
        with open(OUT, "a", encoding="utf-8") as f:
            f.write(json.dumps(res, ensure_ascii=False) + "\n")
        if MODE == "before":
            v1 = res.get("v1") or {}
            print("%s %s cat=%s status=%s dur=%s rec=%s" % (q["id"], res.get("exec_status"), v1.get("category"), (res.get("row") or {}).get("db_status"), res.get("duration_s"), (v1.get("recommendation") or "")[:60].replace("\n", " ")))
        else:
            v2 = res.get("v2") or {}
            print("%s %s mode=%s status=%s dur=%s top=%s reason=%s src=%s p.%s" % (q["id"], res.get("exec_status"), v2.get("answer_mode"), (res.get("row") or {}).get("db_status"), res.get("duration_s"), v2.get("top_score"), v2.get("escalation_reason"), v2.get("source_title"), v2.get("source_page")))
        sys.stdout.flush()
        time.sleep(1.2)


if __name__ == "__main__":
    main()
