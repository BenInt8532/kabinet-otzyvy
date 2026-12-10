"""Исправления по внешней проверке кода; опыты - сценарии, на которых находки воспроизводились.
"""
from __future__ import annotations

from conftest import dobavit_zadachu  # noqa: F401
from kabinet import otvety_ploshchadki as op
from test_otvety_ploshchadki import SEJCHAS, TEKST, csv_fajl, klient_pl, vhod, zapis  # noqa: F401
from test_publikaciya_dva_etapa import (_vtoroj_etap_opublikovan, dvuhetapnaya, izmenit, nazad, novyj, stroka,
                                        zagruzit)

KOROTKIJ = "Короткий ответ: разбираемся, напишите нам"


# ---------- 1. Яндекс: полный ответ дописан под коротким ----------

def test_1_tekst_izmenen_posle_korotkogo():
    assert op.tekst_izmenen_posle_korotkogo(KOROTKIJ + ". Мы разобрались, ждём вас.", KOROTKIJ)     # дописан
    assert op.tekst_izmenen_posle_korotkogo("Совсем другой полный ответ", KOROTKIJ)                # заменён
    assert not op.tekst_izmenen_posle_korotkogo(KOROTKIJ, KOROTKIJ)                                # тот же
    assert not op.tekst_izmenen_posle_korotkogo("Короткий ответ: разбира…", KOROTKIJ)              # обрезан площадкой
    assert not op.tekst_izmenen_posle_korotkogo("", KOROTKIJ)


