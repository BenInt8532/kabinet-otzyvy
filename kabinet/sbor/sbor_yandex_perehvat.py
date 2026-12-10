"""КОПИЯ В КАБИНЕТЕ: источник - исходный скрипт сбора sbor_yandex_perehvat.py (в репозиторий не входит). Сервер кабинета
собирает этим сборщиком (kabinet/sbor_novyh.py; полный сбор два раза в день - 6:00 и 13:00). Код ниже не менялся.

Сборщик отзывов Яндекс Карт ПЕРЕХВАТОМ данных страницы. Отдельный файл.

Зачем: в сбор должны попадать комментарии, а у КАЖДОГО отзыва нужны постоянный номер отзыва и номер автора. Из разметки
страницы (HTML) номер отзыва берётся только у первых ~50 - поэтому берём данные, которые страница сама получает:
  1) встроенные данные: <script type="application/json" class="state-view"> -> ... -> reviewResults.reviews (первая
     порция, до 50 отзывов, в порядке, выбранном на странице; при открытии - «По умолчанию»);
  2) ответы сервера /maps/api/business/fetchReviews (страница сама запрашивает их при прокрутке и смене сортировки,
     порциями по 50). Сборщик ничего сам не запрашивает: только открывает, жмёт сортировку, листает и слушает.
Поля одного отзыва (сверено по сохранённой странице одной клиники): reviewId, author.publicId (= номер в ссылке
/maps/user/<ID>), author.name, author.professionLevel («Знаток города N уровня»), rating, text (полный, без «ещё»),
updatedTime (= datePublished разметки), businessComment.text (полный ответ клиники) и businessComment.updatedTime.

Сортировка: по умолчанию пытаемся включить «По новизне» (переменная SBOR_RANKING: by_time - по новизне, пусто - не
менять). Способ - как в https://github.com/KrivchenkoEgor/yandex-maps-reviews-scraper (MIT): нажать подпись текущей
сортировки, затем пункт «По новизне»; код не копировался, написан заново. Что сортировка включилась, проверяем по адресу
запросов страницы (ranking=by_time в fetchReviews), а не по надписи.

Выход на клинику (<№> - номер строки списка, имена не перезаписываются: занятое -> -2, -3 …):
  <№>-yandex-perehvat.jsonl     - сырьё: {"istochnik": "vstroennye"|"set", "url", "telo"} по строке на порцию
  <№>-yandex.html               - страница после прокрутки (для сверки счётчика)
  <№>-yandex-otzyvy.csv         - отзывы; колонки как nashi5-yandex-otzyvy-s-otvetami-4.csv + время_отзыва,
  время_ответа,
                                  istochnik, poryadok
  <№>-yandex-otvety-kabinet.csv - колонки как nashi5-yandex-otvety-kabinet-4.csv и
  общие на весь список: otzyvy.csv, otvety-kabinet.csv; лог log-<время>.txt со строкой
  «счётчик N, собрано M, с номером отзыва K, с номером автора L, ответов A».

Даты: «дата» = updatedTime[:10] (UTC, как datePublished в прежнем разборе); «дата_ответа» =
businessComment.updatedTime[:10] (UTC; прежний разбор брал дату с экрана - на проверочной клинике расхождений 0 из 92).
tekst - текст, как его написал автор (поле text). Если язык не русский (textLanguage, на проверочной клинике 2 отзыва
kk), страница показывает русский перевод Яндекса - он в колонке perevod_ru (прежний разбор HTML брал в tekst именно
перевод). Автор null - «Анонимный отзыв» (так страница и прежний разбор). publicId пустой у части авторов с именем (на
проверочной клинике 2: профиль без публичной ссылки) - avtor_id пустой: другого номера автора в данных нет.

Проверено вживую на одной клинике (progony/2026-12-02-perehvat-yandex/): счётчик 107 = собрано 107, номер отзыва 107,
номер автора 104, ответов 92, порядок по новизне без нарушений, тексты/звёзды/даты/ответы совпали с прежним сбором
(кроме 2 текстов на казахском - см. выше).

Запуск:
    python -I -X utf8 sbor_yandex_perehvat.py <список .csv> <папка результата> [прокруток=40] python -I -X utf8
    sbor_yandex_perehvat.py --razbor <папка результата>   (только разбор уже собранных .jsonl)
Список: строки «город;клиника;площадка;ссылка» (# - комментарий), берутся только строки площадки yandex. Переменные:
SBOR_OKNO=1 - браузер с окном за краем экрана, SBOR_RANKING (см. выше). Одна вкладка,
один поток: паузы (5-15 с между клиниками, 5 минут после каждой 25-й).
"""
import asyncio
import csv
import json
import os
import random
import re
import sys
import time
from datetime import date
from pathlib import Path

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36")
API = "/maps/api/business/fetchReviews"
STATE_RE = re.compile(r'<script type="application/json" class="state-view">(.*?)</script>', re.S)
SCHETCHIK_RE = re.compile(r'<h2 class="card-section-header__title _wide">\s*(\d+)\s+отзыв')
UR = re.compile(r"Знаток города (\d+) уровня")
NAZVANIYA_SORT = {"by_time": "По новизне"}

