"""Write data/games.ttl and data/users.ttl from the compact tables below.

The Turtle files are the source of truth the app reads; this script only
makes the 40 games and 25 users easy to edit as tables.
Run:  python scripts/seed_data.py
"""

from __future__ import annotations

from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

ALL = ["US", "GB", "DE", "AT", "CH", "FR", "CA", "AU", "NL"]
ENGLISH = ["US", "GB", "CA", "AU"]
MOBILE = ["iOS", "Android"]

# id, name, tagline, genres, mechanics, themes, platforms, countries, difficulty, session min, payout (coins)
GAMES = [
    # --- Puzzle / casual ---
    ("gem-cascade", "Gem Cascade", "Swap jewels, set off cascades.", ["Match3"], ["LevelProgression"], ["Fantasy"], MOBILE, ALL, "Easy", 5, 4500),
    ("sweet-swap", "Sweet Swap", "A candy shop of match-3 levels.", ["Match3"], ["LevelProgression", "Leaderboards"], ["Food"], ["Android"], ALL, "Easy", 4, 3800),
    ("manor-match", "Manor Match", "Match tiles to restore an old manor.", ["Match3"], ["Decorating", "LevelProgression"], ["HomeGarden"], MOBILE, ALL, "Easy", 8, 6200),
    ("tile-kingdom", "Tile Kingdom", "Match-3 battles with your guild.", ["Match3"], ["Guilds", "LevelProgression"], ["Medieval"], MOBILE, ALL, "Medium", 7, 8000),
    ("merge-meadows", "Merge Meadows", "Merge seeds into a thriving farm.", ["Merge", "Farming"], ["Collection", "Decorating"], ["Animals"], MOBILE, ALL, "Easy", 10, 5200),
    ("merge-manor-mysteries", "Merge Manor Mysteries", "Merge clues, solve the manor's secret.", ["Merge"], ["Narrative", "Decorating"], ["Mystery"], MOBILE, ALL, "Medium", 10, 7000),
    ("word-garden", "Word Garden", "Grow a garden one word at a time.", ["Word"], ["LevelProgression"], ["HomeGarden"], MOBILE, ALL, "Easy", 5, 2500),
    ("brainy-blitz", "Brainy Blitz", "Fast trivia duels.", ["Trivia"], ["Tournaments", "Leaderboards"], [], MOBILE, ENGLISH, "Easy", 3, 2000),
    ("hidden-harbor", "Hidden Harbor", "Find clues in a fog-bound port town.", ["HiddenObject"], ["Narrative"], ["Mystery"], ["iOS", "Android", "PC"], ALL, "Easy", 12, 5600),
    ("solitaire-sunset", "Solitaire Sunset", "Relaxing solitaire with daily tournaments.", ["Solitaire"], ["Tournaments"], ["Cozy"], MOBILE, ALL, "Easy", 5, 3000),
    ("card-cove", "Card Cove", "Solitaire journeys across tropical islands.", ["Solitaire"], ["Collection"], ["Animals"], ["Android"], ALL, "Easy", 6, 2800),
    ("dice-district", "Dice District", "Roll, build and trade on the board.", ["BoardGame"], ["Spins", "Coop"], ["Cozy"], MOBILE, ENGLISH + ["DE"], "Easy", 6, 9000),
    # --- Arcade ---
    ("rooftop-rush", "Rooftop Rush", "Endless parkour above the city.", ["Runner"], ["Leaderboards"], ["Cars"], MOBILE, ALL, "Easy", 3, 1800),
    ("pixel-hopper", "Pixel Hopper", "Retro platforming, 200 levels.", ["Platformer"], ["LevelProgression"], ["Fantasy"], ["Android", "PC"], ALL, "Medium", 8, 2400),
    # --- Simulation ---
    ("burger-empire", "Burger Empire Idle", "Flip burgers, then let the empire run itself.", ["Idle", "Tycoon"], ["IdleProgress"], ["Food"], MOBILE, ALL, "Easy", 4, 3500),
    ("mine-magnate", "Mine Magnate", "Dig deeper while you sleep.", ["Idle"], ["IdleProgress", "Collection"], [], ["Android"], ALL, "Easy", 3, 2600),
    ("hotel-tycoon", "Hotel Tycoon Deluxe", "Build and decorate a five-star resort.", ["Tycoon"], ["BaseBuilding", "Decorating"], ["HomeGarden"], ["iOS", "Android", "PC"], ALL, "Medium", 15, 6800),
    ("sunny-acres", "Sunny Acres", "Co-op farming with friends.", ["Farming"], ["Coop", "BaseBuilding"], ["Animals"], MOBILE, ALL, "Easy", 10, 5400),
    ("pocket-life", "Pocket Life", "Live a second life in your pocket.", ["LifeSim"], ["Decorating", "Narrative"], ["Cozy"], ["iOS"], ENGLISH, "Easy", 12, 4200),
    # --- Strategy ---
    ("realm-of-crowns", "Realm of Crowns", "Raise a kingdom, forge alliances, conquer.", ["FourX"], ["BaseBuilding", "Guilds", "PvP"], ["Medieval"], MOBILE, ALL, "Hard", 20, 18000),
    ("star-dominion", "Star Dominion", "Galactic empire building.", ["FourX"], ["BaseBuilding", "Guilds"], ["Space"], ["iOS", "Android", "PC"], ALL, "Hard", 25, 22000),
    ("tower-legion", "Tower Legion", "Hold the line with hero towers.", ["TowerDefense"], ["LevelProgression", "Collection"], ["Fantasy"], MOBILE, ALL, "Medium", 8, 7500),
    ("metro-builder", "Metro Builder", "Design the city of tomorrow.", ["CityBuilder"], ["BaseBuilding"], [], ["iOS", "Android", "PC"], ALL, "Medium", 20, 9500),
    ("warfront", "Warfront", "Real-time battles, clan wars.", ["RTS"], ["PvP", "Guilds"], ["Military"], ["Android", "PC"], ALL, "Hard", 15, 14000),
    ("arcane-cards", "Arcane Cards", "Duel with a deck of spells.", ["CCG"], ["Collection", "PvP", "LootBoxes"], ["Fantasy"], ["iOS", "Android", "PC"], ALL, "Medium", 10, 11000),
    # --- RPG ---
    ("myth-summoners", "Myth Summoners", "Summon gods and heroes of legend.", ["GachaRPG"], ["LootBoxes", "Collection", "Guilds"], ["Mythology"], MOBILE, ALL, "Medium", 15, 16000),
    ("shadow-blade", "Shadow Blade", "Hack-and-slash dungeons with friends.", ["ActionRPG"], ["LevelProgression", "Coop"], ["Medieval"], MOBILE, ALL, "Hard", 20, 15000),
    ("galaxy-heroes", "Galaxy Heroes", "Collect a squad of space heroes.", ["GachaRPG"], ["LootBoxes", "PvP"], ["Space"], ["Android"], ALL, "Medium", 12, 13000),
    # --- Action ---
    ("dropzone", "Dropzone Royale", "100 drop in, one walks out.", ["BattleRoyale"], ["PvP", "Leaderboards"], ["Military"], ["iOS", "Android", "PC"], ALL, "Hard", 20, 12000),
    ("strike-squad", "Strike Squad", "Tactical 5v5 shooter.", ["FPS"], ["PvP", "Coop"], ["Military"], ["Android", "PC"], ALL, "Hard", 15, 10000),
    ("last-outpost", "Last Outpost", "Survive the alien winter.", ["Survival"], ["BaseBuilding", "Coop"], ["SciFi"], MOBILE, ALL, "Hard", 25, 14500),
    ("lane-legends", "Lane Legends", "Fast mobile MOBA matches.", ["MOBA"], ["PvP", "Guilds"], ["Fantasy"], MOBILE, ALL, "Hard", 20, 12500),
    # --- Casino ---
    ("lucky-reels", "Lucky Reels", "Classic Vegas slots, daily jackpots.", ["Slots"], ["Spins", "Tournaments"], ["Vegas"], MOBILE, ENGLISH, "Easy", 5, 5000),
    ("golden-jackpot", "Golden Jackpot", "Hundreds of themed slot machines.", ["Slots"], ["Spins", "Collection"], ["Vegas"], ["Android"], ["US", "CA", "AU"], "Easy", 5, 6000),
    ("bingo-bay", "Bingo Bay", "Bingo rooms by the seaside.", ["Bingo"], ["Tournaments", "Collection"], ["Animals"], MOBILE, ENGLISH + ["DE", "NL"], "Easy", 6, 4000),
    ("vegas-nights", "Vegas Nights", "Neon slots with weekly leaderboards.", ["Slots"], ["Spins", "Leaderboards"], ["Vegas"], MOBILE, ENGLISH + ["NL"], "Easy", 4, 5500),
    ("bingo-fiesta", "Bingo Fiesta", "Team bingo parties, every hour.", ["Bingo"], ["Coop", "Tournaments"], ["Food"], MOBILE, ENGLISH + ["DE", "AT"], "Easy", 5, 4600),
    ("royal-poker", "Royal Poker Club", "Texas Hold'em with friends.", ["Poker"], ["Tournaments", "PvP"], ["Vegas"], ["iOS", "Android", "PC"], ENGLISH, "Medium", 15, 7000),
    # --- Sports & racing ---
    ("turbo-drift", "Turbo Drift", "Collect cars, win drift duels.", ["Racing"], ["PvP", "Collection"], ["Cars"], MOBILE, ALL, "Medium", 6, 6500),
    ("pitch-manager", "Pitch Manager", "Run your football club.", ["Sports"], ["Tournaments", "Guilds"], ["Football"], ["iOS", "Android", "PC"], ALL, "Medium", 10, 8500),
    ("street-kings", "Street Kings Racing", "Night-time street races.", ["Racing"], ["Leaderboards", "LevelProgression"], ["Cars"], ["Android", "PC"], ALL, "Medium", 8, 5500),
    ("goal-rush", "Goal Rush", "Two-minute football duels.", ["Sports"], ["PvP", "Leaderboards"], ["Football"], MOBILE, ["DE", "AT", "CH", "GB", "FR", "NL"], "Easy", 4, 3200),
]