def test_1_yandex_dopisal_pod_korotkim_ne_vozvrashchaetsya(okruzhenie, klient_pl):
    """Опыт E1a: ответ на площадке = короткий + дописанный полный -> полный есть, «На площадке ответа нет» не ставится."""
    baza = okruzhenie["baza"]
    oid = _vtoroj_etap_opublikovan(baza, "Яндекс")
    zagruzit(okruzhenie, "Яндекс", ответ=KOROTKIJ + ". Мы разобрались: врач принёс извинения, ждём вас на бесплатный приём.",
             дата_ответа="2026-12-06")
    z = stroka(baza, "SELECT status, net_na_ploshchadke FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["net_na_ploshchadke"]) == ("otvechena", None)


def test_1_yandex_snachala_korotkij_potom_dopisan(okruzhenie, klient_pl):
    """Опыт E1b: сбор сначала видел короткий, потом дописанный."""
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza, ploshchadka="Яндекс", status="korotkij_opublikovan", korotkij_opublikovan_kogda=nazad(12),
                       otpravlen_korotkij=KOROTKIJ)
    zagruzit(okruzhenie, "Яндекс", ответ=KOROTKIJ, дата_ответа="2026-11-28")
    izmenit(baza, "UPDATE zadachi SET status='otvechena', zakryl='администратор', opublikovano_kogda=?, zakryto=? "
                  "WHERE otzyv_id=?", nazad(5), nazad(5), oid)
    zagruzit(okruzhenie, "Яндекс", ответ=KOROTKIJ + ". Мы разобрались: врач принёс извинения.", дата_ответа="2026-12-06")
    z = stroka(baza, "SELECT status, net_na_ploshchadke FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["net_na_ploshchadke"]) == ("otvechena", None)


def test_1_yandex_tot_zhe_korotkij_vozvrashchaetsya(okruzhenie, klient_pl):
    """Обратная сторона: на площадке по-прежнему только короткий - второй этап снова (как было)."""
    baza = okruzhenie["baza"]
    oid = _vtoroj_etap_opublikovan(baza, "Яндекс")
    zagruzit(okruzhenie, "Яндекс", ответ=KOROTKIJ, дата_ответа="2026-11-28")
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "korotkij_opublikovan"


# ---------- полный ответ появился на площадке без «Опубликовал» - задача закрывается ----------

def test_v13_yandex_vtoroj_etap_polnyj_na_ploshchadke_zakryvaet(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza, ploshchadka="Яндекс", status="korotkij_opublikovan", korotkij_opublikovan_kogda=nazad(3),
                       otpravlen_korotkij=KOROTKIJ)
    zagruzit(okruzhenie, "Яндекс", ответ=KOROTKIJ, дата_ответа="2026-12-07")                 # пока только короткий
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "korotkij_opublikovan"
    zagruzit(okruzhenie, "Яндекс", ответ=KOROTKIJ + ". Разобрались: врач принёс извинения.", дата_ответа="2026-12-09")
    z = stroka(baza, "SELECT status, zakryl, opublikovano_kogda FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["zakryl"], z["opublikovano_kogda"]) == ("otvechena", op.ZAKRYL, "2026-12-09T23:59:59")


def test_v13_2gis_vtoroj_etap_kommentarij_kliniki_zakryvaet(okruzhenie, klient_pl):
    from kabinet import kommentarii as km
    from test_kommentarii_2gis import fajl, kom
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza, ploshchadka="2ГИС", status="korotkij_opublikovan", korotkij_opublikovan_kogda=nazad(3),
                       otpravlen_korotkij=KOROTKIJ, nomer_otzyva="777")
    km.zagruzit(fajl(okruzhenie["papka"], [kom("777", "10", "клиника", "2026-12-07", KOROTKIJ)]), baza)
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "korotkij_opublikovan"
    itog = km.zagruzit(fajl(okruzhenie["papka"], [kom("777", "10", "клиника", "2026-12-07", KOROTKIJ),
                                                  kom("777", "11", "клиника", "2026-12-09", "Полный ответ", oficialnyj="0")],
                            imya="k2.csv"), baza)
    z = stroka(baza, "SELECT status, zakryl, opublikovano_kogda FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["zakryl"], z["opublikovano_kogda"]) == ("otvechena", op.ZAKRYL, "2026-12-09T23:59:59")
    assert itog["kliniki"]["a"]["zakryto_polnym"] == 1


def test_v13_2gis_bez_oficialnogo_ne_trogaem(okruzhenie, klient_pl):
    """Комментарий клиники без официального (короткого) ответа: не закрываем."""
    from kabinet import kommentarii as km
    from test_kommentarii_2gis import fajl, kom
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza, ploshchadka="2ГИС", status="korotkij_opublikovan", korotkij_opublikovan_kogda=nazad(3),
                       otpravlen_korotkij=KOROTKIJ, nomer_otzyva="778")
    km.zagruzit(fajl(okruzhenie["papka"], [kom("778", "11", "клиника", "2026-12-09", "Ответ", oficialnyj="0")]), baza)
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "korotkij_opublikovan"


# ---------- 3. «Автор дописал»: ответ в тот же день - повторная загрузка не открывает задачу снова ----------

def test_3_otvet_v_tot_zhe_den_povtornaya_zagruzka_ne_otkryvaet(okruzhenie, klient_pl):
    """Опыт: комментарий автора 10.12 -> задача открыта -> «Опубликовал» 10.12 -> тот же файл ещё раз."""
    from kabinet import kommentarii as km
    from test_kommentarii_2gis import fajl, kom, otvechennyj
    baza = okruzhenie["baza"]
    oid = otvechennyj(baza, "222")
    f = fajl(okruzhenie["papka"], [kom("222", "10", "клиника", "2026-12-02", "Здравствуйте"),
                                   kom("222", "20", "автор отзыва", "2026-12-10", "Никто не ответил")])
    km.zagruzit(f, baza)
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "otkryta"
    vhod(klient_pl, "администратор")
    klient_pl.post(f"/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"})
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "otvechena"
    km.zagruzit(f, baza)
    z = stroka(baza, "SELECT status, avtor_dopisal FROM zadachi WHERE otzyv_id = ?", oid)
    n = stroka(baza, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ? AND deystvie = ?", oid, km.DEJSTVIE)[0]
    assert (z["status"], z["avtor_dopisal"], n) == ("otvechena", None, 1)


def test_3_otvet_v_tot_zhe_den_do_zagruzki_kommentariya_otkryvaet(okruzhenie, klient_pl):
    """«Опубликовал» нажат в тот же день, но ДО того, как комментарий попал в кабинет, - порядок неизвестен, задача
    открывается, как раньше."""
    from kabinet import kommentarii as km
    from test_kommentarii_2gis import fajl, kom, otvechennyj
    baza = okruzhenie["baza"]
    oid = otvechennyj(baza, "223", zakryl="администратор", opublikovano_kogda="2026-12-10T09:00:00+05:00",
                      zakryto="2026-12-10T09:00:00+05:00")
    km.zagruzit(fajl(okruzhenie["papka"], [kom("223", "10", "клиника", "2026-12-02", "Здравствуйте"),
                                           kom("223", "20", "автор отзыва", "2026-12-10", "Никто не ответил")]), baza)
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "otkryta"


# ---------- 4. «Передать администратору» просроченной задачи без правки срока ----------

def test_4_peredat_prosrochennuyu_bez_pravki_sroka(okruzhenie, klient_pl):
    """Опыт: срок 08.12, сейчас 10.12; управляющий жмёт «Передать», поле «Срок» не трогает."""
    import re
    baza = okruzhenie["baza"]
    oid = novyj(baza, srok="2026-12-08T23:59:59+05:00")
    vhod(klient_pl, "управляющий")
    pole = re.search(r'<input[^>]*name="srok"[^>]*>', klient_pl.get(f"/otzyv/{oid}").text).group(0)
    znach = re.search(r'value="([^"]*)"', pole).group(1)
    assert znach == ""                                     # пустое поле = срок модуля
    r = klient_pl.post(f"/upravlyayushchij/otzyv/{oid}/peredat", data={"kommentarij": "посмотрите", "srok": znach})
    assert r.status_code == 303
    z = stroka(baza, "SELECT komu, srok, srok_upr FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["komu"], z["srok"], z["srok_upr"]) == ("administrator", "2026-12-08T23:59:59+05:00", None)


def test_4_proshedshij_srok_modulya_iz_staroj_formy_ne_oshibka(okruzhenie, klient_pl):
    """Форма, открытая раньше (в поле - прошедший срок модуля), отправлена как есть - не ошибка, срок модуля."""
    baza = okruzhenie["baza"]
    oid = novyj(baza, srok="2026-12-08T23:59:59+05:00")
    vhod(klient_pl, "управляющий")
    r = klient_pl.post(f"/upravlyayushchij/otzyv/{oid}/peredat", data={"kommentarij": "", "srok": "2026-12-08"})
    assert r.status_code == 303
    assert stroka(baza, "SELECT srok_upr FROM zadachi WHERE otzyv_id = ?", oid)[0] is None
    # другая прошедшая дата - по-прежнему ошибка
    oid2 = novyj(baza, srok="2026-12-08T23:59:59+05:00")
    assert klient_pl.post(f"/upravlyayushchij/otzyv/{oid2}/peredat",
                          data={"kommentarij": "", "srok": "2026-12-05"}).status_code == 400


# ---------- 5. Срок от управляющего на втором этапе ----------

def _tekst_stroki(html: str, oid: int) -> str:
    import re
    i = html.find(f'/otzyv/{oid}"')
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html[i:i + 900]))


