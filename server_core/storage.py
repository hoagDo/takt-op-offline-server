import json
import os
import tempfile
import sys
import threading
import time

from .config import LOG_FILE, MASTERDATA_DIR, SAVE_FILE

_SAVE_LOCK = threading.RLock()

def log(msg):
    timestamp = time.strftime("[%Y-%m-%d %H:%M:%S]")
    line = f"{timestamp} {msg}\n"
    sys.stdout.write(line)
    sys.stdout.flush()
    try:
        os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass
def load_save_data():
    with _SAVE_LOCK:
        if os.path.exists(SAVE_FILE):
            with open(SAVE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}
def update_save_data(new_data):
    with _SAVE_LOCK:
        current = load_save_data()
        current.update(new_data)
        directory = os.path.dirname(SAVE_FILE)
        os.makedirs(directory, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".offline_save-", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(current, f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary, SAVE_FILE)
            log(f"[+] Saved updated game progress to {SAVE_FILE}")
        except Exception as e:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            log(f"[!] Error saving to {SAVE_FILE}: {e}")
            raise

def apply_offline_rewards(save, *reward_sets):
    player = save.setdefault("player", {})
    inventory = save.setdefault("inventory", {})
    items = inventory.setdefault("items", [])
    equipment_masters = None
    # Generic MasterData wallets do not distinguish paid and free currency; credit them as free.
    wallet_fields = {
        107000001: "free_gems", 108000001: "free_stones",
        201000001: "paid_gems", 202000001: "free_gems",
        211000001: "paid_stones", 212000001: "free_stones",
    }
    for rewards in reward_sets:
        for item_id, count in rewards.items():
            item_id, count = int(item_id), int(count)
            if count <= 0:
                continue
            if item_id == 106000001:
                player["coins"] = int(player.get("coins", 0)) + count
                continue
            if item_id == 110000001:
                player["stamina"] = min(999, int(player.get("stamina", 0)) + count)
                continue
            if item_id == 113000001:
                player["exp"] = int(player.get("exp", 0)) + count
                continue
            wallet_field = wallet_fields.get(item_id)
            if wallet_field:
                player[wallet_field] = int(player.get(wallet_field, 0)) + count
                continue
            if item_id // 1_000_000 == 118:
                keywords = inventory.setdefault("keywords", [])
                if not any(int(keyword.get("id", 0) if isinstance(keyword, dict) else keyword) == item_id
                           for keyword in keywords):
                    keywords.append({"id": item_id})
                items[:] = [item for item in items if int(item.get("id", 0)) != item_id]
                continue
            if item_id // 1_000_000 == 102:
                if equipment_masters is None:
                    equipment_masters = {int(row["id"]): row for row in load_master_rows("EquipmentMaster")}
                master = equipment_masters.get(item_id)
                if not master:
                    log(f"[!] Ignoring unknown EquipmentMaster reward {item_id}")
                    continue
                equipments = save.setdefault("equipments", [])
                instance_ids = {str(equipment.get("player_equipment_id", equipment.get("id", "")))
                                for equipment in equipments}
                for _ in range(count):
                    equipment_id = f"offline-{item_id}"
                    suffix = 2
                    while equipment_id in instance_ids:
                        equipment_id = f"offline-{item_id}-{suffix}"
                        suffix += 1
                    instance_ids.add(equipment_id)
                    equipments.append({
                        "id": item_id, "player_equipment_id": equipment_id,
                        "battle_character_master_id": 0, "exp": 0,
                        "grade": int(master.get("initialGrade", 1)),
                        "rank": int(master.get("initialRank", 1)), "is_lock": False,
                    })
                items[:] = [item for item in items if int(item.get("id", 0)) != item_id]
                continue
            owned = next((item for item in items if int(item.get("id", 0)) == int(item_id)), None)
            if owned:
                owned["count"] = int(owned.get("count", 0)) + count
            else:
                items.append({"id": item_id, "count": count})
    return player, inventory


def offline_reward_updates(save):
    updates = {key: save[key] for key in ("player", "inventory", "equipments")
               if key in save and (key != "player" or save[key])}
    return updates

def load_master_rows(name):
    from .masterdata_catalog import get_cached_table
    cached = get_cached_table(name)
    if cached is not None:
        return cached
    path = os.path.join(MASTERDATA_DIR, name + ".json")
    with open(path, "r", encoding="utf-8-sig") as source:
        rows = json.load(source)
    if not isinstance(rows, list):
        raise ValueError(f"{name} must be a JSON array")
    return rows

def get_master_row(table_name, row_id):
    from .masterdata_catalog import get_catalog_row_by_id
    return get_catalog_row_by_id(table_name, row_id)

def validate_masterdata():
    if not os.path.isdir(MASTERDATA_DIR):
        raise FileNotFoundError(
            f"MasterData directory not found: {MASTERDATA_DIR}. "
            "Place your 241 decrypted MasterData JSON files into data/masterdata_working/ "
            "or set OFFLINE_MASTERDATA_DIR (see README.md)."
        )
    files = [name for name in os.listdir(MASTERDATA_DIR) if name.lower().endswith(".json")]
    if len(files) != 241:
        raise ValueError(
            f"Expected 241 masterdata JSON files in {MASTERDATA_DIR}; found {len(files)}. "
            "See README.md for instructions on supplying your own decrypted MasterData tables."
        )
    for name in files:
        with open(os.path.join(MASTERDATA_DIR, name), "r", encoding="utf-8-sig") as source:
            if not isinstance(json.load(source), list):
                raise ValueError(f"{name} must be a JSON array")
    for name in ("ChapterMaster", "AdvBattleMaster", "DropMaster", "BattleCharacterMaster",
                 "ExploreEventMaster", "LocationMaster", "MapObjectLocationMaster", "TargetMaster",
                 "BattleActivityMaster"):
        if not load_master_rows(name):
            raise ValueError(f"Required gameplay masterdata table is empty: {name}.json")
