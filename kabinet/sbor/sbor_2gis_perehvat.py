"""КОПИЯ В КАБИНЕТЕ: источник - исходный скрипт сбора sbor_2gis_perehvat.py (в репозиторий не входит). Сервер кабинета собирает
этим сборщиком (kabinet/sbor_novyh.py; полный сбор два раза в день - 6:00 и 13:00). Код ниже не менялся.

Сборщик отзывов 2ГИС с перехватом запросов страницы.

Зачем: в сбор попадают комментарии в ветке отзыва и постоянные номера авторов.
Способ: браузер (Playwright) открывает страницу отзывов клиники, листает, нажимает «Все комментарии» и раздел
«Неподтвержденные отзывы» и ЗАПИСЫВАЕТ ответы сервера public-api.reviews.2gis.com, которые страница запрашивает сама.
Своих запросов к серверу отзывов сборщик не делает (ключ из адресов в записи заменяется на ***). Способ (не код) взят из
открытых проектов на GitHub без лицензии (код не копировался):
  - github.com/deyrann00/Narxoz2GisScraper (plugins/mcp/src/scraper/api.ts, parse.ts): ветка комментариев —
    /2.0/reviews/<id отзыва>/comments; comments_count считает и ответ клиники; ответ клиники — official_answer;
  - github.com/GOTULBEK/reviews_parser (app/services/scraper.py): раздел неподтверждённых — rated=false;
  - gist.github.com/khoshov/66974331a057d7cffda35a90ccdd4271: sort_by=date_edited, offset_date.

Запуск (окружение с kabinet/sbor/requirements-sbor.txt, python -I -X utf8):
  сбор:   python sbor_2gis_perehvat.py sbor <список.csv> <папка> [прокруток=300] [номера через запятую]
          список — «город;клиника;площадка;ссылка» (строки не 2gis пропускаются); номера — какие строки списка брать
          (1,4). Перезапуск в ту же папку пропускает клиники, у которых уже есть NNN-2gis-api.jsonl. Переменные:
          SBOR_OKNO=1 — окно за краем экрана;
          SBOR_SORT_2GIS="<текст пункта>" — выбрать сортировку перед листанием (какие есть — пишется в лог сбора; на
          странице были: «Сначала подтверждённые», «Сначала новые», «Только отрицательные», «Только положительные»);
          SBOR_RAZVEDKA_SORT="<текст пункта>" — после сбора нажать пункт и только записать, что запросит страница.
  разбор: python sbor_2gis_perehvat.py razbor <папка со страницами> <префикс выхода>
          -> <префикс>.csv (отзывы), <префикс>-kommentarii.csv, <префикс>-otvety-kabinet.csv (основной раздел, колонки
          для кабинета),<префикс>-otvety-kabinet-nepodtv.csv, строки итога в вывод.
Найдено живыми заходами (одна из клиник): страница сама запрашивает rated=false (неподтверждённые) при открытии и
/2.0/reviews/<id>/comments для каждого отзыва с комментариями при листании — нажимать «Все комментарии» не нужно;
«Сначала новые» = sort_by=friends, по умолчанию sort_by=trust.
  сверка: python sbor_2gis_perehvat.py sverka <наш .csv> <старый 2gis-5-klinik.csv> <клиника как в колонке «клиника»>
На клинику в папке: NNN-2gis-api.jsonl (все ответы сервера отзывов + события сборщика), NNN-2gis.html, NNN-2gis.txt,
log-*.txt.
"""
import asyncio
import csv
import json
import os
import random
import re
import sys
import time
from collections import Counter
from pathlib import Path

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36")
API_HOST = "reviews.2gis.com"
_KEY = re.compile(r"([?&]key=)[^&]+")
_SCHETCHIK = re.compile(r"^(\d+) отзыв(?:а|ов)?$", re.MULTILINE)
MORE_BUTTONS = ["Загрузить ещё", "Показать ещё", "Ещё отзывы", "Показать еще", "Загрузить еще"]
KLIK_TITLE_JS = """(s) => { const el = document.querySelector(`[title="${s}"]`); if (!el) return false; el.click(); return true; }"""


def bez_klyucha(u):
    return _KEY.sub(r"\1***", u)