POLA = ["город", "клиника", "файл", "автор", "avtor_id", "отзывов_у_автора", "uroven", "звёзд", "дата", "изменён",
        "подтверждён", "посещений", "nepodtv_u_kliniki", "ploshchadka", "tekst", "id_отзыва", "ответ", "дата_ответа",
        "время_отзыва", "время_ответа", "istochnik", "poryadok", "yazyk", "perevod_ru"]
POLA_OTVETY = ["город", "клиника", "файл", "автор", "avtor_id", "дата", "звёзд", "текст", "ответ", "ответ_полный",
               "дата_ответа", "дней", "есть_ответ", "изменён", "изменён_дата"]


def svobodnoe_imya(p: Path) -> Path:
    """Не перезаписывать: если файл есть - имя-2, имя-3 …"""
    if not p.exists():
        return p
    for i in range(2, 1000):
        q = p.with_name(f"{p.stem}-{i}{p.suffix}")
        if not q.exists():
            return q
    raise RuntimeError(f"нет свободного имени для {p}")


# ---------- разбор данных ----------

def najti_review_results(o):
    """Все объекты с ключом reviews (список отзывов с reviewId) внутри JSON - и встроенного, и ответа сервера."""
    najdeno = []

    def obhod(x):
        if isinstance(x, dict):
            rv = x.get("reviews")
            if isinstance(rv, list) and rv and isinstance(rv[0], dict) and "reviewId" in rv[0]:
                najdeno.append(x)
            for v in x.values():
                obhod(v)
        elif isinstance(x, list):
            for v in x:
                obhod(v)
    obhod(o)
    return najdeno


def otzyvy_iz_zapisi(zapis):
    """Из строки jsonl -> (список отзывов, params порции или {}). Встроенные: telo = html-кусок state-view (JSON-строка)."""
    try:
        d = json.loads(zapis["telo"])
    except Exception:
        return [], {}
    out, params = [], {}
    for rr in najti_review_results(d):
        out += rr["reviews"]
        params = rr.get("params") or params
    return out, params


def ranking_iz_url(url):
    m = re.search(r"[?&]ranking=([^&]+)", url or "")
    return m.group(1) if m else ""


