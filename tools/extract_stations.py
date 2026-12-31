"""Сборка каталога станций из внешних источников.

Читает два файла в корне репозитория:

* «Интернет радио.xml» — каталог вида Shoutcast: <entry> с полями
  server_name / listen_url / genre;
* «Русские интернет радио.html» — сохранённая страница «Российские Internet-станции»
  (кодировка windows-1251): таблица «№ / название-ссылка / формат / битрейт»,
  жанра в строках нет.

Результат — объединённый список «Название / URL / Жанр» (дубли по URL
схлопываются, жанр «NULL»/пустой считается отсутствующим):

* docs/stations_catalog.csv  — таблица с разделителем «;» в UTF-8 с BOM
  (открывается в русском Excel двойным щелчком);
* docs/stations_catalog.json — массив объектов {"name", "url", "genre"}
  в формате src/radios.json.

Запуск (из корня репозитория):
    venv\\Scripts\\python.exe tools\\extract_stations.py
    venv\\Scripts\\python.exe tools\\extract_stations.py --xml путь --html путь
"""

import argparse
import csv
import html
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit, urlunsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_XML = os.path.join(ROOT, "Интернет радио.xml")
DEFAULT_HTML = os.path.join(ROOT, "Русские интернет радио.html")
DEFAULT_CSV = os.path.join(ROOT, "docs", "stations_catalog.csv")
DEFAULT_JSON = os.path.join(ROOT, "docs", "stations_catalog.json")

HTML_ENCODING = "windows-1251"
CSV_DELIMITER = ";"

# Типичные заглушки имён из XML-каталога Shoutcast («Online Radio», «My Station name»,
# «Default Stream» и т. п.). Записи с ними не отбрасываются — это данные источника,
# но в отчёте показывается, сколько таких станций попало в каталог.
PLACEHOLDER_NAMES = {
    "online radio", "unspecified name", "this is my server name", "default stream",
    "my station name", "orban opticodec-pc encoder", "no name", "stream",
    "radioboss stream", "mb studio", "(null)", "null", "n/a", "none", "-",
}


# --- Общие помощники --------------------------------------------------------

def norm_text(value) -> str:
    """Текст из источника: раскрыть HTML-сущности и схлопнуть пробелы/переводы строк.

    В XML встречается двойное экранирование (&amp;amp; -> &amp; -> &), в HTML —
    &amp; в query-строке URL, поэтому unescape нужен для обоих источников.
    """
    text = html.unescape(value or "")
    return " ".join(text.split())


def clean_genre(value) -> str:
    """Жанр станции: пустая строка, если жанр не указан или равен NULL."""
    genre = norm_text(value)
    return "" if genre.upper() == "NULL" else genre


