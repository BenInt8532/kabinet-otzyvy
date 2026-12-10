"""Мини-клиент GigaChat для прогонов промпта «Хороший отзыв».
Ключ GIGACHAT_AUTH_KEY берётся из окружения или из .env в корне проекта и никуда не печатается.
Документация (developers.sber.ru):
  токен  — POST https://ngw.devices.sberbank.ru:9443/api/v2/oauth
           (Authorization: Basic <ключ>, RqUID: uuid4 на каждый запрос, scope=GIGACHAT_API_PERS), живёт 30 мин;
  модели — GET  https://api.giga.chat/v1/models;
  ответ  — POST https://api.giga.chat/v1/chat/completions.
SSL: у Сбера сертификат НУЦ Минцифры. Если Python его не знает, запуск упадёт с SSLError — тогда либо поставить
сертификат, либо осознанно запустить с переменной GIGA_NO_SSL_VERIFY=1.

Запуск (проверка связи и список моделей):
  .venv\Scripts\python.exe cepochka\gigachat_api.py
"""
import os
import time
import uuid
from pathlib import Path

import json
import ssl
import urllib.parse
import urllib.request
import urllib.error

# ключ - из переменной окружения, иначе из файла .env в корне проекта (образец - .env.example)
ENV = Path(__file__).resolve().parents[1] / ".env"
BASE = "https://api.giga.chat/v1"
# вторая платформа — AI Studio (GigaChat 3.5 / 4), протокол OpenAI, ключ GIGACHAT_AISTUDIO_KEY (Bearer без обмена на
# токен). Включается GIGA_BACKEND=aistudio; формат схемы — GIGA_SCHEMA_FMT=openai|giga (что принимает AI Studio —
# проверяется опытом).
AISTUDIO = os.environ.get("GIGA_BACKEND") == "aistudio"
if AISTUDIO:
    BASE = "https://api.aistudio.giga.chat/v1"
VERIFY = os.environ.get("GIGA_NO_SSL_VERIFY") != "1"
_CTX = None if VERIFY else ssl._create_unverified_context()


def _http(method, url, headers, body=None, timeout=180):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as r:
            return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
_tok = {"t": None, "exp": 0.0}


def _key(imya="GIGACHAT_AUTH_KEY"):
    # на сервере ключ приходит из окружения (systemd или cron)
    if os.environ.get(imya):
        return os.environ[imya]
    stroki = ENV.read_text(encoding="utf-8-sig").splitlines() if ENV.is_file() else []
    for line in stroki:
        if line.startswith(imya + "="):
            znachenie = line.split("=", 1)[1].split(" #")[0].strip().strip('"').strip("'")
            if znachenie:
                return znachenie
    raise SystemExit(f"{imya} не задан: ни в окружении, ни в .env проекта")


def token():
    if AISTUDIO:
        return _key("GIGACHAT_AISTUDIO_KEY")
    if _tok["t"] and time.time() < _tok["exp"] - 60:
        return _tok["t"]
    code, text = _http("POST", "https://ngw.devices.sberbank.ru:9443/api/v2/oauth",
        {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json",
         "RqUID": str(uuid.uuid4()), "Authorization": "Basic " + _key()},
        urllib.parse.urlencode({"scope": os.environ.get("GIGA_SCOPE", "GIGACHAT_API_PERS")}).encode())
    if code != 200:
        raise SystemExit(f"токен: HTTP {code} {text[:200]}")
    j = json.loads(text)
    exp = j["expires_at"]
    _tok["t"], _tok["exp"] = j["access_token"], exp / 1000 if exp > 1e12 else exp
    return _tok["t"]


def _headers():
    return {"Authorization": "Bearer " + token(), "Accept": "application/json"}


def models():
    code, text = _http("GET", BASE + "/models", _headers())
    if code != 200:
        raise SystemExit(f"модели: HTTP {code} {text[:200]}")
    return [m["id"] for m in json.loads(text).get("data", [])]


def chat(model, system, user, temperature=0.3, max_tokens=2000, schema=None, repetition_penalty=None):
    d = {"model": model, "temperature": temperature, "max_tokens": max_tokens,
         "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if repetition_penalty:   # «Разбор» зацикливался до max_tokens — штраф за повторы [не проверено, что API принимает; ошибка видна в log-sboi-gigachat.jsonl]
        d["repetition_penalty"] = repetition_penalty
    if schema:  # структурированный вывод (developers.sber.ru/docs/ru/gigachat/guides/structured-output)
        if AISTUDIO and os.environ.get("GIGA_SCHEMA_FMT", "openai") == "openai":
            d["response_format"] = {"type": "json_schema", "json_schema": {"name": "otvet", "schema": schema, "strict": True}}
        else:
            d["response_format"] = {"type": "json_schema", "schema": schema, "strict": True}
    body = json.dumps(d).encode()
    code, text = _http("POST", BASE + "/chat/completions", dict(_headers(), **{"Content-Type": "application/json"}), body)
    if code != 200:
        return None, f"HTTP {code} {text[:300]}", {}
    j = json.loads(text)
    return j["choices"][0]["message"]["content"], None, j.get("usage", {})


if __name__ == "__main__":
    print("SSL проверка:", VERIFY)
    print("модели:", models())