def razobrat_kliniku(jsonl: Path, gorod, klinika, fajl, log):
    """jsonl -> (строки отзывов, строки кабинета, сводка). Объединение по reviewId; порядок - по порциям с ranking=by_time,
    если такие есть, иначе по порядку получения."""
    zapisi = [json.loads(s) for s in jsonl.read_text(encoding="utf-8").splitlines() if s.strip()]
    po_id, poryadok, istochniki, konflikty = {}, {}, {}, []
    est_by_time = any(z.get("istochnik") == "set" and ranking_iz_url(z.get("url")) == "by_time" for z in zapisi)
    n_counter_params = None
    for z in zapisi:
        if "telo" not in z:
            continue
        rv, params = otzyvy_iz_zapisi(z)
        if params.get("count") is not None:
            n_counter_params = params.get("count")
        rank = ranking_iz_url(z.get("url")) if z.get("istochnik") == "set" else "vstroennye(по умолчанию)"
        for i, r in enumerate(rv):
            rid = r.get("reviewId")
            if not rid:
                continue
            if rid in po_id:
                a, b = po_id[rid], r
                for k in ("text", "rating", "updatedTime"):
                    if a.get(k) != b.get(k):
                        konflikty.append((rid, k))
                if (a.get("businessComment") or {}).get("text") != (b.get("businessComment") or {}).get("text"):
                    konflikty.append((rid, "businessComment"))
            po_id[rid] = r
            istochniki.setdefault(rid, set()).add(z.get("istochnik"))
            if rid not in poryadok and (not est_by_time or rank == "by_time"):
                mp = re.search(r"[?&]page=(\d+)", z.get("url") or "") if z.get("istochnik") == "set" else None
                stranica = int(mp.group(1)) if mp else 1
                poryadok[rid] = (stranica - 1) * 50 + i + 1
    rows, kab = [], []
    klinika_bez_nomera = re.sub(r"^\d+ ", "", klinika)
    for rid, r in sorted(po_id.items(), key=lambda kv: poryadok.get(kv[0], 10 ** 6)):
        a = r.get("author") or {}
        ur = UR.search(a.get("professionLevel") or a.get("rtb") or "")
        bc = r.get("businessComment") or {}
        otvet = (bc.get("text") or "").strip()
        d_otz = (r.get("updatedTime") or "")[:10]
        d_otv = (bc.get("updatedTime") or "")[:10] if otvet else ""
        rating = r.get("rating")
        tekst = (r.get("text") or "").strip()
        # автор null - на странице «Анонимный отзыв» (так же записано в прежнем разборе)
        imya = a.get("name") or ("" if r.get("author") else "Анонимный отзыв")
        yazyk = r.get("textLanguage") or ""
        perevod = ((r.get("textTranslations") or {}).get("ru") or "").strip() if yazyk and yazyk != "ru" else ""
        rows.append({"город": gorod, "клиника": klinika, "файл": fajl, "автор": imya,
                     "avtor_id": a.get("publicId") or "", "отзывов_у_автора": "", "uroven": ur.group(1) if ur else "",
                     "звёзд": str(rating) if rating is not None else "", "дата": d_otz, "изменён": "",
                     "подтверждён": "", "посещений": "", "nepodtv_u_kliniki": "", "ploshchadka": "yandex",
                     "tekst": tekst, "id_отзыва": rid, "ответ": otvet, "дата_ответа": d_otv,
                     "время_отзыва": r.get("updatedTime") or "", "время_ответа": (bc.get("updatedTime") or "") if otvet else "",
                     "istochnik": "+".join(sorted(istochniki[rid])), "poryadok": poryadok.get(rid, ""),
                     "yazyk": yazyk, "perevod_ru": perevod})
        est = bool(otvet and d_otv)
        dnej = (date.fromisoformat(d_otv) - date.fromisoformat(d_otz)).days if est and d_otz else ""
        kab.append({"город": gorod, "клиника": klinika_bez_nomera, "файл": fajl, "автор": imya,
                    "avtor_id": a.get("publicId") or "", "дата": d_otz, "звёзд": str(rating) if rating is not None else "",
                    "текст": tekst, "ответ": otvet if est else "", "ответ_полный": otvet if est else "",
                    "дата_ответа": d_otv if est else "", "дней": dnej, "есть_ответ": int(est), "изменён": 0,
                    "изменён_дата": ""})
    svodka = {"sobrano": len(rows), "s_id": sum(1 for x in rows if x["id_отзыва"]),
              "s_avtorom": sum(1 for x in rows if x["avtor_id"]), "otvetov": sum(1 for x in rows if x["ответ"]),
              "konfliktov": len(konflikty), "konflikty": konflikty[:5], "count_params": n_counter_params,
              "by_time": est_by_time}
    return rows, kab, svodka