def url_key(url: str) -> str:
    """Ключ дедупликации: схема и хост в нижнем регистре, без fragment."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(),
                       parts.path, parts.query, ""))


def is_valid_url(url: str) -> bool:
    """URL пригоден для потока: http/https и указан хост."""
    parts = urlsplit(url)
    return parts.scheme.lower() in ("http", "https") and bool(parts.hostname)


# --- Чтение источников ------------------------------------------------------

def read_xml(path: str) -> list:
    """Станции из XML-каталога: список (название, URL, жанр)."""
    root = ET.parse(path).getroot()
    rows = []
    for entry in root.findall("entry"):
        name = norm_text(entry.findtext("server_name"))
        url = norm_text(entry.findtext("listen_url"))
        genre = clean_genre(entry.findtext("genre"))
        rows.append((name, url, genre))
    return rows


ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
CELL_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
LINK_RE = re.compile(r'<a[^>]*href="([^"]*)"[^>]*>(.*?)</a>', re.S)


def read_html(path: str) -> list:
    """Станции из сохранённой HTML-страницы: список (название, URL, жанр).

    В таблице страницы колонки: № / название в <a href=URL> / формат / битрейт;
    жанра нет — возвращается пустая строка.
    """
    with open(path, "rb") as f:
        raw = f.read().decode(HTML_ENCODING)

    rows = []
    for row in ROW_RE.findall(raw):
        if len(CELL_RE.findall(row)) < 4:
            continue
        link = LINK_RE.search(row)
        if link is None:
            continue
        rows.append((norm_text(link.group(2)), norm_text(link.group(1)), ""))
    return rows


# --- Объединение и запись ---------------------------------------------------

def merge(sources: list) -> tuple:
    """Объединение списков станций с дедупликацией по URL.

    sources — последовательность (метка, строки). Первым идёт основной каталог (XML):
    при совпадении URL побеждает первая запись, но пустой жанр дополняется
    из дубля. Возвращает (станции, статистика).
    """
    by_key = {}
    stats = {"added": 0, "duplicates": 0, "bad_url": 0, "no_name": 0, "by_source": {}}

    for label, rows in sources:
        stats["by_source"][label] = 0
        for name, url, genre in rows:
            if not url or not is_valid_url(url):
                stats["bad_url"] += 1
                continue
            if not name:
                name = url
                stats["no_name"] += 1
            known = by_key.get(url_key(url))
            if known is not None:
                stats["duplicates"] += 1
                if not known["genre"] and genre:
                    known["genre"] = genre
                continue
            by_key[url_key(url)] = {"name": name, "url": url, "genre": genre}
            stats["added"] += 1
            stats["by_source"][label] += 1

    stations = sorted(by_key.values(),
                      key=lambda r: (r["genre"] == "", r["genre"].casefold(),
                                     r["name"].casefold(), r["url"]))
    stats["no_genre"] = sum(1 for r in stations if not r["genre"])
    stats["placeholder"] = sum(1 for r in stations
                               if r["name"].strip().casefold() in PLACEHOLDER_NAMES)
    return stations, stats


def write_catalog(stations: list, csv_path: str, json_path: str):
    """Запись результата: CSV (для Excel) и JSON (в формате radios.json)."""
    for path in (csv_path, json_path):
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)

    # UTF-8 с BOM: русский Excel иначе откроет файл в кодировке ANSI
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=CSV_DELIMITER)
        writer.writerow(["Название", "URL", "Жанр"])
        for station in stations:
            writer.writerow([station["name"], station["url"], station["genre"]])

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(stations, f, ensure_ascii=False, indent=2)
        f.write("\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--xml", default=DEFAULT_XML,
                        help="XML-каталог Shoutcast-формата («Интернет радио.xml»)")
    parser.add_argument("--html", default=DEFAULT_HTML,
                        help="сохранённая HTML-страница («Русские интернет радио.html»)")
    parser.add_argument("--csv", default=DEFAULT_CSV,
                        help="куда писать CSV (docs/stations_catalog.csv)")
    parser.add_argument("--json", default=DEFAULT_JSON,
                        help="куда писать JSON (docs/stations_catalog.json)")
    args = parser.parse_args()

    sources = []
    for label, path, reader in (("XML", args.xml, read_xml),
                                ("HTML", args.html, read_html)):
        if not os.path.exists(path):
            print(f"Нет файла {label}: {path}", file=sys.stderr)
            return 1
        rows = reader(path)
        print(f"Прочитано {label}: {len(rows)} записей ({path})")
        sources.append((label, rows))

    stations, stats = merge(sources)
    write_catalog(stations, args.csv, args.json)

    print(f"Добавлено станций: {stats['added']} (XML {stats['by_source']['XML']}, "
          f"HTML {stats['by_source']['HTML']})")
    print(f"Отброшено: дублей URL — {stats['duplicates']}, некорректных URL — "
          f"{stats['bad_url']}, без названия — {stats['no_name']}")
    print(f"Станций без жанра: {stats['no_genre']} из {len(stations)}")
    print(f"Станций с шаблонными именами (Online Radio, My Station name, "
          f"Default Stream и т. п.): {stats['placeholder']}")
    print(f"CSV : {args.csv} ({os.path.getsize(args.csv)} байт)")
    print(f"JSON: {args.json} ({os.path.getsize(args.json)} байт)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
