# -*- coding: utf-8 -*-
"""NW02 v2 — локальный сервис эмбеддингов (замена ProxyAPI, баланс которого исчерпан).

OpenAI-совместимый endpoint POST /v1/embeddings на базе fastembed (ONNX,
sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2, 384 dims, RU/EN).
Слушает только docker-bridge адрес 172.18.0.1 (сеть n8n-lab), не публичен.

Запрос:  {"model": "...", "input": "текст" | ["текст", ...]}
Ответ:   {"object":"list","data":[{"object":"embedding","index":i,"embedding":[...]}],
          "model": "...", "dim": 384, "usage": {"prompt_tokens": n, "total_tokens": n}}
"""
import json
import os
import sys
import time
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL_NAME = os.environ.get("NW02_EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
CACHE_DIR = os.environ.get("NW02_EMBED_CACHE", "/root/nw02_v2/rag/models")
HOST = os.environ.get("NW02_EMBED_HOST", "172.18.0.1")
PORT = int(os.environ.get("NW02_EMBED_PORT", "8770"))

_embedder = None
_lock = threading.Lock()
STARTED_AT = time.time()


def get_embedder():
    global _embedder
    if _embedder is None:
        from fastembed import TextEmbedding
        _embedder = TextEmbedding(model_name=MODEL_NAME, cache_dir=CACHE_DIR)
    return _embedder


def log(msg):
    sys.stderr.write("%s %s\n" % (time.strftime("%H:%M:%S"), msg))
    sys.stderr.flush()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/health", "/v1/health"):
            self._send(200, {"status": "ok", "model": MODEL_NAME, "dim": 384, "uptime_s": round(time.time() - STARTED_AT, 1),
                             "engine": "fastembed/onnxruntime", "loaded": _embedder is not None})
        elif self.path == "/v1/models":
            self._send(200, {"object": "list", "data": [{"id": MODEL_NAME, "object": "model", "owned_by": "local-stand"}]})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path.rstrip("/") not in ("/v1/embeddings", "/embeddings"):
            self._send(404, {"error": "not found"})
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception as e:
            self._send(400, {"error": {"message": "bad json: %s" % e}})
            return
        inp = payload.get("input")
        if isinstance(inp, str):
            inputs = [inp]
        elif isinstance(inp, list) and all(isinstance(x, str) for x in inp):
            inputs = inp
        else:
            self._send(400, {"error": {"message": "input must be string or list of strings"}})
            return
        if not inputs:
            self._send(400, {"error": {"message": "empty input"}})
            return
        t0 = time.time()
        try:
            with _lock:
                vectors = [v.tolist() for v in get_embedder().embed(inputs)]
        except Exception as e:
            log("embed error: %r" % (e,))
            self._send(500, {"error": {"message": "embedding failed: %s" % e}})
            return
        tokens = int(sum(len(x) for x in inputs) / 3.5)
        self._send(200, {
            "object": "list",
            "data": [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vectors)],
            "model": MODEL_NAME,
            "dim": len(vectors[0]),
            "usage": {"prompt_tokens": tokens, "total_tokens": tokens},
            "latency_ms": round((time.time() - t0) * 1000, 1),
            "provider": "local:fastembed-onnx",
        })
        log("embedded %d texts in %.0f ms" % (len(inputs), (time.time() - t0) * 1000))


if __name__ == "__main__":
    log("loading model %s ..." % MODEL_NAME)
    get_embedder()
    log("model ready; listening on %s:%d" % (HOST, PORT))
    class Server(ThreadingHTTPServer):
        request_queue_size = 256      # n8n шлёт до ~50 параллельных запросов на батчи
        daemon_threads = True
        allow_reuse_address = True
    Server((HOST, PORT), Handler).serve_forever()
