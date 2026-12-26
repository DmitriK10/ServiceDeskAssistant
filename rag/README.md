# RAG: база знаний и локальные эмбеддинги

- `embed_service.py` — небольшой HTTP-сервис (FastAPI/uvicorn) с OpenAI-совместимым
  `POST /v1/embeddings` и `GET /health`. Считает эмбеддинги локально через
  `fastembed` + ONNX Runtime, без внешних API.
- `requirements.txt` — закреплённые версии (`fastembed==0.10.0`, `onnxruntime==1.32.0`
  и др.).
- `pdf/reglament_servisnogo_otdela_v2.pdf`, `src/reglament_servisnogo_otdela_v2.docx`,
  `reglament_servisnogo_otdela_v2.pages.json` — собственный регламент сервисного
  отдела, использованный как четвёртый документ базы знаний (10 чанков).

Руководства производителя ОВЕН (ПЧВ0, ПЧВ1, ПЧВ3) в репозиторий не перепубликованы.
Скачайте их с [owen.ru](https://owen.ru) по ссылкам из раздела «База знаний» в
[`docs/README_v2.md`](../docs/README_v2.md) и положите PDF в `rag/pdf/` перед
запуском воркфлоу индексации `workflows/03-rag-indexing.json`.

Запуск сервиса на стенде — systemd-юнит `docs/infra/nw02-embed.service`
(порт `172.18.0.1:8770`, доступен только docker-сети n8n).