# Milestone wording per top-level genre family
TASKS = {
    "puzzle": ["Install and finish level 10", "Finish level 50", "Finish level 150"],
    "sim": ["Install and reach player level 5", "Reach player level 15", "Reach player level 30"],
    "strategy": ["Install and upgrade HQ to level 5", "Upgrade HQ to level 12", "Upgrade HQ to level 20"],
    "action": ["Install and play 5 matches", "Reach account level 15", "Reach account level 35"],
    "casino": ["Install and spin 50 times", "Reach VIP level 3", "Reach VIP level 10"],
    "sports": ["Install and win 3 matches", "Reach division 5", "Reach division 1"],
}
FAMILY = {
    "Match3": "puzzle", "Merge": "puzzle", "Word": "puzzle", "Trivia": "puzzle", "HiddenObject": "puzzle",
    "Solitaire": "puzzle", "BoardGame": "puzzle", "Runner": "action", "Platformer": "puzzle",
    "Idle": "sim", "Tycoon": "sim", "Farming": "sim", "LifeSim": "sim",
    "FourX": "strategy", "TowerDefense": "strategy", "CityBuilder": "strategy", "RTS": "strategy",
    "CCG": "strategy", "GachaRPG": "action", "ActionRPG": "action", "BattleRoyale": "action",
    "FPS": "action", "Survival": "action", "MOBA": "action",
    "Slots": "casino", "Bingo": "casino", "Poker": "casino", "Racing": "sports", "Sports": "sports",
}
DAYS = {"Easy": (3, 10, 21), "Medium": (5, 14, 30), "Hard": (7, 21, 45)}

