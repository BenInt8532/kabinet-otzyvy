"""Цепочка GigaChat лежит в модуле (cepochka/): кабинет по умолчанию ссылается на неё, все файлы, которые она читает
при запуске с окружением кабинета, есть в модуле; результаты цепочки - в data/ (не в git, не рядом с кодом)."""
from __future__ import annotations

import re
from pathlib import Path

from kabinet import nastrojki, pohvala, sbor_novyh

KOREN = nastrojki.KOREN
CEPOCHKA = KOREN / "cepochka"
KONVEJER = CEPOCHKA / "konvejer_a2_v3.py"


def _vnutri(put: Path, papka: Path) -> bool:
    try:
        put.resolve().relative_to(papka.resolve())
        return True
    except ValueError:
        return False


def _po_umolchaniyu(z: str) -> Path:
    p = Path(z)
    return p if p.is_absolute() else (KOREN / p).resolve()


def test_kabinet_po_umolchaniyu_ssylaetsya_na_cepochku_modulya():
    cep = _po_umolchaniyu(sbor_novyh.PO_UMOLCHANIYU["KABINET_SBOR_CEPOCHKA"])
    assert cep == KONVEJER.resolve() and cep.is_file()
    vyhod = _po_umolchaniyu(sbor_novyh.PO_UMOLCHANIYU["KABINET_SBOR_VYHOD"])
    assert _vnutri(vyhod, KOREN / "data") and not _vnutri(vyhod, CEPOCHKA)
    tablica = _po_umolchaniyu(nastrojki.PO_UMOLCHANIYU["KABINET_TABLICA"])
    assert tablica == (CEPOCHKA / "tablicy" / "tablica-v5.json").resolve() and tablica.is_file()
    for klyuch, imya in (("KABINET_POHVALA_OBEZLICHIVANIE", "obezlichivanie.py"),
                         ("KABINET_POHVALA_GIGACHAT", "gigachat_api.py")):
        p = _po_umolchaniyu(pohvala.PO_UMOLCHANIYU[klyuch])
        assert p == (CEPOCHKA / imya).resolve() and p.is_file()
    # ни один путь по умолчанию не ведёт в папку нашей стороны рядом с модулем
    for z in (*sbor_novyh.PO_UMOLCHANIYU.values(), *nastrojki.PO_UMOLCHANIYU.values(), *pohvala.PO_UMOLCHANIYU.values()):
        assert not _vnutri(_po_umolchaniyu(z), KOREN.parent / "ocenshik"), z


def test_vse_fajly_cepochki_est_v_module():
    kod = KONVEJER.read_text(encoding="utf-8")
    # промпты и таблицы: PROMPTY / "имя", TABLICY / "имя", а для выбираемых окружением - версия по умолчанию
    prompty = set(re.findall(r'PROMPTY / "([^"]+)"', kod))
    prompty |= set(re.findall(r'os\.environ\.get\("(?:RAZBOR|USHEL|PRAVILA)", "([^"]+)"\)', kod))
    temy = re.search(r'"prompt-temy-" \+ os\.environ\.get\("TEMY", "([^"]+)"\)', kod)
    assert temy, "не найдена версия промпта тем"
    prompty.add(f"prompt-temy-{temy.group(1)}.txt")
    tablicy = set(re.findall(r'TABLICY / "([^"]+)"', kod))
    assert len(prompty) == 9 and tablicy == {"bank-fraz.json", "tablica-v5.json"}
    for imya in prompty:
        assert (CEPOCHKA / "prompty" / imya).is_file(), imya
    for imya in tablicy:
        assert (CEPOCHKA / "tablicy" / imya).is_file(), imya
    # свои модули цепочки - рядом с ней
    for modul in ("gigachat_api", "obezlichivanie", "kod_pravil"):
        assert (CEPOCHKA / f"{modul}.py").is_file(), modul
    # цепочка не читает и не пишет папки нашей стороны
    for f in ("konvejer_a2_v3.py", "gigachat_api.py", "kod_pravil.py", "obezlichivanie.py"):
        assert "ocenshik" not in (CEPOCHKA / f).read_text(encoding="utf-8"), f
    assert "progony" not in kod


def test_spisok_nakrutki_ne_v_module():
    """Список клиник с накруткой - данные нашей стороны: в модуле его нет, цепочка без него ставит «net»."""
    kod = KONVEJER.read_text(encoding="utf-8")
    assert 'if SPISOK_NAKRUTKI.is_file() else {}' in kod
    assert not (CEPOCHKA / "algoritm-v1d-kliniki.csv").exists()
    assert "cepochka/algoritm-v1d-kliniki.csv" in (KOREN / ".gitignore").read_text(encoding="utf-8")


def test_obezlichivanie_bez_papki_ocenshik(tmp_path):
    """Словарь имён обезличивания - файл модуля cepochka/tablicy/imena.txt: копия модуля в пустой папке (рядом нет
    ocenshik и таблиц отзывов) загружается, словарь = строкам файла, имя из словаря маскируется, сотрудник - нет."""
    import importlib.util
    import shutil
    (tmp_path / "tablicy").mkdir()
    shutil.copy(CEPOCHKA / "obezlichivanie.py", tmp_path / "obezlichivanie.py")
    shutil.copy(CEPOCHKA / "tablicy" / "imena.txt", tmp_path / "tablicy" / "imena.txt")
    assert not (tmp_path.parent / "ocenshik").exists() and not (tmp_path.parent.parent / "ocenshik").exists()
    spec = importlib.util.spec_from_file_location("obezlichivanie_bez_ocenshik", tmp_path / "obezlichivanie.py")
    ob = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ob)
    stroki = (CEPOCHKA / "tablicy" / "imena.txt").read_text(encoding="utf-8").splitlines()
    assert ob.IMENA == set(stroki) and len(ob.IMENA) == len(stroki) > 1000
    assert "айгерим" in ob.IMENA
    t, zam = ob.maskirovat("Спасибо, мне помогла Айгерим. Лечила доктор Иванова, звоните +7 701 234 56 78.", ["Иванова Мария"])
    assert "Айгерим" not in t and "[ИМЯ]" in t and "Иванова" in t and "[ТЕЛЕФОН]" in t
    assert zam.get("[ИМЯ]") == 1
