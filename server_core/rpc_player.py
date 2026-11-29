import copy
import json
import random
from datetime import datetime, timezone

from offline_roster import client_character_id
from . import storage
from .protocol import encode_int, encode_int64_map, encode_string, protobuf_fields, repeated_ints
from .rpc_shared import _content_counts, _consume_contents


def _set_player_name(request, player):
    try:
        requested_name = next(
            value.decode("utf-8").strip()
            for field, wire_type, value in protobuf_fields(request)
            if field == 1 and wire_type == 2
        )
    except (StopIteration, UnicodeDecodeError):
        storage.log("[!] Rejected malformed SetNameV1 request")
        return False

    if not requested_name or len(requested_name) > 10:
        storage.log("[!] Rejected invalid SetNameV1 name length")
        return False

    normalized_name = requested_name.casefold()
    try:
        blocked = any(
            word and word in normalized_name
            for word in (str(row.get("content", "")).strip().casefold()
                         for row in storage.load_master_rows("ProfanityWordsMaster"))
        )
    except (OSError, TypeError, ValueError) as error:
        storage.log(f"[!] Could not load ProfanityWordsMaster for SetNameV1: {error}")
        return False

    if blocked:
        storage.log("[!] Rejected prohibited SetNameV1 name")
        return False

    player["name"] = requested_name
    storage.update_save_data({"player": player})
    return True


def _set_profile_icon(request, save):
    try:
        icon_id = next(
            value for field, wire_type, value in protobuf_fields(request)
            if field == 1 and wire_type == 0
        )
    except (StopIteration, ValueError):
        storage.log("[!] Rejected malformed SetProfileIconV1 request")
        return False

    try:
        valid_ids = {int(row["id"]) for row in storage.load_master_rows("BattleCharacterMaster")}
    except (OSError, KeyError, TypeError, ValueError) as error:
        storage.log(f"[!] Could not validate SetProfileIconV1: {error}")
        return False
    if icon_id not in valid_ids:
        storage.log(f"[!] Rejected unknown SetProfileIconV1 character ID {icon_id}")
        return False

    player = save.setdefault("player", {})
    player["avatar_id"] = icon_id
    storage.update_save_data({"player": player})
    return True


def _set_adv_location(request, save):
    try:
        location = next(
            value.decode("utf-8").strip()
            for field, wire_type, value in protobuf_fields(request)
            if field == 1 and wire_type == 2
        )
    except (StopIteration, UnicodeDecodeError):
        storage.log("[!] Rejected malformed SetAdvLocationV1 request")
        return False
    if not location:
        storage.log("[!] Rejected empty SetAdvLocationV1 location")
        return False
    player = save.setdefault("player", {})
    player["adv_location"] = location
    progress = save.setdefault("progress", {})
    progress["adv_location"] = location
    storage.update_save_data({"player": player, "progress": progress})
    return True


def _set_profile_asset(request, save, master_name, owned_key, selected_key, rpc_name):
    try:
        asset_id = next(
            value for field, wire_type, value in protobuf_fields(request)
            if field == 1 and wire_type == 0
        )
    except (StopIteration, ValueError):
        storage.log(f"[!] Rejected malformed {rpc_name} request")
        return False

    try:
        valid_ids = {int(row["id"]) for row in storage.load_master_rows(master_name)}
        player = save.setdefault("player", {})
        owned_ids = {int(value) for value in player.get(owned_key, [])}
    except (OSError, KeyError, TypeError, ValueError) as error:
        storage.log(f"[!] Could not validate {rpc_name}: {error}")
        return False
    if asset_id not in valid_ids or asset_id not in owned_ids:
        storage.log(f"[!] Rejected unowned or unknown {rpc_name} asset ID {asset_id}")
        return False

    player[selected_key] = asset_id
    storage.update_save_data({"player": player})
    return True