def test_5_srok_upr_na_vtorom_etape_dejstvuet(okruzhenie, klient_pl):
    """Опыт: администратор дал короткий и передал; управляющий вернул со своим сроком 12.12 (срок модуля 16.12)."""
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza, status="peredana", peredal="администратор", peredano_kogda=nazad(1),
                       korotkij_opublikovan_kogda=nazad(1))
    izmenit(baza, "UPDATE zadachi SET srok_polnyj = ? WHERE otzyv_id = ?", "2026-12-16T23:59:59+05:00", oid)
    vhod(klient_pl, "управляющий")
    assert klient_pl.post(f"/upravlyayushchij/otzyv/{oid}/peredat",
                          data={"kommentarij": "", "srok": "2026-12-12"}).status_code == 303
    vhod(klient_pl, "администратор")
    stroka_spiska = _tekst_stroki(klient_pl.get("/spisok").text, oid)
    assert "Ответить до 12.12 — срок от управляющего" in stroka_spiska
    assert "16.12" not in stroka_spiska
    karta = klient_pl.get(f"/otzyv/{oid}").text
    assert "Короткий ответ опубликован. Полный — до 12.12" in karta and ", срок от управляющего" in karta


def test_5_srok_upr_pervogo_etapa_ne_perenositsya_na_polnyj(okruzhenie, klient_pl):
    """Управляющий дал срок до короткого ответа; после «Опубликовал короткий» срок полного - модуля, без подписи."""
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza)
    vhod(klient_pl, "управляющий")
    assert klient_pl.post(f"/upravlyayushchij/otzyv/{oid}/peredat",
                          data={"kommentarij": "", "srok": "2026-12-12"}).status_code == 303
    vhod(klient_pl, "администратор")
    klient_pl.post(f"/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"})
    z = stroka(baza, "SELECT status, srok_upr FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["srok_upr"]) == ("korotkij_opublikovan", None)
    stroka_spiska = _tekst_stroki(klient_pl.get("/spisok").text, oid)
    assert "Ответить до 17.12" in stroka_spiska and "срок от управляющего" not in stroka_spiska


# ---------- 6. Задача управляющего (грубость, «к руководству») не двухэтапная ----------

def test_6_zadacha_upr_grubost_odin_polnyj_otvet(okruzhenie, klient_pl):
    """Опыт E5: хозяин - управляющий, срок по маршруту цепочки (администратор) - «полный за 3 дня»."""
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza, komu="upravlyayushchij", kopiya_upr='["grubost"]')
    izmenit(baza, "UPDATE razbor SET komu = 'administrator' WHERE otzyv_id = ?", oid)
    vhod(klient_pl, "управляющий")
    assert "Опубликовал короткий" not in klient_pl.get(f"/otzyv/{oid}").text
    klient_pl.post(f"/upravlyayushchij/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"})
    z = stroka(baza, "SELECT status, korotkij_opublikovan_kogda FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["korotkij_opublikovan_kogda"]) == ("otvechena", None)
    assert "Короткий ответ опубликован" not in klient_pl.get(f"/otzyv/{oid}").text


def test_6_peresschet_srokov_upr_bez_polnogo(okruzhenie, klient_pl):
    import sqlite3
    from contextlib import closing
    from kabinet import importer, sroki
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, data="2026-12-09", zvezd=1, tekst=TEKST, novyj=1, komu="upravlyayushchij",
                          kopiya_upr='["grubost"]', srok_tekst="24 ч, " + sroki.POLNYJ_MARKER,
                          srok="2026-12-10T23:59:59+05:00", srok_polnyj="2026-12-12T23:59:59+05:00")
    izmenit(baza, "UPDATE razbor SET komu = 'administrator' WHERE otzyv_id = ?", oid)
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.row_factory = sqlite3.Row
        importer.peresschitat_otkrytye(conn, conn.execute("SELECT * FROM kliniki WHERE id = 1").fetchone())
    z = stroka(baza, "SELECT srok, srok_polnyj FROM zadachi WHERE otzyv_id = ?", oid)
    assert z["srok_polnyj"] is None


