"""Свой сбор новых отзывов модуля (работает сам по себе, без внешних папок).

Сервер собирает сборщиком с перехватом запросов страницы (он собирает и комментарии) - копии в kabinet/sbor/:
sbor_2gis_perehvat.py и sbor_yandex_perehvat.py.

Расписание на сервере: 6:00 и 13:00, оба сбора полные
(сборщик листает всю ленту, удалённые ищутся по каждому сбору, где счётчик = собрано); отдельного недельного сбора нет.
На развитие: при росте числа клиник - неполный ежедневный + полный раз в неделю. Расписание (cron) ставится при
выкладке: строки cron - scripts/raspisanie-cron.example, Планировщик Windows - scripts/raspisanie_windows.ps1.

Запуск: python -m kabinet.sbor_novyh [--klinika kod] [--bez-gigachat | --bez-razbora] [--sbor-polnyj] [--papka PAPKA]
        [--baza PATH] [--kliniki PATH]

По каждой клинике из kliniki.json (ссылки "url_otzyvov" - 2ГИС, "url_yandex" - Яндекс), площадки по очереди, 1 поток:
1. сбор: список «город;клиника;площадка;ссылка» ->
   2ГИС - sbor_2gis_perehvat.py sbor <список> <папка> <прокруток> (NNN-2gis-api.jsonl: ответы сервера отзывов, в т.ч.
   ветки комментариев и раздел «Неподтверждённые»); Яндекс - sbor_yandex_perehvat.py <список> <папка> <прокруток>
   (NNN-yandex-perehvat.jsonl; разбор - тем же скриптом: otzyvy.csv, otvety-kabinet.csv, log-*.txt);
2. разбор 2ГИС: sbor_2gis_perehvat.py razbor <папка> <префикс> -> отзывы (<префикс>.csv: номер отзыва id_2gis, номер
   автора id_avtora, podtverzhden), комментарии (-kommentarii.csv), ответы клиник (-otvety-kabinet.csv, неподтверждённые
   - -otvety-kabinet-nepodtv.csv); строки итога «счётчик …; собрано …» - в лог разбора (по ним - полнота сбора); время
   сбора («собрано») - из записи сборщика (NNN-*.jsonl, поле vremya), не время загрузки;
3. новые: строк нет в базе клиники (дата + звёзды + автор + начало текста), дата не старше 30 дней; строка с пометкой
   «изменён», у автора которой (по номеру автора площадки) в базе ровно один отзыв этой площадки, - не новый отзыв, а
   правка того же: её применяет загрузка ответов;
4. новые -> цепочка GigaChat konvejer_a2_v3.py (PEREZAPUSK=<csv новых>, GIGA_MODEL=GigaChat-3-Ultra, RAZBOR_MX=2000,
   RAZBOR_RP=1.1, OTBOR_DEMO снят), отдельно по площадкам: метка novye-<kod>-<ГГГГММДД-ЧЧММ> (2ГИС) и
   novye-<kod>-<ГГГГММДД-ЧЧММ>-yandex; цепочка пишет konvejer3-<метка>.jsonl в папку KABINET_SBOR_VYHOD (по умолчанию
   data/cepochka; передаётся цепочке переменной CEPOCHKA_VYHOD) (+ .meta.json - модель);
5. импорт новых (importer), темы похвалы v3; имена, номера авторов и номера отзывов - из таблиц сбора
   (avtory.dopolnit_iz_sbora: по номеру отзыва потом привязываются комментарии и ищутся удалённые);
6. ответы клиник на площадке и правки отзывов: otvety_ploshchadki.zagruzit (обе площадки; 2ГИС - и неподтверждённые);
   снятые ответы снимаются, если сбор площадки полный (счётчик = собрано у всех клиник) или задан --sbor-polnyj;
7. комментарии 2ГИС: kabinet.kommentarii.zagruzit («Автор дописал комментарий», комментарий клиники как ответ);
8. удалённые: kabinet.udalennye.zagruzit по таблице и логу сбора - пометка «Отзыв удалён» ставится только у клиники, чей
   сбор полный (счётчик на странице = собрано); там же пометка «Неподтверждённый на 2ГИС» и правки по номеру;
8а. изменённые авторами отзывы (помечены «ждёт разбора» загрузкой правок - этим сбором
   или раньше; демо - нет) -> та же цепочка, метка pererazbor-<kod>-<ГГГГММДД-ЧЧММ>[-yandex]; разбор и черновик - в ту
   же строку базы (importer.importirovat_pererazbor), хозяин и сроки задачи не меняются (pererazobrat);
9. итог по клинике в консоль и в itog.txt: страниц, строк, новых, правок, разобрано, импортировано, ответов,
   комментариев, счётчик / собрано, время сбора, удалённых, ошибки.
Клиника с полем "istochniki" (демо Test Clinic) собирается не по своим ссылкам, а по списку клиник-источников - файл
JSON [{"nazvanie": ..., "url_2gis": ..., "url_yandex": ..., "s_daty": "ГГГГ-ММ-ДД"}] (название - только для лога;
образец - demo/kliniki-istochniki.example.json, свой файл - вне git); путь - поле "istochniki" (от корня кабинета),
KABINET_DEMO_ISTOCHNIKI переопределяет. "s_daty" - дата начала: в демо идут только отзывы источника с этой даты (нет
поля - день первого полного запуска, сборщик сам вписывает его в файл), и не повтор текста отзыва, уже лежащего в
клинике (с любой датой). Каждый источник собирается как клиника, но новые ищутся по базе этой клиники
и ложатся в неё: строки - с её городом и названием, метка цепочки novye-<kod>-<ГГГГММДД-ЧЧММ>-i<N>[-yandex] (N - номер
источника в списке), штат для обезличивания - из отзывов своего источника. Шаги 6-8а для источников не идут (их
таблицы - под названиями источников, с клиникой базы не сопоставляются): ответы, комментарии, удалённые и правки
чужих клиник в демо не переносятся. Нет файла списка - клиника пропускается (в итоге - ошибка).
--bez-gigachat - шаги 1-3 без записи в базу (проверка сбора и отбора).
--bez-razbora - всё, кроме цепочки GigaChat (шаги 4 и 8а) и импорта новых: ответы, комментарии, удалённые пишутся в
базу. --papka - папка прогона: клиники, чьи страницы там уже собраны, заново не собираются (повтор разбора и загрузки).

Скрипты сбора лежат в кабинете (kabinet/sbor/), вызываются питоном KABINET_SBOR_PY с ключом -I; цепочка GigaChat - в
модуле, cepochka/konvejer_a2_v3.py (KABINET_SBOR_CEPOCHKA). Питону сбора нужен playwright (+ браузер: python -m
playwright install chromium) - kabinet/sbor/requirements-sbor.txt.
Настройки (KABINET_*, окружение или .env, как nastrojki): KABINET_SBOR_SKRIPTY - папка скриптов сбора (по умолчанию
kabinet/sbor), KABINET_SBOR_PY - питон для них и для цепочки (по умолчанию тот, что запустил
кабинет), KABINET_SBOR_CEPOCHKA - файл цепочки (по умолчанию
cepochka/konvejer_a2_v3.py), KABINET_SBOR_VYHOD - куда цепочка пишет результаты (по умолчанию data/cepochka),
KABINET_SBOR_PROKRUTOK - прокруток ленты, KABINET_SBOR_PAPKA - куда писать прогоны (по умолчанию data/sbor; в
.gitignore). SBOR_CHERNYJ_YASHCHIK_SEK - «чёрный ящик» сборщика: каждые N секунд трейсбек всех потоков в stderr, по
журналу видно, где стоит зависший сбор (по умолчанию 1200 = 20 минут; 0 - выключено). KABINET_DEMO_ISTOCHNIKI - файл
списка клиник-источников (см. выше).
Всё, что пишется (списки, страницы, таблицы, логи), - в <папка>/<дата-время>/.
"""
from __future__ import annotations

