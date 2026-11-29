#!/usr/bin/env python3
"""Generate 241 synthetic placeholder MasterData JSON tables for Demo / Home-UI Mode.

This script contains ZERO copyrighted game data. It populates the minimal client-required
schema tables (HomeScene, roster stats, rank/grade/panel stubs, global config, UI page
limits, locations, shop/login fallbacks) plus all server boot validation tables so the
server boots cleanly and the game client can enter the Home UI without extracted game
MasterData.

For full gameplay (Story, Battle, Gacha, Shop, Explore, Bonds, etc.), replace
data/masterdata_working/ with your own 241 decrypted MasterData JSON files.
"""

import argparse
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from config import MASTERDATA_DIR  # noqa: E402
from offline_roster import OFFLINE_CHARACTER_IDS  # noqa: E402
from server_core.masterdata_catalog import ALL_MASTERDATA_TABLES  # noqa: E402


def _synthetic_tables():
    """Return clean-room Home-UI-compatible placeholder records."""
    character_ids = tuple(OFFLINE_CHARACTER_IDS.values())

    battle_characters = []
    for idx, cid in enumerate(character_ids, start=1):
        battle_characters.append({
            "id": cid,
            "name": f"Demo Unit {idx}",
            "isOpen": 1,
            "isLeader": 1,
            "characterMasterId": cid,
            "characterTypeId": 1,
            "characterResourceId": cid,
            "battleCharacterCategory": 1,
            "size": 1,
            "sortId": idx,
            "rarity": 5,
            "initialRank": 1,
            "species": 1,
            "initialLv": 1,
            "initialGrade": 1,
            "musicalEffectId": 0,
            "musicalEffectEXId": 0,
            "skill1Id": 0,
            "skill2Id": 0,
            "skill3Id": 0,
            "skill4Id": 0,
            "optionalCommandIds": [],
            "passiveSkill1Id": 0,
            "passiveSkill2Id": 0,
            "attribute": 1,
            "job": 1,
            "initialHp": 1000,
            "initialAp": 100,
            "afterContractAp": 100,
            "initialAtk": 500,
            "initialDef": 200,
            "initialDex": 200,
            "initialInt": 200,
            "initialRes": 200,
            "initialCrt": 100,
            "initialCrd": 100,
            "initialAcrt": 100,
            "initialCrdr": 100,
            "hpGrowthValue": 10,
            "atkGrowthValue": 10,
            "defGrowthValue": 10,
            "dexGrowthValue": 10,
            "intGrowthValue": 10,
            "resGrowthValue": 10,
            "crtGrowthValue": 10,
            "crdGrowthValue": 10,
            "acrtGrowthValue": 10,
            "crdrGrowthValue": 10,
            "notes": [],
            "recommendPosition": [],
            "characterTags": [],
            "battleCharacterIntroId": 0,
            "isForcedIntro": 0,
            "entryEffectId": 0,
            "rateHp": 100,
            "rateAtk": 100,
            "rateDef": 100,
            "rateInt": 100,
            "rateRes": 100,
            "rateDex": 100,
            "rateCrt": 100,
            "rateCrd": 100,
            "rateAcrt": 100,
            "rateCrdr": 100,
            "zoneSkillCommandId": 0,
            "defaultZoneSkillCommandId": 0,
            "isDeadAsync": 0,
            "tempCharacter": 0,
            "contractSkillId": 0,
            "originBattleCharacterId": 0,
        })

    rank_ups = []
    for r in range(1, 11):
        rank_ups.append({
            "id": r,
            "rank": r,
            "battleCharacterMasterId": character_ids[0],
            "hpGrowthValue": 10,
            "atkGrowthValue": 10,
            "defGrowthValue": 10,
            "dexGrowthValue": 10,
            "intGrowthValue": 10,
            "resGrowthValue": 10,
            "crtGrowthValue": 10,
            "crdGrowthValue": 10,
            "acrtGrowthValue": 10,
            "crdrGrowthValue": 10,
            "kalaniRank": "",
            "musicalEffectId": 0,
            "musicalEffectEXId": 0,
            "requireContents": [],
        })
    for cid in character_ids:
        for r in range(1, 11):
            rank_ups.append({
                "id": (cid * 10) + r,
                "rank": r,
                "battleCharacterMasterId": cid,
                "hpGrowthValue": 10,
                "atkGrowthValue": 10,
                "defGrowthValue": 10,
                "dexGrowthValue": 10,
                "intGrowthValue": 10,
                "resGrowthValue": 10,
                "crtGrowthValue": 10,
                "crdGrowthValue": 10,
                "acrtGrowthValue": 10,
                "crdrGrowthValue": 10,
                "kalaniRank": "",
                "musicalEffectId": 0,
                "musicalEffectEXId": 0,
                "requireContents": [],
            })

    rank_ups_v2 = [
        {
            "id": cid * 100 + rank,
            "battleCharacterMasterId": cid,
            "rank": rank,
            "subRank": 0,
            "autoActive": False,
            "prevRank": max(0, rank - 1),
            "needVoiceRange": "0:0",
            "voiceRange": "0:0",
            "requireContents": [],
            "buffSkill": 0,
            "musicalEffectId": 0,
            "iconPath": "",
            "buffSkill2": 0,
            "initialSkill": [],
            "replaceSkill": [],
            "rankUpDesc": "",
        }
        for cid in character_ids
        for rank in range(1, 11)
    ]

    panels = [
        {
            "id": cid * 100 + page,
            "battleCharacterMasterId": cid,
            "pageId": page,
            "getAttributes": [],
            "getSkillId": 0,
            "getVoiceId": "",
            "getBattleCharacterGrade": 0,
            "requireBattleCharacterLv": 2147483647,
            "requireCharacterPanelMasterIds": [],
            "requireContents": [],
        }
        for cid in character_ids
        for page in range(1, 13)
    ]

    resources = [
        {
            "id": cid,
            "battleCharacterMasterId": cid,
            "equipmentId": 1,
            "pianoBGM": "",
        }
        for cid in character_ids
    ]

    return {
        "BattleCharacterMaster": battle_characters,
        "CharacterMaster": [{"id": cid, "name": f"Demo Unit {i}"} for i, cid in enumerate(character_ids, 1)],
        "AttributeMaster": [{"id": 1, "IconPath": ""}],
        "JobMaster": [{"id": 1, "name": "", "iconAssetName": ""}],
        "CharacterLevelUpMaster": [{"lv": lv, "exp": lv * 1000} for lv in range(1, 65)],
        "PlayerLevelMaster": [
            {"id": lv, "level": lv, "exp": (lv - 1) * 1000, "staminaLimit": 999, "addStamina": 0}
            for lv in range(1, 61)
        ],
        "CharacterRankUpMaster": rank_ups,
        "CharacterRankUpV2Master": rank_ups_v2,
        "CharacterGradeUpMaster": [{"id": g, "grade": g, "levelCap": 60} for g in range(0, 11)],
        "CharacterPanelMaster": panels,
        "CharacterResourceMaster": resources,
        "LocationMaster": [
            {
                "id": 1,
                "label": "Default",
                "displayName": "Home",
                "scene": "HomeScene",
                "scene_night": "HomeScene",
                "level": "",
                "advBg": "",
                "type": 1,
                "scenarioCameraSize": 5.0,
                "startPos": "StartPoint",
                "Firstscenario": "",
                "FogColor": "#000000",
                "FogPower": 0,
                "FogPowerNight": 0,
                "bgmName": "",
            },
            {
                "id": 2,
                "label": "HomeScene",
                "displayName": "Home",
                "scene": "HomeScene",
                "scene_night": "HomeScene",
                "level": "",
                "advBg": "",
                "type": 1,
                "scenarioCameraSize": 5.0,
                "startPos": "StartPoint",
                "Firstscenario": "",
                "FogColor": "#000000",
                "FogPower": 0,
                "FogPowerNight": 0,
                "bgmName": "",
            },
            {
                "id": 3,
                "label": "advBuilding[10]",
                "displayName": "Hall",
                "scene": "HomeScene",
                "scene_night": "HomeScene",
                "level": "",
                "advBg": "",
                "type": 1,
                "scenarioCameraSize": 5.0,
                "startPos": "StartPoint",
                "Firstscenario": "",
                "FogColor": "#000000",
                "FogPower": 0,
                "FogPowerNight": 0,
                "bgmName": "",
            },
        ],
        "GlobalConfigMaster": [
            {"id": 1, "data": 0},
            {"id": 2, "data": 999},
            {"id": 3, "data": 300},
            {"id": 101, "data": 60},
            {"id": 202, "data": 100},
            {"id": 203, "data": 100},
            {"id": 204, "data": 100},
            {"id": 415, "data": 1000},
            {"id": 416, "data": 10000},
            {"id": 420, "data": 100},
            {"id": 421, "data": 100},
            {"id": 501, "data": 100},
            {"id": 703, "data": 1000},
            {"id": 705, "data": 100},
            {"id": 707, "data": 100},
            {"id": 708, "data": 1},
            {"id": 902, "data": 1},
            {"id": 1001, "data": 30},
            {"id": 1204, "data": 1},
            {"id": 1205, "data": 1},
            {"id": 1301, "data": 1},
            {"id": 9999, "data": 150},
        ],
        "FunctionUnlockMaster": [
            {
                "id": fid,
                "requireCondition": [],
                "roomLabel": "",
                "sceneType": 1,
                "lockedScenarioId": "",
            }
            for fid in range(1, 101)
        ],
        "UIPageMaster": [
            {
                "id": 0,
                "pageName": "Default",
                "highCount": 1,
                "middleCount": 1,
                "lowCount": 1,
                "showBefore": False,
                "hideBefore": False,
            }
        ],
        "ChapterIdMaster": [
            {"id": 1, "chapter": 1, "isBattle": 0, "posY": 0, "scenarioBgNames": []}
        ],
        "ChapterMaster": [
            {
                "id": 11,
                "chapter": 1,
                "section": 1,
                "preId": 0,
                "sectionType": 1,
                "scenarioId": "",
                "bgmName": "",
                "requirePlayerLevel": 1,
                "consumeStamina": 0,
                "firstClearRewards": [],
                "showRewards": [],
                "unlockCondition": [],
                "unlockScenario": [],
                "fcId": [],
                "inaccessibleMap": [],
                "sceneAndPrefab": [],
                "advBattleId": 0,
                "afterAdvBattleEnemyGroupId": "",
                "afterAdvBattleTutorialNo": "",
                "autoNextSectionId": 0,
                "battleZoneId": 0,
                "enableWarning": 0,
                "map_label": "",
                "start_point_label": "",
                "time": "",
                "isExtraBattle": False,
            }
        ],
        "AdvBattleMaster": [
            {
                "id": 1000101,
                "battleId": 1000101,
                "useStamina": 0,
                "expPlayer": 10,
                "firstDropId": 1,
                "dropId": 1,
            }
        ],
        "DropMaster": [{"id": 1, "rewards": ["106000001:500"]}],
        "ExploreEventMaster": [
            {"id": 100101, "battleCharacterMasterId": character_ids[0], "firstTimeRewards": []}
        ],
        "MapObjectLocationMaster": [{"id": 1, "locationId": 3, "objectId": 1}],
        "TargetMaster": [{"id": 1, "rewards": []}],
        "BattleActivityMaster": [
            {
                "id": 1,
                "name": "Demo Activity",
                "startTime": "202401010000",
                "endTime": "203012312359",
            }
        ],
        "EquipmentMaster": [
            {"id": 1, "cardVideo": "", "iconId": "", "initialGrade": 1, "initialRank": 1}
        ],
        "LoginRewardMaster": [
            {"id": 1, "day": 1, "loginActivityMasterId": 1, "rewards": [], "isImportant": False}
        ],
        "ShopPopGiftMaster": [
            {
                "id": 0,
                "contents": [],
                "formerId": 0,
                "duration": 0,
                "popType": 0,
                "popTimes": 0,
                "triggerType": 0,
                "triggerParam1": 0,
                "triggerParam2": 0,
                "icon": "",
                "titleIcon": "",
                "bgType": "",
            }
        ],
        "ShopProductMaster": [
            {
                "id": 0,
                "constrainType": 0,
                "constrainValue": 0,
                "contentAmount": 0,
                "contentId": 0,
                "costId": 0,
                "extraCost": "",
                "costType": 0,
                "discount": "",
                "discountedPrice": 0,
                "formerProductId": 0,
                "isFormerProduct": False,
                "labeledPrice": 0,
                "localizeKey": "",
                "purchaseCountLimitType": 0,
                "purchaseLimit": 0,
                "shopMasterId": 0,
                "show": True,
                "sortId": 0,
                "tag": 0,
                "lcxProductId": "",
                "rmbPrice": 0,
                "twdPrice": "",
                "usdPrice": "",
                "hkdPrice": "",
                "region": 0,
                "gotoShopCategoryMasterId": 0,
                "prefabName": "",
                "iconPath": "",
                "giftDiamond": [],
                "extraCost1": [],
                "extraPrize": [],
                "rebateContent": 0,
            }
        ],
        "BackgroundMaster": [{"id": 116000001, "name": "Demo Background", "sortId": 1}],
        "IconFrameMaster": [{"id": 112000001, "name": "Demo Frame", "sortId": 1}],
        "ItemMaster": [
            {"id": 114000001, "name": "Demo Ticket 1", "contentType": 114},
            {"id": 115000001, "name": "Demo Ticket 2", "contentType": 115},
        ],
    }


