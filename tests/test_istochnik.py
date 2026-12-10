"""RAZB-01 / RAZB-04: в базе лежат поля всех узлов цепочки; кабинет сам GigaChat не вызывает; разбор шёл в два потока."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing

import pytest

from kabinet import importer, nastrojki

KOREN = nastrojki.KOREN
OCENSHIK = KOREN.parent / "ocenshik" / "progony"
ZAPUSK = OCENSHIK / "2026-12-01-demo-3-kliniki" / "zapusk.sh"
PAPKA_RAZBORA = OCENSHIK / "2026-11-29-a2-bloki"
TABLICA = PAPKA_RAZBORA / "tablica-v5.json"


def test_kabinet_ne_vyzyvaet_gigachat():
    """(а) T-01-11: ни одного импорта модуля с «giga» в имени и ни одного упоминания переменной ключа."""
    imya_klyucha = "GIGACHAT_" + "AUTH_KEY"      # из двух частей, чтобы сам тест не совпал с поиском
    faily = sorted((KOREN / "kabinet").rglob("*.py"))
    assert faily, "не найдены файлы пакета kabinet"
    for fajl in faily:
        tekst = fajl.read_text(encoding="utf-8")
        for stroka in tekst.splitlines():
            assert not re.match(r"\s*(import|from)\s+.*giga", stroka, re.IGNORECASE), f"{fajl.name}: {stroka}"
        assert imya_klyucha not in tekst, f"{fajl.name} упоминает переменную ключа GigaChat"


def test_razbor_shel_v_dve_dorozhki():
    """(б) две параллельные дорожки = не больше двух обращений к GigaChat одновременно."""
    if not ZAPUSK.exists():
        pytest.skip("нет zapusk.sh разбора трёх клиник (файлы прогонов разбора в репозиторий не входят)")
    dorozhki = [s for s in ZAPUSK.read_text(encoding="utf-8").splitlines() if s.startswith("( run ")]
    assert len(dorozhki) == 2


def _klyuchi_po_faylu(fajl, kod, ploshchadka="2ГИС"):
    """-> {klyuch: ne_razobran в итоге}: «не разобран» заменяется разобранной, обратно - нет (как в импорте). Ключ - как
    в импорте: площадка и номер одинаковой записи в своём файле."""
    itog = {}
    perezapusk = fajl.with_name(fajl.name.replace("konvejer3-demo-", "konvejer3-perezapusk-"))   # перегон «не разобранных»
    fajly = [(fajl, ploshchadka)]
    if perezapusk != fajl and perezapusk.is_file():
        fajly.append((perezapusk, ploshchadka))
    # свежий сбор: импорт читает и konvejer3-novye-<kod>-*.jsonl рядом с istochnik (importer.fajly_novyh); после
    # настоящего сбора такие файлы есть - их отзывы тоже в базе
    shablon = importer._shablon_novyh(kod)
    for novyj in sorted(fajl.parent.glob(f"konvejer3-novye-{kod}-*.jsonl")):
        m = shablon.match(novyj.name)
        if m:
            fajly.append((novyj, importer.ploshchadka_otzyva(m.group(2))))
    for f, pl in fajly:
        nomera = {}
        for stroka in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                z = json.loads(stroka)
            except ValueError:
                continue
            if not isinstance(z, dict):
                continue
            avtor = importer._avtor_zapisi(z)
            osnova = (str(z.get("data")), str(z.get("zvezd")), avtor, str(z.get("tekst")))
            nomera[osnova] = nomera.get(osnova, 0) + 1
            k = importer.klyuch_otzyva(kod, z.get("data"), z.get("zvezd"), z.get("tekst"), pl, avtor, nomera[osnova])
            ne = any("не разобран" in str(p).lower() for p in (z.get("pometki") or []))
            itog[k] = itog.get(k, True) and ne
    return itog


def test_v_baze_polya_vseh_uzlov_cepochki(okruzhenie, monkeypatch):
    """(в) настоящий разбор цепочки: «Редактор тайны» и «Проверка правил» оставили следы, «не разобран» посчитан точно.
    Демо Test Clinic: на файлах Test Clinic (обезличенные записи настоящего разбора) вместо файлов настоящих клиник."""
    from datetime import date
    from demo_test_clinic import KOD, konfig_test_clinic
    monkeypatch.setenv("KABINET_KLINIKI", str(konfig_test_clinic(okruzhenie["papka"] / "razbor", date.today())))
    if TABLICA.exists():
        monkeypatch.setenv("KABINET_TABLICA", str(TABLICA))
    itogi = importer.importirovat_vse()
    klinika = next(i for i in itogi if i["kod"] == KOD)
    assert klinika["dobavleno"] > 0

    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn:
        kod_klinik = [r[0] for r in conn.execute("SELECT kod FROM kliniki")]
        kolonki = {r[1] for r in conn.execute("PRAGMA table_info(razbor)")}
        assert {"syroe", "podskazka", "zadacha_obratilsya", "ne_razobran"} <= kolonki
        ozhidaemo_ne_razobran = 0
        for kod in kod_klinik:
            fajl = _fajl_klinik(conn, kod)
            if fajl is None or not fajl.is_file():
                continue
            po_faylu = _klyuchi_po_faylu(fajl, kod)
            v_baze = {r[0]: r[1] for r in conn.execute(
                "SELECT o.klyuch, r.ne_razobran FROM otzyvy o JOIN razbor r ON r.otzyv_id = o.id "
                "JOIN kliniki k ON k.id = o.klinika_id WHERE k.kod = ?", (kod,))}
            for klyuch, ne in v_baze.items():            # файл мог подрасти после импорта - сверяем то, что уже в базе
                assert klyuch in po_faylu
                assert ne == (1 if po_faylu[klyuch] else 0)
            ozhidaemo_ne_razobran += sum(1 for k in v_baze if po_faylu[k])
        assert conn.execute("SELECT COUNT(*) FROM razbor WHERE ne_razobran = 1").fetchone()[0] == ozhidaemo_ne_razobran

        zapisej = 0
        for syroe, ocenka, ne_razobran in conn.execute("SELECT syroe, ocenka, ne_razobran FROM razbor"):
            zapisej += 1
            z = json.loads(syroe)
            assert "posle_redaktora" in z and "narusheniya" in z     # прошли «Редактор тайны» и «Проверку правил»
            if not ne_razobran:
                assert ocenka is not None                            # оценка по тексту есть
        assert zapisej > 0


def _fajl_klinik(conn, kod):
    istochnik = conn.execute("SELECT istochnik FROM kliniki WHERE kod = ?", (kod,)).fetchone()[0]
    if not istochnik:
        return None
    from pathlib import Path
    p = Path(istochnik)
    return p if p.is_absolute() else KOREN / p
