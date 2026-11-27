#!/usr/bin/env python3
"""Compose the section banners from the extracted game art.

    python3 _build/banners.py            # write assets/banners/*.webp
    python3 _build/banners.py --sheet    # also write a contact sheet to check by eye

The banners used to be generated paintings. Each one is now a line-up of the
real units and buildings its section is about, taken from `assets/art/` (see
coc-gamefiles/extract_art.py), on a dark stage lit in the section's colour.

The picture sits on the right; the left third is left dark on purpose, because
on a section's front page the title is laid over it. Anything listed in LINEUP
that is not in assets/art is reported and skipped, never guessed.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
ART = ROOT / "assets" / "art"
OUT = ROOT / "assets" / "banners"

W, H = 1400, 520
BASELINE = 432          # where the line-up stands
TALLEST = 292           # height of the middle figure, in pixels
STAGE = (520, 1262)     # x range the line-up is spread across (figure centres)

TONES = {
    "gold": (245, 168, 0), "elixir": (214, 63, 184), "dark": (124, 98, 190),
    "builder": (67, 160, 111), "capital": (47, 127, 196), "slate": (120, 134, 152),
    "ore": (63, 135, 176),
}

# banner name -> (tone, [collection/slug, ...]) in left-to-right order
LINEUP = {
    "troops": ("elixir", ["troops/archer", "troops/giant", "troops/wizard", "troops/dragon",
                          "troops/pekka", "troops/hog-rider", "troops/barbarian"]),
    "spells": ("elixir", ["spells/haste-spell", "spells/healing-spell", "spells/rage-spell",
                          "spells/lightning-spell", "spells/freeze-spell", "spells/jump-spell",
                          "spells/poison-spell"]),
    "heroes": ("dark", ["heroes/royal-champion", "heroes/archer-queen", "heroes/barbarian-king",
                        "heroes/grand-warden", "heroes/minion-prince", "heroes/dragon-duke"]),
    "equipment": ("ore", ["equipment/rage-vial", "equipment/giant-gauntlet",
                          "equipment/eternal-tome", "equipment/frozen-arrow",
                          "equipment/fireball", "equipment/spiky-ball", "equipment/seeking-shield"]),
    "pets": ("dark", ["pets/lassi", "pets/electro-owl", "pets/mighty-yak", "pets/unicorn",
                      "pets/frosty", "pets/phoenix"]),
    "buildings": ("gold", ["buildings/cannon", "buildings/archer-tower", "buildings/wizard-tower",
                           "buildings/town-hall", "buildings/inferno-tower", "buildings/x-bow",
                           "buildings/air-defense"]),
    "traps": ("gold", ["traps/bomb", "traps/spring-trap", "traps/giant-bomb",
                       "traps/tornado-trap", "traps/seeking-air-mine", "traps/skeleton-trap",
                       "traps/air-bomb"]),
    "town-hall": ("gold", ["townhalls/town-hall-9", "townhalls/town-hall-11",
                           "townhalls/town-hall-13", "townhalls/town-hall-17",
                           "townhalls/town-hall-15", "townhalls/town-hall-12",
                           "townhalls/town-hall-10"]),
    "progression": ("ore", ["townhalls/town-hall-1", "townhalls/town-hall-5",
                            "townhalls/town-hall-9", "townhalls/town-hall-13",
                            "townhalls/town-hall-17"]),
    "builder-base": ("builder", ["bb-troops/sneaky-archer", "bb-troops/boxer-giant",
                                 "bb-buildings/battle-machine", "bb-troops/power-pekka",
                                 "bb-troops/night-witch", "bb-troops/cannon-cart",
                                 "bb-troops/raged-barbarian"]),
    "clan-capital": ("capital", ["capital-troops/super-barbarians", "capital-troops/battle-ram",
                                 "capital-buildings/capital-hall", "capital-troops/mountain-golem",
                                 "capital-troops/super-wizards", "capital-troops/sneaky-archers"]),
    "mechanics": ("slate", ["buildings/builders-hut", "buildings/laboratory",
                            "buildings/clan-castle", "buildings/army-camp",
                            "buildings/spell-factory", "buildings/barracks"]),
    "treasury": ("gold", ["buildings/elixir-collector", "buildings/elixir-storage",
                          "buildings/gold-storage", "buildings/dark-elixir-storage",
                          "buildings/gold-mine", "buildings/dark-elixir-drill"]),
    "defence": ("slate", ["buildings/mortar", "buildings/scattershot", "buildings/eagle-artillery",
                          "buildings/monolith", "buildings/inferno-tower",
                          "buildings/hidden-tesla", "buildings/bomb-tower"]),
    "war-camp": ("dark", ["troops/wall-wrecker", "buildings/army-camp", "buildings/clan-castle",
                          "troops/battle-blimp", "buildings/workshop", "troops/stone-slammer"]),
    "attack": ("elixir", ["troops/balloon", "troops/lava-hound", "troops/electro-dragon",
                          "troops/dragon-rider", "troops/miner", "troops/hog-rider",
                          "troops/healer"]),
    "tutorials": ("slate", ["troops/barbarian", "buildings/builders-hut", "buildings/laboratory",
                            "troops/archer", "buildings/gold-storage", "troops/giant"]),
    "guides": ("gold", ["troops/goblin", "buildings/gold-storage", "troops/sneaky-goblin",
                        "buildings/elixir-storage", "troops/super-wall-breaker",
                        "buildings/dark-elixir-storage"]),
    "news": ("ore", ["heroes/dragon-duke", "townhalls/town-hall-17", "troops/meteor-golem",
                     "pets/sneezy", "troops/ruin-witch", "equipment/stun-blaster"]),
    "wiki": ("gold", ["troops/dragon", "heroes/barbarian-king", "townhalls/town-hall-16",
                      "spells/rage-spell", "buildings/x-bow", "pets/phoenix", "troops/pekka"]),
}


# The small figure that sits beside an intro, a FAQ or a note. These were
# generated goblin drawings; each is now the game sprite that suits its job.
MASCOT_DIR = ROOT / "assets" / "mascots"
MASCOTS = {
    "wave": "troops/goblin", "point": "troops/archer", "cheer": "troops/barbarian",
    "book": "heroes/grand-warden", "scroll": "equipment/eternal-tome",
    "coins": "buildings/gold-storage", "hammer": "buildings/builders-hut",
    "lantern": "troops/wizard", "magnify": "troops/sneaky-goblin",
    "question": "troops/witch", "shield": "equipment/seeking-shield", "shrug": "troops/giant",
}


def mascots() -> list[str]:
    missing = []
    for name, slug in MASCOTS.items():
        path = ART / f"{slug}.webp"
        if not path.exists():
            missing.append(f"mascot {name}: no art for {slug}")
            continue
        im = Image.open(path).convert("RGBA")
        im = im.crop(im.getbbox())
        side = 320
        scale = min(side * .9 / im.width, side * .9 / im.height)
        im = im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        canvas.alpha_composite(im, ((side - im.width) // 2, side - im.height - round(side * .05)))
        canvas.save(MASCOT_DIR / f"{name}.webp", "WEBP", quality=90, method=6)
    return missing


def stage(tone: tuple[int, int, int]) -> Image.Image:
    """The dark backdrop: black falling to a glow of the section's colour."""
    img = Image.new("RGB", (W, H), (8, 8, 11))
    glow = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(glow)
    cx = (STAGE[0] + STAGE[1]) // 2
    d.ellipse((cx - 620, BASELINE - 250, cx + 620, BASELINE + 250), fill=150)
    d.ellipse((cx - 330, BASELINE - 150, cx + 330, BASELINE + 120), fill=215)
    glow = glow.filter(ImageFilter.GaussianBlur(120))
    img.paste(Image.new("RGB", (W, H), tuple(int(c * .62) for c in tone)), (0, 0), glow)
    # the floor the line-up stands on
    floor = Image.new("L", (W, H), 0)
    ImageDraw.Draw(floor).rectangle((0, BASELINE - 6, W, H), fill=120)
    floor = floor.filter(ImageFilter.GaussianBlur(14))
    img.paste(Image.new("RGB", (W, H), (0, 0, 0)), (0, 0), floor)
    return img