# ---------------------------------------------------------------- сбор
# «Загрузить ещё» — JS-щелчком по <button> (опыт, log-opyt-sb-diag-2.txt: по одной порции на щелчок, у одной клиники до
# offset=2350 и неподтверждённые до 65). Обычный click Playwright в сборе не прошёл ни разу (нажатий 0 во всех логах), а
# сама страница догружает при прокрутке лишь часть списка (SB встал на 1050, повтор — на 150).
ZAGRUZIT_JS = """() => {
  const a = [...document.querySelectorAll('*')].filter(e => e.children.length === 0 &&
      /^(Загрузить ещё|Загрузить еще|Показать ещё|Показать еще)$/.test((e.textContent || '').trim()));
  if (!a.length) return false;
  const e = a[a.length - 1]; const b = e.closest('button, [role=button], a') || e;
  b.scrollIntoView({block: 'center'}); b.click(); return true;
}"""


async def listat(page, scrolls, log, etap, porcij=lambda: 0):
    """Листание: колесо + прокрутка панелей и JS-щелчок «Загрузить ещё».
    porcij() — сколько ответов «/reviews?» записано: после щелчка ждём новую порцию до 8 с.
    Стоп: кнопки нет и текст не растёт SBOR_BEZ_ROSTA кругов (3), или 3 щелчка подряд без новой порции (в лог — КНОПКА НЕ ГРУЗИТ)."""
    last, still, i, klik, pustyh = 0, 0, 0, 0, 0
    for i in range(1, scrolls + 1):
        do = porcij()
        est = await page.evaluate(ZAGRUZIT_JS)
        if est:
            klik += 1
            for _ in range(16):
                await page.wait_for_timeout(500)
                if porcij() > do:
                    break
            pustyh = 0 if porcij() > do else pustyh + 1
            if pustyh >= 3:
                log.write(f"  КНОПКА НЕ ГРУЗИТ ({etap}): 3 щелчка «Загрузить ещё» без новой порции\n")
                break
        await page.mouse.wheel(0, 4000)
        await page.evaluate("""() => document.querySelectorAll('*').forEach(e => {
            if (e.scrollHeight > e.clientHeight + 200 && getComputedStyle(e).overflowY.match(/auto|scroll/)) e.scrollTop = e.scrollHeight;
        })""")
        await page.wait_for_timeout(1200)
        size = len(await page.inner_text("body"))
        still = still + 1 if (size == last and not est) else 0
        last = size
        if still >= int(os.environ.get("SBOR_BEZ_ROSTA", "3")):
            break
    await page.wait_for_timeout(1000)
    log.write(f"  листание ({etap}): {i} кругов, нажатий «Загрузить ещё» {klik}, кнопка в конце "
              f"{'ЕСТЬ' if await page.evaluate(ZAGRUZIT_JS.replace('b.click(); return true', 'return true')) else 'нет'}\n")


RAZVEDKA_JS = """() => {
  // что на странице похоже на выбор сортировки/фильтра: элементы с title и короткие тексты кнопок
  const t = [], b = [];
  document.querySelectorAll('[title]').forEach(e => { const s = e.getAttribute('title'); if (s && s.length < 40) t.push(s); });
  document.querySelectorAll('button, [role=button], [role=option], [role=tab]').forEach(e => {
    const s = (e.textContent || '').trim(); if (s && s.length < 40) b.push(s); });
  return {title: [...new Set(t)].slice(0, 80), knopki: [...new Set(b)].slice(0, 80)};
}"""


