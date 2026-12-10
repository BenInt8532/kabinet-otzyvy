"""Перевод казахских отзывов на русский.

Казахский отзыв хранится в оригинале, рядом - перевод на русский. Какой источник перевода лучше, не решено, поэтому
здесь источник не выбирается:
- у отзыва одно поле перевода (otzyvy.perevod) и его источник (otzyvy.perevod_kto: «Яндекс» / «GigaChat»); в карточке и
  в строках списков под оригиналом - «Перевод на русский:» и текст;
- перевод другого источника поверх уже записанного не кладётся без --zamenit: какой оставить, решает тот, кто грузит.

Казахский отзыв - в тексте не меньше трёх букв из «әғқңөұүһі» (правило пробы перевода; файлы пробы в репозиторий не входят).

Команды (база по умолчанию - KABINET_BAZA или data/kabinet.db; --baza - другой файл):
  python -m kabinet.perevod schet [--baza B]                    - сколько казахских отзывов за 12 мес. и сколько с
переводом
  python -m kabinet.perevod yandex <папка сбора Яндекса> [--baza B] [--zamenit]
        перевод Яндекса из сбора: колонка perevod_ru файлов *-yandex-otzyvy.csv; пусто - textTranslations.ru из
        *-yandex-perehvat.jsonl той же папки (отзыв с textLanguage = kk)
  python -m kabinet.perevod zagruzit <файл .jsonl> [--baza B] [--zamenit]
        перевод GigaChat из файла скрипта scripts/perevod_gigachat.py; отзыв ищется по ключу (klyuch), текст сверяется -
        если отзыв с тех пор изменился, перевод не кладётся (он от старого текста)
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path

from . import baza, obshchee

KAZ_BUKVY = re.compile("[әғқңөұүһі]", re.IGNORECASE)
MIN_KAZ_BUKV = 3
YANDEX, GIGACHAT = "Яндекс", "GigaChat"
ISTOCHNIKI = (YANDEX, GIGACHAT)
# технической информации на экране нет: чей перевод (GigaChat / Яндекс), не пишется, только «Перевод на русский:»;
# источник хранится в базе (otzyvy.perevod_kto)
DLINA_V_STROKE = 120          # перевод в строке списка - начало, по целому слову (как «про что»)


def kazahskij(tekst) -> bool:
    return len(KAZ_BUKVY.findall(str(tekst or ""))) >= MIN_KAZ_BUKV


def podpis(kto) -> str:
    """Подпись источника перевода на экране - пусто всегда (технической информации на экранах нет)."""
    return ""


def sha_teksta(tekst) -> str:
    """Отпечаток текста отзыва (пробелы схлопнуты) - перевод относится к этому тексту."""
    return hashlib.sha1(" ".join(str(tekst or "").split()).encode("utf-8")).hexdigest()


def god_nazad(segodnya: date | None = None) -> str:
    """Начало окна «за 12 мес.»: тот же день год назад (ГГГГ-ММ-ДД)."""
    d = segodnya or obshchee.seychas().date()
    try:
        return d.replace(year=d.year - 1).isoformat()
    except ValueError:                     # 29 февраля
        return d.replace(year=d.year - 1, day=28).isoformat()


def zapisat(conn: sqlite3.Connection, otzyv_id: int, perevod, kto: str, zamenit: bool = False) -> str:
    """Перевод отзыва в базу. Возвращает 'zapisan', 'obnovlen', 'uzhe_byl', 'drugoj_istochnik' (перевод другого источника
    уже есть, без zamenit не трогается), 'pusto', 'net_otzyva'."""
    if kto not in ISTOCHNIKI:
        raise ValueError(f"неизвестный источник перевода: {kto}")
    perevod = str(perevod or "").strip()
    if not perevod:
        return "pusto"
    r = conn.execute("SELECT perevod, perevod_kto FROM otzyvy WHERE id = ?", (otzyv_id,)).fetchone()
    if r is None:
        return "net_otzyva"
    if r["perevod"] and r["perevod_kto"] == kto and r["perevod"] == perevod:
        return "uzhe_byl"
    if r["perevod"] and r["perevod_kto"] != kto and not zamenit:
        return "drugoj_istochnik"
    conn.execute("UPDATE otzyvy SET perevod = ?, perevod_kto = ?, perevod_kogda = ? WHERE id = ?",
                 (perevod, kto, obshchee.seychas().isoformat(timespec="seconds"), otzyv_id))
    return "obnovlen" if r["perevod"] else "zapisan"


# ---------- Яндекс: перевод площадки из сбора ----------

def _obhod(o, out: dict) -> None:
    """reviewId -> перевод ru у отзывов с textLanguage = kk (JSON страницы может лежать строкой внутри записи перехвата)."""
    if isinstance(o, dict):
        if o.get("textLanguage") == "kk" and o.get("reviewId"):
            ru = (o.get("textTranslations") or {}).get("ru")
            if ru:
                out[str(o["reviewId"])] = ru
        for v in o.values():
            _obhod(v, out)
    elif isinstance(o, list):
        for v in o:
            _obhod(v, out)
    elif isinstance(o, str) and o[:1] in "{[" and "textLanguage" in o:
        try:
            _obhod(json.loads(o), out)
        except ValueError:
            pass


def perevody_perehvata(put: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not put.exists():
        return out
    with open(put, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                _obhod(json.loads(line), out)
            except ValueError:
                continue
    return out


def yandex_iz_sbora(papka) -> list[dict]:
    """Казахские отзывы сбора Яндекса с переводом площадки: [{город, клиника, nomer, tekst, perevod}] (perevod может быть
    пустым - тогда Яндекс перевода не дал)."""
    csv.field_size_limit(10 ** 9)
    papka = Path(papka)
    itog = []
    for f in sorted(papka.glob("*-yandex-otzyvy.csv")):
        perehvat = None
        with open(f, encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh, delimiter=";"):
                tekst = r.get("tekst") or ""
                if not (kazahskij(tekst) or (r.get("yazyk") or "").strip() == "kk"):
                    continue
                perevod = (r.get("perevod_ru") or "").strip()
                nomer = (r.get("id_отзыва") or "").strip()
                if not perevod and nomer:
                    if perehvat is None:
                        perehvat = perevody_perehvata(f.with_name(f.name.replace("-otzyvy.csv", "-perehvat.jsonl")))
                    perevod = perehvat.get(nomer, "").strip()
                itog.append({"город": r.get("город"), "клиника": r.get("клиника"), "nomer": nomer, "tekst": tekst,
                             "perevod": perevod})
    return itog


def zagruzit_yandex(papka, put_bazy=None, zamenit: bool = False) -> dict:
    from .otvety_ploshchadki import najti_kliniku
    zapisi = yandex_iz_sbora(papka)
    s = {"kazahskih_v_sbore": len(zapisi), "bez_perevoda": 0, "net_v_baze": 0}
    with obshchee.soedinenie(put_bazy) as conn:
        baza.sozdat_shemu(conn)
        kliniki = conn.execute("SELECT id, kod, nazvanie, gorod FROM kliniki").fetchall()
        for z in zapisi:
            if not z["perevod"]:
                s["bez_perevoda"] += 1
                continue
            k = najti_kliniku(kliniki, z["клиника"], z["город"])
            o = k and z["nomer"] and conn.execute(
                "SELECT id FROM otzyvy WHERE klinika_id = ? AND ploshchadka = ? AND nomer_otzyva = ?",
                (k["id"], YANDEX, z["nomer"])).fetchone()
            if not o:
                s["net_v_baze"] += 1
                continue
            chto = zapisat(conn, o["id"], z["perevod"], YANDEX, zamenit)
            s[chto] = s.get(chto, 0) + 1
    return s


# ---------- GigaChat: перевод из файла скрипта scripts/perevod_gigachat.py ----------

def kandidaty(conn: sqlite3.Connection, s_daty: str, ploshchadka: str | None = "2ГИС") -> list[sqlite3.Row]:
    """Казахские отзывы базы с даты s_daty (по дате, старые первыми), без демо-отзывов."""
    uslovie = " AND o.ploshchadka = ?" if ploshchadka else ""
    rows = conn.execute("SELECT o.id, o.klyuch, o.ploshchadka, o.data, o.tekst, o.perevod, o.perevod_kto, k.kod "
                        "FROM otzyvy o JOIN kliniki k ON k.id = o.klinika_id "
                        f"WHERE substr(COALESCE(o.data, ''), 1, 10) >= ? AND COALESCE(o.demo, 0) = 0{uslovie} "
                        "ORDER BY substr(o.data, 1, 10), o.id",                  # условие - константа кода
                        (s_daty, *((ploshchadka,) if ploshchadka else ()))).fetchall()
    return [r for r in rows if kazahskij(r["tekst"])]


def zagruzit_fajl(put, put_bazy=None, zamenit: bool = False) -> dict:
    s = {"strok": 0, "sboj_perevoda": 0, "ne_pereveden": 0, "net_v_baze": 0, "tekst_izmenilsya": 0}
    with open(put, encoding="utf-8") as f:
        zapisi = [json.loads(line) for line in f if line.strip()]
    # последняя удачная запись по ключу (скрипт дописывает файл; повторный прогон мог перевести заново)
    luchshie: dict[str, dict] = {}
    for z in zapisi:
        s["strok"] += 1
        if z.get("err") or not str(z.get("perevod") or "").strip():
            s["sboj_perevoda"] += 1
            continue
        if kazahskij(z["perevod"]):          # модель вернула текст по-казахски (в пробном прогоне 2 из 300) - не перевод
            s["ne_pereveden"] += 1
            continue
        luchshie[z["klyuch"]] = z
    with obshchee.soedinenie(put_bazy) as conn:
        baza.sozdat_shemu(conn)
        for klyuch, z in luchshie.items():
            o = conn.execute("SELECT id, tekst FROM otzyvy WHERE klyuch = ?", (klyuch,)).fetchone()
            if o is None:
                s["net_v_baze"] += 1
                continue
            # без отпечатка текста перевод не кладётся вслепую - отпечаток берётся из оригинала записи, нет и
            # его - запись пропускается
            otpechatok = z.get("tekst_sha1") or (sha_teksta(z["orig"]) if z.get("orig") else "")
            if not otpechatok:
                s["bez_otpechatka"] = s.get("bez_otpechatka", 0) + 1
                continue
            if otpechatok != sha_teksta(o["tekst"]):
                s["tekst_izmenilsya"] += 1
                continue
            chto = zapisat(conn, o["id"], z["perevod"], z.get("kto") or GIGACHAT, zamenit)
            s[chto] = s.get(chto, 0) + 1
    return s


def schet(put_bazy=None) -> dict:
    with obshchee.soedinenie(put_bazy) as conn:
        baza.sozdat_shemu(conn)
        s_daty = god_nazad()
        itog = {"s_daty": s_daty}
        for pl in ("2ГИС", YANDEX):
            rows = kandidaty(conn, s_daty, pl)
            itog[pl] = {"kazahskih": len(rows), **{kto: sum(1 for r in rows if r["perevod_kto"] == kto) for kto in ISTOCHNIKI}}
    return itog


SLOVA = {"zapisan": "записано", "obnovlen": "обновлено", "uzhe_byl": "уже был тот же", "pusto": "пустой перевод",
         "net_otzyva": "отзыва нет", "drugoj_istochnik": "есть перевод другого источника (не тронут, --zamenit - заменить)",
         "kazahskih_v_sbore": "казахских в сборе", "bez_perevoda": "без перевода площадки", "net_v_baze": "нет в базе",
         "strok": "строк файла", "sboj_perevoda": "сбой перевода (пропущено)",
         "ne_pereveden": "ответ модели снова по-казахски (пропущено)",
         "tekst_izmenilsya": "текст отзыва изменился (перевод от старого текста, не положен)",
         "bez_otpechatka": "в записи нет текста-оригинала и его отпечатка (не положено)"}


def _pechat(s: dict) -> None:
    print("; ".join(f"{SLOVA.get(k, k)}: {v}" for k, v in s.items()))


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    a = argparse.ArgumentParser(description="Перевод казахских отзывов на русский")
    sub = a.add_subparsers(dest="komanda", required=True)
    p = sub.add_parser("schet")
    p.add_argument("--baza")
    for imya, arg in (("yandex", "papka"), ("zagruzit", "fajl")):
        p = sub.add_parser(imya)
        p.add_argument(arg)
        p.add_argument("--baza")
        p.add_argument("--zamenit", action="store_true", help="заменить перевод другого источника")
    ar = a.parse_args(argv)
    if ar.komanda == "schet":
        for k, v in schet(ar.baza).items():
            print(k, v)
    elif ar.komanda == "yandex":
        _pechat(zagruzit_yandex(Path(ar.papka), ar.baza, ar.zamenit))
    else:
        _pechat(zagruzit_fajl(Path(ar.fajl), ar.baza, ar.zamenit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
