#!/usr/bin/env python3
"""Write the wiki's numbers out as plain JSON for other people to use.

    python3 _build/export_open_data.py --out ../clash-of-clans-data

This is what the public data repository (github.com/GoblinsFarm/clash-of-clans-data)
is generated from. It publishes numbers only: names, quick facts and level
tables, each with the address of its wiki page. The written prose stays on the
site, and no artwork is exported at all. Run it after every data refresh, then
commit and push the other repository.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import calculator
from build import WIKI_COLLECTIONS, load, game_build

BASE = "https://goblinsfarm.com"
# Hand-written, so not data.
SKIP = {"mechanics"}

_NUMBER = re.compile(r"^-?[\d,]+(?:\.\d+)?$")
_COST = re.compile(r"^([\d,]+)\s+([A-Za-z][A-Za-z ]*?)$")
_DURATION = re.compile(r"(\d+)\s*([dhms])")
_SECONDS = {"d": 86400, "h": 3600, "m": 60, "s": 1}


def key(column: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", column.lower()).strip("_")


def typed(column: str, cell):
    """One table cell as something a program can use without parsing English.
    Unknown and not-applicable both become null; the text table keeps which."""
    text = str(cell).strip()
    if text in ("—", "-", "", "TODO"):
        return None
    name = column.lower()
    if "time" in name:
        if text == "Instant":
            return 0
        parts = _DURATION.findall(text)
        if parts and not re.sub(r"[\d\sdhms]", "", text):
            return sum(int(n) * _SECONDS[u] for n, u in parts)
    if "cost" in name:
        m = _COST.match(text)
        if m:
            return {"amount": int(m.group(1).replace(",", "")), "resource": m.group(2)}
    if _NUMBER.match(text):
        number = float(text.replace(",", ""))
        return int(number) if number.is_integer() else number
    return text


def records(table: dict) -> list[dict]:
    columns = table["columns"]
    names = [key(c) + ("_seconds" if "time" in c.lower() else "") for c in columns]
    return [{n: typed(c, cell) for n, c, cell in zip(names, columns, row)}
            for row in table["rows"]]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="directory of the data repository")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    (out / "data").mkdir(parents=True, exist_ok=True)

    build = game_build()
    index, collections, total = [], {}, 0
    for name, folder in WIKI_COLLECTIONS:
        data = load(name)
        if not data:
            continue
        collections[name] = {"data": data, "folder": folder}
        if name in SKIP:
            continue
        source = data.get("source") or {}
        entries = []
        for entry in data.get("entries", []):
            entries.append({
                "name": entry["name"],
                "slug": entry["slug"],
                "url": f"{BASE}/{folder}/{entry['slug']}.html",
                "facts": entry.get("quick") or {},
                "tables": [{"caption": t.get("caption", ""), "columns": t["columns"],
                            "rows": t["rows"], "records": records(t)}
                           for t in entry.get("tables") or []],
            })
        doc = {
            "collection": name,
            "game_build": source.get("game_version") or build,
            "read_on": source.get("fetched"),
            "wiki": f"{BASE}/{folder}/",
            "attribution": source.get("attribution", ""),
            "entries": entries,
        }
        (out / "data" / f"{name}.json").write_text(
            json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        index.append({"collection": name, "file": f"data/{name}.json",
                      "entries": len(entries), "wiki": doc["wiki"]})
        total += len(entries)

    calc = calculator.build(collections)
    for item in calc["items"]:
        item["url"] = f"{BASE}/{item.pop('u')}"
        item["name"], item["group"] = item.pop("n"), item.pop("g")
        item["cumulative_by_town_hall"] = item.pop("c")
    (out / "data" / "upgrade_costs.json").write_text(json.dumps({
        "game_build": build,
        "calculator": f"{BASE}/tools/upgrade-calculator/",
        "how_to_read": "cumulative_by_town_hall[n-1] is [gold, elixir, dark_elixir, seconds] "
                       "for everything a Town Hall n village may build of this item, every "
                       "level times every copy. Hero equipment rows are seven long: the same "
                       "four, then [shiny_ore, glowy_ore, starry_ore]. Subtract the previous "
                       "Town Hall to get what is new at n. A group's queue says where its "
                       "seconds are spent: builder, lab, pets (the Pet House) or none.",
        **calc,
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    (out / "data" / "index.json").write_text(json.dumps({
        "game_build": build, "collections": index, "entries": total,
        "upgrade_costs": "data/upgrade_costs.json", "site": f"{BASE}/wiki/",
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {len(index)} collections, {total} entries, build {build} -> {out / 'data'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