async def sobrat_kliniku(page, n, gorod, klinika, url, out, scrolls, log):
    name = f"{n:03d}-2gis"
    zapisi = []           # (порядок, этап, url, статус, задача чтения тела)
    zaprosy = []          # адреса запросов к серверу отзывов (в т.ч. без ответа)
    etap = ["otkrytie"]

    def na_zapros(r):
        if API_HOST in r.url:
            zaprosy.append((etap[0], r.method, bez_klyucha(r.url)))

    def na_otvet(r):
        if API_HOST in r.url:
            zapisi.append((len(zapisi) + 1, etap[0], bez_klyucha(r.url), r.status, asyncio.ensure_future(r.text())))

    page.on("request", na_zapros)
    page.on("response", na_otvet)
    sobytiya = []
    try:
        for popytka in range(3):  # заглушка антивируса; не больше 3 заходов
            await page.goto(url, timeout=45000, wait_until="domcontentloaded")
            await page.wait_for_timeout(3000)
            if "KlIntermediateFrame" not in await page.content():
                break
            log.write(f"  заглушка антивируса {name}, попытка {popytka + 1}\n")
            await page.wait_for_timeout(20000)
        else:
            log.write(f"АНТИВИРУС {name} — страница не открылась {url}\n")
            return
        for _ in range(6):
            if len(await page.inner_text("body")) > 1500:
                break
            await page.wait_for_timeout(2500)
        text0 = await page.inner_text("body")
        if "подозрительную активность" in text0:
            log.write(f"КАПЧА {name} — перерыв 15 минут и повтор клиники\n")
            return "kapcha"
        rz = await page.evaluate(RAZVEDKA_JS)
        sobytiya.append({"sobytie": "razvedka_sortirovki", **rz})
        log.write(f"  разведка: title={rz['title'][:40]}\n  кнопки={rz['knopki'][:40]}\n")
        sort = os.environ.get("SBOR_SORT_2GIS")
        if sort:
            etap[0] = "sortirovka"
            ok = await page.evaluate(KLIK_TITLE_JS, sort)            await page.wait_for_timeout(3000)
            log.write(f"  сортировка «{sort}»: {'выбрана' if ok else 'НЕ НАЙДЕНА'}\n")
            sobytiya.append({"sobytie": "sortirovka", "tekst": sort, "ok": ok})
        etap[0] = "listanie"
        porcij = lambda: sum(1 for z in zapisi if "/branches/" in z[2] and "/reviews?" in z[2])
        await listat(page, scrolls, log, "основной список", porcij)

        # «Все комментарии»: по одной, после каждой — что запросила страница и не ушла ли она со списка
        etap[0] = "kommentarii"
        url0 = page.url
        knopki = page.locator("button", has_text=re.compile(r"^\s*Все комментарии\s*$"))
        vsego = await knopki.count()
        nazhato = 0
        # живой заход 2: ветки страница получает сама при листании (/reviews/<id>/comments), обычный click по кнопке
        # не проходил (таймаут). Нажатие — только при SBOR_KLIK_KOMM=1 (через JS); полноту проверяет разбор по comments_count.
        for i in range(vsego if os.environ.get("SBOR_KLIK_KOMM") == "1" else 0):
            do = len(zaprosy)
            ok = await page.evaluate("""(i) => { const b = [...document.querySelectorAll('button')].filter(e =>
                (e.textContent || '').trim() === 'Все комментарии')[i]; if (!b) return false; b.click(); return true; }""", i)
            if not ok:
                continue
            nazhato += 1
            await page.wait_for_timeout(2000)
            novye = [z[2] for z in zaprosy[do:]]
            sobytiya.append({"sobytie": "vse_kommentarii", "nomer": i + 1, "adres_posle": page.url, "zaprosy": novye})
            log.write(f"  «Все комментарии» №{i + 1}: запросов {len(novye)} {[re.sub(r'[?].*', '', z) for z in novye]}; "
                      f"адрес {'тот же' if page.url == url0 else page.url}\n")
            if page.url != url0:
                log.write("  КНОПКА УВЕЛА СО СПИСКА — дальше не нажимаю (возврат назад не делаю: лишний заход)\n")
                break
        ostalos = await page.locator("button", has_text=re.compile(r"^\s*Все комментарии\s*$")).count()
        log.write(f"  «Все комментарии»: было {vsego}, нажато {nazhato}, кнопок с этим текстом сейчас {ostalos}\n")

        # раздел «Неподтвержденные отзывы»
        etap[0] = "nepodtverzhdennye"
        do = len(zaprosy)
        # живой заход 1: страница сама запрашивает rated=false при открытии; обычный click не дождался видимости —
        # нажимаем через JS родителя строки «Неподтвержденные отзывы» (там стрелка)
        nep_ok = await page.evaluate("""() => { const d = [...document.querySelectorAll('div')].find(e =>
            e.children.length <= 1 && (e.textContent || '').trim().startsWith('Неподтвержденные отзывы'));
            if (!d) return false; (d.parentElement || d).click(); return true; }""")
        if nep_ok:
            try:
                await page.wait_for_timeout(2500)
                await listat(page, scrolls, log, "неподтверждённые", porcij)
                log.write(f"  «Неподтвержденные отзывы»: нажато; запросов после {len(zaprosy) - do}; адрес "
                          f"{'тот же' if page.url == url0 else page.url}\n")
            except Exception as e:
                log.write(f"  «Неподтвержденные отзывы»: {type(e).__name__}: {str(e)[:120]}\n")
        else:
            log.write("  «Неподтвержденные отзывы»: на странице нет\n")
        sobytiya.append({"sobytie": "nepodtverzhdennye", "zaprosy": [z[2] for z in zaprosy[do:]], "adres_posle": page.url})

        html = await page.content()  # состояние ДО разведки сортировки
        text = await page.inner_text("body")
        rs = os.environ.get("SBOR_RAZVEDKA_SORT")
        if rs and not sort:  # только нажать пункт и записать, что запросит страница (без листания)
            etap[0] = "razvedka_sort"
            do = len(zaprosy)
            ok = await page.evaluate(KLIK_TITLE_JS, rs)
            await page.wait_for_timeout(3000)
            sobytiya.append({"sobytie": "razvedka_sort", "tekst": rs, "ok": ok, "zaprosy": [z[2] for z in zaprosy[do:]]})
            log.write(f"  разведка сортировки «{rs}»: нажато {ok}, запросы {[z[2][:320] for z in zaprosy[do:]]}\n")
        etap[0] = "konec"
        (out / f"{name}.txt").write_text(f"{gorod} | {klinika} | 2gis | {url}\n\n{text}", encoding="utf-8")
        (out / f"{name}.html").write_text(html, encoding="utf-8")
        m = _SCHETCHIK.search(text0) or _SCHETCHIK.search(text)
        n_ok = 0
        with open(out / f"{name}-api.jsonl", "w", encoding="utf-8") as fa:
            fa.write(json.dumps({"sobytie": "klinika", "gorod": gorod, "klinika": klinika, "url": url,
                                 "schetchik_na_stranice": int(m.group(1)) if m else None,
                                 "vremya": time.strftime("%Y-%m-%d %H:%M:%S")}, ensure_ascii=False) + "\n")
            for s in sobytiya:
                fa.write(json.dumps(s, ensure_ascii=False) + "\n")
            for z in zaprosy:
                fa.write(json.dumps({"sobytie": "zapros", "etap": z[0], "metod": z[1], "url": z[2]}, ensure_ascii=False) + "\n")
            for por, et, u, st, zad in zapisi:
                try:
                    telo = await asyncio.wait_for(zad, 30)
                except Exception as e:
                    fa.write(json.dumps({"sobytie": "otvet", "poryadok": por, "etap": et, "url": u, "status": st,
                                         "oshibka": f"{type(e).__name__}: {str(e)[:100]}"}, ensure_ascii=False) + "\n")
                    continue
                n_ok += 1
                fa.write(json.dumps({"sobytie": "otvet", "poryadok": por, "etap": et, "url": u, "status": st, "telo": telo},
                                    ensure_ascii=False) + "\n")
        log.write(f"  запросов к серверу отзывов {len(zaprosy)}, ответов записано {n_ok} из {len(zapisi)}\n")
        log.write(f"OK {name} {klinika} {url}\n")
    except Exception as e:
        log.write(f"ОШИБКА {name} {type(e).__name__}: {str(e)[:200]} {url}\n")
    finally:
        log.flush()