# id, name, country, platform, explicit interests, completed, dismissed
USERS = [
    # Story users for the demo
    ("mia", "Mia", "DE", "iOS", ["Match3", "Decorating"], ["gem-cascade", "manor-match", "word-garden"], ["dropzone"]),
    ("jake", "Jake", "US", "Android", ["Slots", "Vegas"], ["lucky-reels", "golden-jackpot"], ["word-garden"]),
    ("lena", "Lena", "DE", "Android", ["FourX", "Medieval", "Guilds"], ["star-dominion", "warfront"], []),
    ("noah", "Noah", "GB", "Android", ["Merge", "Animals"], [], []),  # brand-new user, interests only
    # Puzzle / cosy cluster
    ("sofia", "Sofia", "FR", "Android", ["Match3"], ["gem-cascade", "tile-kingdom", "merge-meadows", "manor-match"], []),
    ("emma", "Emma", "US", "iOS", ["Puzzle", "HomeGarden"], ["gem-cascade", "tile-kingdom", "hidden-harbor"], ["warfront"]),
    ("lukas", "Lukas", "AT", "Android", ["Word", "Trivia"], ["word-garden", "gem-cascade", "tile-kingdom"], []),
    ("chloe", "Chloe", "CA", "iOS", ["Decorating", "Cozy"], ["manor-match", "merge-meadows", "pocket-life", "hotel-tycoon"], []),
    ("hannah", "Hannah", "CH", "iOS", ["Mystery"], ["hidden-harbor", "merge-manor-mysteries", "manor-match"], []),
    ("olivia", "Olivia", "AU", "Android", ["Solitaire", "CardBoard"], ["solitaire-sunset", "card-cove", "dice-district", "bingo-bay"], []),
    ("finn", "Finn", "NL", "Android", ["Farming", "Animals"], ["sunny-acres", "merge-meadows", "manor-match"], []),
    # Casino / board cluster
    ("tyler", "Tyler", "US", "iOS", ["Casino"], ["lucky-reels", "royal-poker", "dice-district"], []),
    ("grace", "Grace", "AU", "Android", ["Bingo", "Slots"], ["bingo-bay", "golden-jackpot", "lucky-reels", "solitaire-sunset"], []),
    ("ryan", "Ryan", "CA", "Android", ["Poker", "Tournaments"], ["royal-poker", "lucky-reels", "golden-jackpot"], []),
    # Strategy / RPG cluster
    ("jonas", "Jonas", "DE", "Android", ["Strategy", "PvP"], ["realm-of-crowns", "warfront", "arcane-cards"], ["sweet-swap"]),
    ("max", "Max", "AT", "iOS", ["FourX", "Fantasy"], ["realm-of-crowns", "tower-legion", "myth-summoners"], []),
    ("sarah", "Sarah", "GB", "PC", ["CityBuilder", "Tycoon"], ["metro-builder", "hotel-tycoon", "star-dominion"], []),
    ("leon", "Leon", "CH", "Android", ["GachaRPG", "Collection"], ["myth-summoners", "galaxy-heroes", "arcane-cards"], []),
    ("ella", "Ella", "NL", "iOS", ["TowerDefense", "Fantasy"], ["tower-legion", "realm-of-crowns", "shadow-blade"], []),
    # Action cluster
    ("ben", "Ben", "US", "PC", ["Shooter", "Military"], ["dropzone", "strike-squad", "warfront"], []),
    ("david", "David", "DE", "Android", ["BattleRoyale"], ["dropzone", "lane-legends", "last-outpost"], ["gem-cascade"]),
    ("kai", "Kai", "FR", "iOS", ["ActionRPG", "Coop"], ["shadow-blade", "last-outpost", "lane-legends"], []),
    # Idle / sim / sports
    ("anna", "Anna", "GB", "Android", ["Idle", "Food"], ["burger-empire", "mine-magnate", "sunny-acres"], []),
    ("paul", "Paul", "DE", "Android", ["Football", "Racing"], ["goal-rush", "pitch-manager", "turbo-drift"], []),
    ("zoe", "Zoe", "US", "iOS", ["Runner", "Cars"], ["rooftop-rush", "turbo-drift"], []),
]