import argparse
import csv
import faulthandler
import json
import os
import re
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from . import avtory, baza, importer, ishodnyj_tekst, izmeneniya, nastrojki, obshchee, otvety_ploshchadki, pohvala

# питон сбора (нужен playwright - kabinet/sbor/requirements-sbor.txt); по умолчанию - питон кабинета,
# другой - через KABINET_SBOR_PY
PO_UMOLCHANIYU = {
    "KABINET_SBOR_SKRIPTY": "kabinet/sbor",
    "KABINET_SBOR_PY": sys.executable,
    "KABINET_SBOR_CEPOCHKA": "cepochka/konvejer_a2_v3.py",
    "KABINET_SBOR_PAPKA": "data/sbor",
    "KABINET_SBOR_VYHOD": "data/cepochka",      # результаты цепочки (konvejer3-<метка>.jsonl, .meta.json, журнал сбоев)
}
# новый сборщик с перехватом (копии в kabinet/sbor/) - имя площадки в файлах -> скрипт
SKRIPTY_SBORA = {"2gis": "sbor_2gis_perehvat.py", "yandex": "sbor_yandex_perehvat.py"}

DNEJ = 30                     # новые - только за последние 30 дней
NACHALO = 200                 # сравнивается начало текста (знаков)
POROG = 0.6                   # сходство начала текста (в базе текст обезличен цепочкой - точного совпадения нет)
# 1 поток: в 2 потока длинная лента 2ГИС обрывается (у одной клиники было 300 из 2374); 300 прокруток - как в полном
# сборе 5 клиник в 1 поток (02.12); KABINET_SBOR_PROKRUTOK переопределяет
POTOKOV, PROKRUTOK = "1", "300"
CEPOCHKA_OKRUZHENIE = {"GIGA_MODEL": "GigaChat-3-Ultra", "RAZBOR_MX": "2000", "RAZBOR_RP": "1.1"}
VREMYA_SBORA, VREMYA_RAZBORA, VREMYA_CEPOCHKI = 3 * 3600, 1800, 3 * 3600   # потолки, с
# столбцы таблицы для цепочки (как отбирает konvejer_a2_v3.py) + площадка строки
POLYA_CEPOCHKI = ["город", "клиника", "файл", "автор", "отзывов_у_автора", "звёзд", "дата", "изменён", "подтверждён",
                  "посещений", "nepodtv_u_kliniki", "tekst", "ploshchadka"]
# (площадка, поле ссылки в kliniki.json, имя в файлах)
PLOSHCHADKI = (("2ГИС", "url_otzyvov", "2gis"),
               ("Яндекс", "url_yandex", "yandex"))
# файл записи сборщика на клинику (NNN - номер строки списка): по нему видно, что клиника собрана, и время сбора
ZAPIS_SBORA = {"2gis": "{n:03d}-2gis-api.jsonl", "yandex": "{n:03d}-yandex-perehvat.jsonl"}
METKI_2GIS = re.compile(r"\s*\d+\s+посещени\w*|\s*Отзыв подтверждён")   # как в цепочке: в базе текст без этих меток


@dataclass(frozen=True)
class Puti:
    skripty: Path
    py: Path
    cepochka: Path
    papka: Path
    vyhod: Path
    prokrutok: str = PROKRUTOK


def puti() -> Puti:
    znacheniya = nastrojki._znacheniya()
    z = {**PO_UMOLCHANIYU, **{k: v for k, v in znacheniya.items() if k in PO_UMOLCHANIYU}}
    p = {k: Path(v) if Path(v).is_absolute() else (nastrojki.KOREN / v).resolve() for k, v in z.items()}
    prokrutok = str(znacheniya.get("KABINET_SBOR_PROKRUTOK") or PROKRUTOK).strip()
    return Puti(p["KABINET_SBOR_SKRIPTY"], p["KABINET_SBOR_PY"], p["KABINET_SBOR_CEPOCHKA"], p["KABINET_SBOR_PAPKA"],
                p["KABINET_SBOR_VYHOD"], prokrutok if prokrutok.isdigit() else PROKRUTOK)


def izmeneniya_v_baze(put_bazy: Path, kod: str, stroki: list[dict]) -> set[int]:
    """Номера строк таблицы 2ГИС (в списке stroki), которые - правка отзыва, уже лежащего в базе: пометка «изменён» и у
    автора в базе ровно один отзыв этой площадки (izmeneniya.nayti_otzyv_avtora). Такие строки - не новые отзывы
    (изменение ловится на том же отзыве; применяет их загрузка ответов). Только чтение базы."""
    if not Path(put_bazy).is_file():
        return set()
    try:
        conn = sqlite3.connect(f"{Path(put_bazy).resolve().as_uri()}?mode=ro", uri=True)
    except sqlite3.Error:
        return set()
    conn.row_factory = sqlite3.Row
    try:
        r = conn.execute("SELECT id FROM kliniki WHERE kod = ?", (kod,)).fetchone()
        if r is None:
            return set()
        # отзывы базы, которые сами стоят в сборе своей строкой, - живые: изменённая запись того же автора - ДРУГОЙ
        # отзыв, она идёт как новый
        indeks: dict[tuple[str, str], list[dict]] = {}
        for b in conn.execute("SELECT id, data, zvezd, avtor, tekst FROM otzyvy WHERE klinika_id = ? AND ploshchadka = '2ГИС' "
                              "AND demo = 0", (r["id"],)):
            indeks.setdefault((str(b["data"] or "")[:10], _zvezd(b["zvezd"])), []).append(dict(b))
        zhivye = {b["id"] for s in stroki if s.get("ploshchadka") == "2ГИС" for b in sovpadeniya_v_baze(s, indeks)}
        itog = set()
        for i, s in enumerate(stroki):
            # автор - по номеру автора площадки (avtor_id; 2ГИС - id_avtora нового сборщика), не по имени; номера автора
            # в строке нет - правкой строка не считается, идёт как новая
            if s.get("ploshchadka") == "2ГИС" and str(s.get("изменён") or "").strip() == "1" and \
                    izmeneniya.nayti_otzyv_avtora(conn, r["id"], "2ГИС", s.get("avtor_id"), isklyuchit=zhivye,
                                                  data_pravki=s.get("дата")) is not None:
                itog.add(i)
        return itog
    except sqlite3.Error:
        return set()
    finally:
        conn.close()


# --- отбор новых -------------------------------------------------------------------------------------------------

def _chist(t) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()


def _tekst_dlya_sravneniya(t) -> str:
    return _chist(METKI_2GIS.sub("", str(t or ""))).casefold()[:NACHALO]


def _zvezd(z) -> str:
    s = str(z if z is not None else "").strip()
    return s[:-2] if s.endswith(".0") else s


