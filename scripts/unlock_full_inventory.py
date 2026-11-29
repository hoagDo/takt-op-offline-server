import json
import os
import shutil
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
MASTER_DIR = os.path.join(DATA_DIR, "masterdata_working")
SAVE_FILE = os.path.join(DATA_DIR, "offline_save.json")

def unlock_full_inventory():
    print(f"[*] Reading masterdata from: {MASTER_DIR}")
    
    # 1. Load Masterdata
    items_master = json.load(open(os.path.join(MASTER_DIR, "ItemMaster.json"), "r", encoding="utf-8"))
    equip_master = json.load(open(os.path.join(MASTER_DIR, "EquipmentMaster.json"), "r", encoding="utf-8"))
    kw_master = json.load(open(os.path.join(MASTER_DIR, "KeywordMaster.json"), "r", encoding="utf-8"))
    phoneme_master = json.load(open(os.path.join(MASTER_DIR, "PhonemeMaster.json"), "r", encoding="utf-8"))
    
    print(f"    - ItemMaster: {len(items_master)} items")
    print(f"    - EquipmentMaster: {len(equip_master)} memories/equipments")
    print(f"    - KeywordMaster: {len(kw_master)} keywords")
    print(f"    - PhonemeMaster: {len(phoneme_master)} phonemes")

    # 2. Backup existing save
    if os.path.exists(SAVE_FILE):
        backup_file = os.path.join(DATA_DIR, f"offline_save_backup_{int(time.time())}.json")
        shutil.copy2(SAVE_FILE, backup_file)
        print(f"[*] Backup created: {backup_file}")
        with open(SAVE_FILE, "r", encoding="utf-8") as f:
            save = json.load(f)
    else:
        save = {}

    # 3. Unlock all items in inventory
    inv = save.setdefault("inventory", {})
    existing_items = inv.get("items", [])
    item_map = {int(it["id"]): it for it in existing_items if "id" in it}

    added_items = 0
    updated_items = 0
    for row in items_master:
        item_id = int(row["id"])
        if item_id in item_map:
            old_count = int(item_map[item_id].get("count", 0))
            if old_count < 999:
                item_map[item_id]["count"] = 999
                updated_items += 1
        else:
            item_map[item_id] = {"id": item_id, "count": 999}
            added_items += 1

    inv["items"] = list(item_map.values())
    print(f"[*] Inventory items updated: {len(inv['items'])} total (added {added_items}, boosted {updated_items})")

    # 4. Unlock all equipments (Memories)
    equipments = save.setdefault("equipments", [])
    owned_eq_ids = {int(eq["id"]) for eq in equipments if "id" in eq}
    added_equip = 0
    for row in equip_master:
        eq_id = int(row["id"])
        if eq_id not in owned_eq_ids:
            equipments.append({
                "id": eq_id,
                "player_equipment_id": f"offline-{eq_id}",
                "battle_character_master_id": 0,
                "exp": 0,
                "grade": int(row.get("initialGrade", 1)),
                "rank": int(row.get("initialRank", 1)),
                "is_lock": False
            })
            owned_eq_ids.add(eq_id)
            added_equip += 1
    print(f"[*] Equipments updated: {len(equipments)} total (added {added_equip} missing memories, now covering {len(owned_eq_ids)}/{len(equip_master)} master equipments)")

    # 5. Unlock all private talk keywords
    kw_list = inv.setdefault("keywords", [])
    kw_map = {int(kw["id"]): kw for kw in kw_list if isinstance(kw, dict) and "id" in kw}
    added_kw = 0
    for row in kw_master:
        kw_id = int(row["id"])
        if kw_id not in kw_map:
            kw_map[kw_id] = {"id": kw_id, "created_at": 1717200000, "updated_at": 1717200000}
            added_kw += 1
    inv["keywords"] = list(kw_map.values())
    print(f"[*] Keywords updated: {len(inv['keywords'])} total (added {added_kw})")

    # 6. Unlock all phonemes
    phonemes = save.setdefault("phonemes", [])
    phoneme_map = {int(p["phoneme_master_id"]): p for p in phonemes if "phoneme_master_id" in p}
    added_phoneme = 0
    for row in phoneme_master:
        p_id = int(row["id"])
        if p_id not in phoneme_map:
            p_obj = {
                "player_phoneme_id": f"offline-phoneme-{p_id}",
                "phoneme_master_id": p_id,
                "exp": 0,
                "grade": 1,
                "buff_ids_values": "",
                "buff_ids_values_candidates": "",
                "battle_character_master_id": 0,
                "equipped_slot_position_index": 0,
                "construct_buff_master_id": 0,
                "pending_construct_buff_master_id": 0,
                "is_lock": False,
                "created_at": 1717200000,
                "updated_at": 1717200000
            }
            phonemes.append(p_obj)
            phoneme_map[p_id] = p_obj
            added_phoneme += 1
    print(f"[*] Phonemes updated: {len(phonemes)} total (added {added_phoneme})")

    # 7. Maximize currencies & stamina
    player = save.setdefault("player", {})
    player["stamina"] = 999
    player["coins"] = max(99999999, int(player.get("coins", 0)))
    player["free_gems"] = max(999999, int(player.get("free_gems", 0)))
    player["paid_gems"] = max(999999, int(player.get("paid_gems", 0)))
    player["free_stones"] = max(999999, int(player.get("free_stones", 0)))
    print("[*] Currencies & stamina maxed out.")

    # 8. Save atomically to offline_save.json
    temp_file = SAVE_FILE + ".tmp"
    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(save, f, indent=2, ensure_ascii=False)
    os.replace(temp_file, SAVE_FILE)
    print(f"[+] Successfully saved updated save to: {SAVE_FILE}")

if __name__ == "__main__":
    unlock_full_inventory()
