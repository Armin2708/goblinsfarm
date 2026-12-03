#!/usr/bin/env python3
"""Turn the app's CHANGELOG.md into the /dev-notes/ section.

    python3 _build/devnotes.py ../clashofclans/CHANGELOG.md
    python3 _build/build.py --check

Why this exists
---------------
The app keeps a changelog and the site said nothing about it, so the only way
to see what a release changed was to open the installer's release page. This
reads that changelog and writes `_build/data/devnotes.json`: one page per
release line (1.5, 1.6, ...) holding every version in it, and the data for the
timeline on the hub -- every version with its date, what kind of release it was
and how many things it added, changed and fixed (`hub.timeline`, drawn by
templates/timeline.html.j2).

The changelog is the source. Re-run this after each release rather than editing
the JSON; the only hand-written parts are the titles and summaries in SERIES
and the hub prose below, and a release line with no SERIES entry stops the run
so a new line cannot ship with a placeholder title.
"""
from __future__ import annotations

import html
import json
import re
import sys
from datetime import date
from pathlib import Path

OUT = Path(__file__).resolve().parent / "data" / "devnotes.json"

# Versions the changelog does not date (it starts at 1.2.0). From the release tags.
KNOWN_DATES = {"1.1.0": "2026-06-17"}

SERIES = {
    "1.7": {
        "sign": "Free 3-day trial",
        "name": "Goblins Farm 1.7: a free 3-day trial",
        "head_title": "Goblins Farm 1.7 Dev Notes — Free 3-Day Trial",
        "description": "What changed in Goblins Farm 1.7: a new install can farm free for "
                       "3 days with both bases unlocked, no email or payment details.",
        "summary": "The 1.7 line lets you see the bot farm your own village before you "
                   "pay for it. One trial per computer, both bases unlocked, and the app "
                   "shows how long is left.",
    },
    "1.6": {
        "sign": "4x battle speed and phone status",
        "name": "Goblins Farm 1.6: 4x battle speed, phone status and village screenshots",
        "head_title": "Goblins Farm 1.6 Dev Notes — 4x Battle Speed, Phone Status, Screenshots",
        "description": "What changed in Goblins Farm 1.6: battles finish at 4x speed, the phone "
                       "Status reply shows your resources, a village screenshot arrives when the "
                       "farm is done, and a long list of reliability fixes.",
        "summary": "The 1.6 line is about the bot looking after itself. It taps the new 4x "
                   "speed button, handles Connection lost dialogs and slow emulators, and "
                   "tells your phone what it actually has in storage.",
    },
    "1.5": {
        "sign": "Builder Base farming",
        "name": "Goblins Farm 1.5: Builder Base farming",
        "head_title": "Goblins Farm 1.5 Dev Notes — Builder Base Farming and the New Game UI",
        "description": "What changed across Goblins Farm 1.5.0 to 1.5.8: Builder Base farming, "
                       "separate licences per base, support for the redesigned Clash of Clans "
                       "interface, and Star Bonus chests.",
        "summary": "1.5 added a second village. The bot learned to sail to the Builder Base, "
                   "claim the elixir cart and fight both battle stages, then spent eight "
                   "releases keeping up with a redesigned game interface.",
    },
    "1.4": {
        "sign": "A new name, licences and guided setup",
        "name": "Goblins Farm 1.4: a new name, licences and guided setup",
        "head_title": "Goblins Farm 1.4 Dev Notes — New Name, Licences and Guided Setup",
        "description": "What changed across Goblins Farm 1.4.0 to 1.4.3: the Goblins Farm name "
                       "and logo, one-time licence activation, a six-step setup wizard, and a "
                       "signed and notarized macOS app.",
        "summary": "1.4 is where the project became Goblins Farm: a name, a logo, a licence "
                   "you buy once, a setup wizard that finds the emulator for you, and a macOS "
                   "app that opens without security warnings.",
    },
    "1.3": {
        "sign": "Phone notifications and remote control",
        "name": "Goblins Farm 1.3: phone notifications and remote control",
        "head_title": "Goblins Farm 1.3 Dev Notes — Phone Notifications and Remote Control",
        "description": "What changed across Goblins Farm 1.3.0 to 1.3.2: phone notifications "
                       "through ntfy, Stop / Start / Restart / Status from your phone, and fixes "
                       "for restart loops on slow PCs.",
        "summary": "1.3 put the bot on your phone. Updates arrive as notifications and the "
                   "buttons on them stop, start or restart the farm, with no account and no "
                   "server to run.",
    },
    "1.2": {
        "sign": "Dark Elixir farming and instant Stop",
        "name": "Goblins Farm 1.2: Dark Elixir farming and instant Stop",
        "head_title": "Goblins Farm 1.2 Dev Notes — Dark Elixir Farming and Instant Stop",
        "description": "What changed in Goblins Farm 1.2: Dark Elixir farming, target sliders on "
                       "the Farm page, a stop-mode switch, a Stop button that acts within a "
                       "second, and a rebuilt Logs tab.",
        "summary": "1.2 made it a three-resource farmer. Dark Elixir joined gold and elixir, "
                   "targets became sliders, and Stop started meaning stop now rather than "
                   "after this attack.",
    },
    "1.1": {
        "sign": "The first builds",
        "name": "Goblins Farm 1.0 and 1.1: the first builds",
        "head_title": "Goblins Farm 1.0 and 1.1 Dev Notes — The First Builds",
        "description": "The first Goblins Farm releases, from the first macOS build in March "
                       "2026 to the first Windows installer in June: what was tried, what was "
                       "dropped, and what the app settled on.",
        "summary": "The first three months, before there was a changelog. A macOS-only build, "
                   "an experiment with a trained object detector that was dropped, and the "
                   "first Windows installer.",
    },
}

