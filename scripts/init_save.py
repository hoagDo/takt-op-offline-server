#!/usr/bin/env python3
"""Initialize a clean starter data/offline_save.json profile."""

import argparse
import json
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
MASTERDATA_DIR = DATA_DIR / "masterdata_working"
SAVE_FILE = DATA_DIR / "offline_save.json"
FROZEN_TIME = 1717200000

STARTER_CHARACTERS = [
    {"id": 101000001, "name": "Destiny", "level": 60, "rank": 5, "grade": 5, "affinity": 10, "unlocked": True},
    {"id": 101000003, "name": "Twinkle Star", "level": 60, "rank": 5, "grade": 5, "affinity": 10, "unlocked": True},
    {"id": 101000004, "name": "Carmen", "level": 60, "rank": 5, "grade": 5, "affinity": 10, "unlocked": True},
    {"id": 101000007, "name": "Walkure", "level": 60, "rank": 5, "grade": 5, "affinity": 10, "unlocked": True},
]


def _build_starter_save(name="Conductor", unlock_all_chapters=False, unlock_all_characters=False):
    characters = [dict(c) for c in STARTER_CHARACTERS]
    cleared_sections = [[0, 1], [1, 1]]

    if unlock_all_characters:
        bc_path = MASTERDATA_DIR / "BattleCharacterMaster.json"
        if bc_path.exists():
            rows = json.loads(bc_path.read_text(encoding="utf-8-sig"))
            seen = {c["id"] for c in characters}
            for row in rows:
                cid = int(row.get("id", 0))
                if 101000000 <= cid < 102000000 and row.get("isOpen") and cid not in seen:
                    characters.append({
                        "id": cid,
                        "name": str(row.get("name") or f"Musicart-{cid}"),
                        "level": 60,
                        "rank": 5,
                        "grade": 5,
                        "affinity": 10,
                        "unlocked": True,
                    })
                    seen.add(cid)

    if unlock_all_chapters:
        ch_path = MASTERDATA_DIR / "ChapterMaster.json"
        if ch_path.exists():
            rows = json.loads(ch_path.read_text(encoding="utf-8-sig"))
            pairs = sorted({
                (int(row["chapter"]), int(row["section"]))
                for row in rows
                if "chapter" in row and "section" in row
            })
            if pairs:
                cleared_sections = [[ch, sec] for ch, sec in pairs]

    return {
        "player": {
            "uid": "10001",
            "name": name,
            "level": 60,
            "exp": 999999,
            "stamina": 999,
            "max_stamina": 999,
            "free_gems": 999999,
            "paid_gems": 999999,
            "free_stones": 999999,
            "paid_stones": 0,
            "coins": 99999999,
            "signature": "Music is destiny.",
            "avatar_id": 101000001,
            "frame_id": 112000001,
            "background_id": 116000001,
            "home_background_id": 101000001,
            "owned_icon_frames": [112000001],
            "owned_backgrounds": [116000001, 116000002, 116000003, 116000004],
            "profile_deck": [c["id"] for c in characters[:4]],
            "adv_location": "advBuilding[10]",
            "profile_badge_list": [],
            "profile_badges": [],
            "create_time": 1688140800,
            "last_login_time": FROZEN_TIME,
            "stamina_updated_time": FROZEN_TIME,
        },
        "progress": {
            "tutorial_completed": True,
            "current_chapter": 1,
            "current_section": 1,
            "max_cleared_stage": 100042 if unlock_all_chapters else 100001,
            "unlocked_features": [
                "battle",
                "chara_detail",
                "gacha",
                "inventory",
                "teabreak",
                "mission",
                "mail",
                "shop",
            ],
            "cleared_sections": cleared_sections,
            "claimed_first_clear_rewards": [],
            "targets": {},
        },
        "characters": characters,
        "decks": {
            "1": {
                "deck_id": 1,
                "deck_type": 1,
                "battle_character_master_ids": [c["id"] for c in characters[:4]],
                "leader_id": characters[0]["id"],
                "name": "Deck 1",
                "created_at": FROZEN_TIME,
                "updated_at": FROZEN_TIME,
            }
        },
        "inventory": {
            "items": [
                {"id": 114000001, "count": 999},
                {"id": 115000001, "count": 999},
            ],
            "keywords": [],
        },
        "equipments": [],
        "phonemes": [],
        "bonds": {},
        "bonds_attributes": {},
        "gacha": {"banners": {}, "history": [], "preferences": {}},
        "minigames": {"claimed_first_clear": [], "completed": []},
        "mails": [
            {
                "id": "offline-welcome-1",
                "title": "Welcome, Conductor!",
                "content": "Your offline local server starter gift is ready to collect.",
                "rewards": {
                    "212000001": 5000,
                    "110000001": 500,
                    "115000001": 20,
                },
                "read_at": 0,
                "claimed_at": 0,
                "created_at": FROZEN_TIME,
                "updated_at": FROZEN_TIME,
            }
        ],
    }


def main():
    parser = argparse.ArgumentParser(description="Create a starter data/offline_save.json.")
    parser.add_argument("--name", default="Conductor", help="Conductor display name.")
    parser.add_argument("--unlock-chapters", action="store_true", help="Mark all MasterData chapters as cleared.")
    parser.add_argument("--unlock-characters", action="store_true", help="Unlock all open Musicarts from MasterData.")
    parser.add_argument("--force", action="store_true", help="Overwrite existing offline_save.json.")
    args = parser.parse_args()

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if SAVE_FILE.exists() and not args.force:
        print(f"[*] Save file already exists: {SAVE_FILE}. Pass --force to overwrite.")
        return

    save = _build_starter_save(
        name=args.name,
        unlock_all_chapters=args.unlock_chapters,
        unlock_all_characters=args.unlock_characters,
    )
    SAVE_FILE.write_text(json.dumps(save, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[+] Created starter save: {SAVE_FILE} ({len(save['characters'])} characters)")


if __name__ == "__main__":
    main()