async def sbor(spisok, papka, scrolls=300, nomera=None):
    from playwright.async_api import async_playwright
    out = Path(papka)
    out.mkdir(parents=True, exist_ok=True)
    rows = [r for r in csv.reader(open(spisok, encoding="utf-8"), delimiter=";") if r and not r[0].startswith("#")]
    with open(out / f"log-sbor-{time.strftime('%Y%m%d-%H%M%S')}.txt", "w", encoding="utf-8") as log:
        async with async_playwright() as p:
            headed = os.environ.get("SBOR_OKNO") == "1"
            browser = await p.chromium.launch(
                headless=not headed, channel=None if headed else "chromium",
                args=["--disable-blink-features=AutomationControlled"]
                     + (["--window-position=-2400,0", "--window-size=1366,900"] if headed else []))
            for n, (gorod, klinika, site, url) in enumerate(rows, 1):
                if site != "2gis" or (nomera and n not in nomera):
                    continue
                # перезапуск: клиника, у которой уже есть NNN-2gis-api.jsonl в этой папке, собрана — пропускаем
                if (out / f"{n:03d}-2gis-api.jsonl").exists():
                    continue
                for popytka in range(2):  # капча: перерыв 15 минут и ещё одна попытка
                    log.write(f"{time.strftime('%H:%M:%S')} {n:03d} {klinika}\n")
                    ctx = await browser.new_context(locale="ru-RU", viewport={"width": 1366, "height": 900}, user_agent=UA)
                    page = await ctx.new_page()  # одна вкладка
                    try:
                        itog = await sobrat_kliniku(page, n, gorod, klinika, url, out, scrolls, log)
                    finally:
                        await ctx.close()
                    if itog != "kapcha":
                        break
                    log.flush()
                    await asyncio.sleep(900)
                await asyncio.sleep(random.uniform(5, 15))  # паузы между клиниками
                if n % 25 == 0:
                    log.write(f"перерыв 5 минут после {n}\n")
                    await asyncio.sleep(300)
            await browser.close()
    print(f"готово: результат в {out}")