# Releases older than the changelog, written from the release tags and commit
# history. Appended to the oldest series page. Each item is (kind, lead, rest);
# `builds` is how many tagged releases the row stands for.
EARLY = [
    {"label": "1.0.4 to 1.0.10", "date": "2026-06-12", "builds": 7, "items": [
        ("new", "Faster screen reading",
         "The bot stopped taking one screenshot at a time and started reading a continuous "
         "video stream from the emulator."),
        ("changed", "A trained object detector was tried and dropped",
         "It was built between March and June and taken back out of the runtime in these "
         "builds. Screen detection went back to matching known buttons and screen regions, "
         "which is what every release since has used."),
        ("fixed", "The macOS app starts and stays up",
         "Seven builds in one day: the bundled ffmpeg and its libraries are found, the app's "
         "own files resolve from inside the bundle, and the updater works for the farm-only "
         "app."),
        ("changed", "Dark mode, and a window that fits the screen", ""),
    ]},
    {"label": "1.0.1 to 1.0.3", "date": "2026-03-27", "builds": 3, "items": [
        ("fixed", "Stability fixes",
         "For settings, the update checker and the template cache when several parts of the "
         "app use them at once."),
        ("fixed", "The packaged app can save its own screen templates", ""),
    ]},
    {"label": "1.0.0", "date": "2026-03-18", "builds": 1, "items": [
        ("new", "The first build, macOS only",
         "A farming loop that searches for a base, reads the loot on offer, attacks or "
         "skips, and stops when gold and elixir reach a target."),
        ("new", "A setup wizard on first run", ""),
    ]},
]

# Which of the three colours a changelog heading belongs to. Anything not
# listed is a change: licence tiers, maintenance, renames.
KINDS = {"new": "new", "builder base farming": "new",
         "fixes": "fixed", "fixed": "fixed"}

HUB = {
    "h1": "Goblins Farm Dev Notes",
    "head_title": "Goblins Farm Dev Notes — Every Release of the Clash of Clans Bot",
    "description": "The release history of the Goblins Farm Clash of Clans bot: every version, "
                   "its date, what was added and what was fixed, from the first build in March "
                   "2026 to the current one.",
    "summary": "Every release of the app, newest first. What was added, what broke when the "
               "game changed and how it was fixed, taken from the changelog that ships with "
               "the app.",
    "nav_label": "Release by release",
    "feed_title": "Dev notes",
    "priority": "0.7",
    "faq": [
        {"q": "Are updates free?",
         "a": "Yes. A licence is a one-time payment and covers every later version. Your key "
              "carries over when you update; there is nothing to buy or activate again."},
        {"q": "How do I get a new version?",
         "a": "The app checks for a newer release when it starts and offers to install it. "
              "You can also press Check for Updates in Settings, or download the installer "
              "from the home page."},
        {"q": "Why are so many releases fixes?",
         "a": "The bot reads the game's screen, so when Clash of Clans moves a button or adds "
              "a screen, something stops working until the bot is taught the new layout. Most "
              "fix releases here follow a game update by a few days."},
    ],
}