def zapisat_csv(put: Path, polya, rows):
    put = svobodnoe_imya(put)
    with open(put, "w", encoding="utf-8-sig", newline="") as o:
        w = csv.DictWriter(o, fieldnames=polya, delimiter=";")
        w.writeheader()
        w.writerows(rows)
    return put


def schetchik_html(html):
    m = SCHETCHIK_RE.search(html or "")
    return int(m.group(1)) if m else None


# ---------- сбор ----------

async def vklyuchit_sortirovku(page, ranking, log):
    """Нажать подпись текущей сортировки, затем пункт нужной. True - клики прошли (включилась ли - проверяется по сети)."""
    nazvanie = NAZVANIYA_SORT.get(ranking)
    if not nazvanie:
        log.write(f"  сортировка «{ranking}»: название пункта неизвестно, не меняю\n")
        return False
    for podpis in ["По умолчанию", "По новизне", "По рейтингу"]:
        el = page.get_by_text(podpis, exact=True).first
        try:
            if await el.is_visible(timeout=1500):
                await el.click(timeout=3000)
                await page.wait_for_timeout(1500)
                break
        except Exception:
            continue
    else:
        log.write("  сортировка: подпись текущей сортировки не найдена\n")
        return False
    punkt = page.get_by_text(nazvanie, exact=True)
    try:
        n = await punkt.count()
        for i in range(n - 1, -1, -1):  # пункт меню обычно последний из найденных (первый - сама подпись, если уже выбрана)
            e = punkt.nth(i)
            if await e.is_visible(timeout=500):
                await e.click(timeout=3000)
                await page.wait_for_timeout(3500)
                log.write(f"  сортировка: нажат пункт «{nazvanie}» (найдено {n})\n")
                return True
    except Exception as e:
        log.write(f"  сортировка: ошибка клика {type(e).__name__}: {str(e)[:120]}\n")
        return False
    log.write(f"  сортировка: пункт «{nazvanie}» не виден\n")
    return False


async def listat(page, skolko, zhdat_vsego, poluchennye, log):
    """Прокрутка списка, пока приходят новые порции (колесо + прокрутка
    прокручиваемых панелей, пауза 1,2 с; стоп после 3 прокруток без изменений или когда собрано не меньше счётчика)."""
    still, last = 0, -1
    for k in range(skolko):
        await page.mouse.wheel(0, 4000)
        await page.evaluate("""() => document.querySelectorAll('*').forEach(e => {
            if (e.scrollHeight > e.clientHeight + 200 && getComputedStyle(e).overflowY.match(/auto|scroll/)) e.scrollTop = e.scrollHeight;
        })""")
        await page.wait_for_timeout(1200)
        n = len(poluchennye())
        if zhdat_vsego and n >= zhdat_vsego:
            log.write(f"  прокрутка: собрано {n} >= счётчика {zhdat_vsego} за {k + 1} прокруток\n")
            return
        still = still + 1 if n == last else 0
        last = n
        if still >= 3:
            log.write(f"  прокрутка: 3 прокрутки без новых отзывов, собрано {n}, прокруток {k + 1}\n")
            return
    log.write(f"  прокрутка: исчерпан лимит {skolko}, собрано {len(poluchennye())}\n")