# ---------------------------------------------------------------- разбор
def _obekty(s, kluch, nado):
    """Объекты JSON из текста s, начинающиеся с ключа kluch и содержащие все поля nado."""
    dec = json.JSONDecoder()
    res = []
    for m in re.finditer(r'\{"' + kluch + '":', s):
        try:
            o, _ = dec.raw_decode(s, m.start())
        except Exception:
            continue
        if isinstance(o, dict) and all(k in o for k in nado):
            res.append(o)
    return res


def _norm(s):
    return " ".join((s or "").split())


def _d(s):
    return (s or "")[:10]


def _rated(u):
    m = re.search(r"[?&]rated=(true|false)", u or "")
    return m.group(1) if m else ""


def razobrat_kliniku(html_f):
    """-> (отзывы {id: dict}, комментарии [dict], сводка dict). Источники: встроенные данные html и NNN-2gis-api.jsonl."""
    html_f = Path(html_f)
    api_f = html_f.with_name(html_f.stem + "-api.jsonl")
    txt_f = html_f.with_suffix(".txt")
    head = txt_f.read_text(encoding="utf-8").split("\n", 1)[0].lstrip("﻿") if txt_f.exists() else ""
    ch = head.split(" | ") + ["", ""]
    gorod, klinika = ch[0].strip(), ch[1].strip()
    sv = Counter()
    sv["schetchik"] = None
    otz, poryadok = {}, 0
    meta = {}

    def dobavit(o, istochnik, razdel):
        nonlocal poryadok
        if o["id"] in otz:
            if razdel and not otz[o["id"]]["_razdel"]:
                otz[o["id"]]["_razdel"] = razdel
            return
        poryadok += 1
        o = dict(o)
        o["_ist"], o["_por"], o["_razdel"] = istochnik, poryadok, razdel
        otz[o["id"]] = o

    # 1) встроенные данные страницы (первые ~50): в html текст внутри строки JS, переносы как «\\n»
    if html_f.exists():
        html = html_f.read_text(encoding="utf-8")
        # встроенные данные экранированы дважды (в файле «\\"» и «\\n»): на опыте у двух клиник по одному отзыву с
        # кавычками в тексте не разбирался (отсюда «−1» к счётчику). Снимаем один уровень — только для поиска отзывов.
        for o in _obekty(html.replace("\\\\", "\\"), "additional_data", ("comments_count", "id", "date_created")):
            dobavit(o, "html", "true" if o.get("is_rated") else ("false" if o.get("is_rated") is False else ""))
        m = re.search(r'"total":(\d+),"rating":[\d.]+,"orgRating":[\d.]+,"totalForRequest":(\d+)', html)
        if m:
            meta["html_total"], meta["html_totalForRequest"] = int(m.group(1)), int(m.group(2))
        t = txt_f.read_text(encoding="utf-8") if txt_f.exists() else ""
        mm = _SCHETCHIK.search(t)
        if mm:
            sv["schetchik"] = int(mm.group(1))
    komm = {}
    # 2) записанные ответы сервера
    if api_f.exists():
        for line in api_f.read_text(encoding="utf-8").splitlines():
            try:
                z = json.loads(line)
            except Exception:
                sv["plohih_strok"] += 1
                continue
            if z.get("sobytie") == "klinika":
                if z.get("schetchik_na_stranice") is not None:
                    sv["schetchik"] = z["schetchik_na_stranice"]
                gorod, klinika = z.get("gorod") or gorod, z.get("klinika") or klinika
                continue
            if z.get("sobytie") != "otvet":
                continue
            sv["otvetov_servera"] += 1
            if "telo" not in z:
                sv["otvetov_bez_tela"] += 1
                continue
            try:
                telo = json.loads(z["telo"])
            except Exception:
                sv["otvetov_ne_json"] += 1
                continue
            u = z.get("url", "")
            mk = re.search(r"/reviews/(\d+)/comments", u)
            if mk:  # ветка комментариев отзыва
                rid = mk.group(1)
                for c in (telo.get("comments") or telo.get("items") or []) if isinstance(telo, dict) else []:
                    if isinstance(c, dict) and c.get("id"):
                        komm.setdefault((rid, str(c["id"])), (c, "comments"))
                continue
            if isinstance(telo, dict) and isinstance(telo.get("reviews"), list):
                r = _rated(u)
                mt = telo.get("meta") or {}
                if r and mt.get("total_count") is not None:
                    meta[f"total_count_rated_{r}"] = mt["total_count"]
                if mt.get("branch_reviews_count") is not None:
                    meta["branch_reviews_count"] = mt["branch_reviews_count"]
                ms = re.search(r"[?&]sort_by=([^&]+)", u)
                if ms:
                    meta.setdefault("sort_by", set()).add(ms.group(1))
                for o in telo["reviews"]:
                    if isinstance(o, dict) and o.get("id"):
                        dobavit(o, "api", r or ("true" if o.get("is_rated") else "false" if o.get("is_rated") is False else ""))
    # комментарии: ответ клиники из отзыва + ветки, полученные страницей
    stroki_k = []
    for rid, o in otz.items():
        oa = o.get("official_answer")
        if isinstance(oa, dict) and oa.get("id"):
            komm.setdefault((rid, str(oa["id"])), (oa, "official_answer"))
    po_otzyvu = Counter()
    for (rid, cid), (c, ist) in komm.items():
        o = otz.get(rid, {})
        u = c.get("user") or {}
        avtor_otz = (o.get("user") or {})
        org = c.get("org") or {}
        # живой заход 2: 2ГИС пишет от себя как org с name «2ГИС» (7 у одной клиники) — проверяем раньше клиники
        if (org.get("name") or c.get("org_name") or u.get("name") or "").strip() == "2ГИС":
            kto = "2ГИС"
        elif ist == "official_answer" or c.get("is_official_answer") or org:
            kto = "клиника"
        elif u.get("public_id") and u.get("public_id") == avtor_otz.get("public_id"):
            kto = "автор отзыва"
        else:
            kto = "другой"
        po_otzyvu[rid] += 1
        stroki_k.append({"город": gorod, "клиника": klinika, "id_2gis_otzyva": rid, "id_kommentariya": cid,
                         "otzyv_avtor": avtor_otz.get("name", ""), "otzyv_data": _d(o.get("date_edited") or o.get("date_created")),
                         "avtor": org.get("name") or c.get("org_name") or u.get("name") or "",
                         "id_avtora": u.get("public_id") or "", "kto": kto,
                         "data": _d(c.get("date_created")), "data_pravki": _d(c.get("date_edited")),
                         "oficialnyj": int(ist == "official_answer" or bool(c.get("is_official_answer"))),
                         "skryt": int(bool(c.get("is_hidden"))), "istochnik": ist, "tekst": c.get("text") or ""})
    stroki_k.sort(key=lambda k: (k["id_2gis_otzyva"], k["data"], k["id_kommentariya"]))
    sv["meta"] = meta
    sv["gorod"], sv["klinika"] = gorod, klinika
    sv["po_otzyvu"] = po_otzyvu
    return otz, stroki_k, sv


