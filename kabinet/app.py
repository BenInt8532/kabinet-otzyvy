"""FastAPI-приложение кабинета: сессия, статика, маршрутизаторы, импорт при старте.

Запуск: python -m uvicorn kabinet.app:app --host 127.0.0.1 --port 8010
В Starlette 1.x нет on_event и старой формы TemplateResponse(name, ctx): используются
lifespan и shablony.TemplateResponse(request, "имя.html", {...}).
"""
from __future__ import annotations

import re
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware

from . import importer, marshruty_kartochka, marshruty_spisok, marshruty_upravlyayushchij, marshruty_vhod, nastrojki
from .obshchee import shablony, vklyuchit_wal

# адрес действия, набранный руками (GET вместо кнопки), - та же понятная страница, что «не найдена»
# (технической информации на экранах нет)
TEKSTY_OSHIBOK = {403: "Нет доступа", 404: "Страница не найдена", 405: "Страница не найдена"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:        # режим базы - при запуске, до первых запросов (повторно soedinenie его не ставит)
        n = nastrojki.poluchit()
        n.baza.parent.mkdir(parents=True, exist_ok=True)
        vklyuchit_wal(n.baza)
    except Exception as e:   # noqa: BLE001 - не получилось сейчас - включится при первом открытии базы
        print(f"режим базы не включён при запуске: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    try:
        for itog in importer.importirovat_vse():
            print("импорт:", importer.stroka_itoga(itog), flush=True)
    except Exception as e:   # импорт упал - приложение всё равно стартует
        print(f"импорт не выполнен: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    yield


def sozdat_prilozhenie() -> FastAPI:
    n = nastrojki.poluchit()
    if n.sekret_sluchajnyj:   # без KABINET_SEKRET перезапуск сервера сбрасывает все входы
        print("[кабинет] KABINET_SEKRET не задан: секрет сессии случайный для этого процесса - после перезапуска "
              "сервера всем придётся войти заново; задайте KABINET_SEKRET в .env", flush=True)
    app = FastAPI(
        lifespan=lifespan,
        docs_url=None, redoc_url=None, openapi_url=None,
        middleware=[Middleware(SessionMiddleware, secret_key=n.sekret, session_cookie="kabinet",
                               same_site="lax", https_only=n.https, max_age=12 * 3600)],
    )
    app.mount("/static", StaticFiles(directory=str(Path(__file__).resolve().parent / "static")), name="static")
    app.include_router(marshruty_vhod.router)
    app.include_router(marshruty_spisok.router)
    app.include_router(marshruty_kartochka.router)
    app.include_router(marshruty_upravlyayushchij.router)

    @app.exception_handler(StarletteHTTPException)
    async def obrabotchik_oshibok(request: Request, exc: StarletteHTTPException):
        if exc.status_code in TEKSTY_OSHIBOK:
            tekst = exc.detail if re.search("[А-Яа-яЁё]", str(exc.detail)) else TEKSTY_OSHIBOK[exc.status_code]
            return shablony.TemplateResponse(request, "oshibka.html", {"tekst": tekst}, status_code=exc.status_code)
        return await http_exception_handler(request, exc)

    @app.exception_handler(RequestValidationError)
    async def obrabotchik_adresa(request: Request, exc: RequestValidationError):
        # Т3: адрес с ошибкой (/otzyv/abc), набранный руками, - «Страница не найдена», а не сырой ответ на английском;
        # формы (POST) - как раньше
        if request.method == "GET":
            return shablony.TemplateResponse(request, "oshibka.html", {"tekst": TEKSTY_OSHIBOK[404]}, status_code=404)
        return await request_validation_exception_handler(request, exc)

    return app


app = sozdat_prilozhenie()