# ---------- 11. Старый отзыв со сроком от управляющего: без противоречия в карточке ----------

def test_11_staryj_so_srokom_upr_kartochka(okruzhenie, klient_pl):
    """Опыт: в карточке администратора одновременно «Старый, без срока» и «Ответить — до 12.12»."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, data="2026-06-20", zvezd=2, tekst=TEKST, staryj=1, novyj=0)
    vhod(klient_pl, "управляющий")
    assert klient_pl.post(f"/upravlyayushchij/otzyv/{oid}/peredat",
                          data={"kommentarij": "", "srok": "2026-12-12"}).status_code == 303
    vhod(klient_pl, "администратор")
    karta = klient_pl.get(f"/otzyv/{oid}").text
    assert "Ответить до 12.12 — срок от управляющего" in karta
    assert "без срока" not in karta.lower()


# ---------- 7 + 16. Перевод после правки текста отзыва ----------

KAZ_STARYJ = "Өте нашар клиника, қызмет ұнамады, енді келмеймін"
KAZ_NOVYJ = "Рахмет, бәрі өте жақсы болды, қайта келемін"


def test_7_pravka_otzyva_sbrasyvaet_perevod(okruzhenie, klient_pl):
    """Опыт E4: перевод от прежнего текста не остаётся под новым."""
    from kabinet import izmeneniya, obshchee, perevod
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, data="2026-11-20", zvezd=2, tekst=KAZ_STARYJ, ploshchadka="Яндекс")
    with obshchee.soedinenie(baza) as conn:
        assert perevod.zapisat(conn, oid, "Очень плохая клиника", "GigaChat") == "zapisan"
        izmeneniya.primenit_izmenenie(conn, oid, 5, KAZ_NOVYJ, "2026-12-08")
    r = stroka(baza, "SELECT tekst, perevod, perevod_kto FROM otzyvy WHERE id = ?", oid)
    assert (r["tekst"], r["perevod"], r["perevod_kto"]) == (KAZ_NOVYJ, None, None)
    vhod(klient_pl, "администратор")
    assert "Очень плохая клиника" not in klient_pl.get(f"/otzyv/{oid}").text


def test_7_tolko_zvezdy_perevod_ostaetsya(okruzhenie, klient_pl):
    from kabinet import izmeneniya, obshchee, perevod
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, data="2026-11-20", zvezd=2, tekst=KAZ_STARYJ, ploshchadka="Яндекс")
    with obshchee.soedinenie(baza) as conn:
        perevod.zapisat(conn, oid, "Очень плохая клиника", "GigaChat")
        izmeneniya.primenit_izmenenie(conn, oid, 4, KAZ_STARYJ, "2026-12-08")
    assert stroka(baza, "SELECT perevod FROM otzyvy WHERE id = ?", oid)[0] == "Очень плохая клиника"


def test_16_zagruzka_bez_otpechatka_ne_propuskaet_proverku(okruzhenie, klient_pl):
    import json
    from kabinet import perevod
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, data="2026-11-20", zvezd=5, tekst=KAZ_NOVYJ, klyuch="k-novyj")
    oid2 = dobavit_zadachu(baza, data="2026-11-20", zvezd=5, tekst=KAZ_NOVYJ, klyuch="k-bez")
    oid3 = dobavit_zadachu(baza, data="2026-11-20", zvezd=5, tekst=KAZ_NOVYJ, klyuch="k-ok")
    f = okruzhenie["papka"] / "perevod.jsonl"
    f.write_text("\n".join(json.dumps(z, ensure_ascii=False) for z in [
        {"klyuch": "k-novyj", "orig": KAZ_STARYJ, "perevod": "Очень плохая клиника"},      # перевод старого текста
        {"klyuch": "k-bez", "perevod": "Спасибо"},                                          # ни оригинала, ни отпечатка
        {"klyuch": "k-ok", "orig": KAZ_NOVYJ, "perevod": "Спасибо, всё было хорошо"},
    ]), encoding="utf-8")
    s = perevod.zagruzit_fajl(f, baza)
    assert (s["tekst_izmenilsya"], s["bez_otpechatka"], s["zapisan"]) == (1, 1, 1)
    assert [stroka(baza, "SELECT perevod FROM otzyvy WHERE id = ?", i)[0] for i in (oid, oid2, oid3)] == [
        None, None, "Спасибо, всё было хорошо"]


def test_16_skript_perevodit_izmenivshijsya_tekst_zanovo(okruzhenie):
    import importlib.util
    import json
    from pathlib import Path
    from kabinet import perevod
    put = Path(__file__).resolve().parents[1] / "scripts" / "perevod_gigachat.py"
    spec = importlib.util.spec_from_file_location("perevod_gigachat_test", put)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    f = okruzhenie["papka"] / "vyhod.jsonl"
    f.write_text(json.dumps({"klyuch": "k1", "tekst_sha1": perevod.sha_teksta(KAZ_STARYJ), "orig": KAZ_STARYJ,
                             "perevod": "Очень плохая клиника", "err": None}, ensure_ascii=False), encoding="utf-8")
    uzhe = m.gotovye(f)
    assert ("k1", perevod.sha_teksta(KAZ_STARYJ)) in uzhe
    assert ("k1", perevod.sha_teksta(KAZ_NOVYJ)) not in uzhe


# ---------- 8. Комментарий, изменённый или скрытый площадкой ----------

def test_8_kommentarij_izmenen_i_skryt_obnovlyaetsya(okruzhenie, klient_pl):
    """Опыт E3: при повторной загрузке обновляются текст, дата правки, «скрыт»; скрытый не показывается и не держит метку."""
    from kabinet import kommentarii as km
    from test_kommentarii_2gis import fajl, kom, otvechennyj
    baza = okruzhenie["baza"]
    oid = otvechennyj(baza, "333")
    km.zagruzit(fajl(okruzhenie["papka"], [kom("333", "10", "клиника", "2026-12-02", "Здравствуйте"),
                                           kom("333", "20", "автор отзыва", "2026-12-05", "Старый текст с оскорблением")]), baza)
    assert stroka(baza, "SELECT avtor_dopisal FROM zadachi WHERE otzyv_id = ?", oid)[0] == "2026-12-05"
    itog = km.zagruzit(fajl(okruzhenie["papka"], [kom("333", "10", "клиника", "2026-12-02", "Здравствуйте"),
                                                  kom("333", "20", "автор отзыва", "2026-12-05", "Новый текст", skryt="1",
                                                      data_pravki="2026-12-06")], imya="k2.csv"), baza)
    r = stroka(baza, "SELECT tekst, skryt, data_pravki FROM kommentarii WHERE nomer = '20'")
    assert (r["tekst"], r["skryt"], r["data_pravki"]) == ("Новый текст", 1, "2026-12-06")
    assert itog["kliniki"]["a"]["obnovleno"] == 1
    assert stroka(baza, "SELECT avtor_dopisal FROM zadachi WHERE otzyv_id = ?", oid)[0] is None
    vhod(klient_pl, "администратор")
    karta = klient_pl.get(f"/otzyv/{oid}").text
    assert "Новый текст" not in karta and "Старый текст с оскорблением" not in karta and km.METKA not in karta


def test_8_izmenen_bez_skrytiya_pokazyvaetsya_novyj(okruzhenie, klient_pl):
    from kabinet import kommentarii as km
    from test_kommentarii_2gis import fajl, kom, otvechennyj
    baza = okruzhenie["baza"]
    oid = otvechennyj(baza, "334")
    km.zagruzit(fajl(okruzhenie["papka"], [kom("334", "10", "клиника", "2026-12-02", "Здравствуйте, ждём вас")]), baza)
    km.zagruzit(fajl(okruzhenie["papka"], [kom("334", "10", "клиника", "2026-12-02", "Здравствуйте, ждём вас снова",
                                               data_pravki="2026-12-04")], imya="k2.csv"), baza)
    vhod(klient_pl, "администратор")
    assert "Здравствуйте, ждём вас снова" in klient_pl.get(f"/otzyv/{oid}").text


# ---------- 14. Дни сверки с площадкой - от времени сбора файла ----------

def test_14_staryj_fajl_ne_daet_lozhnoe_net_otveta(okruzhenie, klient_pl):
    """«Опубликовал» 5 дней назад (05.12), файл собран 04.12 (до публикации), загружен сегодня - ответа он видеть не мог."""
    baza = okruzhenie["baza"]
    oid = novyj(baza, status="otvechena", zakryl="администратор", opublikovano_kogda=nazad(5), zakryto=nazad(5))
    put = csv_fajl(okruzhenie["papka"], [zapis(есть_ответ="0", дата_ответа="", ответ="")])
    itog = op.zagruzit(put, baza, sobrano="2026-12-04T10:00:00")
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "otvechena"
    assert itog["bez_vremeni_sbora"] == 0
    # тот же файл, собранный сегодня (колонка «собрано» строки) - 5 дней прошло, ответа нет: задача возвращается
    from test_otvety_ploshchadki import POLYA
    put2 = csv_fajl(okruzhenie["papka"], [zapis(есть_ответ="0", дата_ответа="", ответ="", собрано="2026-12-10T12:30:00")],
                    imya="o2.csv", polya=POLYA + ["собрано"])
    op.zagruzit(put2, baza)
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "otkryta"


def test_14_bez_vremeni_sbora_kak_ranshe_s_pometkoj(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    oid = novyj(baza, status="otvechena", zakryl="администратор", opublikovano_kogda=nazad(5), zakryto=nazad(5))
    itog = zagruzit(okruzhenie, есть_ответ="0", дата_ответа="", ответ="")
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "otkryta"
    assert itog["bez_vremeni_sbora"] == 1
    assert any("Время сбора не указано" in s for s in op.stroki_itoga(itog))


def test_14_kommentarii_vtoroj_etap_ot_sbora(okruzhenie, klient_pl):
    from kabinet import kommentarii as km
    from test_kommentarii_2gis import fajl, kom
    baza = okruzhenie["baza"]
    oid = _vtoroj_etap_opublikovan(baza, "2ГИС")
    izmenit(baza, "UPDATE otzyvy SET nomer_otzyva = '901' WHERE id = ?", oid)
    km.zagruzit(fajl(okruzhenie["papka"], [kom("901", "10", "клиника", "2026-11-28", KOROTKIJ)]), baza,
                sobrano="2026-12-05T09:00:00")         # собрано в день «Опубликовал» полного - рано судить
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "otvechena"


# ---------- комментарий клиники в ветке 2ГИС без официального ответа - ответ клиники ----------

def test_v14_otkrytaya_zakryvaetsya_kommentariem_kliniki(okruzhenie, klient_pl):
    from kabinet import kommentarii as km
    from test_kommentarii_2gis import fajl, kom
    baza = okruzhenie["baza"]
    oid = novyj(baza, nomer_otzyva="801")
    itog = km.zagruzit(fajl(okruzhenie["papka"], [kom("801", "10", "клиника", "2026-12-07", "Здравствуйте, разобрались",
                                                      oficialnyj="0")]), baza)
    z = stroka(baza, "SELECT z.status, z.zakryl, v.pl_tekst, v.pl_data FROM zadachi z JOIN otvety v "
                     "ON v.otzyv_id = z.otzyv_id WHERE z.otzyv_id = ?", oid)
    assert (z["status"], z["zakryl"], z["pl_tekst"], z["pl_data"]) == (
        "otvechena", op.ZAKRYL, "Здравствуйте, разобрались", "2026-12-07")
    assert itog["kliniki"]["a"]["zakryto_kommentariem"] == 1


def test_v14_net_lozhnogo_net_otveta(okruzhenie, klient_pl):
    """Опыт E8: «Опубликовал» 3 дня назад, на 2ГИС ответ клиники комментарием, официального нет."""
    from kabinet import kommentarii as km
    from test_kommentarii_2gis import fajl, kom
    baza = okruzhenie["baza"]
    oid = novyj(baza, status="otvechena", zakryl="администратор", opublikovano_kogda=nazad(3), zakryto=nazad(3),
                nomer_otzyva="555")
    km.zagruzit(fajl(okruzhenie["papka"], [kom("555", "10", "клиника", "2026-12-07", "Здравствуйте, разобрались",
                                               oficialnyj="0")]), baza)
    zagruzit(okruzhenie, есть_ответ="0", дата_ответа="", ответ="")
    z = stroka(baza, "SELECT status, net_na_ploshchadke, zakryl FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["net_na_ploshchadke"], z["zakryl"]) == ("otvechena", None, "администратор")


def test_v14_polnyj_sbor_ne_snimaet_otvet_kommentariem(okruzhenie, klient_pl):
    from kabinet import kommentarii as km
    from test_kommentarii_2gis import fajl, kom
    baza = okruzhenie["baza"]
    oid = novyj(baza, nomer_otzyva="802")
    km.zagruzit(fajl(okruzhenie["papka"], [kom("802", "10", "клиника", "2026-12-07", "Ответ клиники", oficialnyj="0")]), baza)
    op.zagruzit(csv_fajl(okruzhenie["papka"], [zapis(есть_ответ="0", дата_ответа="", ответ="")]), baza, sbor_polnyj=True)
    z = stroka(baza, "SELECT z.status, v.pl_tekst FROM zadachi z JOIN otvety v ON v.otzyv_id = z.otzyv_id "
                     "WHERE z.otzyv_id = ?", oid)
    assert (z["status"], z["pl_tekst"]) == ("otvechena", "Ответ клиники")


def test_v14_dva_kommentariya_kliniki_vtoroj_etap_zakryt(okruzhenie, klient_pl):
    """Без официального: первый комментарий клиники - короткий, следующий - полный."""
    from kabinet import kommentarii as km
    from test_kommentarii_2gis import fajl, kom
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza, ploshchadka="2ГИС", status="korotkij_opublikovan", korotkij_opublikovan_kogda=nazad(3),
                       otpravlen_korotkij=KOROTKIJ, nomer_otzyva="803")
    km.zagruzit(fajl(okruzhenie["papka"], [kom("803", "10", "клиника", "2026-12-07", KOROTKIJ, oficialnyj="0")]), baza)
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "korotkij_opublikovan"
    km.zagruzit(fajl(okruzhenie["papka"], [kom("803", "10", "клиника", "2026-12-07", KOROTKIJ, oficialnyj="0"),
                                           kom("803", "11", "клиника", "2026-12-09", "Полный ответ", oficialnyj="0")],
                     imya="k2.csv"), baza)
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "otvechena"


# ---------- Т4 (прокликивание): двухэтапная задача администратора после первого «Опубликовал» не закрывается ----------

def _peresschitat(baza):
    import sqlite3
    from contextlib import closing
    from kabinet import importer
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.row_factory = sqlite3.Row
        importer.peresschitat_otkrytye(conn, conn.execute("SELECT * FROM kliniki WHERE id = 1").fetchone())


def test_t4_dvuhetapnaya_iz_razbora_perezhivaet_pereschet_i_ne_zakryvaetsya(okruzhenie, klient_pl):
    """Настоящая двухэтапная: «полный за 3 дня» в сроке разбора. Пересчёт сроков (импорт) её срок полного не снимает,
    первый «Опубликовал» - короткий ответ, задача не закрыта."""
    from kabinet import sroki
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, data="2026-12-09", zvezd=1, tekst=TEKST, novyj=1, srok_tekst="24 ч, " + sroki.POLNYJ_MARKER,
                          srok="2026-12-10T23:59:59+05:00", srok_polnyj="2026-12-12T23:59:59+05:00",
                          korotkij="Короткий ответ: разбираемся")
    _peresschitat(baza)
    assert stroka(baza, "SELECT srok_polnyj FROM zadachi WHERE otzyv_id = ?", oid)[0] is not None
    vhod(klient_pl, "администратор")
    klient_pl.post(f"/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"})
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "korotkij_opublikovan"


def test_t4_ruchnoj_srok_polnogo_bez_razbora_snimaetsya_pereschetom(okruzhenie, klient_pl):
    """Случай 699 в копии прокликивания: срок разбора «24 ч» (полного нет), srok_polnyj поставлен правкой базы - пересчёт
    сроков по разбору его снимает, задача одноэтапная и закрывается одним «Опубликовал». Это следствие правки базы."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, data="2026-12-09", zvezd=1, tekst=TEKST, novyj=1, srok_tekst="24 ч",
                          srok="2026-12-10T23:59:59+05:00", srok_polnyj="2026-12-12T23:59:59+05:00",
                          korotkij="Короткий ответ: разбираемся")
    _peresschitat(baza)
    assert stroka(baza, "SELECT srok_polnyj FROM zadachi WHERE otzyv_id = ?", oid)[0] is None


