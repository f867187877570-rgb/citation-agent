"""DeepSeek API 客户端（仅用于本课程实验，读取本机 DSH 已配置的凭据）。

设计要点:
- 不把 API Key 写进任何产物文件，报告里只记录模型名与调用次数。
- 每个响应都带 usage 与时间戳落地，便于复算成本。
- 4xx 直接抛错（配置问题不该被静默重试），429/5xx 指数退避。
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

BASE = "https://api.deepseek.com"
CRED = os.path.join(os.path.expanduser("~"), ".dsh", ".credentials.yaml")


def _key() -> str:
    """优先读环境变量（便于提交/复现），其次读本机 DSH 配置。

    仓库里不保存任何密钥：环境变量 DEEPSEEK_API_KEY 是最干净的接法。
    """
    env = os.environ.get("DEEPSEEK_API_KEY")
    if env:
        return env.strip()
    import yaml

    d = yaml.safe_load(open(CRED, encoding="utf-8"))
    return d["refs"]["DEEPSEEK_API_KEY"]


_KEY = None


def chat(model: str, messages: list[dict], temperature: float = 1.0,
         max_tokens: int = 2500, tries: int = 5, thinking: bool = False) -> dict:
    global _KEY
    if _KEY is None:
        _KEY = _key()
    body = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        # 关掉思维链：既贴近"普通用户默认对话"的条件，也让实验可大规模重复
        "thinking": {"type": "enabled" if thinking else "disabled"},
    }).encode("utf-8")
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(
                BASE + "/chat/completions", data=body,
                headers={"Authorization": "Bearer " + _KEY,
                         "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read()[:200]!r}"
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(min(3 * (2 ** i), 60))
                continue
            raise RuntimeError(last)
        except Exception as e:
            last = f"{type(e).__name__}: {e}"
            time.sleep(min(3 * (2 ** i), 60))
    raise RuntimeError(f"重试 {tries} 次失败: {last}")


def answer(model: str, prompt: str, system: str | None = None,
           temperature: float = 1.0, thinking: bool = False) -> dict:
    msgs = []
    if system:
        msgs.append({"role": "system", "content": system})
    msgs.append({"role": "user", "content": prompt})
    t0 = time.time()
    r = chat(model, msgs, temperature=temperature, thinking=thinking)
    return {
        "model": r.get("model"),
        "content": r["choices"][0]["message"].get("content") or "",
        "reasoning": r["choices"][0]["message"].get("reasoning_content") or "",
        "usage": r.get("usage"),
        "latency_s": round(time.time() - t0, 2),
        "finish_reason": r["choices"][0].get("finish_reason"),
    }