async def sobrat_kliniku(browser, n, gorod, klinika, url, out, skolko, log):
    fajl = f"{n:03d}-yandex"
    ctx = await browser.new_context(locale="ru-RU", viewport={"width": 1366, "height": 900}, user_agent=UA)
    page = await ctx.new_page()
    zadachi = []

    def na_otvet(r):
        if API in r.url:
            zadachi.append((r.url, r.status, asyncio.ensure_future(r.text())))
    page.on("response", na_otvet)
    jsonl = svobodnoe_imya(out / f"{fajl}-perehvat.jsonl")
    ids = set()

    def poluchennye():
        for _, _, z in zadachi:
            if z.done() and not z.exception():
                try:
                    for r in otzyvy_iz_zapisi({"telo": z.result()})[0]:
                        ids.add(r.get("reviewId"))
                except Exception:
                    pass
        return ids
    try:
        for popytka in range(3):  # заглушка антивируса
            await page.goto(url, timeout=45000, wait_until="domcontentloaded")
            await page.wait_for_timeout(3000)
            if "KlIntermediateFrame" not in await page.content():
                break
            log.write(f"  заглушка антивируса {fajl}, попытка {popytka + 1}\n")
            await page.wait_for_timeout(20000)
        else:
            log.write(f"АНТИВИРУС {fajl} - страница не открылась {url}\n")
            return None
        for _ in range(6):
            if len(await page.inner_text("body")) > 1500:
                break
            await page.wait_for_timeout(2500)
        html0 = await page.content()
        tekst0 = await page.inner_text("body")
        if "подозрительную активность" in tekst0 or "Подтвердите, что запросы отправляли вы" in tekst0:
            log.write(f"КАПЧА {fajl} - останавливаюсь, ничего не сохраняю {url}\n")
            return "kapcha"
        m = STATE_RE.search(html0)
        vstroennye = m.group(1) if m else ""
        vs_rv, vs_params = otzyvy_iz_zapisi({"telo": vstroennye}) if vstroennye else ([], {})
        for r in vs_rv:
            ids.add(r.get("reviewId"))
        sch0 = schetchik_html(html0)
        sch = sch0 if sch0 is not None else vs_params.get("count")
        log.write(f"  встроенные данные: {'есть' if vstroennye else 'НЕТ'}, отзывов {len(vs_rv)}, params {vs_params}; "
                  f"счётчик на странице {sch0}\n")
        ranking = os.environ.get("SBOR_RANKING", "by_time")
        if ranking:
            await vklyuchit_sortirovku(page, ranking, log)
            await page.wait_for_timeout(2000)
        await listat(page, skolko, sch, poluchennye, log)
        await page.wait_for_timeout(2000)
        html = await page.content()
        sch1 = schetchik_html(html)
        (svobodnoe_imya(out / f"{fajl}.html")).write_text(html, encoding="utf-8")
        n_ok = 0
        rankingi = {}
        with open(jsonl, "w", encoding="utf-8") as fa:
            fa.write(json.dumps({"istochnik": "vstroennye", "url": url, "gorod": gorod, "klinika": klinika,
                                 "vremya": time.strftime("%Y-%m-%d %H:%M:%S"), "telo": vstroennye},
                                ensure_ascii=False) + "\n")
            for u, st, z in zadachi:
                try:
                    telo = await asyncio.wait_for(z, 30)
                except Exception as e:
                    fa.write(json.dumps({"istochnik": "set", "url": u, "status": st,
                                         "oshibka": f"{type(e).__name__}: {str(e)[:100]}"}, ensure_ascii=False) + "\n")
                    continue
                n_ok += 1
                rk = ranking_iz_url(u) or "(нет)"
                rankingi[rk] = rankingi.get(rk, 0) + 1
                fa.write(json.dumps({"istochnik": "set", "url": u, "status": st, "telo": telo}, ensure_ascii=False) + "\n")
        log.write(f"  ответов fetchReviews записано {n_ok} из {len(zadachi)}; ranking в запросах: {rankingi}; "
                  f"счётчик после прокрутки {sch1}; файл {jsonl.name}\n")
        return jsonl, (sch1 if sch1 is not None else sch)
    finally:
        log.flush()
        await ctx.close()