def sovpadeniya_v_baze(stroka: dict, bazovye: dict[tuple[str, str], list[dict]]) -> list[dict]:
    """Отзывы базы, которыми является строка таблицы: та же дата и звёзды, автор совпадает (если известен с обеих
    сторон), начало текста совпадает или похоже (SequenceMatcher >= POROG)."""
    avtor = _chist(stroka.get("автор")).casefold()
    tekst = _tekst_dlya_sravneniya(stroka.get("tekst"))
    itog = []
    for b in bazovye.get((str(stroka.get("дата") or "")[:10], _zvezd(stroka.get("звёзд"))), []):
        b_avtor = _chist(b.get("avtor")).casefold()
        if avtor and b_avtor and avtor != b_avtor:
            continue
        b_tekst = _tekst_dlya_sravneniya(b.get("tekst"))
        if tekst == b_tekst or SequenceMatcher(None, tekst, b_tekst).ratio() >= POROG:
            itog.append(b)
    return itog


def est_v_baze(stroka: dict, bazovye: dict[tuple[str, str], list[dict]]) -> bool:
    """Строка таблицы уже есть в базе (sovpadeniya_v_baze не пуст)."""
    return bool(sovpadeniya_v_baze(stroka, bazovye))


def otobrat_novye(stroki: list[dict], bazovye: list[dict], segodnya: date, dnej: int = DNEJ) -> list[dict]:
    """Строки таблиц сбора, которых нет в базе (bazovye: {data, zvezd, avtor, tekst}), за последние dnej дней.

    Копии одного отзыва в таблице (2ГИС показывает карточку несколько раз) - одна строка (автор, дата, начало текста).
    """
    indeks: dict[tuple[str, str], list[dict]] = {}
    for b in bazovye:
        indeks.setdefault((str(b.get("data") or "")[:10], _zvezd(b.get("zvezd"))), []).append(b)
    s_daty = (segodnya - timedelta(days=dnej)).isoformat()
    vidno, itog = set(), []
    for r in stroki:
        data = str(r.get("дата") or "")[:10]
        if not data or data < s_daty:
            continue
        k = (_chist(r.get("автор")), data, str(r.get("tekst") or "")[:200])
        if k in vidno:
            continue
        vidno.add(k)
        if not est_v_baze(r, indeks):
            itog.append(r)
    return itog


def otzyvy_bazy(put_bazy: Path, kod: str) -> list[dict]:
    """Отзывы клиники из базы (без демо) - только чтение; нет базы или таблиц - пусто."""
    if not Path(put_bazy).is_file():
        return []
    try:
        conn = sqlite3.connect(f"{Path(put_bazy).resolve().as_uri()}?mode=ro", uri=True)
    except sqlite3.Error:
        return []
    try:
        return [{"data": r[0], "zvezd": r[1], "avtor": r[2], "tekst": r[3]} for r in conn.execute(
            "SELECT o.data, o.zvezd, o.avtor, o.tekst FROM otzyvy o JOIN kliniki k ON k.id = o.klinika_id "
            "WHERE k.kod = ? AND o.demo = 0", (kod,))]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


# --- таблицы ------------------------------------------------------------------------------------------------------