POLA = ["город", "клиника", "файл", "автор", "отзывов_у_автора", "звёзд", "дата", "изменён", "подтверждён", "посещений",
        "nepodtv_u_kliniki", "tekst", "id_2gis", "id_avtora", "kommentariev", "podtverzhden",
        "data_sozdaniya", "data_pravki", "kommentariev_sobrano", "est_otvet", "skryt", "poryadok", "istochnik", "posesh_po_dannym"]
POLA_K = ["город", "клиника", "id_2gis_otzyva", "id_kommentariya", "otzyv_avtor", "otzyv_data", "avtor", "id_avtora", "kto",
          "data", "data_pravki", "oficialnyj", "skryt", "istochnik", "tekst"]
POLA_KAB = ["город", "клиника", "файл", "автор", "дата", "звёзд", "текст", "ответ", "ответ_полный", "дата_ответа", "дней",
            "есть_ответ", "изменён", "изменён_дата"]


def razbor(papka, prefiks):
    from datetime import date
    vse, vse_k, kab, kab_nep = [], [], [], []
    itog = []
    for f in sorted(Path(papka).glob("*-2gis.html")):
        otz, kk, sv = razobrat_kliniku(f)
        meta = sv["meta"]
        nep = meta.get("total_count_rated_false", "")
        if nep == "" and "html_total" in meta:
            nep = meta["html_total"] - meta["html_totalForRequest"]
        for o in sorted(otz.values(), key=lambda x: x["_por"]):
            u = o.get("user") or {}
            tf = o.get("trust_factors") or {}
            fv = [x for x in tf.get("factors") or [] if x.get("type") == "location_visit"]
            # колонка «посещений» — как на странице (подпись «N посещений»; у «Частый гость» числа на странице нет);
            # число из данных — отдельно, posesh_po_dannym
            vis = [re.match(r"(\d+) посещени", x.get("caption") or "").group(1) for x in fv
                   if re.match(r"(\d+) посещени", x.get("caption") or "")]
            vis_d = [x.get("visits_count") for x in fv if x.get("visits_count")]
            oa = o.get("official_answer") if isinstance(o.get("official_answer"), dict) else None
            pokaz = _d(o.get("date_edited") or o.get("date_created"))  # на странице: дата правки, если есть (сверено 45/45)
            r = {"город": sv["gorod"], "клиника": sv["klinika"], "файл": f.stem, "автор": u.get("name", ""),
                 "отзывов_у_автора": u.get("reviews_count", ""), "звёзд": o.get("rating", ""), "дата": pokaz,
                 "изменён": int(bool(o.get("date_edited"))),
                 "подтверждён": int(bool((tf.get("trust_info") or {}).get("confirmed_caption"))),
                 "посещений": vis[0] if vis else "", "nepodtv_u_kliniki": nep, "tekst": o.get("text") or "",
                 "id_2gis": o["id"], "id_avtora": u.get("public_id", ""), "kommentariev": o.get("comments_count", ""),
                 "podtverzhden": {"true": "да", "false": "нет"}.get(o["_razdel"], "?"),
                 "data_sozdaniya": _d(o.get("date_created")), "data_pravki": _d(o.get("date_edited")),
                 "kommentariev_sobrano": sv["po_otzyvu"].get(o["id"], 0), "est_otvet": int(bool(oa)),
                 "skryt": int(bool(o.get("is_hidden"))), "poryadok": o["_por"], "istochnik": o["_ist"],
                 "posesh_po_dannym": vis_d[0] if vis_d else ""}
            vse.append(r)
            dd = (date.fromisoformat(_d(oa["date_created"])) - date.fromisoformat(pokaz)).days if oa and oa.get("date_created") and pokaz else ""
            # кабинет: основной раздел — как раньше (<префикс>-otvety-kabinet.csv); неподтверждённые — отдельный файл
            # того же формата
            (kab if r["podtverzhden"] != "нет" else kab_nep).append({"город": sv["gorod"], "клиника": re.sub(r"^\d+ ", "", sv["klinika"]), "файл": f.stem,
                        "автор": r["автор"], "дата": pokaz, "звёзд": r["звёзд"], "текст": r["tekst"],
                        "ответ": (oa or {}).get("text", "") or "", "ответ_полный": (oa or {}).get("text", "") or "",
                        "дата_ответа": _d((oa or {}).get("date_created")), "дней": dd, "есть_ответ": int(bool(oa)),
                        "изменён": r["изменён"], "изменён_дата": r["data_pravki"]})
        for k in kk:
            k["файл"] = f.stem
        vse_k += kk
        osn = [o for o in otz.values() if o["_razdel"] == "true"]
        # нераскрытая ветка: страница знает о комментариях (comments_count) больше, чем записано
        neraskr = sum(1 for o in otz.values() if (o.get("comments_count") or 0) > sv["po_otzyvu"].get(o["id"], 0))
        itog.append(
            f"{f.stem} {sv['klinika']}: счётчик {sv['schetchik']}, сервер total_count(rated=true) "
            f"{meta.get('total_count_rated_true', '?')}, rated=false {meta.get('total_count_rated_false', '?')}, "
            f"в html total/totalForRequest {meta.get('html_total', '?')}/{meta.get('html_totalForRequest', '?')}; "
            f"собрано {len(otz)} (основной раздел {len(osn)}, неподтверждённых {sum(1 for o in otz.values() if o['_razdel'] == 'false')}, "
            f"раздел ? {sum(1 for o in otz.values() if o['_razdel'] == '')}), с номером {sum(1 for o in otz.values() if o.get('id'))}, "
            f"с автором {sum(1 for o in otz.values() if (o.get('user') or {}).get('public_id'))}, "
            f"ответов {sum(1 for o in otz.values() if isinstance(o.get('official_answer'), dict))}, "
            f"комментариев {len(kk)} {dict(Counter(k['kto'] for k in kk))}, нераскрытых веток {neraskr}, "
            f"сумма comments_count {sum(o.get('comments_count') or 0 for o in otz.values())}; "
            f"сортировка {sorted(meta.get('sort_by', []))}; ответов сервера {sv['otvetov_servera']} "
            f"(без тела {sv['otvetov_bez_tela']}, не json {sv['otvetov_ne_json']})")
    for put, pola, data in ((f"{prefiks}.csv", POLA, vse), (f"{prefiks}-kommentarii.csv", POLA_K + ["файл"], vse_k),
                            (f"{prefiks}-otvety-kabinet.csv", POLA_KAB, kab),
                            (f"{prefiks}-otvety-kabinet-nepodtv.csv", POLA_KAB, kab_nep)):
        with open(put, "w", encoding="utf-8-sig", newline="") as o:
            w = csv.DictWriter(o, fieldnames=pola, delimiter=";")
            w.writeheader()
            w.writerows(data)
    for s in itog:
        print(s)
    print(f"готово: отзывов {len(vse)}, комментариев {len(vse_k)} -> {prefiks}.csv / -kommentarii.csv / -otvety-kabinet.csv")


