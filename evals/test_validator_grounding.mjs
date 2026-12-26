// Офлайн-юнит-тест валидатора RAG: смысловая сверка (числа/коды/роли и связка роль↔категория).
// Берёт реальный код ноды «RAG: проверка ответа» из workflow JSON и подставляет мок-данные.
// Запуск: node test_validator_grounding.mjs
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const wf = JSON.parse(fs.readFileSync(path.join(here, '..', 'workflows', '01-service-desk-v2.json'), 'utf-8'));
const code = wf.nodes.find(n => n.name === 'RAG: проверка ответа').parameters.jsCode;

function runValidate({ answerText, hits, issue = 'Кто назначается ответственным за обращения категории обслуживание?', equipment = 'Регламент сервисного отдела' }) {
  const srcPage = Number(hits[0].page) || 1;
  const srcSec = hits[0].section || '';
  const content = JSON.stringify({ answer_available: true, answer: answerText, source: 'Регламент сервисного отдела. Редакция 2.0, стр. ' + srcPage + ', раздел ' + srcSec });
  const sel = { found: true, threshold: 0.76, best_score: hits[0].score, hits };
  const c = { request_id: 'TEST-1', client_name: 'Тест', email: 't@example.com', equipment, issue_text: issue, category: 'консультация', priority: 'средний', summary: 'тест' };
  const inputJson = { choices: [{ message: { content } }] };
  const $input = { first: () => ({ json: inputJson }) };
  const $ = (name) => { if (name === 'RAG: выбрать контекст') return { first: () => ({ json: sel }) }; if (name === 'Разбор ответа ИИ') return { first: () => ({ json: c }) }; throw new Error('unexpected node ref: ' + name); };
  const fn = new Function('$input', '$', '$env', code);
  const out = fn($input, $, {});
  // Code-нода возвращает либо массив [{json}], либо один объект {json} (ветка escalate)
  return Array.isArray(out) ? out[0].json : out.json;
}

const roleChunkText = '[стр. 4]\nРоль Зона ответственности Менеджер поддержки обращения категории «консультация», первичная связь с клиентом Сервисный инженер обращения категории «ремонт», эскалированные обращения, контрольный звонок при негативной оценке Специалист по гарантии обращения категории «гарантия», экспертиза дефекта Инженер по обслуживанию обращения категории «обслуживание», регламентные работы Руководитель сервисного отдела просроченные обращения, контроль качества и разбор инцидентов';
const hitsRole = [{ doc_id: 'svc-reglament-v2', source_title: 'Регламент сервисного отдела. Редакция 2.0 (внутренний документ)', page: '4', page_end: '4', section: '9. Ответственность и роли', text: roleChunkText, score: 0.87, dense_score: 0.62 }];

const cases = [
  { name: 'верный ответ (Инженер по обслуживанию)', answer: 'Ответственным за обращения категории «обслуживание» является Инженер по обслуживанию.', hits: hitsRole, expect: 'rag' },
  { name: 'перепутанная роль (менеджер поддержки) — старый Q12', answer: 'Ответственным за обращения категории «обслуживание» является менеджер поддержки.', hits: hitsRole, expect: 'escalated' },
  { name: 'выдуманное число', answer: 'Срок первого ответа для высокого приоритета — 40 рабочих часов.', hits: [{ doc_id: 'svc-reglament-v2', source_title: 'Регламент сервисного отдела. Редакция 2.0 (внутренний документ)', page: '1', page_end: '1', section: '3. Приоритеты и сроки первого ответа (SLA)', text: '[стр. 1] высокий 4 рабочих часа средний 8 рабочих часов низкий 1 рабочий день', score: 0.85, dense_score: 0.62 }], expect: 'escalated' },
  { name: 'верный ответ с числом 4', answer: 'Срок первого ответа для высокого приоритета — 4 рабочих часа.', hits: [{ doc_id: 'svc-reglament-v2', source_title: 'Регламент сервисного отдела. Редакция 2.0 (внутренний документ)', page: '1', page_end: '1', section: '3. Приоритеты и сроки первого ответа (SLA)', text: '[стр. 1] высокий 4 рабочих часа средний 8 рабочих часов низкий 1 рабочий день', score: 0.85, dense_score: 0.62 }], expect: 'rag' },
];

let fail = 0;
for (const t of cases) {
  const r = runValidate({ answerText: t.answer, hits: t.hits, issue: t.hits[0].section.includes('SLA') ? 'Какой срок первого ответа для обращений высокого приоритета?' : undefined, equipment: 'Регламент сервисного отдела' });
  const got = r.escalate ? 'escalated' : 'rag';
  const ok = got === t.expect;
  if (!ok) fail++;
  console.log((ok ? 'PASS' : 'FAIL') + ' | ' + t.name + ' → ' + got + (r.escalation_reason ? ' (' + r.escalation_reason + ')' : '') + (r.grounding_missing ? ' missing=' + JSON.stringify(r.grounding_missing) : ''));
}
console.log(fail ? 'FAILURES: ' + fail : 'ALL OK');
process.exit(fail ? 1 : 0);