# ---------- Т3 (прокликивание): адрес действия, открытый руками, - понятная страница ----------

def test_t3_405_ponyatnaya_stranica(okruzhenie, klient_pl):
    for rol, adres in (("администратор", "/spisok/vzyat-eshche"), ("администратор", "/otzyv/1/opublikoval"),
                       ("управляющий", "/upravlyayushchij/otzyv/1/peredat")):
        vhod(klient_pl, rol)
        r = klient_pl.get(adres)
        assert r.status_code == 405
        assert "Страница не найдена" in r.text and "Method Not Allowed" not in r.text and "detail" not in r.text
    r = klient_pl.get("/net-takoj-stranicy")
    assert "Страница не найдена" in r.text
    r = klient_pl.get("/otzyv/abc")
    assert r.status_code == 404 and "Страница не найдена" in r.text and "detail" not in r.text


# ---------- 2ГИС - официальный ответ изменён после короткого = полный ответ ----------

def test_v15_2gis_oficialnyj_otredaktirovan_net_lozhnogo_vozvrata(okruzhenie, klient_pl):
    """Опыт E6: клиника заменила короткий официальный ответ полным (правкой), комментария нет."""
    from kabinet import kommentarii as km
    from test_kommentarii_2gis import fajl, kom
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza, ploshchadka="2ГИС", status="otvechena", zakryl="администратор", nomer_otzyva="444",
                       korotkij_opublikovan_kogda=nazad(12), opublikovano_kogda=nazad(5), zakryto=nazad(5),
                       otpravlen_korotkij=KOROTKIJ)
    km.zagruzit(fajl(okruzhenie["papka"], [kom("444", "10", "клиника", "2026-11-28", "Полный ответ: разобрались, врач извинился",
                                               data_pravki="2026-12-06")]), baza)
    z = stroka(baza, "SELECT status, net_na_ploshchadke FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["net_na_ploshchadke"]) == ("otvechena", None)


def test_v15_2gis_vtoroj_etap_zakryvaetsya_pravkoj_oficialnogo(okruzhenie, klient_pl):
    from kabinet import kommentarii as km
    from test_kommentarii_2gis import fajl, kom
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza, ploshchadka="2ГИС", status="korotkij_opublikovan", korotkij_opublikovan_kogda=nazad(3),
                       otpravlen_korotkij=KOROTKIJ, nomer_otzyva="445")
    km.zagruzit(fajl(okruzhenie["papka"], [kom("445", "10", "клиника", "2026-12-07", KOROTKIJ)]), baza)
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "korotkij_opublikovan"
    km.zagruzit(fajl(okruzhenie["papka"], [kom("445", "10", "клиника", "2026-12-07", KOROTKIJ + ". Разобрались, ждём вас.",
                                               data_pravki="2026-12-09")], imya="k2.csv"), baza)
    z = stroka(baza, "SELECT status, zakryl, opublikovano_kogda FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["zakryl"], z["opublikovano_kogda"]) == ("otvechena", op.ZAKRYL, "2026-12-09T23:59:59")


def test_v15_2gis_fajl_otvetov_oficialnyj_izmenen_zakryvaet(okruzhenie, klient_pl):
    """Файл ответов 2ГИС: официальный ответ стал другим после короткого - второй этап закрыт (как Яндекс)."""
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza, ploshchadka="2ГИС", status="korotkij_opublikovan", korotkij_opublikovan_kogda=nazad(3),
                       otpravlen_korotkij=KOROTKIJ)
    zagruzit(okruzhenie, ответ=KOROTKIJ, дата_ответа="2026-12-07")
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "korotkij_opublikovan"
    zagruzit(okruzhenie, ответ="Полный ответ: разобрались, врач извинился", дата_ответа="2026-12-09")
    assert stroka(baza, "SELECT status, zakryl FROM zadachi WHERE otzyv_id = ?", oid)[:] == ("otvechena", op.ZAKRYL)