# ---------------------------------------------------------------- сверка со старым сбором (разбор html)
def sverka(nash, staryj, klinika):
    A = [r for r in csv.DictReader(open(nash, encoding="utf-8-sig"), delimiter=";") if r["клиника"] == klinika]
    B = [r for r in csv.DictReader(open(staryj, encoding="utf-8-sig"), delimiter=";") if r["клиника"] == klinika]
    A_osn = [r for r in A if r.get("podtverzhden") != "нет"]
    print(f"наших {len(A)} (основной раздел {len(A_osn)}), в старом {len(B)}")
    kl = lambda r: _norm(r["tekst"])[:80]
    po_a = {}
    for r in A_osn:
        po_a.setdefault(kl(r), []).append(r)
    ne_najdeno, rash = [], Counter()
    primery = {}
    for b in B:
        # пара: сначала автор + текст (одинаковые короткие тексты у разных авторов), потом текст, потом автор + дата
        c = [a for a in po_a.get(kl(b), []) if a["автор"] == b["автор"]] or po_a.get(kl(b))
        if not c:
            # запасной ключ: автор + дата (пустой текст, «Читать целиком» и т.п.)
            c = [a for a in A_osn if a["автор"] == b["автор"] and a["дата"] == b["дата"]]
        if not c:
            ne_najdeno.append(b)
            continue
        a = c[0]
        if a in po_a.get(kl(b), []):  # взятую пару из списка по тексту убираем
            po_a[kl(b)].remove(a)
        for p in ("звёзд", "дата", "автор", "отзывов_у_автора", "изменён", "подтверждён", "посещений", "nepodtv_u_kliniki"):
            if str(a[p]) != str(b[p]):
                rash[p] += 1
                primery.setdefault(p, []).append((b[p], a[p], b["автор"]))
        if _norm(a["tekst"]) != _norm(b["tekst"]):
            rash["tekst"] += 1
            primery.setdefault("tekst", []).append((_norm(b["tekst"])[:90], _norm(a["tekst"])[:90], b["автор"]))
    print(f"старых без пары у нас: {len(ne_najdeno)}; расхождения по полям: {dict(rash)}")
    for p, v in primery.items():
        print(f"  {p}: {v[:3]}")
    for b in ne_najdeno[:5]:
        print(f"  нет у нас: {b['автор']} {b['дата']} {_norm(b['tekst'])[:80]}")
    vid = {kl(b) for b in B}
    lishnie = [a for a in A_osn if kl(a) not in vid and not any(a["автор"] == b["автор"] and a["дата"] == b["дата"] for b in B)]
    print(f"наших (основной раздел) без пары в старом: {len(lishnie)}")
    for a in lishnie[:5]:
        print(f"  лишний: {a['автор']} {a['дата']} {_norm(a['tekst'])[:80]}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "sbor":
        nom = {int(x) for x in a[4].split(",")} if len(a) > 4 else None
        asyncio.run(sbor(a[1], a[2], int(a[3]) if len(a) > 3 else 300, nom))
    elif a[0] == "razbor":
        razbor(a[1], a[2])
    elif a[0] == "sverka":
        sverka(a[1], a[2], a[3])
