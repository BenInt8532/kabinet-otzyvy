"""Выписка словаря имён обезличивания (cepochka/obezlichivanie.py) в файл модуля cepochka/tablicy/imena.txt.

Нужны исходные таблицы сбора отзывов (CSV «;», UTF-8 с BOM, колонки «автор» и «tekst») - в репозиторий не входят;
готовый словарь уже лежит в cepochka/tablicy/imena.txt, для работы кабинета запускать скрипт не нужно.
Словарь строится из поля «автор» собранных отзывов: первое слово автора с заглавной, встретилось не меньше
3 раз и редко (меньше 20 раз) пишется со строчной в текстах отзывов, минус служебные слова NE_IMENA. В модуль идёт
только этот список имён - сами таблицы отзывов в модуль не копируются.

Запуск вручную, из папки модуля (пути к таблицам - аргументами):
    .venv\\Scripts\\python.exe scripts\\vypisat_imena.py <таблица.csv> [<таблица.csv> ...]             - записать файл
    .venv\\Scripts\\python.exe scripts\\vypisat_imena.py <таблица.csv> [...] --proverit  - только сравнить с файлом
Формат файла: одно имя на строку, строчными, по алфавиту, UTF-8 без BOM.
"""
import csv
import re
import sys
from collections import Counter
from pathlib import Path

MODUL = Path(__file__).resolve().parents[1]
VYHOD = MODUL / "cepochka" / "tablicy" / "imena.txt"

sys.path.insert(0, str(MODUL / "cepochka"))
from obezlichivanie import NE_IMENA  # noqa: E402

csv.field_size_limit(10**9)


def postroit(fajly: list[Path]) -> set[str]:
    c, mal = Counter(), Counter()
    for f in fajly:
        with open(f, encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh, delimiter=";"):
                w = (r.get("автор") or "").split()
                if w and re.fullmatch(r"[А-ЯЁA-Z][а-яёa-z]{2,14}", w[0]):
                    c[w[0].lower()] += 1
                for x in re.findall(r"(?<![А-ЯЁа-яё])[а-яё]{3,15}", r.get("tekst") or ""):
                    mal[x] += 1          # слово со строчной в текстах: частое («отзыв», «мой») - не имя
    return {w for w, k in c.items() if k >= 3 and mal[w] < 20} - NE_IMENA


def main() -> int:
    fajly = [Path(a) for a in sys.argv[1:] if not a.startswith("--")]
    if not fajly:
        print("Укажите исходные таблицы сбора отзывов (CSV) аргументами: они в репозиторий не входят.\n"
              "Готовый словарь уже лежит в cepochka/tablicy/imena.txt.", file=sys.stderr)
        return 2
    net = [str(f) for f in fajly if not f.is_file()]
    if net:
        print("Нет таблиц сбора: " + ", ".join(net) + "\n"
              "Исходные таблицы сбора в репозиторий не входят; готовый словарь - cepochka/tablicy/imena.txt.",
              file=sys.stderr)
        return 2
    imena = postroit(fajly)
    if "--proverit" in sys.argv:
        v_fajle = set(VYHOD.read_text(encoding="utf-8").split()) if VYHOD.is_file() else set()
        print(f"построено {len(imena)}, в файле {len(v_fajle)}, "
              f"нет в файле {len(imena - v_fajle)}, лишних в файле {len(v_fajle - imena)}")
        return 0 if imena == v_fajle else 1
    VYHOD.write_text("".join(i + "\n" for i in sorted(imena)), encoding="utf-8", newline="\n")
    print(f"записано {len(imena)} имён -> {VYHOD}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