def test_v15_podskazka_2gis_prezhnyaya():
    from kabinet.marshruty_kartochka import PODSKAZKA_VTOROGO_ETAPA
    assert "Добавьте комментарий под своим ответом" in PODSKAZKA_VTOROGO_ETAPA["2ГИС"]


# ---------- закрытая двухэтапная, ответа на площадке нет совсем - на второй этап ----------

def test_v16_dvuhetapnaya_bez_otveta_vozvrashchaetsya_na_vtoroj_etap(okruzhenie, klient_pl):
    """Опыт E7: «Опубликовал» полного 5 дней назад, сбор не видит ответа клиники вовсе."""
    baza = okruzhenie["baza"]
    oid = _vtoroj_etap_opublikovan(baza, "2ГИС")
    izmenit(baza, "UPDATE otvety SET tekst_admin = ? WHERE otzyv_id = ?", "Полный ответ администратора: разобрались", oid)
    zagruzit(okruzhenie, есть_ответ="0", дата_ответа="", ответ="")
    z = stroka(baza, "SELECT status, korotkij_opublikovan_kogda, srok_polnyj, net_na_ploshchadke, komu FROM zadachi "
                     "WHERE otzyv_id = ?", oid)
    assert (z["status"], z["net_na_ploshchadke"], z["komu"]) == ("korotkij_opublikovan", "2026-12-10", "administrator")
    assert z["korotkij_opublikovan_kogda"] and z["srok_polnyj"]
    vhod(klient_pl, "администратор")
    karta = klient_pl.get(f"/otzyv/{oid}").text
    assert "Опубликовал короткий" not in karta
    assert "На площадке ответа нет (10.12.2026)" in karta and "Полный ответ администратора: разобрались" in karta
    n = stroka(baza, "SELECT stalo FROM zhurnal WHERE otzyv_id = ? AND deystvie = 'net_otveta_na_ploshchadke'", oid)[0]
    assert n == "korotkij_opublikovan"


