"""Talk to a model through the OpenAI-style chat API, and keep every reply.

A reply is stored under a hash of the whole request. Tests and the live site replay stored replies, so they run without a
model and always give the same result. Any change to a prompt, a case or the model makes a new hash and needs the real model.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path

import httpx


class MissingReply(Exception):
    """There is no stored reply for this request and no model to ask."""


class Chat:
    def __init__(self, model: str, store: str | Path | None = None, url: str | None = None, api_key: str | None = None):
        self.model, self.url, self.key = model, url, api_key
        self.path = Path(store) if store else None
        self.lock = threading.Lock()
        self.replies: dict[str, dict] = {}
        if self.path and self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                self.replies[row["key"]] = row["reply"]
        self.used: set[str] = set()

    @classmethod
    def from_env(cls, store: str | Path) -> "Chat":
        """DISPUTE_MODEL_URL points at any OpenAI-style server. Without it, only stored replies are used."""
        return cls(os.environ.get("DISPUTE_MODEL", "Qwen3.5-4B"), store, os.environ.get("DISPUTE_MODEL_URL"), os.environ.get("DISPUTE_MODEL_KEY"))

    def ask(self, messages: list[dict], *, schema: dict | None = None, tools: list[dict] | None = None, max_tokens: int = 400) -> dict:
        body: dict = {"messages": messages, "temperature": 0, "seed": 0, "max_tokens": max_tokens}
        if schema:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "reply", "strict": True, "schema": schema}}
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
        key = hashlib.sha256(json.dumps([self.model, body], ensure_ascii=False).encode()).hexdigest()[:24]
        self.used.add(key)
        if key not in self.replies:
            if not self.url:
                raise MissingReply("No stored reply for this request. Set DISPUTE_MODEL_URL to ask a model.")
            reply = self._post(body)
            with self.lock:
                self.replies[key] = reply
                if self.path:
                    with self.path.open("a", encoding="utf-8") as f:
                        f.write(json.dumps({"key": key, "reply": reply}, ensure_ascii=False) + "\n")
        return self.replies[key]

    def _post(self, body: dict) -> dict:
        extra = {} if "api.openai.com" in self.url else {"chat_template_kwargs": {"enable_thinking": False}}
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        r = httpx.post(f"{self.url.rstrip('/')}/chat/completions", json={"model": self.model, **body, **extra}, headers=headers, timeout=900)
        if r.status_code == 500 and "pars" in r.text.lower():  # the model wrote a tool call that cannot be read
            return {"text": "", "calls": []}
        r.raise_for_status()
        m = r.json()["choices"][0]["message"]
        calls = [{"name": c["function"]["name"], "arguments": c["function"]["arguments"], "id": c.get("id") or f"c{i}"} for i, c in enumerate(m.get("tool_calls") or [])]
        return {"text": m.get("content") or "", "calls": calls}