def generate_demo_masterdata(target_dir: Path, force: bool = False):
    target_dir.mkdir(parents=True, exist_ok=True)
    existing = list(target_dir.glob("*.json"))
    if existing and not force:
        print(
            f"[*] {target_dir} already contains {len(existing)} JSON file(s). "
            "Pass --force to overwrite with demo placeholders."
        )
        return False

    overrides = _synthetic_tables()
    for table_name in sorted(ALL_MASTERDATA_TABLES):
        rows = overrides.get(table_name, [])
        out_path = target_dir / f"{table_name}.json"
        out_path.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(
        f"[+] Generated {len(ALL_MASTERDATA_TABLES)} demo MasterData JSON files in {target_dir} "
        f"({len(overrides)} Home-UI placeholder tables, {len(ALL_MASTERDATA_TABLES) - len(overrides)} empty arrays)."
    )
    print("[!] Demo MasterData allows entering Home UI for testing; supply real decrypted MasterData for full gameplay.")
    return True


def main():
    parser = argparse.ArgumentParser(
        description="Generate 241 synthetic placeholder MasterData JSON files for demo/Home-UI mode."
    )
    parser.add_argument(
        "--output-dir",
        default=MASTERDATA_DIR,
        help=f"Destination directory (default: {MASTERDATA_DIR})",
    )
    parser.add_argument("--force", action="store_true", help="Overwrite existing JSON files.")
    args = parser.parse_args()
    generate_demo_masterdata(Path(args.output_dir), force=args.force)


if __name__ == "__main__":
    main()
