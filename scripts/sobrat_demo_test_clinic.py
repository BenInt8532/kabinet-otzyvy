r"""Демо-база кабинета «Отзывы» для одной выдуманной клиники Test Clinic - одной командой.

Одна клиника и один общий тестовый набор - чтобы любой, кто заходит на сайт, мог попробовать кабинет; клиника «Test
Clinic»; на входе выбор роли администратор / управляющий; никаких названий настоящих клиник.

Запуск из kabinet-otzyvy (сервер на этой базе перед сборкой остановить):
    .venv\Scripts\python.exe scripts\sobrat_demo_test_clinic.py [--baza data/kabinet-demo-test.db] [--segodnya
    ГГГГ-ММ-ДД]
Потом сервер на этой базе (пароли ролей - как всегда, KABINET_PAROL_ADMIN / KABINET_PAROL_UPRAV):
    $env:KABINET_BAZA = "data\kabinet-demo-test.db"; .venv\Scripts\python.exe -m uvicorn kabinet.app:app --port 8010
(или zapusk.ps1 - он сам собирает базу, если её нет).

Что делает:
1. Набор demo/nabor-test-clinic.json (60 обезличенных отзывов, у каждого блок demo_test: сдвиг даты от «сегодня» набора
   и события) -> файлы разбора в формате цепочки в data/demo-test-clinic/ (2ГИС - файл istochnik клиники из
   kabinet/kliniki.json, Яндекс - файл свежего сбора konvejer3-novye-test-clinic-20261207-0900-yandex.jsonl). Даты - от
   сегодняшнего дня (дата отзыва = сегодня - sdvig_dnej, подключение - за 28 дней), поэтому демо не устаревает: в день
   показа базу достаточно собрать заново. Блок demo_test в файлы не попадает.
2. Чистая база -> importer.importirovat_vse (тот же импорт, что при старте сервера).
3. События demo_test - теми же функциями кода, что работают в жизни (время подменяется obshchee.seychas, как в тестах):
   - ответ клиники из кабинета («Опубликовал») - настоящим маршрутом кабинета (TestClient, вход ролью - пароли
     случайные, только внутри этого процесса); нужен там, где событие идёт «после ответа»;
   - сбор видит ответ клиники на площадке - то же, что делает загрузка ответов otvety_ploshchadki.zagruzit со строкой
     сбора: otvety.pl_* и otvety_ploshchadki.primenit_k_zadache;
   - автор изменил отзыв (повысил / понизил / изменил / написал снова) - izmeneniya.primenit_izmenenie, разбор новой
     версии - importer.importirovat_pererazbor (запись разбора новой версии - из набора, GigaChat не вызывается);
   - удалён с площадки - otvety_ploshchadki.pomechit_udalennym;
   - неподтверждённый на 2ГИС, номер автора (автор вернулся) - те же колонки, что ставит udalennye.zagruzit
     (otzyvy.nepodtverzhden, otzyvy.avtor_id);
   - перевод казахского отзыва - perevod.zapisat;
   - темы похвалы хороших отзывов (demo_test.temy_pohvaly, получены узлом pohvala.razmetit_novye) - pohvala.zagruzit,
     после всех событий (без этого шага «За что хвалят» в демо пустое).
4. Ещё один импорт (как при старте сервера) - ничего не должен поменять; база переносится в --baza.
Лог - в консоль. Сеть и GigaChat не используются.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sqlite3
import sys
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

KOREN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOREN))

NABOR = KOREN / "demo" / "nabor-test-clinic.json"
PAPKA_PO_UMOLCHANIYU = KOREN / "data" / "demo-test-clinic"
BAZA_PO_UMOLCHANIYU = KOREN / "data" / "kabinet-demo-test.db"
KOD = "test-clinic"
FAJL_2GIS = f"konvejer3-demo-{KOD}.jsonl"
FAJL_YANDEX = f"konvejer3-novye-{KOD}-20261207-0900-yandex.jsonl"


# ---------- 1. файлы разбора с датами от сегодняшнего дня ----------

def sdvig_dnya(segodnya: date, sdvig) -> date:
    return segodnya - timedelta(days=int(sdvig))


def napisat_fajly(nabor: dict, segodnya: date, papka: Path) -> dict:
    """Файлы разбора клиники в papka; возвращает {"fajl_2gis", "fajl_yandex", "podklyuchena", "otzyvy": [(n, запись)]}."""
    papka.mkdir(parents=True, exist_ok=True)
    segodnya_nabora = date.fromisoformat(nabor["segodnya"])
    podklyuchena = segodnya - (segodnya_nabora - date.fromisoformat(nabor["podklyuchena"]))
    stroki = {"2ГИС": [], "Яндекс": []}
    otzyvy = []
    for z in nabor["otzyvy"]:
        dt = z["demo_test"]
        zapis = {k: v for k, v in z.items() if k != "demo_test"}
        zapis["data"] = sdvig_dnya(segodnya, dt["sdvig_dnej"]).isoformat()
        stroki[zapis["ploshchadka"]].append(json.dumps(zapis, ensure_ascii=False))
        otzyvy.append((dt, zapis))
    fajl_2gis = papka / FAJL_2GIS
    # имя постоянное (метка - день, когда набор разобран): файл перезаписывается, второй файл Яндекса не появляется
    fajl_yandex = papka / FAJL_YANDEX
    fajl_2gis.write_text("\n".join(stroki["2ГИС"]) + "\n", encoding="utf-8")
    fajl_yandex.write_text("\n".join(stroki["Яндекс"]) + "\n", encoding="utf-8")
    return {"fajl_2gis": fajl_2gis, "fajl_yandex": fajl_yandex, "podklyuchena": podklyuchena, "otzyvy": otzyvy}


def konfig_kliniki(papka: Path, fajl_2gis: Path) -> Path:
    """Конфиг импорта: Test Clinic из kabinet/kliniki.json, istochnik - сгенерированный файл (абсолютный путь)."""
    vse = json.loads((KOREN / "kabinet" / "kliniki.json").read_text(encoding="utf-8"))
    k = next(x for x in vse if x["kod"] == KOD)
    put = papka / "kliniki-sborka.json"
    put.write_text(json.dumps([dict(k, istochnik=str(fajl_2gis))], ensure_ascii=False, indent=2), encoding="utf-8")
    return put


# ---------- 2-3. база и события ----------

class Sborka:
    def __init__(self, baza: Path, segodnya: date, papka: Path, log):
        from kabinet import importer, obshchee
        self.importer, self.obshchee = importer, obshchee
        self.baza, self.D, self.papka, self.log = baza, segodnya, papka, log
        self.nastoyashchee = obshchee.seychas
        # «сегодняшние» события - не позже настоящего «сейчас» (сборка рано утром не пишет действий из будущего)
        sejchas = self.nastoyashchee()
        self.granica = sejchas if sejchas.date() == segodnya else datetime(segodnya.year, segodnya.month, segodnya.day,
                                                                             23, 0, tzinfo=obshchee.TZ)
        self.kl = None
        self.vhod = None
        self.primeneno: dict[str, int] = {}
        self.ne_primeneno: list[str] = []
        self.oidy: dict[int, int] = {}             # номер набора (demo_test.n) -> otzyv_id базы

    def moment(self, sdvig, chas: int, minuta: int = 0) -> datetime:
        d = sdvig_dnya(self.D, sdvig)
        m = datetime(d.year, d.month, d.day, chas, minuta, tzinfo=self.obshchee.TZ)
        if m >= self.granica:
            m = self.granica - timedelta(minutes=30) + timedelta(minutes=minuta % 30)
        return m

    @contextmanager
    def v(self, moment: datetime):
        self.obshchee.seychas = lambda: moment
        try:
            yield
        finally:
            self.obshchee.seychas = self.nastoyashchee

    def conn(self):
        return self.obshchee.soedinenie(self.baza)

    def schet(self, chto: str) -> None:
        self.primeneno[chto] = self.primeneno.get(chto, 0) + 1

    # --- действия людей: настоящие маршруты кабинета ---
    def _voiti(self, rol: str) -> None:
        if self.vhod == rol:
            return
        if self.vhod:
            self.kl.post("/vyhod")
        r = self.kl.post("/vhod", data={"login": "admin" if rol == "administrator" else "uprav",
                                        "parol": os.environ["KABINET_PAROL_ADMIN" if rol == "administrator"
                                                            else "KABINET_PAROL_UPRAV"]})
        if r.status_code != 303:
            raise RuntimeError(f"вход роли {rol}: ответ {r.status_code}")
        self.vhod = rol

    def zadacha(self, oid: int):
        with self.conn() as c:
            return c.execute("SELECT status, komu FROM zadachi WHERE otzyv_id = ?", (oid,)).fetchone()

    def opublikoval(self, oid: int, moment: datetime) -> None:
        """«Опубликовал» тем, у кого задача; у двухэтапной - короткий, через 20 минут полный (как в жизни)."""
        for shag in range(2):
            z = self.zadacha(oid)
            if z["status"] not in ("otkryta", "korotkij_opublikovan"):
                return
            rol = z["komu"]
            self._voiti(rol)
            put = f"/otzyv/{oid}/opublikoval" if rol == "administrator" else f"/upravlyayushchij/otzyv/{oid}/opublikoval"
            with self.v(moment + timedelta(minutes=20 * shag)):
                r = self.kl.post(put, data={"status_bylo": z["status"]})
            if r.status_code != 303:
                raise RuntimeError(f"«Опубликовал» отзыв {oid}: ответ {r.status_code}")
            self.schet("ответ из кабинета («Опубликовал»)")

    # --- события сбора: функции загрузки ---
    def otvet_viden_na_ploshchadke(self, oid: int, tekst: str, den: date, moment: datetime) -> str:
        """Как строка сбора в otvety_ploshchadki.zagruzit: ответ клиники стоит под отзывом -> otvety.pl_*, задача по нему."""
        from kabinet import otvety_ploshchadki as op
        with self.conn() as c, self.v(moment):
            c.execute("UPDATE otvety SET pl_tekst = ?, pl_data = ?, pl_obrezan = 0, pl_ploshchadka = ? WHERE otzyv_id = ?",
                      (tekst, den.isoformat(), "2ГИС", oid))
            return op.primenit_k_zadache(c, oid)

    def nash_otvet_viden(self, oid: int, moment: datetime) -> None:
        """Сбор видит под отзывом ответ, опубликованный из кабинета (текст и дата - из otvety.otpravlen*)."""
        with self.conn() as c:
            r = c.execute("SELECT otpravlen, otpravlen_kogda FROM otvety WHERE otzyv_id = ?", (oid,)).fetchone()
        if r and r["otpravlen"] and r["otpravlen_kogda"]:
            self.otvet_viden_na_ploshchadke(oid, r["otpravlen"], date.fromisoformat(r["otpravlen_kogda"][:10]), moment)

    def izmenit(self, oid: int, data_otzyva: str, izm: dict, nomer: int, n: int) -> str:
        """Правка отзыва автором: izmeneniya.primenit_izmenenie (как загрузка ответов и сверка номеров), разбор новой
        версии - importer.importirovat_pererazbor из файла с записью цепочки (как свой сбор kabinet/sbor_novyh.py)."""
        from kabinet import izmeneniya, otvety_ploshchadki as op
        moment = self.moment(izm["sdvig_dnej"], 8, 15)
        izmenen = moment.date().isoformat()
        with self.conn() as c, self.v(moment):
            pl = c.execute("SELECT pl_data FROM otvety WHERE otzyv_id = ?", (oid,)).fetchone()["pl_data"]
            chto = izmeneniya.primenit_izmenenie(c, oid, int(izm["zvezd"]), izm["tekst"], izmenen, "otvety",
                                                 op.data_dnya(pl) if pl else "")
        zapis = dict(izm.get("zapis") or {}, data=data_otzyva, zvezd=str(izm["zvezd"]), tekst=izm["tekst"])
        papka = self.papka / "pererazbor"
        papka.mkdir(exist_ok=True)
        fajl = papka / f"konvejer3-pererazbor-{KOD}-{n:02d}-{nomer}.jsonl"
        fajl.write_text(json.dumps(zapis, ensure_ascii=False) + "\n", encoding="utf-8")
        with self.conn() as c, self.v(moment):
            klinika = c.execute("SELECT * FROM kliniki WHERE kod = ?", (KOD,)).fetchone()
            itog = self.importer.importirovat_pererazbor(c, klinika, fajl, "2ГИС")
        if itog["primeneno"] != 1:
            self.ne_primeneno.append(f"№{n}: разбор новой версии не применён ({itog})")
        return chto

    # --- сопоставление номера набора с отзывом базы ---
    def otzyv_id(self, zapis: dict) -> int:
        with self.conn() as c:
            r = c.execute("SELECT id FROM otzyvy WHERE ploshchadka = ? AND data = ? AND zvezd = ? AND tekst = ? ORDER BY id",
                          # в базе хвост Яндекса «… Ещё» срезан при загрузке - сверяем так же
                          (zapis["ploshchadka"], zapis["data"], int(zapis["zvezd"]),
                           self.obshchee.bez_hvosta_eshche(zapis["tekst"]))).fetchall()
        if not r:
            raise RuntimeError(f"нет в базе: {zapis['data']} {zapis['zvezd']}★ {zapis['tekst'][:40]}")
        # одинаковые отзывы (накрутка: текст слово в слово, тот же день) - каждому номеру набора свой отзыв базы
        zanyaty = set(self.oidy.values())
        return next((x["id"] for x in r if x["id"] not in zanyaty), r[0]["id"])

    # --- все события набора ---
    def sobytiya(self, otzyvy: list[tuple[dict, dict]]) -> None:
        from kabinet import otvety_ploshchadki as op, perevod
        for dt, zapis in sorted(otzyvy, key=lambda p: -int(p[0]["sdvig_dnej"])):     # от старых к новым
            n, oid, sdvig = dt["n"], self.otzyv_id(zapis), int(dt["sdvig_dnej"])
            self.oidy[n] = oid
            if dt.get("perevod"):
                with self.conn() as c, self.v(self.moment(sdvig, 9, 30)):
                    perevod.zapisat(c, oid, dt["perevod"], dt.get("perevod_kto") or perevod.GIGACHAT)
                self.schet("перевод")
            if dt.get("nepodtverzhden"):
                with self.conn() as c:         # как udalennye.zagruzit, шаг 5 (раздел «Неподтверждённые» 2ГИС)
                    c.execute("UPDATE otzyvy SET nepodtverzhden = 1 WHERE id = ?", (oid,))
                self.schet("неподтверждённый на 2ГИС")
            if dt.get("avtor_id"):
                with self.conn() as c:         # номер автора площадки - как udalennye.prostavit_nomera
                    c.execute("UPDATE otzyvy SET avtor_id = ? WHERE id = ?", (dt["avtor_id"], oid))
                self.schet("номер автора (автор вернулся)")
            pl = dt.get("otvet_na_ploshchadke")
            if pl:
                d = sdvig_dnya(self.D, pl["sdvig_dnej"])
                itog = self.otvet_viden_na_ploshchadke(oid, pl["tekst"], d, self.moment(pl["sdvig_dnej"], 7, 40))
                self.log(f"  №{n}: ответ клиники уже на площадке -> {itog}")
                self.schet("ответ клиники на площадке")
            pravki = dt.get("izmeneniya") or []
            pred = sdvig
            for i, izm in enumerate(pravki, 1):
                s_izm = int(izm["sdvig_dnej"])
                # ответ клиники до правки (правка «после ответа»): на следующий день после прошлого события, но раньше правки
                s_otv = pred - 1 if pred - 1 > s_izm else s_izm + 1
                if s_otv >= pred or s_otv <= s_izm:
                    self.ne_primeneno.append(f"№{n}: нет дня для ответа между событиями ({pred} -> {s_izm})")
                else:
                    self.opublikoval(oid, self.moment(s_otv, 12))
                    self.nash_otvet_viden(oid, self.moment(s_izm, 7, 50))
                chto = self.izmenit(oid, zapis["data"], izm, i, n)
                self.log(f"  №{n}: правка {i} ({izm['zvezd']}★) -> {chto}")
                self.schet("правка отзыва автором")
                pred = s_izm
            if pravki and dt.get("sluchaj") == "napisal-snova" and n == 43:
                # «Написал снова, недоволен», на вторую правку уже ответили: копия управляющему видна в «Проверить»
                self.opublikoval(oid, self.moment(max(0, pred - 1), 11, 30))
            if dt.get("udalen"):
                if dt.get("sluchaj") == "udalen-horoshij":       # «похвала, на которую уже ответили»
                    self.opublikoval(oid, self.moment(sdvig - 1, 12, 40))
                    self.nash_otvet_viden(oid, self.moment(sdvig - 2, 7, 40))
                with self.conn() as c, self.v(self.moment(0, 7, 10)):
                    op.pomechit_udalennym(c, c.execute("SELECT klinika_id FROM otzyvy WHERE id = ?", (oid,)).fetchone()[0], oid)
                self.log(f"  №{n}: удалён с площадки")
                self.schet("удалён с площадки")

    def temy_pohvaly(self, otzyvy: list[tuple[dict, dict]]) -> dict:
        """Темы похвалы v3 (razbor.temy_pohvaly) - из demo_test.temy_pohvaly набора, после событий (правка автора
        сбрасывает темы новой версии, importer.importirovat_pererazbor). Записывает pohvala.zagruzit - та же загрузка
        готовой разметки, что `python -m kabinet.pohvala zagruzit` (только хорошим отзывам). Темы в наборе получены
        узлом pohvala.razmetit_novye (GigaChat), который в жизни вызывает kabinet/sbor_novyh.py после импорта."""
        from kabinet import pohvala
        stroki = [json.dumps({"id": self.oidy[dt["n"]], "temy": dt["temy_pohvaly"]}, ensure_ascii=False)
                  for dt, _z in otzyvy if dt.get("temy_pohvaly") and dt["n"] in self.oidy]
        with self.conn() as c:
            return pohvala.zagruzit(c, stroki)

    def zapusk(self, otzyvy) -> None:
        from fastapi.testclient import TestClient
        from kabinet.app import app
        with TestClient(app, follow_redirects=False) as kl:          # при входе в контекст - импорт, как у сервера
            self.kl = kl
            self.sobytiya(otzyvy)
            if self.vhod:
                kl.post("/vyhod")


def sobrat(baza: Path, segodnya: date, papka: Path = PAPKA_PO_UMOLCHANIYU, log=print) -> dict:
    """Собирает демо-базу в baza (старая заменяется). Возвращает итог (для теста и лога)."""
    nabor = json.loads(NABOR.read_text(encoding="utf-8"))
    f = napisat_fajly(nabor, segodnya, papka)
    konfig = konfig_kliniki(papka, f["fajl_2gis"])
    log(f"сегодня {segodnya}, подключение {f['podklyuchena']}; файлы: {f['fajl_2gis'].name}, {f['fajl_yandex'].name}")

    baza = Path(baza).resolve()
    baza.parent.mkdir(parents=True, exist_ok=True)
    sborka = baza.with_name(baza.stem + ".sborka.db")
    for p in (sborka, Path(str(sborka) + "-wal"), Path(str(sborka) + "-shm")):
        if p.exists():
            p.unlink()
    # окружение только этого процесса: файлы .env не читаются, пароли ролей - случайные на эту сборку
    os.environ.update(KABINET_BAZA=str(sborka), KABINET_KLINIKI=str(konfig), KABINET_BEZ_ENV_FAJLOV="1",
                      KABINET_DEMO_NABOR="", KABINET_SUT_PAPKA="",
                      KABINET_PAROL_ADMIN="Sb-" + secrets.token_urlsafe(16), KABINET_PAROL_UPRAV="Sb-" + secrets.token_urlsafe(16),
                      KABINET_SEKRET=secrets.token_hex(32))
    os.environ.pop("KABINET_HTTPS", None)
    from kabinet import importer, obshchee
    s = Sborka(sborka, segodnya, papka, log)
    with s.v(s.moment(0, 6)):
        itogi = importer.importirovat_vse(sborka, konfig, podklyuchena=f["podklyuchena"].isoformat())
    for i in itogi:
        log("импорт: " + importer.stroka_itoga(i))
    s.zapusk(f["otzyvy"])
    from kabinet import pohvala
    ph = s.temy_pohvaly(f["otzyvy"])
    log("темы похвалы: " + pohvala.stroka_zagruzki(ph))
    povtor = importer.importirovat_vse(sborka, konfig)               # как при старте сервера: ничего не добавляет
    for i in povtor:
        log("повторный импорт: " + importer.stroka_itoga(i))
    with closing(sqlite3.connect(str(sborka))) as c:
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        itog = {"otzyvov": c.execute("SELECT COUNT(*) FROM otzyvy").fetchone()[0],
                "klinik": c.execute("SELECT COUNT(*) FROM kliniki").fetchone()[0],
                "dobavleno_povtorno": sum(i["dobavleno"] for i in povtor),
                "primeneno": s.primeneno, "ne_primeneno": s.ne_primeneno, "pohvala": ph}
    for p in (Path(str(baza) + "-wal"), Path(str(baza) + "-shm")):
        if p.exists():
            p.unlink()
    os.replace(sborka, baza)
    for p in (Path(str(sborka) + "-wal"), Path(str(sborka) + "-shm")):
        if p.exists():
            p.unlink()
    log(f"события: {itog['primeneno']}")
    if itog["ne_primeneno"]:
        log("НЕ применено: " + "; ".join(itog["ne_primeneno"]))
    log(f"база: {baza} - клиник {itog['klinik']}, отзывов {itog['otzyvov']}")
    return itog


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Демо-база Test Clinic одной командой")
    p.add_argument("--baza", default=str(BAZA_PO_UMOLCHANIYU), help="куда положить базу (по умолчанию data/kabinet-demo-test.db)")
    p.add_argument("--segodnya", help="«сегодня» демо ГГГГ-ММ-ДД (по умолчанию - сегодня)")
    a = p.parse_args(argv)
    baza = Path(a.baza)
    baza = baza if baza.is_absolute() else KOREN / baza
    from kabinet import obshchee
    segodnya = date.fromisoformat(a.segodnya) if a.segodnya else obshchee.seychas().date()
    try:
        sobrat(baza, segodnya)
    except PermissionError as e:
        print(f"база занята (остановите сервер на ней): {e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