def long_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%B %Y')}"


def inline(text: str) -> str:
    text = html.escape(text, quote=False)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<em>\1</em>", text)
    return text.replace(" — ", " &mdash; ").replace("→", "&rarr;")


def plain_heading(text: str) -> str:
    """'🐛 Fixes' -> 'Fixes': the emoji are for the release page, not this one."""
    return re.sub(r"^[^\w]+", "", text).strip()


def to_html(lines: list[str]) -> tuple[str, list[tuple[str, str]]]:
    """Markdown body of one version -> (html, [(kind, headline phrase)])."""
    out: list[str] = []
    heads: list[tuple[str, str]] = []
    kind = "new"            # bullets before any heading announce the release
    para: list[str] = []
    item: list[str] | None = None
    in_list = False

    def flush_para():
        nonlocal para
        if para:
            text = " ".join(para)
            # Said once, in the hub's FAQ, instead of on every release.
            if not text.startswith("Free update for every license holder"):
                out.append(f"<p>{inline(text)}</p>")
            para = []

    def flush_item():
        nonlocal item
        if item is not None:
            text = " ".join(item)
            out.append(f"<li>{inline(text)}</li>")
            lead = re.match(r"\*\*(.+?)\*\*", text)
            phrase = lead.group(1) if lead else re.split(r"(?<=[a-z])\. |: | — ", text)[0]
            heads.append((kind, phrase.strip().rstrip(".").replace("*", "").replace("`", "")))
            item = None

    def close_list():
        nonlocal in_list
        flush_item()
        if in_list:
            out.append("</ul>")
            in_list = False

    for raw in lines:
        line = raw.rstrip()
        if not line.strip() or line.strip() == "---":
            flush_para()
            if item is not None and not line.strip():
                flush_item()
            continue
        if line.startswith("### "):
            flush_para()
            close_list()
            title = plain_heading(line[4:])
            kind = KINDS.get(title.lower(), "changed")
            out.append(f'<h3 class="k-{kind}">{inline(title)}</h3>')
        elif line.startswith("- "):
            flush_para()
            flush_item()
            if not in_list:
                out.append("<ul>")
                in_list = True
            item = [line[2:].strip()]
        elif item is not None and line.startswith("  "):
            item.append(line.strip())
        else:
            close_list()
            para.append(line.strip())
    flush_para()
    close_list()
    return "".join(out), heads


def parse(changelog: str) -> list[dict]:
    versions: list[dict] = []
    current = None
    for line in changelog.splitlines():
        m = re.match(r"^## \[(\d+\.\d+\.\d+)\](?: - (\S+))?", line)
        if m:
            when = m.group(2) if m.group(2) and re.match(r"\d{4}-\d\d-\d\d$", m.group(2)) else None
            when = when or KNOWN_DATES.get(m.group(1))
            if not when:
                sys.exit(f"error: no date for {m.group(1)}; add it to KNOWN_DATES")
            current = {"version": m.group(1), "date": when, "lines": []}
            versions.append(current)
        elif line.startswith("## "):
            current = None          # an undated heading such as [Unreleased]
        elif current is not None:
            current["lines"].append(line)
    for v in versions:
        v["body"], v["heads"] = to_html(v.pop("lines"))
    return versions


def anchor(version: str) -> str:
    return "v" + re.sub(r"[^0-9a-z]+", "-", version.lower()).strip("-")


KIND_ORDER = ("new", "changed", "fixed")
KIND_TAG = {"new": "New features", "changed": "Improvements", "fixed": "Fixes"}


def short_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%b %Y')}"