PREFIXES = """@prefix fc:      <https://playgraph.dev/ontology#> .
@prefix c:       <https://playgraph.dev/concept/> .
@prefix game:    <https://playgraph.dev/game/> .
@prefix offer:   <https://playgraph.dev/offer/> .
@prefix user:    <https://playgraph.dev/user/> .
@prefix country: <https://playgraph.dev/country/> .
@prefix rdfs:    <http://www.w3.org/2000/01/rdf-schema#> .
"""


def lst(prefix: str, items: list[str]) -> str:
    return ", ".join(f"{prefix}:{i}" for i in items)


def esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def games_ttl() -> str:
    out = [PREFIXES, "# Fictional games and their offerwall offers. Generated by scripts/seed_data.py.\n"]
    for gid, name, tag, genres, mechs, themes, plats, countries, diff, minutes, payout in GAMES:
        lines = [
            f"game:{gid} a fc:Game ;",
            f'    rdfs:label "{esc(name)}" ;',
            f'    fc:tagline "{esc(tag)}" ;',
            f"    fc:hasGenre {lst('c', genres)} ;",
            f"    fc:hasMechanic {lst('c', mechs)} ;",
        ]
        if themes:
            lines.append(f"    fc:hasTheme {lst('c', themes)} ;")
        lines += [
            f"    fc:onPlatform {lst('fc', plats)} ;",
            f"    fc:availableIn {lst('country', countries)} ;",
            f"    fc:difficulty fc:{diff} ;",
            f"    fc:sessionMinutes {minutes} ;",
            f"    fc:hasOffer offer:{gid} .",
        ]
        tasks = TASKS[FAMILY[genres[0]]]
        split = (0.1, 0.3, 0.6)
        coins = [round(payout * s / 50) * 50 for s in split]
        coins[-1] = payout - coins[0] - coins[1]
        ms = []
        for i, (task, c, d) in enumerate(zip(tasks, coins, DAYS[diff])):
            ms.append(f'[ a fc:Milestone ; fc:task "{task}" ; fc:coins {c} ; fc:withinDays {d} ]')
        lines += [
            f"offer:{gid} a fc:Offer ;",
            f"    fc:payout {payout} ;",
            "    fc:hasMilestone\n        " + " ,\n        ".join(ms) + " .",
        ]
        out.append("\n".join(lines) + "\n")
    return "\n".join(out)


def users_ttl() -> str:
    out = [PREFIXES, "# Demo users. Generated by scripts/seed_data.py.\n"]
    for uid, name, country, plat, interests, completed, dismissed in USERS:
        lines = [
            f"user:{uid} a fc:User ;",
            f'    rdfs:label "{name}" ;',
            f"    fc:livesIn country:{country} ;",
            f"    fc:usesPlatform fc:{plat} ;",
            f"    fc:interestedIn {lst('c', interests)}",
        ]
        if completed:
            lines[-1] += " ;"
            lines.append(f"    fc:completed {lst('game', completed)}")
        if dismissed:
            lines[-1] += " ;"
            lines.append(f"    fc:dismissed {lst('game', dismissed)}")
        lines[-1] += " ."
        out.append("\n".join(lines) + "\n")
    return "\n".join(out)


if __name__ == "__main__":
    ids = {g[0] for g in GAMES}
    for u in USERS:
        bad = [g for g in u[5] + u[6] if g not in ids]
        assert not bad, (u[0], bad)
    (DATA / "games.ttl").write_text(games_ttl(), encoding="utf-8")
    (DATA / "users.ttl").write_text(users_ttl(), encoding="utf-8")
    print(f"wrote {len(GAMES)} games and {len(USERS)} users")