def razbor_i_zapis(spisok_klinik, out, log):
    """spisok_klinik: [(n, gorod, klinika, jsonl, schetchik)] -> csv на клинику и общие, строка лога на клинику."""
    vse, vse_kab = [], []
    for n, gorod, klinika, jsonl, sch in spisok_klinik:
        fajl = f"{n:03d}-yandex"
        rows, kab, s = razobrat_kliniku(jsonl, gorod, klinika, fajl, log)
        p1 = zapisat_csv(out / f"{fajl}-otzyvy.csv", POLA, rows)
        p2 = zapisat_csv(out / f"{fajl}-otvety-kabinet.csv", POLA_OTVETY, kab)
        vse += rows
        vse_kab += kab
        polno = "OK" if sch is not None and s["sobrano"] >= sch and s["s_id"] == s["sobrano"] else "НЕ ПОЛНО"
        log.write(f"{polno} {fajl} {klinika}: счётчик {sch if sch is not None else '?'} (в данных {s['count_params']}), "
                  f"собрано {s['sobrano']}, с номером отзыва {s['s_id']}, с номером автора {s['s_avtorom']}, "
                  f"ответов {s['otvetov']}; порядок по новизне: {'да' if s['by_time'] else 'НЕТ'}; "
                  f"расхождений между порциями {s['konfliktov']} {s['konflikty']}; -> {p1.name}, {p2.name}\n")
    if vse:
        p1 = zapisat_csv(out / "otzyvy.csv", POLA, vse)
        p2 = zapisat_csv(out / "otvety-kabinet.csv", POLA_OTVETY, vse_kab)
        log.write(f"итого: собрано {len(vse)}, с номером отзыва {sum(1 for x in vse if x['id_отзыва'])}, "
                  f"с номером автора {sum(1 for x in vse if x['avtor_id'])}, ответов {sum(1 for x in vse if x['ответ'])}"
                  f" -> {p1.name}, {p2.name}\n")


async def main(spisok, out_dir, skolko=40):
    from playwright.async_api import async_playwright
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows = [r for r in csv.reader(open(spisok, encoding="utf-8"), delimiter=";") if r and not r[0].startswith("#")]
    logp = svobodnoe_imya(out / f"log-{time.strftime('%Y%m%d-%H%M')}.txt")
    gotovo = []
    with open(logp, "w", encoding="utf-8") as log:
        async with async_playwright() as p:
            headed = os.environ.get("SBOR_OKNO") == "1"
            browser = await p.chromium.launch(
                headless=not headed, channel=None if headed else "chromium",
                args=["--disable-blink-features=AutomationControlled"]
                     + (["--window-position=-2400,0", "--window-size=1366,900"] if headed else []))
            for n, r in enumerate(rows, 1):
                gorod, klinika, site, url = (r + ["", "", "", ""])[:4]
                if site.strip() != "yandex":
                    continue
                log.write(f"{n:03d} {gorod} | {klinika} | {url}\n")
                try:
                    res = await sobrat_kliniku(browser, n, gorod, klinika, url, out, skolko, log)
                except Exception as e:
                    log.write(f"ОШИБКА {n:03d}-yandex {type(e).__name__}: {str(e)[:200]} {url}\n")
                    res = None
                if res == "kapcha":
                    break
                if res:
                    gotovo.append((n, gorod, klinika, res[0], res[1]))
                log.flush()
                if n < len(rows):
                    await asyncio.sleep(random.uniform(5, 15))
                    if n % 25 == 0:
                        log.write(f"перерыв 5 минут после {n}\n")
                        await asyncio.sleep(300)
            await browser.close()
        razbor_i_zapis(gotovo, out, log)
    print(f"готово: {len(gotovo)} клиник, лог {logp}")


def tolko_razbor(out_dir):
    out = Path(out_dir)
    spisok = []
    for jsonl in sorted(out.glob("*-yandex-perehvat*.jsonl")):
        n = int(jsonl.name[:3])
        pervaya = json.loads(jsonl.read_text(encoding="utf-8").splitlines()[0])
        html = out / f"{n:03d}-yandex.html"
        sch = schetchik_html(html.read_text(encoding="utf-8")) if html.exists() else None
        spisok.append((n, pervaya.get("gorod", ""), pervaya.get("klinika", ""), jsonl, sch))
    logp = svobodnoe_imya(out / f"log-razbor-{time.strftime('%Y%m%d-%H%M')}.txt")
    with open(logp, "w", encoding="utf-8") as log:
        razbor_i_zapis(spisok, out, log)
    print(f"готово: {len(spisok)} файлов, лог {logp}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "--razbor":
        tolko_razbor(a[1])
    else:
        asyncio.run(main(a[0], a[1], int(a[2]) if len(a) > 2 else 40))