def release_card(label: str, when: str, href: str, items: list[tuple[str, str]],
                 builds: int = 1) -> dict:
    """One row of the hub's timeline."""
    counts = {k: sum(1 for kind, _ in items if kind == k) for k in KIND_ORDER}
    # A release is named for the best thing in it: anything new makes it a
    # feature release, otherwise whichever of the other two it has more of.
    if counts["new"]:
        kind = "new"
    elif counts["changed"] and counts["changed"] >= counts["fixed"]:
        kind = "changed"
    else:
        kind = "fixed"
    shown = items[:4]
    return {
        "label": label, "date": when, "date_label": short_date(when), "href": href,
        "kind": kind, "tag": KIND_TAG[kind], "builds": builds,
        "counts": counts,
        "items": [{"kind": k, "text": html.escape(t, quote=False)} for k, t in shown],
        "more": len(items) - len(shown),
    }


def early_body(items) -> str:
    rows = []
    for _, lead, rest in items:
        lead_html = f"<strong>{html.escape(lead, quote=False)}.</strong>" if rest else \
            html.escape(lead, quote=False) + "."
        rows.append(f"<li>{lead_html}{' ' + html.escape(rest, quote=False) if rest else ''}</li>")
    return "<ul>" + "".join(rows) + "</ul>"


def main() -> int:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    versions = parse(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if not versions:
        sys.exit("error: no versions found in the changelog")

    by_series: dict[str, list[dict]] = {}
    for v in versions:
        by_series.setdefault(".".join(v["version"].split(".")[:2]), []).append(v)
    missing = [s for s in by_series if s not in SERIES]
    if missing:
        sys.exit(f"error: no SERIES entry for release line(s) {', '.join(missing)}")

    entries, eras = [], []
    for series, members in by_series.items():
        meta = SERIES[series]
        slug = "goblins-farm-" + series.replace(".", "-")
        # (label, date, body html, [(kind, phrase)], builds)
        rows = [(v["version"], v["date"], v["body"], v["heads"], 1) for v in members]
        if series == "1.1":
            rows += [(e["label"], e["date"], early_body(e["items"]),
                      [(k, lead) for k, lead, _ in e["items"]], e["builds"]) for e in EARLY]
        newest, oldest = rows[0], rows[-1]
        first, last = members[-1]["version"], members[0]["version"]
        if series == "1.1":
            first = "1.0.0"
        span = first if first == last else f"{first} to {last}"
        entries.append({
            "slug": slug,
            "name": meta["name"],
            "head_title": meta["head_title"],
            "description": meta["description"],
            "summary": meta["summary"],
            "byline": "Goblins Farm",
            "tags": [{"label": span, "kind": "gold"}],
            "series": "1.0" if series == "1.1" else series,
            "span": span,
            "date": newest[1],
            "date_label": long_date(newest[1]),
            "priority": "0.5",
            "sections": [
                {"id": anchor(label), "h": f"Version {label}", "date_label": long_date(when),
                 "body": body}
                for label, when, body, _, _ in rows
            ],
            "related": ["devnotes:index"],
        })
        eras.append({
            "series": "1.0" if series == "1.1" else series,
            "sign": meta["sign"],
            "href": f"{slug}.html",
            "from": short_date(oldest[1]), "to": short_date(newest[1]),
            "releases": [release_card(label, when, f"{slug}.html#{anchor(label)}", heads, builds)
                         for label, when, _, heads, builds in rows],
        })

    cards = [r for era in eras for r in era["releases"]]
    hub = dict(HUB)
    hub["updated"] = long_date(cards[0]["date"])
    hub["timeline"] = {
        "first": long_date(cards[-1]["date"]),
        "latest": cards[0]["label"],
        "releases": sum(r["builds"] for r in cards),
        "totals": {k: sum(r["counts"][k] for r in cards) for k in KIND_ORDER},
        "eras": eras,
    }
    hub["sections"] = [
        {"id": "what-this-is", "h": "What this is",
         "body": "<p>These are the notes that ship with each version of the app, grouped by "
                 "release line. They are written for the people who run the bot, so they say "
                 "what you will notice rather than what changed in the code.</p>"
                 "<p>For changes to the game itself, read from its data files, see the "
                 '<a href="../patch-notes/">patch notes</a>. There is an '
                 '<a href="feed.xml">RSS feed</a> for this section.</p>'},
    ]
    OUT.write_text(json.dumps({"hub": hub, "entries": entries}, indent=1, ensure_ascii=False)
                   + "\n", encoding="utf-8")
    print(f"wrote {OUT.name}: {len(entries)} pages, {len(cards)} timeline rows, "
          f"{hub['timeline']['releases']} releases, totals {hub['timeline']['totals']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
