#!/usr/bin/env python3
"""Refresh shows.json from the Musica Viva Australia website.

Reads the "Live In School Tour Dates" table on each show page listed in
shows-config.json and writes shows.json, which the email builder loads.

The website is the source of truth for which shows tour where, and when.
shows-config.json supplies what the website does not carry: each state's
metro area, the region names the builder uses, the "new" badge and known
term week numbers.

If the website looks wrong (a page will not load, or far fewer dates come back
than last time) the script stops with an error and leaves shows.json as it was.
"""
import html
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "shows-config.json"
OUTPUT = HERE / "shows.json"
STATE_CODES = "NSW|VIC|QLD|WA|SA|TAS|ACT|NT"
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
UA = "Mozilla/5.0 (compatible; MVA-email-builder-date-check)"


def fetch(url):
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # retried, then reported
            last = e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"could not load {url}: {last}")


def read_tour_table(page):
    """Return [(area heading, [date row, ...]), ...] from one show page."""
    start = page.find('id="datesTarget"')
    if start < 0:
        return None
    end = page.find("</table>", start)
    block = page[start:end if end > 0 else len(page)]
    out, current = [], None
    for cell in re.findall(r"<td[^>]*>(.*?)</td>", block, re.S):
        text = html.unescape(re.sub(r"<[^>]+>", "", cell))
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        if re.search(r"<b>|<strong>", cell):
            current = (text, [])
            out.append(current)
        elif current:
            current[1].append(text)
    return out


def tidy_dates(text):
    text = re.sub(r"\s*[-–—]\s*", "–", text.strip())
    text = re.sub(r"\s*&\s*", " & ", text)
    return re.sub(r"\s*,\s*", ", ", text)


def parse_row(row):
    """'2027 - Term 3 (26 - 30 Jul)' -> dict, or None if the format is unfamiliar."""
    m = re.match(r"^(\d{4})\s*[-–—]\s*Term\s*(\d)\s*\((.*)\)\s*$", row)
    if not m:
        return None
    inner = m.group(3)
    sold = bool(re.search(r"sold\s*out", inner, re.I))
    inner = re.sub(r"\s*[-–—,]?\s*sold\s*out\s*", "", inner, flags=re.I)
    return {"year": int(m.group(1)), "term": int(m.group(2)), "dates": tidy_dates(inner), "sold": sold}


def date_set(text):
    """Comparable set of date ranges, ignoring spacing, term and week notes."""
    text = text.split("|")[0]
    text = re.sub(r"\([^)]*\)", "", text)
    text = re.sub(r"[–—]", "-", text)
    return {p.replace(" ", "").lower() for p in re.split(r"[&,]", text) if p.strip()}


def sort_key(dates):
    day = re.search(r"\d+", dates)
    month = re.search(r"(?i)\b(" + "|".join(MONTHS) + r")", dates)
    return (MONTHS.index(month.group(1).lower()) if month else 99, int(day.group()) if day else 99)


def dateline(rows, known):
    """Builder dateline. Keeps the known week numbers when the dates are unchanged."""
    sold = any(r["sold"] for r in rows)
    joined = " & ".join(r["dates"] for r in rows)
    if known and date_set(known) == date_set(joined):
        line = re.sub(r"\s*\|\s*SOLD OUT\s*$", "", known)
    elif len({r["term"] for r in rows}) == 1:
        line = f"{joined} | Term {rows[0]['term']}"
    else:
        glue = "; " if any("&" in r["dates"] for r in rows) else " & "
        line = glue.join(f"{r['dates']} (T{r['term']})" for r in rows)
    return line + (" | SOLD OUT" if sold else "")


