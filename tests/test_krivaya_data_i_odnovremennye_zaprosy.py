"""Проверка кода: тесты подтверждённых находок.

Находка 1 - кривая дата отзыва (не календарная, но проходит строковое сравнение периода) роняла экран управляющего:
svodka._rabota разбирал её date.fromisoformat без защиты, хотя весь остальной кабинет пользуются безопасным sroki.v_datu
(None на мусоре).
"""
from __future__ import annotations

import calendar
import sqlite3
from contextlib import closing
from datetime import timedelta

from kabinet import baza as modul_bazy
from kabinet import obshchee, sroki, svodka
from conftest import dobavit_zadachu, vojti


def podgotovit(okruzhenie):
    """Временная база со схемой и двумя клиниками (окruzhenie даёт только конфиг и пароли)."""
    baza = okruzhenie["baza"]
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        modul_bazy.sozdat_shemu(conn)
        for i, kod in ((1, "a"), (2, "b")):
            conn.execute("INSERT INTO kliniki (id, kod, nazvanie, podklyuchena) VALUES (?, ?, ?, '2026-11-25')",
                         (i, kod, f"Клиника {kod}"))
    return baza


def _krivaya_data() -> str:
    """Дата-«мусор» внутри окна 12 месяцев: выглядит как ГГГГ-ММ-ДД (проходит строковые сравнения SQL
    периода), но календарно не существует - 29 февраля невисокосного года, fromisoformat падает."""
    segodnya = obshchee.seychas().date()
    nachalo = sroki.minus_mesyacy(segodnya, 12).isoformat()
    for god in (segodnya.year, segodnya.year - 1):
        if calendar.isleap(god):
            continue
        d = f"{god}-02-29"
        if nachalo <= d <= segodnya.isoformat():
            return d
    raise AssertionError("в окне 12 месяцев не нашлось кривой даты для теста")


def test_krivaya_data_otzyva_ne_ronyaet_ekran_upravlyayushchego(okruzhenie):
    baza = podgotovit(okruzhenie)
    dobavit_zadachu(baza, data=_krivaya_data(), komu="upravlyayushchij", put="плохой",
                    opasnyj='["vred"]', novyj=1, status="otkryta")
    with obshchee.soedinenie() as conn:
        itog = svodka.za_period(conn, 1, "mesyac")
    # расчёт дошёл до конца; опасный с кривой датой посчитан в «опасных без внимания» (окно 12 месяцев),
    # в «ждут больше суток» он не идёт - дату разобрать нельзя
    assert itog["merila"]["opasnye_bez_vnimaniya"] == {"n": 1, "k": 0}
    assert len(itog["opasnye_otzyvy"]) == 1


# ---------- находка 2: гонка выдачи старых (два одновременных запроса к /spisok) ----------

def test_odnovremennye_zaprosy_vydachi_ne_podayut(okruzhenie, monkeypatch):
    """Два запроса (например, два администратора открывают /spisok в одну секунду) оба видели
    «строки дня в vydacha_den нет» и оба вставляли её; вторая вставка падала sqlite3.IntegrityError -
    страница отдавала 500. Остановкой внутри выдачи сводим потоки в момент сразу после обеих проверок
    «дня нет» (в старом коде оба доходили до выдачи), ни один запрос не должен упасть."""
    import threading

    from kabinet import ochered

    baza = podgotovit(okruzhenie)
    segodnya = obshchee.seychas().date()
    for i in range(8):        # старые плохие в окне 12 месяцев - есть что выдавать
        dobavit_zadachu(baza, staryj=1, novyj=0, zvezd=2, status="otkryta", komu="administrator",
                        data=(segodnya - timedelta(days=3)).isoformat(), tekst=f"старый {i}")

    ishodnyj_vydat = ochered._vydat
    barjer = threading.Barrier(2, timeout=3)

    def s_ostanovkoj(conn, klinika_id, den, skolko, rol=None):
        try:
            barjer.wait()      # старый код: оба запроса стоят здесь - оба прошли проверку «дня нет»
        except threading.BrokenBarrierError:
            pass               # новый код: в выдачу заходит один запрос, второму барьер не нужен
        return ishodnyj_vydat(conn, klinika_id, den, skolko, rol)

    monkeypatch.setattr(ochered, "_vydat", s_ostanovkoj)
    oshibki: list[str] = []

    def zapros():
        try:
            with obshchee.soedinenie() as conn:
                ochered.vydat_starye(conn, 1, segodnya)
        except Exception as e:     # noqa: BLE001 - суть теста: ни один из одновременных запросов не падает
            oshibki.append(f"{type(e).__name__}: {e}")

    # без «тёплого» соединения: режим WAL ставится один раз на базу под замком (obshchee.vklyuchit_wal), поэтому
    # первые одновременные соединения не мешают друг другу
    potoki = [threading.Thread(target=zapros) for _ in range(2)]
    for p in potoki:
        p.start()
    for p in potoki:
        p.join(timeout=30)
    assert not any(p.is_alive() for p in potoki)
    assert not oshibki
    with closing(sqlite3.connect(str(baza))) as conn:
        dni = conn.execute("SELECT avto, eshche FROM vydacha_den WHERE klinika_id = 1 AND den = ?",
                           (segodnya.isoformat(),)).fetchall()
        vydano = conn.execute("SELECT COUNT(*) FROM zadachi WHERE vydano_den IS NOT NULL").fetchone()[0]
    assert len(dni) == 1                       # строка дня одна
    assert vydano <= ochered.DNEVNAYA_NORMA    # задвоения выдачи нет


# ---------- находка 3: срок управляющего на странице «Все отзывы клиники» ----------

def test_srok_upravlyayushchego_na_stranice_vseh_otzyvov(klient, okruzhenie):
    """Управляющий вернул администратору старый отзыв со своим сроком (zadachi.srok_upr).
    На «Все отзывы клиники» (/otzyvy) метка срока не показывалась вовсе - запрос страницы не выбирал z.srok_upr, и
    строка выглядела «старый, без срока», хотя в списке задач срок виден."""
    baza = okruzhenie["baza"]
    srok = sroki.konec_dnya(obshchee.seychas().date() + timedelta(days=5)).isoformat(timespec="seconds")
    dobavit_zadachu(baza, data=(obshchee.seychas().date() - timedelta(days=3)).isoformat(),
                    staryj=1, novyj=0, status="otkryta", komu="administrator", peredal="управляющий",
                    srok=srok, srok_upr=srok, tekst="старый отзыв со сроком от управляющего")
    vojti(klient, 1, "администратор", okruzhenie["parol_admin"])
    t = klient.get("/otzyvy").text
    assert "старый отзыв со сроком от управляющего" in t
    assert "срок от управляющего" in t            # метка «до ДД.ММ (срок от управляющего)» в строке