def figure(path: Path, height: int, max_width: float) -> Image.Image:
    im = Image.open(path).convert("RGBA")
    box = im.getbbox()
    if box:
        im = im.crop(box)
    # Extracted sprites are at most 256px tall, so enlargement is capped: 1.5x
    # normally, a little more for the smallest (traps are 60-130px). Width is
    # capped too, so neighbours overlap a little instead of burying each other.
    cap = 2.1 if im.height < 140 else 1.5
    scale = min(height / im.height, cap, max_width / im.width)
    return im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))),
                     Image.LANCZOS)


def compose(name: str, tone_key: str, slugs: list[str]) -> tuple[Image.Image, list[str]]:
    img = stage(TONES[tone_key]).convert("RGBA")
    found, missing = [], []
    for slug in slugs:
        path = ART / f"{slug}.webp"
        (found if path.exists() else missing).append(path if path.exists() else slug)
    n = len(found)
    if not n:
        return img.convert("RGB"), missing
    mid = (n - 1) / 2
    gap = (STAGE[1] - STAGE[0]) / max(n - 1, 1)
    placed = []
    for i, path in enumerate(found):
        off = abs(i - mid) / max(mid, 1)                 # 0 in the middle, 1 at the ends
        fig = figure(path, round(TALLEST * (1 - .2 * off)), gap * 1.32)
        x = STAGE[0] + (STAGE[1] - STAGE[0]) * (i / (n - 1) if n > 1 else .5)
        placed.append((off, fig, round(x)))
    for off, fig, x in sorted(placed, key=lambda p: -p[0]):   # ends first, middle on top
        shadow = Image.new("L", img.size, 0)
        sw = round(fig.width * .42)
        ImageDraw.Draw(shadow).ellipse((x - sw, BASELINE - 12, x + sw, BASELINE + 16), fill=190)
        shadow = shadow.filter(ImageFilter.GaussianBlur(9))
        img.paste(Image.new("RGBA", img.size, (0, 0, 0, 255)), (0, 0), shadow)
        img.alpha_composite(fig, (x - fig.width // 2, BASELINE - fig.height + 6))
    return img.convert("RGB"), missing


def main() -> int:
    OUT.mkdir(exist_ok=True)
    made, problems = [], []
    for name, (tone, slugs) in LINEUP.items():
        img, missing = compose(name, tone, slugs)
        img.save(OUT / f"{name}.webp", "WEBP", quality=86, method=6)
        made.append((name, img))
        problems += [f"{name}: no art for {m}" for m in missing]
    problems += mascots()
    print(f"wrote {len(made)} banners to {OUT.relative_to(ROOT)}/ and "
          f"{len(MASCOTS)} mascots to {MASCOT_DIR.relative_to(ROOT)}/")
    for p in problems:
        print("  missing:", p)
    if "--sheet" in sys.argv:
        cols = 2
        rows = -(-len(made) // cols)
        tw, th = W // 2, H // 2
        sheet = Image.new("RGB", (cols * tw, rows * th), (30, 30, 30))
        for i, (name, img) in enumerate(made):
            thumb = img.resize((tw, th), Image.LANCZOS)
            ImageDraw.Draw(thumb).text((10, 8), name, fill=(255, 255, 255))
            sheet.paste(thumb, ((i % cols) * tw, (i // cols) * th))
        path = Path(sys.argv[sys.argv.index("--sheet") + 1]) if len(sys.argv) > sys.argv.index("--sheet") + 1 \
            else ROOT / "_build" / "banner-sheet.jpg"
        sheet.save(path, quality=85)
        print(f"contact sheet: {path}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