def main():
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    year = cfg["year"]
    aliases = cfg.get("areaNames", {})
    base = cfg["states"]

    # 1. Read the website: site[state][area][slug] = [parsed rows]
    site, warnings, total_rows, odd_rows, empty_shows = {}, [], 0, 0, []
    for slug, url in cfg["showPages"].items():
        table = read_tour_table(fetch(url))
        if table is None:
            empty_shows.append(slug)
            warnings.append(f"{slug}: no tour dates table on {url}")
            continue
        found = 0
        for heading, rows in table:
            m = re.match(r"^(.*?)\s+(" + STATE_CODES + r")$", heading)
            if not m:
                warnings.append(f"{slug}: area heading without a state: '{heading}'")
                continue
            state, area = m.group(2), m.group(1).strip()
            area = aliases.get(f"{state}|{area}", area)
            for row in rows:
                parsed = parse_row(row)
                total_rows += 1
                if parsed is None:
                    odd_rows += 1
                    warnings.append(f"{slug}: unfamiliar date format '{row}' ({heading})")
                    continue
                if parsed["year"] != year:
                    continue
                site.setdefault(state, {}).setdefault(area, {}).setdefault(slug, []).append(parsed)
                found += 1
        if not found:
            empty_shows.append(slug)
        time.sleep(0.5)

    # 2. Refuse to publish if the website read looks broken.
    kept = sum(len(rows) for s in site.values() for a in s.values() for rows in a.values())
    previous = 0
    if OUTPUT.exists():
        try:
            previous = json.loads(OUTPUT.read_text(encoding="utf-8")).get("dateCount", 0)
        except Exception:
            previous = 0
    problems = []
    if len(empty_shows) > 3:
        problems.append(f"{len(empty_shows)} shows came back with no {year} dates: {', '.join(empty_shows)}")
    if total_rows and odd_rows / total_rows > 0.2:
        problems.append(f"{odd_rows} of {total_rows} date rows were in an unfamiliar format")
    if previous and kept < previous * 0.6:
        problems.append(f"only {kept} dates found, down from {previous} last time")
    if kept == 0:
        problems.append("no dates found at all")
    if problems:
        print("NOT UPDATED. The website read looks wrong:", file=sys.stderr)
        for p in problems + warnings:
            print("  - " + p, file=sys.stderr)
        sys.exit(1)

    # 3. Known weeks and "new" badges from the config.
    known, new_slugs = {}, set()
    for code, st in base.items():
        areas = [(st["primary"], st.get("primaryShows", []))] + [(r["name"], r["shows"]) for r in st.get("regions", [])]
        for name, shows in areas:
            for s in shows:
                known[(code, name, s["slug"])] = s.get("dateline", "")
                if s.get("isNew"):
                    new_slugs.add(s["slug"])

    def build(code, name):
        shows = []
        for slug, rows in site.get(code, {}).get(name, {}).items():
            seen, unique = set(), []
            for r in rows:  # two website areas can map to one builder region
                if (r["term"], r["dates"]) not in seen:
                    seen.add((r["term"], r["dates"]))
                    unique.append(r)
            rows = sorted(unique, key=lambda r: sort_key(r["dates"]))
            shows.append({
                "slug": slug,
                "dateline": dateline(rows, known.get((code, name, slug))),
                "isNew": slug in new_slugs,
                "_k": sort_key(rows[0]["dates"]),
            })
        shows.sort(key=lambda s: s["_k"])
        for s in shows:
            del s["_k"]
        return shows

    # 4. Assemble in the shape the builder expects.
    states = {}
    for code, st in base.items():
        out = {k: v for k, v in st.items() if k not in ("primaryShows", "regions")}
        out["primaryShows"] = build(code, st["primary"])
        order = [r["name"] for r in st.get("regions", [])]
        extra = sorted(a for a in site.get(code, {}) if a != st["primary"] and a not in order)
        out["regions"] = []
        for name in order + extra:
            shows = build(code, name)
            if shows:
                out["regions"].append({"name": name, "shows": shows})
            else:
                warnings.append(f"{code}: '{name}' has no {year} dates on the website, so it was left out")
        states[code] = out

    result = {
        "checked": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "Live In School Tour Dates tables on musicaviva.com.au show pages",
        "year": year,
        "dateCount": kept,
        "warnings": warnings,
        "states": states,
    }
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"shows.json updated: {kept} dates across {sum(1 + len(s['regions']) for s in states.values())} areas")
    for w in warnings:
        print("  note: " + w)


if __name__ == "__main__":
    main()