def _set_profile_home_background(request, save):
    try:
        background_id = next(value for field, wire_type, value in protobuf_fields(request)
                             if field == 1 and wire_type == 0)
        valid_ids = {int(row["id"]) for row in storage.load_master_rows("BattleCharacterMaster")}
        owned_ids = {int(row["id"]) for row in save.get("characters", [])}
    except (KeyError, StopIteration, TypeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected malformed SetProfileOwnBackgroundIdV1: {error}")
        return False

    if background_id and (background_id not in valid_ids or background_id not in owned_ids):
        storage.log(f"[!] Rejected unowned or unknown SetProfileOwnBackgroundIdV1 ID {background_id}")
        return False

    player = save.setdefault("player", {})
    player["home_background_id"] = background_id
    storage.update_save_data({"player": player})
    return True


def _set_profile_badges_v1(request, save):
    try:
        badge_ids = repeated_ints(request, 1)
        valid_ids = {int(row["id"]) for row in storage.load_master_rows("BadgeMaster")}
    except (KeyError, TypeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected malformed SetProfileBadgeV1: {error}")
        return False
    if any(badge_id not in valid_ids for badge_id in badge_ids):
        storage.log(f"[!] Rejected unknown SetProfileBadgeV1 badge IDs {badge_ids}")
        return False
    player = save.setdefault("player", {})
    player["profile_badges"] = badge_ids
    storage.update_save_data({"player": player})
    return True


def _set_profile_badges_v2(request, save):
    try:
        badges = []
        for field, wire_type, value in protobuf_fields(request):
            if field != 1 or wire_type != 2:
                continue
            fields = list(protobuf_fields(value))
            badge_id = next(value for field, wire_type, value in fields if field == 1 and wire_type == 0)
            x = next((value.decode("utf-8") for field, wire_type, value in fields
                      if field == 2 and wire_type == 2), "")
            y = next((value.decode("utf-8") for field, wire_type, value in fields
                      if field == 3 and wire_type == 2), "")
            badges.append({
                "id": int(badge_id), "x": x, "y": y,
            })
        valid_ids = {int(row["id"]) for row in storage.load_master_rows("BadgeMaster")}
    except (KeyError, StopIteration, UnicodeDecodeError, TypeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected malformed SetProfileBadgeV2: {error}")
        return False
    if any(badge["id"] not in valid_ids for badge in badges):
        storage.log(f"[!] Rejected unknown SetProfileBadgeV2 badges {badges}")
        return False
    player = save.setdefault("player", {})
    player["profile_badge_list"] = badges
    player["profile_badges"] = [badge["id"] for badge in badges]
    storage.update_save_data({"player": player})
    return True


def _set_profile_deck(request, save):
    try:
        entries = [value for field, wire_type, value in protobuf_fields(request)
                   if field == 1 and wire_type == 2]
        if len(entries) > 4:
            raise ValueError("too many profile deck slots")
        character_ids = [
            {field: value for field, wire_type, value in protobuf_fields(entry) if wire_type == 0}.get(1, 0)
            for entry in entries
        ]
    except ValueError as error:
        storage.log(f"[!] Rejected malformed SetProfileDeckV1 request: {error}")
        return False

    try:
        valid_ids = {int(row["id"]) for row in storage.load_master_rows("BattleCharacterMaster")}
    except (OSError, KeyError, TypeError, ValueError) as error:
        storage.log(f"[!] Could not validate SetProfileDeckV1: {error}")
        return False
    if any(character_id and character_id not in valid_ids for character_id in character_ids):
        storage.log(f"[!] Rejected unknown SetProfileDeckV1 character IDs {character_ids}")
        return False

    player = save.setdefault("player", {})
    player["profile_deck"] = character_ids + [0] * (4 - len(character_ids))
    storage.update_save_data({"player": player})
    return True


def _use_item(request, save, now_ts):
    try:
        fields = {field: value for field, wire_type, value in protobuf_fields(request) if wire_type == 0}
        item_id, count = int(fields[1]), int(fields[2])
        item = next(row for row in storage.load_master_rows("ItemMaster") if int(row["id"]) == item_id)
        player = save["player"]
        inventory = save["inventory"]
        inventory_items = inventory["items"]
        owned = next(row for row in inventory_items if int(row.get("id", 0)) == item_id)
        available = int(owned.get("count", 0))
        if count <= 0 or available < count:
            raise ValueError("invalid item count or insufficient ownership")

        if int(item.get("contentType", 0)) == 105:
            drop_id = int(item.get("dropMasterId", 0))
            drop = next(row for row in storage.load_master_rows("DropMaster") if int(row["id"]) == drop_id)
            pick_num = int(drop.get("pickNum", 0))
            pick_indexes = repeated_ints(request, 3)
            fixed_drop = drop.get("fixedDrop", [])
            if pick_num <= 0 or len(pick_indexes) != pick_num:
                raise ValueError("missing selectable-drop choices")
            rewards = {}
            for index in pick_indexes:
                if index >= len(fixed_drop):
                    raise ValueError(f"selectable-drop index out of range: {index}")
                reward_id, reward_count = map(int, fixed_drop[index].split(":"))
                rewards[reward_id] = rewards.get(reward_id, 0) + reward_count * count
            owned["count"] = available - count
            storage.apply_offline_rewards(save, rewards)
            storage.update_save_data(storage.offline_reward_updates(save))
            return rewards

        if int(item.get("contentType", 0)) != 123:
            raise ValueError("unsupported item type")
        recover_amount = int(item.get("exp", 0))
        level = int(player.get("level", 1))
        level_data = next(row for row in storage.load_master_rows("PlayerLevelMaster")
                          if int(row.get("level", row.get("id", 0))) == level)
        limit = int(level_data["staminaLimit"])
        cycle = int(next(row["data"] for row in storage.load_master_rows("GlobalConfigMaster")
                         if int(row.get("id", 0)) == 3))
        if recover_amount <= 0 or cycle <= 0:
            raise ValueError("invalid recovery amount, ownership, or cycle")
    except (KeyError, StopIteration, TypeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected UseItemV1: {error}")
        return {}

    updated_at = int(player.get("stamina_updated_time", now_ts))
    elapsed = max(0, now_ts - updated_at)
    stamina = min(limit, int(player.get("stamina", 0)) + elapsed // cycle)
    missing = limit - stamina
    if missing <= 0:
        storage.log("[!] Ignored UseItemV1 stamina recovery at stamina limit")
        return {}

    used_count = min(count, available, (missing + recover_amount - 1) // recover_amount)
    restored = min(missing, used_count * recover_amount)
    player["stamina"] = stamina + restored
    player["stamina_updated_time"] = now_ts if player["stamina"] >= limit else now_ts - elapsed % cycle
    owned["count"] = available - used_count
    storage.update_save_data({"player": player, "inventory": inventory})
    return {110000001: restored}


def _use_battle_character_exp(request, save):
    try:
        character_id = next(value for field, wire_type, value in protobuf_fields(request)
                            if field == 2 and wire_type == 0)
        item_counts = {}
        for field, wire_type, value in protobuf_fields(request):
            if field != 1 or wire_type != 2:
                continue
            item_fields = {field: value for field, wire_type, value in protobuf_fields(value)
                           if wire_type == 0}
            item_id, count = int(item_fields[1]), int(item_fields[2])
            item_counts[item_id] = item_counts.get(item_id, 0) + count
        if not item_counts or any(count <= 0 for count in item_counts.values()):
            raise ValueError("missing exp items or invalid counts")

        character = next(row for row in save["characters"] if int(row["id"]) == character_id)
        master = next(row for row in storage.load_master_rows("BattleCharacterMaster")
                      if int(row["id"]) == character_id)
        thresholds = {}
        total_exp = 0
        for row in sorted(storage.load_master_rows("CharacterLevelUpMaster"), key=lambda row: int(row["lv"])):
            total_exp += int(row["exp"])
            thresholds[int(row["lv"])] = total_exp
        max_level = max(thresholds)
        max_exp = thresholds[max_level]
        current_exp = int(character.get("exp", thresholds.get(int(character.get("level", 1)), 0)))
        old_level = max((level for level, exp in thresholds.items() if exp <= current_exp), default=1)
        if old_level >= max_level:
            raise ValueError("character is already at maximum level")

        item_masters = {int(row["id"]): row for row in storage.load_master_rows("ItemMaster")}
        inventory_items = save["inventory"]["items"]
        exp_items = {}
        for item_id, count in item_counts.items():
            item = item_masters[item_id]
            owned = next(row for row in inventory_items if int(row.get("id", 0)) == item_id)
            exp_amount = int(item.get("exp", 0))
            if exp_amount <= 0 or int(owned.get("count", 0)) < count:
                raise ValueError(f"invalid or insufficient exp item {item_id}")
            exp_items[item_id] = (exp_amount, owned)

        updated_exp = current_exp
        used_counts = {}
        for item_id, count in item_counts.items():
            exp_amount, _ = exp_items[item_id]
            used = min(count, (max_exp - updated_exp + exp_amount - 1) // exp_amount)
            if used:
                used_counts[item_id] = used
                updated_exp = min(max_exp, updated_exp + exp_amount * used)
            if updated_exp >= max_exp:
                break
        if updated_exp <= current_exp:
            raise ValueError("exp items do not increase character level")

        new_level = max(level for level, exp in thresholds.items() if exp <= updated_exp)
    except (KeyError, StopIteration, TypeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected BattleCharacter/UseExpItemV1: {error}")
        return 0

    for item_id, count in used_counts.items():
        exp_items[item_id][1]["count"] = int(exp_items[item_id][1].get("count", 0)) - count
    character["exp"] = updated_exp
    character["level"] = new_level
    storage.update_save_data({"characters": save["characters"], "inventory": save["inventory"]})
    return new_level - old_level


def _rank_up_v2(request, save):
    try:
        fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
        character_id, sub_rank_id = int(fields[1]), int(fields[2])
        character = next(row for row in save.get("characters", [])
                         if int(row["id"]) == character_id)
        rank = int(character.get("rank", 1))
        master = next(row for row in storage.load_master_rows("CharacterRankUpV2Master")
                      if int(row["battleCharacterMasterId"]) == character_id
                      and int(row["id"]) == sub_rank_id)
        activated = [int(value) for value in character.get("activated_sub_rank_ids", [])]
        if (sub_rank_id in activated or int(master.get("rank", 1)) > rank or
                int(master.get("prevRank", 0)) > rank):
            raise ValueError("sub-rank is already active or its required rank is missing")
        costs = _content_counts(master.get("requireContents", []))
        for item_id, count in _content_counts([master.get("needVoiceRange", "")]).items():
            costs[item_id] = costs.get(item_id, 0) + count
        rewards = _content_counts([master.get("voiceRange", "")])
        if not _consume_contents(save, costs):
            raise ValueError("insufficient sub-rank materials")
    except (KeyError, StopIteration, TypeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected BattleCharacter/RankUpV2: {error}")
        return False

    character.setdefault("activated_sub_rank_ids", []).append(sub_rank_id)
    storage.apply_offline_rewards(save, rewards)
    storage.update_save_data({"characters": save["characters"], **storage.offline_reward_updates(save)})
    return True


def _activate_character_panel(request, save):
    try:
        fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
        character_id, panel_id = int(fields[1]), int(fields[2])
        character = next(row for row in save.get("characters", [])
                         if int(row["id"]) == character_id)
        master = next(row for row in storage.load_master_rows("CharacterPanelMaster")
                      if int(row["battleCharacterMasterId"]) == character_id
                      and int(row["id"]) == panel_id)
        activated = [int(value) for value in character.get("activated_character_panel_master_ids", [])]
        requirements = [int(value) for value in master.get("requireCharacterPanelMasterIds", [])]
        if panel_id in activated or not set(requirements).issubset(activated):
            raise ValueError("panel is already active or prerequisite panels are missing")
        level = int(character.get("level", 1))
        grade = int(character.get("grade", 1))
        if level < int(master.get("requireBattleCharacterLv", 0)):
            raise ValueError("Musicart level requirement is not met")
        if grade < int(master.get("getBattleCharacterGrade", 0)):
            raise ValueError("Musicart grade requirement is not met")
        if not _consume_contents(save, _content_counts(master.get("requireContents", []))):
            raise ValueError("insufficient panel materials or coins")
    except (KeyError, StopIteration, TypeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected BattleCharacter/ActivatePanelV1: {error}")
        return False

    character.setdefault("activated_character_panel_master_ids", []).append(panel_id)
    storage.update_save_data({"characters": save["characters"], "inventory": save["inventory"],
                      "player": save.get("player", {})})
    return True


def _equipment_level_up(request, save, now_ts):
    try:
        player_equipment_id = next(value.decode("utf-8") for field, wire, value in protobuf_fields(request)
                                   if field == 1 and wire == 2)
        items = {}
        for field, wire, entry in protobuf_fields(request):
            if field != 2 or wire != 2:
                continue
            values = {key: value for key, field_wire, value in protobuf_fields(entry)
                      if field_wire == 0}
            item_id, count = int(values[1]), int(values[2])
            if count <= 0:
                raise ValueError("material count must be positive")
            items[item_id] = items.get(item_id, 0) + count
        if not items:
            raise ValueError("no memory experience items selected")
        equipment = next(row for row in save.get("equipments", [])
                         if str(row.get("player_equipment_id", row.get("id", ""))) == player_equipment_id)
        master = next(row for row in storage.load_master_rows("EquipmentMaster")
                      if int(row["id"]) == int(equipment["id"]))
        item_masters = {int(row["id"]): row for row in storage.load_master_rows("ItemMaster")}
        exp_gain = 0
        costs = {106000001: 0}
        for item_id, count in items.items():
            exp_gain += int(item_masters[item_id].get("exp", 0)) * count
            costs[item_id] = count
        if exp_gain <= 0:
            raise ValueError("selected items do not provide memory experience")

        old_exp = int(equipment.get("exp", 0))
        old_level = int(equipment.get("level", 1))
        cap_rows = [row for row in storage.load_master_rows("EquipmentGradeUpMaster")
                    if int(row["equipmentMasterId"]) == int(equipment["id"])
                    and int(row["grade"]) == int(equipment.get("grade", master.get("initialGrade", 1)))]
        level_cap = min(int(master.get("maxLevel", 60)),
                        int(cap_rows[0]["levelCap"]) if cap_rows else int(master.get("maxLevel", 60)))
        rarity_field = {1: "expN", 2: "expR", 3: "expSR", 4: "expSSR"}[int(master.get("rarity", 1))]
        thresholds, total_required = {}, 0
        for row in sorted(storage.load_master_rows("EquipmentLevelUpMaster"), key=lambda row: int(row["level"])):
            level = int(row["level"])
            if level == 1:
                thresholds[level] = 0
                continue
            total_required += int(row[rarity_field])
            thresholds[level] = total_required
        old_level = max(old_level, max((level for level, threshold in thresholds.items()
                                        if old_exp >= threshold), default=1))
        target_exp = old_exp + exp_gain
        new_level = min(level_cap, max((level for level, threshold in thresholds.items()
                                        if level <= level_cap and target_exp >= threshold), default=1))
        if old_level >= level_cap:
            raise ValueError("memory is already at its grade level cap")
        # shortcut: the client charged 8 gold per supplied Memory EXP; replace when a price master is recovered.
        costs[106000001] = exp_gain * 8
        if not _consume_contents(save, costs):
            raise ValueError("insufficient memory materials or gold")
    except (KeyError, StopIteration, TypeError, UnicodeDecodeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected Equipment/LevelUpV1: {error}")
        return 0

    equipment["exp"] = target_exp
    equipment["level"] = new_level
    equipment["updated_at"] = now_ts
    storage.update_save_data({"equipments": save["equipments"], "inventory": save["inventory"],
                      "player": save.get("player", {})})
    return new_level - old_level


def _request_item_counts(request, field_number):
    counts = {}
    for field, wire, item in protobuf_fields(request):
        if field != field_number or wire != 2:
            continue
        values = {key: value for key, item_wire, value in protobuf_fields(item) if item_wire == 0}
        item_id, count = int(values.get(1, 0)), int(values.get(2, 0))
        if item_id <= 0 or count <= 0:
            raise ValueError("invalid selected material")
        counts[item_id] = counts.get(item_id, 0) + count
    return counts


def _equipment_grade_up(request, save, now_ts):
    try:
        equipment_uid = next(value.decode("utf-8") for field, wire, value in protobuf_fields(request)
                             if field == 1 and wire == 2)
        equipment = next(row for row in save.get("equipments", [])
                         if str(row.get("player_equipment_id", row.get("id", ""))) == equipment_uid)
        equipment_master_id = int(equipment["id"])
        master = next(row for row in storage.load_master_rows("EquipmentMaster")
                      if int(row["id"]) == equipment_master_id)
        current_grade = int(equipment.get("grade", master.get("initialGrade", 1)))
        grades = [row for row in storage.load_master_rows("EquipmentGradeUpMaster")
                  if int(row["equipmentMasterId"]) == equipment_master_id]
        current_master = next(row for row in grades if int(row["grade"]) == current_grade)
        next_master = next(row for row in grades if int(row["grade"]) == current_grade + 1)
        if int(equipment.get("level", 1)) < int(current_master["levelCap"]):
            raise ValueError("memory has not reached its current grade level cap")

        costs = _content_counts(next_master.get("requireContents", []))
        selected_costs = _request_item_counts(request, 2)
        if selected_costs and selected_costs != costs:
            raise ValueError("selected grade-up materials do not match masterdata")
        if not _consume_contents(save, costs):
            raise ValueError("insufficient grade-up materials")
    except (KeyError, StopIteration, TypeError, UnicodeDecodeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected Equipment/GradeUpV1: {error}")
        return False

    equipment["grade"] = current_grade + 1
    equipment["updated_at"] = now_ts
    storage.update_save_data({"equipments": save["equipments"], "inventory": save["inventory"],
                              "player": save.get("player", {})})
    return True


def _equipment_rank_up(request, save, now_ts):
    try:
        equipment_uid = next(value.decode("utf-8") for field, wire, value in protobuf_fields(request)
                             if field == 1 and wire == 2)
        fodder_uids = [value.decode("utf-8") for field, wire, value in protobuf_fields(request)
                       if field == 3 and wire == 2]
        if len(fodder_uids) != len(set(fodder_uids)):
            raise ValueError("duplicate Memory selected for rank-up")

        equipments = save.get("equipments", [])
        main = next(row for row in equipments
                    if str(row.get("player_equipment_id", row.get("id", ""))) == equipment_uid)
        equipment_master_id = int(main["id"])
        master = next(row for row in storage.load_master_rows("EquipmentMaster")
                      if int(row["id"]) == equipment_master_id)
        current_rank = int(main.get("rank", master.get("initialRank", 1)))
        rank_master = next(row for row in storage.load_master_rows("EquipmentRankUpMaster")
                           if int(row["equipmentMasterId"]) == equipment_master_id
                           and int(row["rank"]) == current_rank + 1)
        required_equipments = _content_counts(rank_master.get("requireEquipments", []))
        if not fodder_uids:
            for fodder_master_id, count in required_equipments.items():
                available = [row for row in equipments if row is not main
                             and int(row["id"]) == fodder_master_id
                             and int(row.get("battle_character_master_id", 0)) == 0
                             and not row.get("is_lock", False)]
                if len(available) < count:
                    raise ValueError("insufficient unlocked duplicate Memory")
                fodder_uids.extend(str(row.get("player_equipment_id", row["id"]))
                                   for row in available[:count])
        used = []
        used_counts = {}
        for fodder_uid in fodder_uids:
            fodder = next(row for row in equipments
                          if str(row.get("player_equipment_id", row.get("id", ""))) == fodder_uid)
            if (fodder is main or int(fodder.get("battle_character_master_id", 0)) != 0
                    or fodder.get("is_lock", False)):
                raise ValueError("rank-up Memory is missing or currently equipped")
            fodder_master_id = int(fodder["id"])
            used_counts[fodder_master_id] = used_counts.get(fodder_master_id, 0) + 1
            used.append(fodder)
        if used_counts != required_equipments:
            raise ValueError("selected Memory do not match rank-up requirements")

        costs = _content_counts(rank_master.get("requireContents", []))
        selected_costs = _request_item_counts(request, 2)
        if selected_costs and selected_costs != costs:
            raise ValueError("selected rank-up materials do not match masterdata")
        if not _consume_contents(save, costs):
            raise ValueError("insufficient rank-up materials")
    except (KeyError, StopIteration, TypeError, UnicodeDecodeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected Equipment/RankUpV1: {error}")
        return None

    deleted = set(fodder_uids)
    main["rank"] = current_rank + 1
    main["updated_at"] = now_ts
    save["equipments"] = [row for row in equipments
                          if str(row.get("player_equipment_id", row.get("id", ""))) not in deleted]
    storage.update_save_data({"equipments": save["equipments"], "inventory": save["inventory"],
                              "player": save.get("player", {})})
    return used


def _rank_up_v1(request, save, now_ts):
    try:
        character_id = next(value for field, wire, value in protobuf_fields(request)
                            if field == 1 and wire == 0)
        character = next(row for row in save.get("characters", [])
                         if int(row["id"]) == character_id)
        current_rank = int(character.get("rank", 1))
        master = next(row for row in storage.load_master_rows("CharacterRankUpMaster")
                      if int(row["battleCharacterMasterId"]) == character_id
                      and int(row["rank"]) == current_rank + 1)
        costs = _content_counts(master.get("requireContents", []))
        if not _consume_contents(save, costs):
            raise ValueError("insufficient Musicart star-up materials")
    except (KeyError, StopIteration, TypeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected BattleCharacter/RankUpV1: {error}")
        return False

    character["rank"] = current_rank + 1
    character["updated_at"] = now_ts
    storage.update_save_data({"characters": save["characters"], "inventory": save["inventory"],
                              "player": save.get("player", {})})
    return True


def _equipment_fit(request, save):
    try:
        fields = {field: value for field, wire, value in protobuf_fields(request)
                  if wire == 0}
        equipment_id = next(value.decode("utf-8") for field, wire, value in protobuf_fields(request)
                            if field == 1 and wire == 2)
        character_id, is_fit = int(fields[2]), bool(fields.get(3, 0))
        equipment = next(row for row in save.get("equipments", [])
                         if str(row.get("player_equipment_id", row.get("id", ""))) == equipment_id)
        master = next(row for row in storage.load_master_rows("EquipmentMaster")
                      if int(row["id"]) == int(equipment["id"]))
        if is_fit:
            if character_id not in {int(row["id"]) for row in save.get("characters", [])}:
                raise ValueError("target Musicart is not owned")
            position = int(master.get("position", 0))
            for other in save["equipments"]:
                if (other is not equipment and int(other.get("battle_character_master_id", 0)) == character_id
                        and int(next((row.get("position", 0) for row in storage.load_master_rows("EquipmentMaster")
                                     if int(row["id"]) == int(other["id"])), 0)) == position):
                    other["battle_character_master_id"] = 0
            equipment["battle_character_master_id"] = character_id
        else:
            equipment["battle_character_master_id"] = 0
    except (KeyError, StopIteration, TypeError, UnicodeDecodeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected Equipment/FitV1: {error}")
        return False
    storage.update_save_data({"equipments": save["equipments"]})
    return True


def _phoneme_equip(request, save):
    try:
        phoneme_id = next(value.decode("utf-8") for field, wire, value in protobuf_fields(request)
                          if field == 1 and wire == 2)
        fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
        character_id, slot_index = int(fields[2]), int(fields[3])
        if not 0 <= slot_index < 12:
            raise ValueError("phoneme slot is outside the 12 Musicart slots")
        if character_id not in {int(row["id"]) for row in save.get("characters", [])}:
            raise ValueError("target Musicart is not owned")
        phonemes = save.get("phonemes", [])
        phoneme = next(row for row in phonemes
                       if str(row.get("player_phoneme_id", row.get("id", ""))) == phoneme_id)
        if not any(int(row["id"]) == int(phoneme["phoneme_master_id"])
                   for row in storage.load_master_rows("PhonemeMaster")):
            raise ValueError("unknown PhonemeMaster ID")
        for other in phonemes:
            if (other is not phoneme and int(other.get("battle_character_master_id", 0)) == character_id
                    and int(other.get("equipped_slot_position_index", 0)) == slot_index):
                other["battle_character_master_id"] = 0
        phoneme["battle_character_master_id"] = character_id
        phoneme["equipped_slot_position_index"] = slot_index
    except (KeyError, StopIteration, TypeError, UnicodeDecodeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected Phoneme/EquipV1: {error}")
        return False
    storage.update_save_data({"phonemes": phonemes})
    return True


def _phoneme_suit(request, save, equip=True):
    try:
        fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
        character_id, suit_id = int(fields[1]), int(fields[2])
        character = next(row for row in save.get("characters", [])
                         if int(row["id"]) == character_id)
        suit_master = next(row for row in storage.load_master_rows("PhonemeSuitMaster")
                           if int(row["id"]) == suit_id)
        suits = [int(value) for value in character.get("suits", [])]
        if equip:
            slot_id = int(fields[3])
            if not 0 <= slot_id < 12:
                raise ValueError("slot id is outside the 12 Musicart scale slots")
            suits.extend([0] * (slot_id + 1 - len(suits)))
            suits[slot_id] = suit_id
        else:
            try:
                suits[suits.index(suit_id)] = 0
            except ValueError:
                raise ValueError("suit is not equipped")
        skill_ids = {int(row["id"]): int(row.get("buffSkill", 0))
                     for row in storage.load_master_rows("PhonemeSuitMaster")}
        character["suits"] = suits
        character["suit_buff_ids"] = list(dict.fromkeys(
            skill_ids[value] for value in suits if value and skill_ids.get(value, 0)
        ))
        _ = suit_master
    except (KeyError, StopIteration, TypeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected Phoneme/{'EquipSuit' if equip else 'UnEquipSuit'}: {error}")
        return False
    storage.update_save_data({"characters": save["characters"]})
    return True


def _common_equipments_proto(save, uid, now_ts):
    return b"".join(
        encode_string(4, _player_equipment_message(item, uid, now_ts))
        for item in save.get("equipments", [])
    )


def _equipment_wake_up_response(system_info):
    equipment_ids = {int(row["id"]) for row in storage.load_master_rows("EquipmentMaster")}
    available = []
    for row in storage.load_master_rows("EquipmentExchangeMaster"):
        rule = _equipment_exchange_rule(row)
        if rule and rule[0] in equipment_ids:
            available.append(encode_int(1, rule[0]))
    return b"".join(available) + encode_string(2, system_info)


def _equipment_exchange_rule(row):
    try:
        target_id = int(row["id"])
        cost_id, count = map(int, str(row["unchangedEquipments"][0]).split(":", 1))
        if min(target_id, cost_id, count) <= 0:
            return None
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return None
    return target_id, cost_id, count


def _equipment_wake_up(request, save):
    try:
        target_id = next(int(value) for field, wire, value in protobuf_fields(request)
                         if field == 1 and wire == 0)
        exchange = next(row for row in storage.load_master_rows("EquipmentExchangeMaster")
                        if int(row["id"]) == target_id)
        rule = _equipment_exchange_rule(exchange)
        if not rule:
            raise ValueError("invalid exchange recipe")
        _, cost_id, cost_count = rule
        if not any(int(row["id"]) == target_id
                   for row in storage.load_master_rows("EquipmentMaster")):
            raise ValueError("unknown target EquipmentMaster")
        eligible = [row for row in save.get("equipments", [])
                    if int(row.get("id", 0)) == cost_id
                    and not bool(row.get("is_lock", False))
                    and int(row.get("battle_character_master_id", 0)) == 0]
        if len(eligible) < cost_count:
            raise ValueError("insufficient unlocked, unequipped exchange equipment")
    except (AttributeError, IndexError, KeyError, OSError, StopIteration, TypeError, ValueError) as error:
        storage.log(f"[!] Rejected Equipment/WakeUpV1: {error}")
        return []

    deleted = eligible[:cost_count]
    deleted_ids = {id(row) for row in deleted}
    save["equipments"] = [row for row in save.get("equipments", []) if id(row) not in deleted_ids]
    storage.apply_offline_rewards(save, {target_id: 1})
    storage.update_save_data({"equipments": save["equipments"]})
    return deleted


def _player_equipment_message(item, uid, now_ts):
    return (encode_string(1, str(uid)) +
            encode_string(2, str(item.get("player_equipment_id", item.get("id", "")))) +
            encode_int(3, int(item["id"])) +
            encode_int(4, int(item.get("battle_character_master_id", 0))) +
            encode_int(5, int(item.get("exp", 0))) +
            encode_int(6, int(bool(item.get("is_lock", False)))) +
            encode_int(7, int(item.get("grade", 1))) +
            encode_int(8, int(item.get("rank", 1))) +
            encode_int(9, int(bool(item.get("get_for_first_time", False)))) +
            encode_int(91, int(item.get("created_at", now_ts))) +
            encode_int(92, int(item.get("updated_at", now_ts))))


def _player_phoneme_message(item, uid, now_ts):
    return (
        encode_string(1, str(uid)) +
        encode_string(2, str(item.get("player_phoneme_id", item.get("id", "")))) +
        encode_int(3, int(item["phoneme_master_id"])) +
        encode_int(4, int(item.get("exp", 0))) +
        encode_int(5, int(item.get("grade", 1))) +
        encode_string(31, item.get("buff_ids_values") or "{}") +
        encode_string(39, item.get("buff_ids_values_candidates") or "{}") +
        encode_int(8, int(item.get("battle_character_master_id", 0))) +
        encode_int(9, int(item.get("equipped_slot_position_index", 0))) +
        encode_int(10, int(item.get("construct_buff_master_id", 0))) +
        encode_int(11, int(item.get("pending_construct_buff_master_id", 0))) +
        encode_int(12, int(bool(item.get("is_lock", False)))) +
        encode_int(91, int(item.get("created_at", now_ts))) +
        encode_int(92, int(item.get("updated_at", now_ts)))
    )


def _common_phonemes_proto(save, uid, now_ts):
    return b"".join(
        encode_string(32, _player_phoneme_message(item, uid, now_ts))
        for item in save.get("phonemes", [])
    )


def _set_deck(request, save, now_ts):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    character_ids = [int(cid) for cid in repeated_ints(request, 3) if int(cid) > 0]
    if 2 not in fields and not character_ids:
        return False
    deck_type = int(fields.get(2, 1))
    leader_id = int(fields.get(4, character_ids[0] if character_ids else 0))
    decks = save.setdefault("decks", {})
    if not isinstance(decks, dict):
        decks = save["decks"] = {}
    existing = decks.get(str(deck_type), {})
    decks[str(deck_type)] = {
        "deck_id": deck_type,
        "deck_type": deck_type,
        "battle_character_master_ids": character_ids,
        "leader_id": leader_id,
        "name": existing.get("name", f"Deck {deck_type}"),
        "created_at": int(existing.get("created_at", now_ts)),
        "updated_at": now_ts,
    }
    storage.update_save_data({"decks": decks})
    return True


def _common_decks_proto(save, uid, now_ts):
    decks = save.get("decks", {})
    if not isinstance(decks, dict):
        return b""
    out = bytearray()
    for key in sorted(decks):
        deck = decks[key]
        if not isinstance(deck, dict):
            continue
        deck_pb = (
            encode_string(1, str(uid)) +
            encode_int(2, int(deck.get("deck_id", 1))) +
            b"".join(encode_int(3, int(cid)) for cid in deck.get("battle_character_master_ids", [])) +
            encode_string(4, str(deck.get("name", "Deck"))) +
            encode_int(5, int(deck.get("deck_type", 1))) +
            encode_int(6, int(deck.get("leader_id", 0))) +
            encode_int(91, int(deck.get("created_at", now_ts))) +
            encode_int(92, int(deck.get("updated_at", now_ts)))
        )
        out.extend(encode_string(24, deck_pb))
    return bytes(out)


def _set_character_skills(request, save, now_ts):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    character_id = int(fields.get(1, 0))
    skill_ids = [int(sid) for sid in repeated_ints(request, 2)]
    character = next((row for row in save.get("characters", [])
                      if client_character_id(row.get("id", 0)) == character_id), None)
    if character is None:
        storage.log(f"[!] Rejected BattleCharacter/SetSkillsV1: unknown character {character_id}")
        return False
    character["skill_ids"] = skill_ids
    character["updated_at"] = now_ts
    storage.update_save_data({"characters": save["characters"]})
    return True


def _engage_character(request, save, now_ts):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    character_id = int(fields.get(1, 0))
    character = next((row for row in save.get("characters", [])
                      if client_character_id(row.get("id", 0)) == character_id), None)
    if character is None:
        storage.log(f"[!] Rejected BattleCharacter/EngagedV1: unknown character {character_id}")
        return False, 0
    character["engaged"] = True
    character["engaged_at"] = int(character.get("engaged_at") or now_ts)
    character["updated_at"] = now_ts
    storage.update_save_data({"characters": save["characters"]})
    return True, character["engaged_at"]


def _equipment_lock(request, save, now_ts):
    try:
        equipment_id = next(value.decode("utf-8") for field, wire, value in protobuf_fields(request)
                            if field == 1 and wire == 2)
        is_lock = bool(next((value for field, wire, value in protobuf_fields(request)
                             if field == 2 and wire == 0), 0))
        equipment = next(row for row in save.get("equipments", [])
                         if str(row.get("player_equipment_id", row.get("id", ""))) == equipment_id)
        equipment["is_lock"] = is_lock
        equipment["updated_at"] = now_ts
    except (StopIteration, TypeError, UnicodeDecodeError, ValueError) as error:
        storage.log(f"[!] Rejected Equipment/LockV1: {error}")
        return False
    storage.update_save_data({"equipments": save["equipments"]})
    return True


def _equipment_decompose(request, save):
    target_ids = {value.decode("utf-8", errors="replace")
                  for field, wire, value in protobuf_fields(request) if field == 1 and wire == 2}
    if not target_ids:
        return []
    masters = {int(row["id"]): row for row in storage.load_master_rows("EquipmentMaster")}
    deleted = []
    kept = []
    coins_gain = 0
    for item in save.get("equipments", []):
        item_uid = str(item.get("player_equipment_id", item.get("id", "")))
        if (item_uid in target_ids and not bool(item.get("is_lock", False))
                and int(item.get("battle_character_master_id", 0)) == 0):
            deleted.append(item)
            master = masters.get(int(item.get("id", 0)), {})
            coins_gain += max(100, int(master.get("expSupply", 50)) * 10)
        else:
            kept.append(item)
    if deleted:
        save["equipments"] = kept
        storage.apply_offline_rewards(save, {106000001: coins_gain})
        storage.update_save_data({"equipments": kept, **storage.offline_reward_updates(save)})
    return deleted


def _find_phoneme(save, request):
    phoneme_id = next((value.decode("utf-8", errors="replace")
                       for field, wire, value in protobuf_fields(request)
                       if field == 1 and wire == 2), "")
    phonemes = save.get("phonemes", [])
    phoneme = next((row for row in phonemes
                    if str(row.get("player_phoneme_id", row.get("id", ""))) == phoneme_id), None)
    return phonemes, phoneme


def _phoneme_level_up(request, save, now_ts):
    phonemes, phoneme = _find_phoneme(save, request)
    if phoneme is None:
        return [], 0
    use_items = {}
    for field, wire, value in protobuf_fields(request):
        if field == 2 and wire == 2:
            entry = {f: v for f, w, v in protobuf_fields(value) if w == 0}
            if 1 in entry and 2 in entry and int(entry[2]) > 0:
                use_items[int(entry[1])] = use_items.get(int(entry[1]), 0) + int(entry[2])
    if use_items and not _consume_contents(save, use_items):
        storage.log("[!] Rejected Phoneme/LevelUpV1: insufficient items")
        return [], 0
    sacrificed_ids = {value.decode("utf-8", errors="replace")
                      for field, wire, value in protobuf_fields(request) if field == 3 and wire == 2}
    masters = {int(row["id"]): row for row in storage.load_master_rows("PhonemeMaster")}
    exp_gain = sum(int(count) * 100 for count in use_items.values())
    deleted = []
    kept = []
    for row in phonemes:
        row_uid = str(row.get("player_phoneme_id", row.get("id", "")))
        if (row is not phoneme and row_uid in sacrificed_ids and not bool(row.get("is_lock", False))
                and int(row.get("battle_character_master_id", 0)) == 0):
            deleted.append(row)
            exp_gain += int(masters.get(int(row.get("phoneme_master_id", 0)), {}).get("expSupply", 100))
        else:
            kept.append(row)
    phoneme["exp"] = int(phoneme.get("exp", 0)) + max(100, exp_gain)
    phoneme["updated_at"] = now_ts
    save["phonemes"] = kept
    storage.update_save_data({"phonemes": kept, "inventory": save.get("inventory", {})})
    return deleted, 1


def _phoneme_grade_up(request, save, now_ts):
    phonemes, phoneme = _find_phoneme(save, request)
    if phoneme is None:
        return False
    phoneme["grade"] = min(5, int(phoneme.get("grade", 1)) + 1)
    phoneme["updated_at"] = now_ts
    storage.update_save_data({"phonemes": phonemes})
    return True


def _phoneme_set_lock(request, save, locked, now_ts):
    phonemes, phoneme = _find_phoneme(save, request)
    if phoneme is None:
        return False
    phoneme["is_lock"] = bool(locked)
    phoneme["updated_at"] = now_ts
    storage.update_save_data({"phonemes": phonemes})
    return True


def _phoneme_decompose(request, save):
    target_ids = {value.decode("utf-8", errors="replace")
                  for field, wire, value in protobuf_fields(request) if field == 1 and wire == 2}
    if not target_ids:
        return [], {}
    masters = {int(row["id"]): row for row in storage.load_master_rows("PhonemeMaster")}
    deleted = []
    kept = []
    rewards = {}
    for row in save.get("phonemes", []):
        row_uid = str(row.get("player_phoneme_id", row.get("id", "")))
        if (row_uid in target_ids and not bool(row.get("is_lock", False))
                and int(row.get("battle_character_master_id", 0)) == 0):
            deleted.append(row)
            master = masters.get(int(row.get("phoneme_master_id", 0)), {})
            for item_id, cnt in _content_counts(master.get("decomposition", ["132000016:40"])).items():
                rewards[item_id] = rewards.get(item_id, 0) + cnt
        else:
            kept.append(row)
    if deleted:
        save["phonemes"] = kept
        storage.apply_offline_rewards(save, rewards)
        storage.update_save_data({"phonemes": kept, **storage.offline_reward_updates(save)})
    return deleted, rewards


def _phoneme_construct(request, save, now_ts):
    phonemes, phoneme = _find_phoneme(save, request)
    if phoneme is None:
        return False
    buff_ids = [int(row["id"]) for row in storage.load_master_rows("PhonemeBuffMaster")]
    current = int(phoneme.get("construct_buff_master_id", 0))
    choices = [bid for bid in buff_ids if bid != current] or buff_ids
    if choices:
        phoneme["pending_construct_buff_master_id"] = random.choice(choices)
        phoneme["updated_at"] = now_ts
        storage.update_save_data({"phonemes": phonemes})
    return True


def _phoneme_construct_confirm(request, save, now_ts):
    phonemes, phoneme = _find_phoneme(save, request)
    if phoneme is None:
        return False
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    chosen = int(fields.get(2, 0)) or int(phoneme.get("pending_construct_buff_master_id", 0))
    if chosen:
        phoneme["construct_buff_master_id"] = chosen
    phoneme["pending_construct_buff_master_id"] = 0
    phoneme["updated_at"] = now_ts
    storage.update_save_data({"phonemes": phonemes})
    return True


def _phoneme_buff_gacha(request, save, now_ts):
    phonemes, phoneme = _find_phoneme(save, request)
    if phoneme is None:
        return False
    buff_rows = storage.load_master_rows("PhonemeBuffMaster")
    if buff_rows:
        chosen = random.choice(buff_rows)
        candidates = {str(chosen["id"]): 100}
        phoneme["buff_ids_values_candidates"] = json.dumps(candidates)
        phoneme["updated_at"] = now_ts
        storage.update_save_data({"phonemes": phonemes})
    return True


def _phoneme_buff_gacha_confirm(request, save, now_ts):
    phonemes, phoneme = _find_phoneme(save, request)
    if phoneme is None:
        return False
    if phoneme.get("buff_ids_values_candidates"):
        phoneme["buff_ids_values"] = phoneme["buff_ids_values_candidates"]
        phoneme["buff_ids_values_candidates"] = ""
        phoneme["updated_at"] = now_ts
        storage.update_save_data({"phonemes": phonemes})
    return True


def _phoneme_equip_buff(request, save, now_ts):
    phonemes, phoneme = _find_phoneme(save, request)
    if phoneme is None:
        return False
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    cand_idx = int(fields.get(2, 0))
    slot_idx = int(fields.get(3, 0))
    try:
        cands = json.loads(phoneme.get("buff_ids_values_candidates") or "{}")
        buffs = json.loads(phoneme.get("buff_ids_values") or "{}")
    except ValueError:
        return False
    if isinstance(cands, dict) and isinstance(buffs, dict) and cands:
        cand_items = list(cands.items())
        if 0 <= cand_idx < len(cand_items):
            k, v = cand_items[cand_idx]
            buffs[str(k)] = v
            phoneme["buff_ids_values"] = json.dumps(buffs)
            phoneme["updated_at"] = now_ts
            storage.update_save_data({"phonemes": phonemes})
    _ = slot_idx
    return True


def _phoneme_delete_buff(request, save, now_ts):
    phonemes, phoneme = _find_phoneme(save, request)
    if phoneme is None:
        return False
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    slot_idx = int(fields.get(3, 0))
    try:
        buffs = json.loads(phoneme.get("buff_ids_values") or "{}")
    except ValueError:
        return False
    if isinstance(buffs, dict) and buffs:
        keys = list(buffs.keys())
        if 0 <= slot_idx < len(keys):
            del buffs[keys[slot_idx]]
            phoneme["buff_ids_values"] = json.dumps(buffs)
            phoneme["updated_at"] = now_ts
            storage.update_save_data({"phonemes": phonemes})
    return True


def _wallet_proto(player):
    paid_gems = int(player.get("paid_gems", 999999))
    free_gems = int(player.get("free_gems", 999999))
    paid_stones = int(player.get("paid_stones", 0))
    free_stones = int(player.get("free_stones", 0))
    resources = {
        106000001: int(player.get("coins", 99999999)),
        107000001: paid_gems + free_gems,
        108000001: paid_stones + free_stones,
        201000001: paid_gems,
        202000001: free_gems,
        211000001: paid_stones,
        212000001: free_stones,
    }
    return (encode_int64_map(1, resources) + encode_int(11, resources[106000001]) +
            encode_int(12, resources[201000001]) + encode_int(13, resources[202000001]) +
            encode_int(21, resources[211000001]) + encode_int(22, resources[212000001]))


def _convert_gem_to_stone(request, save):
    try:
        count = next(int(value) for field, wire_type, value in protobuf_fields(request)
                     if field == 1 and wire_type == 0)
        player = save.setdefault("player", {})
        paid = int(player.get("paid_gems", 0))
        free = int(player.get("free_gems", 0))
        if count <= 0 or count > paid + free:
            raise ValueError(f"invalid conversion count {count}")
    except (StopIteration, TypeError, ValueError) as error:
        storage.log(f"[!] Rejected Shop/ConvertGemToStone: {error}")
        return 0, 0

    # shortcut: spend free Gems before paid; revisit if a real backend debit trace shows otherwise.
    free_used = min(free, count)
    player["free_gems"] = free - free_used
    player["paid_gems"] = paid - (count - free_used)
    player["free_stones"] = int(player.get("free_stones", 0)) + count
    storage.update_save_data({"player": player})
    return count, count


def _common_badges_proto(save, uid, now_ts):
    return b"".join(
        encode_string(28, encode_string(1, str(uid)) + encode_int(2, int(badge["id"])) +
                      encode_int(91, int(badge.get("created_at", now_ts))) +
                      encode_int(92, int(badge.get("updated_at", now_ts))))
        for badge in save.get("badges", [])
    )


def _common_player_items(save, uid, now_ts):
    player = save.get("player", {})
    created_at = int(player.get("create_time", 1688140800))
    item_master_ids = {int(row["id"]) for row in storage.load_master_rows("ItemMaster")}
    return b"".join(
        encode_string(2, encode_string(1, str(uid)) + encode_int(2, item_id) +
                      encode_int(3, count) + encode_int(91, int(item.get("created_at", created_at))) +
                      encode_int(92, int(item.get("updated_at", now_ts))))
        for item in save.get("inventory", {}).get("items", [])
        if (item_id := int(item.get("id", 0))) > 0 and item_id // 1_000_000 not in (102, 118) and
        (count := int(item.get("count", 0))) > 0 and
        item_id in item_master_ids
    )


def _migrate_legacy_equipment_items(save):
    items = save.get("inventory", {}).get("items", [])
    rewards = {}
    for item in items:
        item_id, count = int(item.get("id", 0)), int(item.get("count", 0))
        if item_id // 1_000_000 == 102 and count > 0:
            rewards[item_id] = rewards.get(item_id, 0) + count
    if rewards:
        equipment_count = len(save.get("equipments", []))
        storage.apply_offline_rewards(save, rewards)
        if len(save.get("equipments", [])) > equipment_count:
            storage.update_save_data(storage.offline_reward_updates(save))


def _common_keywords_proto(save, uid, now_ts):
    inventory = save.get("inventory", {})
    owned = inventory.get("keywords", [])
    items = inventory.get("items", [])
    if not owned and not any(int(item.get("id", 0)) // 1_000_000 == 118 and
                             int(item.get("count", 0)) > 0 for item in items):
        return b""
    try:
        masters = {int(row["id"]): row for row in storage.load_master_rows("KeywordMaster")}
    except (OSError, KeyError, TypeError, ValueError) as error:
        storage.log(f"[!] Could not load KeywordMaster for player response: {error}")
        return b""

    owned = inventory.setdefault("keywords", [])
    items = inventory.setdefault("items", [])
    legacy = {int(item.get("id", 0)): item for item in items
              if int(item.get("id", 0)) in masters and int(item.get("count", 0)) > 0}
    if legacy:
        inventory["items"] = [item for item in items if int(item.get("id", 0)) not in legacy]
        owned_ids = {int(keyword.get("id", 0) if isinstance(keyword, dict) else keyword)
                     for keyword in owned}
        for keyword_id, item in legacy.items():
            if keyword_id not in owned_ids:
                owned.append({"id": keyword_id, "created_at": item.get("created_at", 1688140800),
                              "updated_at": item.get("updated_at", now_ts)})
        storage.update_save_data({"inventory": inventory})

    keywords = {}
    for keyword in owned:
        keyword_id = int(keyword.get("id", 0) if isinstance(keyword, dict) else keyword)
        if keyword_id in masters:
            keywords[keyword_id] = keyword
    return b"".join(
        encode_string(25, encode_string(1, str(uid)) + encode_int(2, keyword_id) +
                      b"".join(encode_int(3, int(character_id))
                               for character_id in masters[keyword_id].get("characterMasterIds", [])) +
                      encode_int(91, int(keyword.get("created_at", 1688140800)
                                         if isinstance(keyword, dict) else 1688140800)) +
                      encode_int(92, int(keyword.get("updated_at", now_ts)
                                         if isinstance(keyword, dict) else now_ts)))
        for keyword_id, keyword in sorted(keywords.items())
    )


def _owned_profile_asset_ids(player):
    owned = {}
    for save_key, master_name in (("owned_backgrounds", "BackgroundMaster"),
                                  ("owned_icon_frames", "IconFrameMaster")):
        try:
            valid_ids = {int(row["id"]) for row in storage.load_master_rows(master_name)}
            requested_ids = {int(value) for value in player.get(save_key, [])}
        except (OSError, KeyError, TypeError, ValueError) as error:
            storage.log(f"[!] Could not load {master_name} ownership for player response: {error}")
            owned[save_key] = []
            continue
        owned[save_key] = sorted(valid_ids & requested_ids)
    return owned


def _set_disguise(request, save, now_ts):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    character_id, disguise_id = int(fields.get(1, 0)), int(fields.get(2, 0))
    try:
        character = next(row for row in save.get("characters", [])
                         if int(row.get("id", 0)) == character_id and int(row.get("unlocked", True)))
        disguise = storage.get_master_row("DisguiseMaster", disguise_id)
        if not disguise or str(character_id) not in [str(value) for value in disguise.get("target", [])]:
            raise ValueError("disguise does not target this Musicart")
        owned_disguises = {int(value) for value in character.get("disguise_ids", [])}
        owned_disguises.update(int(row["disguiseMasterId"])
                               for row in storage.load_master_rows("DisguiseOwnMaster"))
        if disguise.get("cost") and disguise_id not in owned_disguises:
            raise ValueError("disguise is not owned")
    except (KeyError, StopIteration, TypeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected Player/SetDisguiseV1: {error}")
        return False

    character["disguise_id"] = disguise_id
    character["updated_at"] = now_ts
    storage.update_save_data({"characters": save["characters"]})
    return True


def _purchase_stamina(request, save, uid, common_pb, system_info, now_ts, refresh_common):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    cost_type = int(fields.get(1, 0))
    progress = save.setdefault("progress", {})
    state = progress.get("stamina_purchases")
    if not isinstance(state, dict):
        state = progress["stamina_purchases"] = {"date": "", "counts": {}}
    today = datetime.fromtimestamp(now_ts, timezone.utc).date().isoformat()
    if state.get("date") != today:
        state["date"], state["counts"] = today, {}
    counts = state.setdefault("counts", {})
    purchase_count = int(counts.get(str(cost_type), 0)) + 1
    master = next((row for row in storage.load_master_rows("StaminaPurchaseMaster")
                   if int(row.get("costType", -1)) == cost_type and
                   int(row.get("purchaseCount", 0)) == purchase_count), None)
    player = save.setdefault("player", {})
    current = int(player.get("stamina", 0))
    if current >= 999 or not master:
        return encode_string(1, common_pb) + encode_int(2, 0) + encode_string(3, system_info)
    try:
        costs = _content_counts(master.get("requireContent", []))
        if not _consume_contents(save, costs):
            raise ValueError("insufficient purchase currency")
    except (KeyError, TypeError, ValueError) as error:
        storage.log(f"[!] Rejected Player/PurchaseStaminaV1: {error}")
        return encode_string(1, common_pb) + encode_int(2, 0) + encode_string(3, system_info)

    recovered = min(int(master.get("recoverCount", 0)), 999 - current)
    player["stamina"] = current + recovered
    counts[str(cost_type)] = purchase_count
    storage.update_save_data({"progress": progress, "player": player,
                              "inventory": save.get("inventory", {})})
    updated_common = refresh_common(common_pb, save, uid, now_ts)
    return encode_string(1, updated_common) + encode_int(2, recovered) + encode_string(3, system_info)


def _exchange_equipment(request, save, uid, common_pb, system_info, now_ts, refresh_common):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    target_id = int(fields.get(1, 0))
    try:
        master = storage.get_master_row("EquipmentExchangeMaster", target_id)
        if not master:
            raise ValueError("unknown equipment exchange")
        requirements = _content_counts(master.get("unchangedEquipments", []))
        equipment_costs = {item_id: count for item_id, count in requirements.items()
                           if item_id // 1_000_000 == 102}
        item_costs = {item_id: count for item_id, count in requirements.items()
                      if item_id // 1_000_000 != 102}
        equipments = save.get("equipments", [])
        selected = []
        for item_id, count in equipment_costs.items():
            available = [row for row in equipments
                         if int(row.get("id", 0)) == item_id and
                         int(row.get("battle_character_master_id", 0)) == 0 and
                         not row.get("is_lock", False)]
            if len(available) < count:
                raise ValueError("required exchange Memory is missing, equipped, or locked")
            selected.extend(available[:count])
        if not _consume_contents(save, item_costs):
            raise ValueError("insufficient exchange materials")
    except (KeyError, OSError, TypeError, ValueError) as error:
        storage.log(f"[!] Rejected Shop/ExchangeEquipmentV1: {error}")
        return encode_string(1, common_pb) + encode_string(3, system_info)

    selected_ids = {id(row) for row in selected}
    save["equipments"] = [row for row in equipments if id(row) not in selected_ids]
    storage.apply_offline_rewards(save, {target_id: 1})
    storage.update_save_data({"inventory": save.get("inventory", {}),
                              **storage.offline_reward_updates(save)})
    updated_common = refresh_common(common_pb, save, uid, now_ts)
    new_equipment = next(row for row in reversed(save["equipments"])
                         if int(row.get("id", 0)) == target_id)
    return (encode_string(1, updated_common) +
            encode_string(2, _player_equipment_message(new_equipment, uid, now_ts)) +
            encode_string(3, system_info))


def _shop_purchase(request, save, common_pb, system_info, uid="", now_ts=0, refresh_common=None):
    fields = {field: int(value) for field, wire, value in protobuf_fields(request) if wire == 0}
    product_id, count = int(fields.get(1, 0)), int(fields.get(2, 0))
    product = storage.get_master_row("ShopProductMaster", product_id) if product_id else None
    if not product or count <= 0 or not product.get("show"):
        return encode_string(1, common_pb) + encode_string(3, system_info) + encode_string(4, "")

    progress = save.get("progress", {})
    purchased = progress.get("shop_purchases", {}) if isinstance(progress, dict) else {}
    try:
        purchased_count = int(purchased.get(str(product_id), 0)) if isinstance(purchased, dict) else 0
        limit = int(product.get("purchaseLimit", 0))
    except (TypeError, ValueError):
        storage.log(f"[!] Rejected Shop/PurchaseV1 malformed purchase limit for product={product_id}")
        return encode_string(1, common_pb) + encode_string(3, system_info) + encode_string(4, "")
    if limit > 0 and purchased_count + count > limit:
        return encode_string(1, common_pb) + encode_string(3, system_info) + encode_string(4, "")

    try:
        working = copy.deepcopy(save)
        costs = {}

        def add_purchase_cost(item_id, amount):
            aggregate_currency = {
                201000001: 107000001, 202000001: 107000001,
                211000001: 108000001, 212000001: 108000001,
            }.get(int(item_id), int(item_id))
            costs[aggregate_currency] = costs.get(aggregate_currency, 0) + int(amount) * count

        cost_type = int(product.get("costType", -1))
        if cost_type == 1:
            cost_id = int(product.get("costId", 0))
            price = int(product.get("discountedPrice", 0))
            if cost_id <= 0 or price < 0:
                raise ValueError("invalid virtual-currency price")
            if price > 0:
                add_purchase_cost(cost_id, price)
            for item_id, amount in _content_counts([product.get("extraCost", "")]).items():
                add_purchase_cost(item_id, amount)
            for item_id, amount in _content_counts(product.get("extraCost1", [])).items():
                add_purchase_cost(item_id, amount)
        elif cost_type != 0:
            raise ValueError("real-money and unknown purchase types are disabled")
        if costs and not _consume_contents(working, costs):
            raise ValueError("insufficient purchase currency")

        rewards = {}
        content_id = int(product.get("contentId", 0))
        content_amount = int(product.get("contentAmount", 0)) * count
        monthly_pass = next((row for row in storage.load_master_rows("MonthlyPassMaster")
                             if int(row.get("shopProductMasterId", 0)) == product_id), None)
        if not monthly_pass and content_id == 137000001:
            monthly_pass = next((row for row in storage.load_master_rows("MonthlyPassMaster")
                                 if int(row.get("region", -1)) == int(product.get("region", -2))), None)
        if content_id == 137000001 and not monthly_pass:
            raise ValueError("MonthlyPassMaster link is missing")
        if content_id // 1_000_000 == 139:
            if content_amount:
                item = storage.get_master_row("ItemMaster", content_id)
                drop_id = int(item.get("dropMasterId", content_id)) if item else content_id
                drop = storage.get_master_row("DropMaster", drop_id)
                if drop:
                    if drop.get("randomDrop") or int(drop.get("pickNum", 0)):
                        raise ValueError("shop package has an unsupported random drop")
                    rewards = _content_counts(drop.get("fixedDrop", []))
                    rewards = {item_id: amount * content_amount for item_id, amount in rewards.items()}
                elif content_id == 139020041:
                    candidates = [int(row["id"]) for row in storage.load_master_rows("BattleCharacterMaster")
                                  if int(row.get("rarity", 0)) == 3 and
                                  int(row.get("battleCharacterCategory", 0)) == 0 and
                                  int(row.get("isOpen", 0)) and not int(row.get("tempCharacter", 0))]
                    if not candidates:
                        raise ValueError("random 3-star character pool is empty")
                    rewards[random.choice(candidates)] = content_amount
                elif content_id == 139020042:
                    candidates = [int(row["id"]) for row in storage.load_master_rows("EquipmentMaster")
                                  if int(row.get("rarity", 0)) == 3]
                    if not candidates:
                        raise ValueError("random 3-star equipment pool is empty")
                    rewards[random.choice(candidates)] = content_amount
                else:
                    raise ValueError("shop package drop is missing")
        elif content_id > 0 and content_amount > 0 and not (content_id == 137000001 and monthly_pass):
            rewards[content_id] = content_amount
        for field in ("giftDiamond", "extraPrize"):
            for item_id, amount in _content_counts(product.get(field, [])).items():
                rewards[item_id] = rewards.get(item_id, 0) + amount * count

        if monthly_pass:
            progress_state = working.setdefault("progress", {})
            pass_state = progress_state.setdefault("monthly_pass", {})
            if not isinstance(pass_state, dict):
                pass_state = progress_state["monthly_pass"] = {}
            old_expire = int(pass_state.get("expire_at", 0))
            pass_state["expire_at"] = max(now_ts, old_expire) + 30 * 86400 * count
            pass_state["created_at"] = int(pass_state.get("created_at", 0)) or now_ts
            pass_state["updated_at"] = now_ts
            pass_state["region"] = int(monthly_pass.get("region", product.get("region", 0)))
            pass_state["contents"] = list(monthly_pass.get("contents", []))
            pass_state["product_id"] = product_id
            for item_id, amount in _content_counts(monthly_pass.get("bonus", [])).items():
                rewards[item_id] = rewards.get(item_id, 0) + amount * count

        battle_pass_stages = [row for row in storage.load_master_rows("BattlePassSeasonStageMaster")
                              if int(row.get("shopProductMasterId", 0)) == product_id]
        if battle_pass_stages:
            state = working.setdefault("progress", {}).setdefault("battle_pass", {})
            owned_stages = {int(value) for value in state.get("purchased_stage_ids", [])}
            for stage in battle_pass_stages:
                owned_stages.add(int(stage["id"]))
            state["purchased_stage_ids"] = sorted(owned_stages)

        if rewards:
            battle_characters = ({int(row["id"]): row for row in
                                  storage.load_master_rows("BattleCharacterMaster")}
                                 if any(int(reward_id) // 1_000_000 == 101 for reward_id in rewards)
                                 else {})
            owned_characters = {int(row.get("id", 0)) for row in working.get("characters", [])}
            item_rewards = {}
            characters = working.setdefault("characters", [])
            for reward_id, amount in rewards.items():
                character = battle_characters.get(int(reward_id))
                if character:
                    if int(amount) > 0 and int(reward_id) not in owned_characters:
                        characters.append({
                            "id": int(reward_id), "name": str(character.get("name", "")),
                            "level": int(character.get("initialLv", 1)),
                            "rank": int(character.get("initialRank", 1)),
                            "grade": int(character.get("initialGrade", 1)), "affinity": 0,
                            "unlocked": True, "suits": [0] * 7, "suit_buff_ids": [],
                            "activated_sub_rank_ids": [], "activated_character_panel_master_ids": [],
                        })
                        owned_characters.add(int(reward_id))
                else:
                    item_rewards[reward_id] = amount
            if item_rewards:
                storage.apply_offline_rewards(working, item_rewards)
        new_progress = working.setdefault("progress", {})
        new_progress.setdefault("shop_purchases", {})[str(product_id)] = purchased_count + count
        bill_id = f"BILL-{uid or '10001'}-{product_id}-{now_ts}-{purchased_count + count}"
        shop_bills = new_progress.setdefault("shop_bills", {})
        if not isinstance(shop_bills, dict):
            shop_bills = new_progress["shop_bills"] = {}
        shop_bills[bill_id] = {
            "product_id": product_id,
            "count": count,
            "costs": {str(k): int(v) for k, v in costs.items()},
            "rewards": {str(k): int(v) for k, v in rewards.items()},
            "status": "issued",
        }
        if len(shop_bills) > 50:
            for stale_key in list(shop_bills.keys())[:-50]:
                del shop_bills[stale_key]
    except (KeyError, OSError, TypeError, ValueError) as error:
        storage.log(f"[!] Rejected Shop/PurchaseV1 product={product_id} count={count}: {error}")
        return encode_string(1, common_pb) + encode_string(3, system_info) + encode_string(4, "")

    save.clear()
    save.update(working)
    storage.update_save_data({"progress": save.get("progress", {}),
                              "characters": save.get("characters", []),
                              **storage.offline_reward_updates(save)})
    updated_common = refresh_common(common_pb, save, uid, now_ts) if refresh_common else common_pb
    purchased_count += count
    product_info = (
        encode_int(1, product_id) + encode_int(2, purchased_count) +
        encode_int(5, int(bool(product.get("rebateContent", 0)))) +
        encode_int(6, int(product.get("shopMasterId", 0))) +
        encode_int(7, limit)
    )
    return (encode_string(1, updated_common) + encode_string(2, product_info) +
            encode_string(3, system_info) + encode_string(4, bill_id))


def _wallet_claim_bill(request, save, common_pb, system_info, uid="", now_ts=0, refresh_common=None):
    bill_id = next(
        (value.decode("utf-8", errors="ignore") for field, wire, value in protobuf_fields(request)
         if field == 1 and wire == 2),
        "",
    )
    progress = save.setdefault("progress", {})
    shop_bills = progress.get("shop_bills")
    bill = shop_bills.get(bill_id) if isinstance(shop_bills, dict) and bill_id else None
    rewards = {}
    if isinstance(bill, dict):
        if bill.get("status") != "cancelled":
            rewards = {int(k): int(v) for k, v in bill.get("rewards", {}).items() if int(v) > 0}
        if bill.get("status") == "issued":
            bill["status"] = "claimed"
            storage.update_save_data({"progress": progress})
    updated_common = refresh_common(common_pb, save, uid, now_ts) if refresh_common else common_pb
    return (encode_string(1, updated_common) + encode_string(2, system_info) +
            encode_int64_map(3, rewards))


def _wallet_cancel_bill(request, save, common_pb, system_info, uid="", now_ts=0, refresh_common=None):
    str_values = [
        value.decode("utf-8", errors="ignore") for _, wire, value in protobuf_fields(request)
        if wire == 2
    ]
    progress = save.setdefault("progress", {})
    shop_bills = progress.get("shop_bills")
    bill_id = next(
        (cand for cand in str_values if isinstance(shop_bills, dict) and cand in shop_bills),
        "",
    )
    bill = shop_bills.get(bill_id) if bill_id else None
    if isinstance(bill, dict) and bill.get("status") == "issued":
        refund_costs = {int(k): int(v) for k, v in bill.get("costs", {}).items() if int(v) > 0}
        if refund_costs:
            storage.apply_offline_rewards(save, refund_costs)
        pid_key = str(bill.get("product_id", ""))
        purchases = progress.setdefault("shop_purchases", {})
        if pid_key in purchases:
            new_count = max(0, int(purchases[pid_key]) - int(bill.get("count", 1)))
            if new_count:
                purchases[pid_key] = new_count
            else:
                del purchases[pid_key]
        bill["status"] = "cancelled"
        storage.update_save_data({"progress": progress, **storage.offline_reward_updates(save)})
    return b""
