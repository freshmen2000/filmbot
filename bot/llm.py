"""Клиент локальной LLM (Ollama).

Ollama работает в домашней сети (LXC с RTX 3060), поэтому клиент ходит к ней напрямую —
без xray-прокси и без переменных окружения HTTP(S)_PROXY.
"""
import asyncio
import json
import logging

import httpx

log = logging.getLogger(__name__)


class LLMError(Exception):
    """Модель недоступна или вернула не то, что просили."""


class LLM:
    def __init__(self, url: str, model: str, timeout: float = 45, parallel: int = 2):
        self.model = model
        self.client = httpx.AsyncClient(base_url=url, timeout=timeout, trust_env=False)
        # Видеокарта одна: не держим в очереди Ollama больше пары запросов от бота.
        self._sem = asyncio.Semaphore(parallel)

    async def close(self) -> None:
        await self.client.aclose()

    async def chat_json(self, messages: list[dict], schema: dict) -> dict:
        """Ответ модели строго по JSON-схеме (structured outputs Ollama)."""
        payload = {
            "model": self.model,
            "messages": messages,
            "format": schema,
            "stream": False,
            "think": False,  # qwen3: без «размышлений» — быстрее и не нужно для разбора запроса
            "keep_alive": "24h",  # держим модель в видеопамяти: загрузка с диска — это 5–30 секунд
            "options": {"temperature": 0, "num_ctx": 4096},
        }
        async with self._sem:
            try:
                resp = await self.client.post("/api/chat", json=payload)
                resp.raise_for_status()
                body = resp.json()
                data = json.loads(body["message"]["content"])
            except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
                log.warning("LLM: %s", exc)
                raise LLMError(str(exc)) from exc
        ms = 1_000_000  # Ollama отдаёт длительности в наносекундах
        log.info("LLM %s: всего %d мс (загрузка %d, промпт %s ток. за %d мс, ответ %s ток. за %d мс)",
                 self.model, body.get("total_duration", 0) // ms, body.get("load_duration", 0) // ms,
                 body.get("prompt_eval_count", "?"), body.get("prompt_eval_duration", 0) // ms,
                 body.get("eval_count", "?"), body.get("eval_duration", 0) // ms)
        if not isinstance(data, dict):
            raise LLMError("ответ не объект JSON")
        return data