def chitat_tablicu(put: Path) -> list[dict]:
    if not put.is_file():
        return []
    csv.field_size_limit(10 ** 9)
    with open(put, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def pisat_tablicu(put: Path, stroki: list[dict]) -> None:
    with open(put, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=POLYA_CEPOCHKI, delimiter=";", extrasaction="ignore")
        w.writeheader()
        w.writerows(stroki)


def v_format_cepochki(r: dict, klinika: dict, ploshchadka: str) -> dict:
    """Строка таблицы разбора -> строка для цепочки: город и клиника - из kliniki.json (по ним цепочка отбирает)."""
    s = {p: str(r.get(p) or "") for p in POLYA_CEPOCHKI}
    # номер автора площадки (Яндекс: /maps/user/<ID>) - не для цепочки (в её файл не пишется, POLYA_CEPOCHKI), а для
    # базы: avtory.dopolnit_iz_sbora кладёт его в otzyvy.avtor_id (связь авторов - по номеру)
    # номер отзыва площадки (новые сборщики с перехватом: 2ГИС - id_2gis, Яндекс - id_отзыва) и номер автора 2ГИС
    # (id_avtora) - тоже только для базы (otzyvy.nomer_otzyva, otzyvy.avtor_id); по номеру отзыва ищутся удалённые
    # (kabinet/udalennye.py)
    s.update({"город": klinika.get("gorod", ""), "клиника": klinika["nazvanie"], "дата": s["дата"][:10],
              "ploshchadka": ploshchadka,
              "avtor_id": str(r.get("avtor_id") or r.get("id_avtora") or "").strip(),
              "nomer_otzyva": nomer_iz_stroki(r)})
    return s


KOLONKI_NOMERA = ("id_2gis", "id_отзыва")          # номер отзыва площадки в таблицах новых сборщиков


def nomer_iz_stroki(r: dict) -> str:
    """Номер отзыва площадки из строки таблицы сбора (колонки KOLONKI_NOMERA); нет - ''."""
    for k in KOLONKI_NOMERA:
        z = str(r.get(k) or "").strip()
        if z:
            return z
    return ""


def nomer_stranicy(fajl: str) -> int:
    """'003-2gis' -> 3 (номер строки списка сбора); непонятно - 0."""
    m = re.match(r"^(\d+)-", str(fajl or ""))
    return int(m.group(1)) if m else 0


# --- клиники-источники (демо Test Clinic) -----------------------------------------------------------------------

def _cel(k: dict) -> dict:
    """Клиника базы, куда идут отзывы записи обхода: у клиники-источника - клиника с полем "istochniki", иначе сама."""
    return k.get("v_kliniku") or k


def fajl_istochnikov(klinika: dict) -> Path | None:
    """Файл списка клиник-источников клиники: KABINET_DEMO_ISTOCHNIKI, иначе поле "istochniki" (путь от корня кабинета).
    Нет поля - None (клиника собирается по своим ссылкам)."""
    if not str(klinika.get("istochniki") or "").strip():
        return None
    put = (str(nastrojki._znacheniya().get("KABINET_DEMO_ISTOCHNIKI") or "").strip()
           or str(klinika["istochniki"]).strip())
    p = Path(put)
    return p if p.is_absolute() else (nastrojki.KOREN / p).resolve()


def _data_ili_pusto(z) -> str:
    """'ГГГГ-ММ-ДД' (дата из поля s_daty списка источников) или '' - нет поля или не дата."""
    s = str(z or "").strip()[:10]
    try:
        return date.fromisoformat(s).isoformat()
    except ValueError:
        return ""


def razvernut_istochniki(kliniki: list[dict], segodnya: date | None = None,
                         zapisat_daty: bool = False) -> tuple[list[dict], dict[str, str]]:
    """Список обхода сбора: клиника без поля "istochniki" - как есть; с полем - по записи на каждый источник из её
    файла: kod <kod>-i<N>, ссылки url_2gis / url_yandex -> url_otzyvov / url_yandex, v_kliniku - сама клиника,
    suffiks i<N> (хвост метки цепочки), s_daty - дата начала: в демо идут только отзывы источника с этой даты (поле
    "s_daty" записи списка; нет - сегодня, т.е. день первого запуска). zapisat_daty - вписать эту дату в файл списка
    тем источникам, у которых её не было (полный сбор; проверка --bez-gigachat файл не меняет).
    -> (обход, {kod клиники: ошибка чтения или записи списка})."""
    segodnya = segodnya or obshchee.seychas().date()
    obhod: list[dict] = []
    oshibki: dict[str, str] = {}
    for k in kliniki:
        f = fajl_istochnikov(k)
        if f is None:
            obhod.append(k)
            continue
        try:
            spisok = json.loads(f.read_text(encoding="utf-8"))
            if not isinstance(spisok, list):
                raise ValueError("ожидался список")
        except (OSError, ValueError) as e:
            oshibki[k["kod"]] = f"список клиник-источников {f.name}: {type(e).__name__}"
            continue
        bez_daty = False
        for n, ist in enumerate(spisok, 1):
            if not isinstance(ist, dict):
                continue
            s_daty = _data_ili_pusto(ist.get("s_daty"))
            if not s_daty:
                s_daty = ist["s_daty"] = segodnya.isoformat()
                bez_daty = True
            obhod.append({"kod": f"{k['kod']}-i{n}", "nazvanie": str(ist.get("nazvanie") or f"источник {n}").strip(),
                          "gorod": "", "url_otzyvov": str(ist.get("url_2gis") or "").strip(),
                          "url_yandex": str(ist.get("url_yandex") or "").strip(), "v_kliniku": k, "suffiks": f"i{n}",
                          "s_daty": s_daty})
        if bez_daty and zapisat_daty:
            try:
                f.write_text(json.dumps(spisok, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            except OSError as e:
                oshibki[k["kod"]] = f"список клиник-источников {f.name}: дата начала не записана: {type(e).__name__}"
    return obhod, oshibki


def tolko_novye_istochnika(novye: list[dict], s_daty: str, bazovye: list[dict]) -> tuple[list[dict], int, int]:
    """Источник демо: из новых - только с даты начала s_daty; и не тот же текст, что у отзыва клиники в базе с любой
    датой (в демо-наборе даты сдвинуты - совпадение по дате его не ловит; начало текста похоже, SequenceMatcher >=
    POROG). -> (оставшиеся, отброшено датой, отброшено как уже бывший текст)."""
    s_dati = [r for r in novye if str(r.get("дата") or "")[:10] >= s_daty]
    teksty = [t for t in (_tekst_dlya_sravneniya(b.get("tekst")) for b in bazovye) if t]
    itog = []
    for r in s_dati:
        t = _tekst_dlya_sravneniya(r.get("tekst"))
        if t and any(t == b or SequenceMatcher(None, t, b).ratio() >= POROG for b in teksty):
            continue
        itog.append(r)
    return itog, len(novye) - len(s_dati), len(s_dati) - len(itog)


# --- запуск -------------------------------------------------------------------------------------------------------

# -I (изолированный режим) не читает PYTHONIOENCODING, поэтому вывод шел в кодировке Windows (cp1251) и строка «счётчик
# / собрано» в логе разбора 2ГИС не читалась: сбор 2ГИС всегда считался неполным, «Отзыв удалён» не ставился. -X utf8 -
# флаг командной строки, его -I не отключает
PY_FLAGI = ("-I", "-X", "utf8")


def _zapusk(komanda: list, log_put: Path, env: dict | None = None, cwd: Path | None = None,
            timeout: int | None = None) -> tuple[int, str]:
    """Запускает команду, полный вывод - в свой лог (UTF-8: сборщики печатают названия клиник). -> (код, описание сбоя)."""
    komanda = [str(c) for c in komanda]
    env = {**(os.environ if env is None else env), "PYTHONIOENCODING": "utf-8"}
    with open(log_put, "w", encoding="utf-8") as log:
        log.write("команда: " + " ".join(komanda) + "\n\n")
        log.flush()
        try:
            r = subprocess.run(komanda, stdout=log, stderr=subprocess.STDOUT, env=env,
                               cwd=str(cwd) if cwd else None, timeout=timeout)
        except (OSError, subprocess.SubprocessError) as e:
            log.write(f"\nсбой запуска: {type(e).__name__}: {e}\n")
            return -1, type(e).__name__
    return r.returncode, ""


def _oshibka_zapuska(chto: str, kod: int, sboj: str) -> str:
    """Строка ошибки шага: «<что>: код <код>[ <сбой запуска>]»."""
    return f"{chto}: код {kod}{' ' + sboj if sboj else ''}"


def _oshibka_vsem(itogi: dict, chto: str, e: Exception) -> None:
    """Шаг упал целиком - ошибка в итог каждой клиники."""
    for it in itogi.values():
        it["oshibki"].append(f"{chto}: {type(e).__name__}: {e}")


def zapisat_meta(fajl_cepochki: Path, okr: dict) -> None:
    """Рядом с файлом результата цепочки - konvejer3-<метка>.meta.json: модель и версия промпта «Разбор», с которыми шёл
    прогон (цепочка их в запись не пишет; импорт берёт отсюда). Версия промпта - из RAZBOR, если он задан окружением
    (иначе цепочка взяла свой по умолчанию - версию не пишем)."""
    razbor = str(okr.get("RAZBOR") or "")
    m = re.search(r"(v\d+[a-z0-9-]*)", razbor)
    meta = {"model": str(okr.get("GIGA_MODEL") or CEPOCHKA_OKRUZHENIE["GIGA_MODEL"])}
    if m:
        meta["prompt_versiya"] = m.group(1).removesuffix(".txt")
    try:
        importer.put_meta(fajl_cepochki).write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass                       # не записалось - импорт поставит «неизвестно», сбор не падает


def _novaya_papka(koren: Path) -> Path:
    s = obshchee.seychas()
    papka = koren / s.strftime("%Y-%m-%d_%H%M")
    if papka.exists():
        papka = koren / s.strftime("%Y-%m-%d_%H%M%S")
    papka.mkdir(parents=True, exist_ok=True)
    return papka


def _strok_v_fajle(f: Path) -> int:
    if not f.is_file():
        return 0
    return sum(1 for s in f.read_text(encoding="utf-8", errors="replace").splitlines() if s.strip())


# --- записи и логи нового сборщика ----------------------------------------------------------------------------------

def vremya_sbora(zapis: Path) -> str:
    """Когда собрана клиника («собрано» - время сбора, а не загрузки): поле vremya первой строки записи сборщика
    (NNN-2gis-api.jsonl / NNN-yandex-perehvat.jsonl, «ГГГГ-ММ-ДД ЧЧ:ММ:СС» по часам компьютера сбора) ->
    «ГГГГ-ММ-ДДTЧЧ:ММ:СС»; нет файла или поля - ''."""
    try:
        with open(zapis, encoding="utf-8") as f:
            pervaya = json.loads(f.readline() or "{}")
    except (OSError, ValueError):
        return ""
    v = str(pervaya.get("vremya") or "").strip() if isinstance(pervaya, dict) else ""
    return v.replace(" ", "T", 1) if re.match(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}", v) else ""


def s_vremenem_sbora(vhod: list[Path], vyhod: Path, vremena: dict[str, str]) -> int:
    """Таблицы ответов или комментариев (одного вида) -> одна таблица с колонкой «собрано» по колонке «файл»
    (otvety_ploshchadki и kommentarii считают дни сверки от неё). Возвращает число строк."""
    stroki, polya = [], []
    for put in vhod:
        for r in chitat_tablicu(put):
            for k in r:
                if k not in polya:
                    polya.append(k)
            stroki.append(r)
    if "собрано" not in polya:
        polya.append("собрано")
    for r in stroki:
        r["собрано"] = r.get("собрано") or vremena.get(str(r.get("файл") or "").strip(), "")
    with open(vyhod, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=polya, delimiter=";", extrasaction="ignore")
        w.writeheader()
        w.writerows(stroki)
    return len(stroki)


def log_polnoty(papka: Path, imya: str) -> Path | None:
    """Лог со строками «счётчик / собрано» (по ним udalennye решает, полный ли сбор): 2ГИС - вывод разбора
    (log-razbor-2gis.txt в папке прогона), Яндекс - log-ГГГГММДД-ЧЧММ*.txt сборщика в папке страниц (последний)."""
    if imya == "2gis":
        f = papka / "log-razbor-2gis.txt"
        return f if f.is_file() else None
    logi = sorted((papka / "stranicy-yandex").glob("log-2*.txt"))
    return logi[-1] if logi else None


# --- запуск -------------------------------------------------------------------------------------------------------

def _novyj_itog(k: dict, bez_gigachat: bool, bez_razbora: bool) -> dict:
    return {"kod": k["kod"], "nazvanie": k["nazvanie"], "stranic": 0, "strok": 0, "novyh": 0, "pravok": 0,
            "razobrano": 0, "importirovano": 0, "pohvala": 0, "otvetov": 0, "izmeneno": 0, "kommentariev": 0,
            "udaleno": 0, "pererazobrano": 0, "sbor": {}, "oshibki": [], "bez_gigachat": bez_gigachat, "bez_razbora": bez_razbora}


def sobrat(kody: list[str] | None = None, bez_gigachat: bool = False, put_bazy=None,
           put_klinik=None, chat_pohvaly=None, sbor_polnyj: bool = False, bez_razbora: bool = False,
           papka=None) -> tuple[list[dict], Path | None]:
    """Весь прогон; -> (итоги по клиникам, папка прогона). Клиник с такими кодами нет - ([], None).

    chat_pohvaly - функция chat для узла тем похвалы (pohvala.razmetit_novye); None - GigaChat (тесты подставляют заглушку).
    sbor_polnyj - оператор ручается, что сбор полный (загрузка ответов снимает пропавшие ответы); без него сбор площадки
    считается полным, если у всех её клиник счётчик на странице = собрано (лог сборщика). Удалённые отзывы - только по
    полноте из лога (kabinet/udalennye.py).
    bez_razbora - без цепочки GigaChat и импорта новых; ответы, комментарии, удалённые пишутся в базу.
    papka - папка прогона: уже собранные там клиники заново не собираются.
    """
    from . import kommentarii, udalennye

    n = nastrojki.poluchit()
    p = puti()
    put_bazy = Path(put_bazy) if put_bazy else n.baza
    konfig = json.loads((Path(put_klinik) if put_klinik else n.kliniki).read_text(encoding="utf-8"))
    kliniki = [k for k in konfig if not kody or k["kod"] in kody]
    if not kliniki:
        return [], None
    if papka:
        papka = Path(papka)
        papka.mkdir(parents=True, exist_ok=True)
    else:
        papka = _novaya_papka(p.papka)
    seychas = obshchee.seychas()
    metka_vremeni = seychas.strftime("%Y%m%d-%H%M")
    # клиника с полем "istochniki" (демо) собирается по клиникам-источникам: в обходе - они, итог - и по клинике
    obhod, oshibki_istochnikov = razvernut_istochniki(kliniki, seychas.date(), zapisat_daty=not bez_gigachat)
    itogi = {k["kod"]: _novyj_itog(k, bez_gigachat, bez_razbora) for k in obhod}
    for k in obhod:
        if k.get("v_kliniku"):
            itogi[k["kod"]]["nazvanie"] = f"{k['nazvanie']} -> {k['v_kliniku']['nazvanie']}"
    s_istochnikami = [k for k in kliniki if fajl_istochnikov(k) is not None]
    for k in s_istochnikami:
        itogi[k["kod"]] = _novyj_itog(k, bez_gigachat, bez_razbora)
        if k["kod"] in oshibki_istochnikov:
            itogi[k["kod"]]["oshibki"].append(oshibki_istochnikov[k["kod"]])
    stroki: dict[str, list[dict]] = {k["kod"]: [] for k in obhod}
    # по площадке: таблица отзывов, ответов, комментариев, лог полноты, полный ли сбор
    sobrano: dict[str, dict] = {}

    okr_sbora = {k: v for k, v in os.environ.items() if k not in ("SBOR_PROSHLYJ", "SBOR_SORT", "SBOR_SORT_2GIS",
                                                                  "SBOR_RAZVEDKA_SORT", "SBOR_KLIK_KOMM")}
    okr_sbora["SBOR_OKNO"] = "1"
    for ploshchadka, pole, imya in PLOSHCHADKI:
        spisok = [k for k in obhod if str(k.get(pole) or "").strip()]
        if not spisok:
            continue
        f_spisok = papka / f"spisok-{imya}.csv"
        with open(f_spisok, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, delimiter=";")
            for k in spisok:
                w.writerow([k.get("gorod", ""), k["nazvanie"], imya, str(k[pole]).strip()])
        stranicy = papka / f"stranicy-{imya}"
        skript = p.skripty / SKRIPTY_SBORA[imya]
        zapisi = [stranicy / ZAPIS_SBORA[imya].format(n=i) for i in range(1, len(spisok) + 1)]
        # 1. сбор (повторный прогон в ту же папку: всё уже собрано - сборщик не запускается)
        if not all(z.is_file() for z in zapisi):
            komanda = ([p.py, *PY_FLAGI, skript, "sbor", f_spisok, stranicy, p.prokrutok] if imya == "2gis"
                       else [p.py, *PY_FLAGI, skript, f_spisok, stranicy, p.prokrutok])
            kod, sboj = _zapusk(komanda, papka / f"log-sbor-{imya}.txt", env=okr_sbora, timeout=VREMYA_SBORA)
            if kod != 0:
                for k in spisok:
                    itogi[k["kod"]]["oshibki"].append(_oshibka_zapuska(f"сбор {ploshchadka}", kod, sboj))
        vremena: dict[str, str] = {}
        for i, (k, z) in enumerate(zip(spisok, zapisi), 1):
            if z.is_file():
                itogi[k["kod"]]["stranic"] += 1
                vremena[f"{i:03d}-{imya}"] = vremya_sbora(z)
                itogi[k["kod"]]["sbor"]["vremya_" + imya] = vremena[f"{i:03d}-{imya}"]
            else:
                itogi[k["kod"]]["oshibki"].append(f"страница {ploshchadka} не собрана")
        if not vremena:
            continue
        # 2. разбор: 2ГИС - отдельным шагом (строки итога «счётчик / собрано» - в лог разбора); Яндекс разобран сборщиком
        if imya == "2gis":
            prefiks = papka / "tablica-2gis"
            kod, sboj = _zapusk([p.py, *PY_FLAGI, skript, "razbor", stranicy, prefiks], papka / "log-razbor-2gis.txt",
                                timeout=VREMYA_RAZBORA)
            if kod != 0:
                for k in spisok:
                    itogi[k["kod"]]["oshibki"].append(_oshibka_zapuska(f"разбор {ploshchadka}", kod, sboj))
            tablica = Path(f"{prefiks}.csv")
            otvety = [Path(f"{prefiks}-otvety-kabinet.csv"), Path(f"{prefiks}-otvety-kabinet-nepodtv.csv")]
            komm = Path(f"{prefiks}-kommentarii.csv")
        else:
            tablica = stranicy / "otzyvy.csv"
            otvety, komm = [stranicy / "otvety-kabinet.csv"], None
        log = log_polnoty(papka, imya)
        polnota = udalennye.polnota_iz_loga(log.read_text(encoding="utf-8", errors="replace")) if log else {}
        for i, k in enumerate(spisok, 1):
            if polnota.get(f"{i:03d}-{imya}"):
                itogi[k["kod"]]["sbor"][imya] = polnota[f"{i:03d}-{imya}"]
        s = sobrano[ploshchadka] = {
            "tablica": tablica, "log": log, "otvety": papka / f"otvety-{imya}.csv", "kommentarii": None,
            # полный сбор площадки: у каждой собранной клиники счётчик на странице = собрано
            "polnyj": bool(vremena) and all((polnota.get(f) or {}).get("polnyj") for f in vremena)}
        s_vremenem_sbora([f for f in otvety if f.is_file()], s["otvety"], vremena)
        if komm is not None and komm.is_file():
            s["kommentarii"] = papka / f"kommentarii-{imya}.csv"
            s_vremenem_sbora([komm], s["kommentarii"], vremena)
            po_fajlam: dict[str, int] = {}
            for r in chitat_tablicu(s["kommentarii"]):
                po_fajlam[str(r.get("файл") or "")] = po_fajlam.get(str(r.get("файл") or ""), 0) + 1
            for i, k in enumerate(spisok, 1):
                itogi[k["kod"]]["kommentariev"] += po_fajlam.get(f"{i:03d}-{imya}", 0)
        for r in chitat_tablicu(tablica):
            nomer = nomer_stranicy(r.get("файл"))
            if 1 <= nomer <= len(spisok):
                k = spisok[nomer - 1]
                # источник демо - город и название клиники базы (по ним цепочка отбирает строки)
                stroki[k["kod"]].append(v_format_cepochki(r, _cel(k), ploshchadka))

    zapuskov_cepochki = 0
    novye_istochnikov: dict[str, list[dict]] = {}     # источник демо -> его отобранные новые строки
    for k in obhod:
        it, vse, cel = itogi[k["kod"]], stroki[k["kod"]], _cel(k)
        it["strok"] = len(vse)
        pravki = izmeneniya_v_baze(put_bazy, cel["kod"], vse)        # правки отзывов из базы - не новые (шаг 6)
        it["pravok"] = len(pravki)
        bazovye = otzyvy_bazy(put_bazy, cel["kod"])
        novye = otobrat_novye([r for i, r in enumerate(vse) if i not in pravki], bazovye, seychas.date())
        if k.get("v_kliniku"):        # источник демо: только с даты начала и не повтор текста из базы
            novye, it["do_daty"], it["dublej"] = tolko_novye_istochnika(novye, k["s_daty"], bazovye)
            novye_istochnikov[k["kod"]] = novye
        it["novyh"] = len(novye)
        if not novye:
            continue
        f_vse = papka / f"vse-{k['kod']}.csv"      # все отзывы клиники: по ним цепочка узнаёт штат (обезличивание)
        pisat_tablicu(f_vse, vse)
        for ploshchadka, _pole, imya in PLOSHCHADKI:
            chast = [r for r in novye if r["ploshchadka"] == ploshchadka]
            if not chast:
                continue
            f_novye = papka / f"novye-{k['kod']}-{imya}.csv"
            pisat_tablicu(f_novye, chast)
            if bez_gigachat or bez_razbora:
                continue
            # источник демо: файл - на клинику базы (его читает импорт), хвост i<N> - чтобы источники не совпали
            metka = (f"novye-{cel['kod']}-{metka_vremeni}" + (f"-{k['suffiks']}" if k.get("suffiks") else "")
                     + ("-yandex" if imya == "yandex" else ""))
            okr = {kl: v for kl, v in os.environ.items() if kl != "OTBOR_DEMO"}
            okr.update(CEPOCHKA_OKRUZHENIE, PEREZAPUSK=str(f_novye), CEPOCHKA_VYHOD=str(p.vyhod))
            kod, sboj = _zapusk([p.py, *PY_FLAGI, p.cepochka, f_vse, cel.get("gorod", ""), cel["nazvanie"], str(len(vse)), metka],
                                papka / f"log-cepochka-{k['kod']}-{imya}.txt", env=okr, cwd=p.cepochka.parent,
                                timeout=VREMYA_CEPOCHKI)
            zapuskov_cepochki += 1
            fajl_cepochki = p.vyhod / f"konvejer3-{metka}.jsonl"
            zapisat_meta(fajl_cepochki, okr)
            if kod != 0:
                it["oshibki"].append(_oshibka_zapuska(f"цепочка {ploshchadka}", kod, sboj))
            it["razobrano"] += _strok_v_fajle(fajl_cepochki)
    # итог клиники с источниками - сумма по её источникам (импорт и темы похвалы ниже пишутся в него же)
    for k in obhod:
        if k.get("v_kliniku"):
            cel_it = itogi[k["v_kliniku"]["kod"]]
            for pole in ("stranic", "strok", "novyh", "pravok", "razobrano", "kommentariev"):
                cel_it[pole] += itogi[k["kod"]][pole]
            for pole in ("do_daty", "dublej"):
                cel_it[pole] = cel_it.get(pole, 0) + itogi[k["kod"]].get(pole, 0)

    if zapuskov_cepochki:
        try:
            for i in importer.importirovat_vse(put_bazy, put_klinik):
                if i["kod"] in itogi:
                    itogi[i["kod"]]["importirovano"] = i["dobavleno"]
                    if i["oshibok"]:
                        itogi[i["kod"]]["oshibki"].append(f"импорт: ошибок {i['oshibok']}")
        except Exception as e:          # итог сбора важнее: пишем, что импорт упал
            _oshibka_vsem(itogi, "импорт", e)
        # темы похвалы v3 новым хорошим отзывам (узел GigaChat, kabinet/pohvala.py; текст - обезличенный)
        _shag("темы похвалы")
        try:
            with obshchee.soedinenie(put_bazy) as conn:
                baza.sozdat_shemu(conn)
                ph = pohvala.razmetit_novye(conn, chat=chat_pohvaly)
            for kod, n in ph["po_klinikam"].items():
                if kod in itogi:
                    itogi[kod]["pohvala"] = n["razmecheno"]
                    if n["oshibok"]:
                        itogi[kod]["oshibki"].append(f"темы похвалы: ошибок {n['oshibok']}")
        except Exception as e:          # как с импортом: итог сбора важнее
            _oshibka_vsem(itogi, "темы похвалы", e)

    if not bez_gigachat:
        kody_klinik = {k["kod"] for k in kliniki}
        # имена, номера авторов и номера отзывов - из таблиц сбора (цепочка их не переносит): по номеру автора узнаются
        # будущие правки, по номеру отзыва привязываются комментарии и ищутся удалённые
        _shag("авторы")
        try:
            with obshchee.soedinenie(put_bazy) as conn:
                baza.sozdat_shemu(conn)
                for k in obhod:
                    r = conn.execute("SELECT id FROM kliniki WHERE kod = ?", (_cel(k)["kod"],)).fetchone()
                    # источник демо - в клинику базы и только по своим новым строкам: прочие отзывы клиники (демо-набор
                    # с выдуманными именами) не сопоставляются со строками чужой клиники
                    svoi = novye_istochnikov.get(k["kod"], []) if k.get("v_kliniku") else stroki[k["kod"]]
                    if r is not None and svoi:
                        avtory.dopolnit_iz_sbora(conn, r["id"], svoi)
                        # исходный текст отзыва в базе (цепочка пишет в запись обезличенный) - из тех же таблиц сбора
                        ishodnyj_tekst.iz_sbora(conn, r["id"], svoi)
        except Exception as e:
            _oshibka_vsem(itogi, "имена авторов", e)
        stroki_zagruzki: list[str] = []
        # ответы клиник, уже стоящие на площадке, и правки отзывов; «собрано» - из записи сборщика
        for ploshchadka, s in sobrano.items():
            if not s["otvety"].is_file():
                continue
            polnyj = sbor_polnyj or s["polnyj"]
            _shag(f"ответы {ploshchadka}")
            try:
                itog_otvetov = otvety_ploshchadki.zagruzit(s["otvety"], put_bazy, polnyj, ploshchadka)
                stroki_zagruzki += [f"Ответы {ploshchadka} (сбор {'полный' if polnyj else 'неполный'}):"]
                stroki_zagruzki += otvety_ploshchadki.stroki_itoga(itog_otvetov)
                for kod, sk in itog_otvetov["kliniki"].items():
                    if kod in itogi:
                        itogi[kod]["otvetov"] += sk["sopostavleno"]
                        itogi[kod]["izmeneno"] += sk["izmeneno"]
            except Exception as e:
                _oshibka_vsem(itogi, f"ответы клиник {ploshchadka}", e)
        # комментарии 2ГИС
        for ploshchadka, s in sobrano.items():
            if not s["kommentarii"]:
                continue
            _shag(f"комментарии {ploshchadka}")
            try:
                itog_komm = kommentarii.zagruzit(s["kommentarii"], put_bazy, kody_klinik)
                stroki_zagruzki += [f"Комментарии {ploshchadka}:"] + kommentarii.stroki_itoga(itog_komm)
            except Exception as e:
                _oshibka_vsem(itogi, f"комментарии {ploshchadka}", e)
        # удалённые - по номеру отзыва; пометка только у клиники с полным сбором (счётчик = собрано) - проверяет udalennye
        for ploshchadka, s in sobrano.items():
            if not (s["log"] and s["tablica"].is_file()):
                stroki_zagruzki.append(f"Удалённые {ploshchadka}: не искались - нет таблицы или лога сбора")
                continue
            if not chitat_tablicu(s["tablica"]):
                stroki_zagruzki.append(f"Удалённые {ploshchadka}: не искались - сбор не дал ни одного отзыва")
                continue
            _shag(f"удалённые {ploshchadka}")
            try:
                itog_ud = udalennye.zagruzit(s["tablica"], s["log"], ploshchadka, put_bazy)
                stroki_zagruzki += [f"Удалённые {ploshchadka}:"] + udalennye.stroki_itoga(itog_ud)
                for kod, sk in itog_ud["kliniki"].items():
                    if kod in itogi:
                        itogi[kod]["udaleno"] += sk["udaleno"]
            except Exception as e:
                _oshibka_vsem(itogi, f"удалённые {ploshchadka}", e)
        # отзывы, изменённые авторами (этим сбором или раньше), - той же цепочкой GigaChat, что и новые
        # клиника с источниками (демо) - нет: правки отзывов чужих клиник в неё не переносятся
        if not bez_razbora:
            _shag("переразбор изменённых")
            pererazobrat([k for k in kliniki if k not in s_istochnikami], stroki, papka, p, put_bazy, metka_vremeni,
                         itogi, chat_pohvaly)
        if stroki_zagruzki:
            (papka / "itog-otvety.txt").write_text("\n".join(stroki_zagruzki) + "\n", encoding="utf-8")

    spisok_itogov = list(itogi.values())
    (papka / "itog.txt").write_text("\n".join(stroka_itoga(i) for i in spisok_itogov) + "\n", encoding="utf-8")
    return spisok_itogov, papka


# --- изменённые отзывы - заново через цепочку ---------------------------------------------------------------------

def stroka_pererazbora(r, klinika: dict) -> dict:
    """Отзыв базы, ждущий разбора новой версии, -> строка для цепочки (те же столбцы, что у строк сбора). Дата - дата
    отзыва в базе (по ней и звёздам запись цепочки потом находит ту же строку, importer.nayti_zhdushchij)."""
    s = {p: "" for p in POLYA_CEPOCHKI}
    s.update({"город": klinika.get("gorod", ""), "клиника": klinika["nazvanie"], "автор": str(r["avtor"] or ""),
              "звёзд": "" if r["zvezd"] is None else str(r["zvezd"]), "дата": str(r["data"] or "")[:10],
              "изменён": "1", "tekst": str(r["tekst"] or ""), "ploshchadka": r["ploshchadka"]})
    return s


def pererazobrat(kliniki: list[dict], stroki: dict[str, list[dict]], papka: Path, p: Puti, put_bazy, metka_vremeni: str,
                 itogi: dict, chat_pohvaly=None) -> None:
    """Отзывы, ждущие разбора новой версии (izmeneniya.zhdut_razbora; демо - нет),
    идут той же цепочкой konvejer_a2_v3.py тем же способом, что новые (PEREZAPUSK=<csv>, те же модель и настройки,
    отдельно по площадкам), с меткой pererazbor-<kod>-<ГГГГММДД-ЧЧММ>[-yandex]; таблица «все отзывы клиники» для штата -
    эти отзывы + строки сбора. Результат - в ту же строку базы (importer.importirovat_pererazbor), новый отзыв не
    заводится; хорошим - темы похвалы. Цепочка не ответила - отзыв ждёт до следующего сбора."""
    from . import izmeneniya
    primeneno = 0
    for k in kliniki:
        it = itogi[k["kod"]]
        try:
            with obshchee.soedinenie(put_bazy) as conn:
                baza.sozdat_shemu(conn)
                kl = conn.execute("SELECT * FROM kliniki WHERE kod = ?", (k["kod"],)).fetchone()
                zhdut = [stroka_pererazbora(r, k) for r in izmeneniya.zhdut_razbora(conn, kl["id"])] if kl else []
        except Exception as e:
            it["oshibki"].append(f"разбор изменённых: {type(e).__name__}")
            continue
        for ploshchadka, _pole, imya in PLOSHCHADKI:
            chast = [r for r in zhdut if r["ploshchadka"] == ploshchadka and r["дата"]]
            if not chast:
                continue
            klyuchi = {(r["дата"], r["звёзд"], r["tekst"]) for r in chast}
            # свои строки - первыми: цепочка убирает повторы (автор, дата, начало текста), оставляя первую
            vse = chast + [r for r in stroki.get(k["kod"], []) if (r["дата"], r["звёзд"], r["tekst"]) not in klyuchi]
            f_vse = papka / f"pererazbor-vse-{k['kod']}-{imya}.csv"
            f_vybor = papka / f"pererazbor-{k['kod']}-{imya}.csv"
            pisat_tablicu(f_vse, vse)
            pisat_tablicu(f_vybor, chast)
            metka = f"pererazbor-{k['kod']}-{metka_vremeni}" + ("-yandex" if imya == "yandex" else "")
            okr = {kl_: v for kl_, v in os.environ.items() if kl_ != "OTBOR_DEMO"}
            okr.update(CEPOCHKA_OKRUZHENIE, PEREZAPUSK=str(f_vybor), CEPOCHKA_VYHOD=str(p.vyhod))
            kod, sboj = _zapusk([p.py, *PY_FLAGI, p.cepochka, f_vse, k.get("gorod", ""), k["nazvanie"], str(len(vse)), metka],
                                papka / f"log-cepochka-pererazbor-{k['kod']}-{imya}.txt", env=okr, cwd=p.cepochka.parent,
                                timeout=VREMYA_CEPOCHKI)
            fajl = p.vyhod / f"konvejer3-{metka}.jsonl"
            zapisat_meta(fajl, okr)
            if kod != 0:
                it["oshibki"].append(_oshibka_zapuska(f"цепочка изменённых {ploshchadka}", kod, sboj))
            try:
                with obshchee.soedinenie(put_bazy) as conn:
                    kl = conn.execute("SELECT * FROM kliniki WHERE kod = ?", (k["kod"],)).fetchone()
                    n = importer.importirovat_pererazbor(conn, kl, fajl, ploshchadka)
                it["pererazobrano"] += n["primeneno"]
                primeneno += n["primeneno"]
            except Exception as e:
                it["oshibki"].append(f"разбор изменённых {ploshchadka}: {type(e).__name__}")
    if primeneno:
        try:
            with obshchee.soedinenie(put_bazy) as conn:
                ph = pohvala.razmetit_novye(conn, chat=chat_pohvaly)
            for kod_, n in ph["po_klinikam"].items():
                if kod_ in itogi and n["oshibok"]:
                    itogi[kod_]["oshibki"].append(f"темы похвалы: ошибок {n['oshibok']}")
        except Exception as e:
            _oshibka_vsem(itogi, "темы похвалы", e)


def _stroka_sbora(i: dict) -> str:
    """«2ГИС: счётчик 214, собрано 221, полный, собран 2026-12-02T15:10:03» по площадкам."""
    chasti = []
    for ploshchadka, _pole, imya in PLOSHCHADKI:
        pk, vremya = i.get("sbor", {}).get(imya), i.get("sbor", {}).get("vremya_" + imya)
        if not pk and not vremya:
            continue
        s = f"{ploshchadka}:"
        if pk:
            s += (f" счётчик {pk['schetchik'] if pk['schetchik'] is not None else '?'}, собрано {pk['sobrano']}, "
                  f"{'полный' if pk['polnyj'] else 'НЕПОЛНЫЙ (' + pk['prichina'] + ')'}")
        else:
            s += " строки «счётчик / собрано» в логе нет"
        chasti.append(s + (f", собран {vremya}" if vremya else ""))
    return "; ".join(chasti)


def stroka_itoga(i: dict) -> str:
    s = f"{i['nazvanie']}: страниц {i['stranic']}, строк {i['strok']}, новых {i['novyh']}, правок {i.get('pravok', 0)}, "
    if "do_daty" in i:      # источник демо (и его клиника): отброшены по дате начала и как повтор текста из базы
        s += f"раньше даты начала {i['do_daty']}, повторов текста {i.get('dublej', 0)}, "
    if i["bez_gigachat"]:
        s += "без GigaChat (разбор, импорт и ответы не запускались)"
    else:
        s += ("без разбора GigaChat (новые не импортированы), " if i.get("bez_razbora")
              else f"разобрано {i['razobrano']}, импортировано {i['importirovano']}, темы похвалы {i.get('pohvala', 0)}, ")
        s += (f"ответов клиник сопоставлено {i.get('otvetov', 0)}, отзывов изменено {i.get('izmeneno', 0)}, "
              f"помечено удалёнными {i.get('udaleno', 0)}")
        if i.get("pererazobrano"):
            s += f", изменённых разобрано заново {i['pererazobrano']}"
    s += f"; комментариев в сборе {i.get('kommentariev', 0)}"
    sb = _stroka_sbora(i)
    s += f"; сбор - {sb}" if sb else ""
    return s + (f"; ошибки: {'; '.join(i['oshibki'])}" if i["oshibki"] else "")


# --- «чёрный ящик»: зависший сбор сам показывает, где стоит ------------------------------------------------------

CHERNYJ_YASHCHIK_PO_UMOLCHANIYU = 1200        # секунд между дампами трейсбека (20 минут)


def chernyj_yashchik_sek() -> int:
    """Интервал дампов «чёрного ящика» из SBOR_CHERNYJ_YASHCHIK_SEK: по умолчанию 1200 секунд (20 минут),
    0 или меньше - выключено, непонятное значение - по умолчанию."""
    znach = str(os.environ.get("SBOR_CHERNYJ_YASHCHIK_SEK", "")).strip()
    try:
        return int(znach) if znach else CHERNYJ_YASHCHIK_PO_UMOLCHANIYU
    except ValueError:
        return CHERNYJ_YASHCHIK_PO_UMOLCHANIYU


def _shag(nazvanie: str) -> None:
    """«шаг: <название> <ЧЧ:ММ:СС>» в stderr с flush: по журналу сбора видно последний начатый шаг (где стоит
    зависший сбор). Время - по Алматы, как во всём кабинете (obshchee.seychas)."""
    print(f"шаг: {nazvanie} {obshchee.seychas().strftime('%H:%M:%S')}", file=sys.stderr, flush=True)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    # «чёрный ящик»: пока сбор живёт, каждые N секунд (SBOR_CHERNYJ_YASHCHIK_SEK, по умолчанию
    # 1200 = 20 минут; 0 - выключено) трейсбек всех потоков падает в stderr (на сервере он пишется в журнал сбора). В
    # конце main() и при исключении дамп отменяется (finally).
    chernyj_yashchik = chernyj_yashchik_sek()
    if chernyj_yashchik > 0:
        faulthandler.dump_traceback_later(chernyj_yashchik, repeat=True, file=sys.stderr)
    try:
        a = argparse.ArgumentParser(description="Сбор новых отзывов подключённых клиник: страницы -> новые -> GigaChat -> база")
        a.add_argument("--klinika", action="append", help="код клиники из kliniki.json (можно несколько раз); нет - все")
        rezhim = a.add_mutually_exclusive_group()
        rezhim.add_argument("--bez-gigachat", action="store_true", help="только сбор, разбор и отбор новых (база не меняется)")
        rezhim.add_argument("--bez-razbora", action="store_true",
                            help="всё, кроме цепочки GigaChat и импорта новых: ответы, комментарии, удалённые - в базу")
        a.add_argument("--sbor-polnyj", action="store_true",
                       help="считать сбор полным для снятия пропавших ответов (без ключа - по счётчику в логе сборщика)")
        a.add_argument("--papka", help="папка прогона: уже собранные там клиники заново не собираются")
        a.add_argument("--baza", help="путь к базе (по умолчанию KABINET_BAZA или data/kabinet.db)")
        a.add_argument("--kliniki", help="путь к kliniki.json")
        ar = a.parse_args(argv)
        itogi, papka = sobrat(ar.klinika, ar.bez_gigachat, ar.baza, ar.kliniki, sbor_polnyj=ar.sbor_polnyj,
                              bez_razbora=ar.bez_razbora, papka=ar.papka)
        if not itogi:
            print("клиники не найдены:", ", ".join(ar.klinika or []))
            return 2
        for i in itogi:
            print(stroka_itoga(i))
        print(f"прогон: {papka}")
        return 1 if any(i["oshibki"] for i in itogi) else 0
    finally:
        if chernyj_yashchik > 0:
            faulthandler.cancel_dump_traceback_later()


if __name__ == "__main__":
    raise SystemExit(main())
