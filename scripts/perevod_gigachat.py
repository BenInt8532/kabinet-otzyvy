r"""Перевод GigaChat казахских отзывов 2ГИС на русский - в ОТДЕЛЬНЫЙ файл, база только читается.

Загрузка в базу - отдельной командой: python -m kabinet.perevod zagruzit <файл> --baza <база>. Промпт и модель - как в
пробе перевода (файлы пробы в репозиторий не входят): GigaChat-3-Ultra, «Переведи отзыв на русский язык.
Сохрани смысл, не добавляй ничего от себя. Ответ — только перевод.», temperature 0.1. Казахский - не меньше трёх букв из
«әғқңөұүһі» (kabinet.perevod.kazahskij). Окно - 12 мес. до сегодня, старые первыми. Файл дописывается построчно (JSONL);
повторный запуск пропускает уже переведённые ключи - остаток переводится той же командой. 429 / 5xx - пауза и повтор, не
больше 2 повторов. Потоков 1-2.

Запуск (из папки kabinet-otzyvy):
  set GIGA_NO_SSL_VERIFY=1
  .venv\Scripts\python.exe -X utf8 scripts\perevod_gigachat.py --baza <база> --vyhod <файл.jsonl> [--limit 300]
  [--potokov 2] --tolko-schet - только посчитать, без перевода.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

KOREN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOREN))
from kabinet import perevod as pv  # noqa: E402

GIGA_PAPKA = KOREN / "cepochka"          # gigachat_api.py цепочки модуля
MODEL = "GigaChat-3-Ultra"
PROMPT = "Переведи отзыв на русский язык. Сохрани смысл, не добавляй ничего от себя. Ответ — только перевод."
POVTOROV = 2
PAUZA = {"429": 30, "5xx": 15}


def kandidaty(put_bazy: Path, s_daty: str) -> list[dict]:
    conn = sqlite3.connect(f"file:{put_bazy.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT o.id, o.klyuch, o.data, o.tekst, k.kod, r.syroe FROM otzyvy o "
                            "JOIN kliniki k ON k.id = o.klinika_id LEFT JOIN razbor r ON r.otzyv_id = o.id "
                            "WHERE o.ploshchadka = '2ГИС' AND substr(COALESCE(o.data, ''), 1, 10) >= ? "
                            "AND COALESCE(o.demo, 0) = 0 ORDER BY substr(o.data, 1, 10), o.id", (s_daty,)).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows if pv.kazahskij(r["tekst"])]


def obezlichit(r: dict) -> str:
    """В базе - исходный текст отзыва; в GigaChat он идёт только обезличенным - тем же обезличиванием, что у тем похвалы
    (kabinet.pohvala: имена сотрудников из разбора остаются)."""
    from kabinet import pohvala
    return pohvala._maskirovat(r["tekst"], pohvala._shtat(r.get("syroe")))[0]


def gotovye(vyhod: Path) -> set[tuple[str, str]]:
    """(ключ отзыва, отпечаток текста) уже переведённых. Отзыв, текст которого изменился после перевода, переводится
    заново (иначе он остался бы без перевода - загрузка перевод от старого текста не кладёт)."""
    if not vyhod.exists():
        return set()
    s = set()
    for line in vyhod.read_text(encoding="utf-8").splitlines():
        if line.strip():
            z = json.loads(line)
            if not z.get("err") and str(z.get("perevod") or "").strip() and not pv.kazahskij(z["perevod"]):
                s.add((z["klyuch"], z.get("tekst_sha1") or pv.sha_teksta(z.get("orig"))))
    return s


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    a = argparse.ArgumentParser()
    a.add_argument("--baza", required=True)
    a.add_argument("--vyhod", required=True)
    a.add_argument("--limit", type=int, default=0, help="не больше N за запуск (0 - все)")
    a.add_argument("--potokov", type=int, default=2, choices=(1, 2))
    a.add_argument("--s-daty", help="ГГГГ-ММ-ДД, по умолчанию 12 мес. назад")
    a.add_argument("--tolko-schet", action="store_true")
    ar = a.parse_args()
    s_daty = ar.s_daty or pv.god_nazad()
    vse = kandidaty(Path(ar.baza), s_daty)
    vyhod = Path(ar.vyhod)
    uzhe = gotovye(vyhod)
    ostalos = [r for r in vse if (r["klyuch"], pv.sha_teksta(r["tekst"])) not in uzhe]
    porciya = ostalos[:ar.limit] if ar.limit else ostalos
    print(f"казахских отзывов 2ГИС с {s_daty}: {len(vse)}; уже переведено в файле: {len(vse) - len(ostalos)}; "
          f"в этом запуске: {len(porciya)}; останется: {len(ostalos) - len(porciya)}", flush=True)
    if ar.tolko_schet or not porciya:
        return 0
    sys.path.insert(0, str(GIGA_PAPKA))
    import gigachat_api as g          # ключ читает сам модуль, сюда не попадает
    g.token()                         # токен один раз до потоков
    zamok = threading.Lock()
    schet = {"ok": 0, "sboj": 0, "zaprosov": 0, "povtorov": 0}
    t0 = time.time()

    def perevesti(r: dict) -> None:
        t1 = time.time()
        txt, err = None, None
        for popytka in range(POVTOROV + 1):
            with zamok:
                schet["zaprosov"] += 1
            txt, err, _ = g.chat(MODEL, PROMPT, obezlichit(r), temperature=0.1, max_tokens=1500)
            vid = "429" if err and "HTTP 429" in err else "5xx" if err and err.startswith("HTTP 5") else None
            if vid and popytka < POVTOROV:
                with zamok:
                    schet["povtorov"] += 1
                print(f"{vid} по отзыву {r['id']}, пауза {PAUZA[vid]} с", flush=True)
                time.sleep(PAUZA[vid])
                continue
            break
        txt = (txt or "").strip()
        if not err and not txt:
            err = "пустой ответ"
        elif not err and pv.kazahskij(txt):
            err = "ответ не переведён (снова по-казахски)"         # повторный запуск попробует ещё раз
        z = {"klyuch": r["klyuch"], "otzyv_id": r["id"], "klinika": r["kod"], "data": r["data"],
             "tekst_sha1": pv.sha_teksta(r["tekst"]), "orig": r["tekst"], "perevod": None if err else txt,
             "kto": pv.GIGACHAT, "model": MODEL, "err": err, "sek": round(time.time() - t1, 1),
             "kogda": datetime.now().isoformat(timespec="seconds")}
        with zamok:
            schet["sboj" if err else "ok"] += 1
            with open(vyhod, "a", encoding="utf-8") as f:
                f.write(json.dumps(z, ensure_ascii=False) + "\n")
            n = schet["ok"] + schet["sboj"]
            if n % 20 == 0 or err:
                print(f"{n}/{len(porciya)} ok {schet['ok']} сбой {schet['sboj']}" + (f" - {err[:200]}" if err else ""),
                      flush=True)

    vyhod.parent.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=ar.potokov) as ex:
        list(ex.map(perevesti, porciya))
    print(f"ИТОГО: переведено {schet['ok']}, сбоев {schet['sboj']}, запросов {schet['zaprosov']}, "
          f"повторов {schet['povtorov']}, время {time.time() - t0:.0f} с", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