# ---------- «Автор дописал комментарий» у задачи, переданной управляющему ----------

def test_v18_avtor_dopisal_vidit_upravlyayushchij_u_peredannoj(okruzhenie, klient_pl):
    from kabinet import kommentarii as km
    from test_kommentarii_2gis import fajl, kom
    baza = okruzhenie["baza"]
    oid = novyj(baza, status="peredana", peredal="администратор", peredano_kogda=nazad(1), nomer_otzyva="901",
                pl_tekst="Здравствуйте", pl_data="2026-12-02")
    km.zagruzit(fajl(okruzhenie["papka"], [kom("901", "10", "клиника", "2026-12-02", "Здравствуйте"),
                                           kom("901", "20", "автор отзыва", "2026-12-09", "Никто не ответил")]), baza)
    assert stroka(baza, "SELECT status, avtor_dopisal FROM zadachi WHERE otzyv_id = ?", oid)[:] == ("peredana", "2026-12-09")
    vhod(klient_pl, "управляющий")
    assert "Автор дописал комментарий (09.12.2026)" in klient_pl.get(f"/otzyv/{oid}").text  # «Автор дописал комментарий» (было «Автор написал снова»)
    glav = klient_pl.get("/upravlyayushchij").text
    i = glav.find(f'/otzyv/{oid}"')
    assert i >= 0 and "Автор дописал комментарий" in glav[i:i + 3000]
    vhod(klient_pl, "администратор")                     # администратор задачу сейчас не ведёт - строки в карточке нет
    assert "Автор дописал комментарий (" not in klient_pl.get(f"/otzyv/{oid}").text
