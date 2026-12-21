"""Talk to a local AI model through the OpenAI-compatible API that almost every local runner offers:
Ollama (http://localhost:11434/v1), LM Studio (http://localhost:1234/v1), llama.cpp server, vLLM,
KoboldCpp, Jan, text-generation-webui... Only the standard library is used.
"""
import base64
import json
import os
import urllib.error
import urllib.request

from storage import log

PRESETS = {
    "Ollama": "http://localhost:11434/v1",
    "LM Studio": "http://localhost:1234/v1",
    "llama.cpp / KoboldCpp": "http://localhost:8080/v1",
    "Jan": "http://localhost:1337/v1",
}


class LocalError(Exception):
    pass


class Local:
    def __init__(self, url, model="", key=""):
        self.url = (url or PRESETS["Ollama"]).rstrip("/")
        if not self.url.endswith("/v1"):
            self.url += "/v1"
        self.model = model
        self.key = key
        self.no_think = True        # ask thinking models (qwen3, deepseek-r1...) to answer straight away
        self.free_after = False     # give the graphics card back after each answer (while gaming)
        self.cpu_only = {}          # model -> runs on the processor only
        self.vision, self.no_vision = set(), set()     # models known to see / not see pictures

    def _req(self, path, body=None, timeout=120):
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise LocalError(f"{e.code}: {e.read().decode('utf-8', 'replace')[:200]}")
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise LocalError(str(getattr(e, "reason", e)))

    def models(self):
        """Names of the models the server has (empty list if it isn't running)."""
        try:
            return [m.get("id") for m in self._req("/models", timeout=5).get("data", []) if m.get("id")]
        except LocalError:
            return []

    def pick_model(self):
        if not self.model:
            ms = self.models()
            if not ms:
                raise LocalError("no model found - is the local AI app running?")
            self.model = ms[0]
        return self.model

    def chat(self, system, messages, image=None, max_tokens=400, timeout=120):
        """messages: [{"role": "user"/"assistant", "content": "..."}]. image: path to a picture for the
        last user message (needs a vision model, e.g. qwen2.5-vl, llava, gemma3)."""
        msgs = [{"role": "system", "content": system}] + [dict(m) for m in messages]
        if image and not self.can_see():
            raise LocalError(f"{self.model} can't look at pictures")
        if image and os.path.exists(image):
            with open(image, "rb") as f:
                b64 = base64.b64encode(f.read()).decode()
            mime = "image/png" if image.lower().endswith(".png") else "image/jpeg"
            # the picture first: a second question about the same one is then answered without looking again
            msgs[-1]["content"] = [{"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                                   {"type": "text", "text": msgs[-1]["content"]}]
        body = {"model": self.pick_model(), "messages": msgs, "max_tokens": max_tokens, "temperature": 0.5,
                "stream": False}
        if self.no_think:
            body["reasoning_effort"] = "none"
        try:
            d = self._req("/chat/completions", body, timeout)
        except LocalError as e:
            if image and "multimodal" in str(e).lower():
                self.no_vision.add(self.model)                  # remember: don't send it pictures again
                raise LocalError(f"{self.model} can't look at pictures")
            if not self.no_think or not str(e).startswith("4"):
                raise
            self.no_think = False               # this server doesn't know that option
            body.pop("reasoning_effort")
            d = self._req("/chat/completions", body, timeout)
        try:
            text = d["choices"][0]["message"].get("content") or ""
        except (KeyError, IndexError, TypeError):
            raise LocalError("unexpected reply: " + json.dumps(d)[:200])
        if not text.strip() and d["choices"][0].get("finish_reason") == "length" and max_tokens < 4000:
            return self.chat(system, messages, image, max_tokens * 4, timeout)    # it spent it all thinking
        if "</think>" in text:                 # reasoning models (qwen3, deepseek-r1) think out loud first
            text = text.split("</think>")[-1]
        u = d.get("usage") or {}
        log.info("Local model %s: %s in / %s out tokens", self.model, u.get("prompt_tokens"), u.get("completion_tokens"))
        if self.free_after:
            import threading
            threading.Thread(target=self.unload, daemon=True, name="free-gpu").start()
        return text.strip()

    def _ollama(self, path):
        root = self.url[:-3]
        if ":11434" not in root:
            return None
        try:
            return json.loads(urllib.request.urlopen(root + path, timeout=4).read())
        except (urllib.error.URLError, OSError, ValueError):
            return None

    def sizes(self):
        """{model: GB on disk} (Ollama only; {} elsewhere)."""
        d = self._ollama("/api/tags") or {}
        return {m["name"]: m.get("size", 0) / 2**30 for m in d.get("models", []) if m.get("name")}

    def loaded_vram(self):
        """GB of video memory Ollama's models are using right now."""
        d = self._ollama("/api/ps") or {}
        return sum(m.get("size_vram", 0) for m in d.get("models", [])) / 2**30

    def on_cpu(self, model):
        """Is this model set up to run on the processor only (Ollama's num_gpu 0)? Then it fits next to any game."""
        if model not in self.cpu_only:
            root = self.url[:-3]
            if ":11434" not in root or not model:
                return False
            try:
                req = urllib.request.Request(root + "/api/show", json.dumps({"model": model}).encode(),
                                             {"Content-Type": "application/json"})
                p = json.loads(urllib.request.urlopen(req, timeout=4).read()).get("parameters") or ""
            except (urllib.error.URLError, OSError, ValueError):
                return False
            self.cpu_only[model] = any(x.split() == ["num_gpu", "0"] for x in p.splitlines())
        return self.cpu_only[model]

    def unload(self):
        """Ollama: take whatever model is loaded out of video memory now (instead of after 5 idle minutes).
        Does nothing (and logs nothing) when no model is loaded. Other runners are left alone."""
        root = self.url[:-3]
        if ":11434" not in root:
            return
        loaded = [m.get("name") for m in (self._ollama("/api/ps") or {}).get("models", [])
                  if m.get("name") and m.get("size_vram", 1)]     # one that runs on the processor can stay: it's in nobody's way
        for name in loaded:
            req = urllib.request.Request(root + "/api/generate", json.dumps({"model": name, "keep_alive": 0}).encode(),
                                         {"Content-Type": "application/json"})
            try:
                urllib.request.urlopen(req, timeout=20).read()
                log.info("Freed the graphics card (%s unloaded for the game)", name)
            except (urllib.error.URLError, OSError, ValueError) as e:
                log.info("Couldn't unload the local model: %r", e)

    def can_see(self, model=None):
        """Can this model look at pictures? Ollama says so in /api/show; other runners: assume yes and
        learn from the first refusal."""
        model = model or self.model
        if model in self.no_vision:
            return False
        if model in self.vision:
            return True
        root = self.url[:-3]
        if ":11434" in root and model:
            try:
                req = urllib.request.Request(root + "/api/show", json.dumps({"model": model}).encode(),
                                             {"Content-Type": "application/json"})
                caps = json.loads(urllib.request.urlopen(req, timeout=4).read()).get("capabilities")
                if caps is not None:
                    (self.vision if "vision" in caps else self.no_vision).add(model)
                    return "vision" in caps
            except (urllib.error.URLError, OSError, ValueError):
                pass
        return True
