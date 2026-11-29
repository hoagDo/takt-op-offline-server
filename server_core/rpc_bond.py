from . import storage
from .protocol import encode_int, encode_int64_map, encode_string, protobuf_fields, repeated_ints
from .rpc_shared import _content_counts, _consume_contents


def _bond_record(save, character_id):
    return save.get("bonds", {}).get(str(int(character_id)), {})


def _private_talk_use_keyword(request, save, uid, common_pb, system_info, now_ts, refresh_common):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    character_id = int(fields.get(2, 0))
    item_id, item_count = int(fields.get(3, 0)), int(fields.get(4, 0))
    talk_point = int(fields.get(5, 0))
    keyword_ids = repeated_ints(request, 1)
    try:
        if not any(int(row.get("id", 0)) == character_id and int(row.get("unlocked", True))
                   for row in save.get("characters", [])):
            raise ValueError("Musicart is not owned")
        if not any(int(row.get("id", 0)) == character_id
                   for row in storage.load_master_rows("BattleCharacterMaster")):
            raise ValueError("unknown BattleCharacterMasterId")
        if talk_point < 0 or len(keyword_ids) != len(set(keyword_ids)):
            raise ValueError("invalid private-talk result")
        talk_rows = [row for row in storage.load_master_rows("PrivateTalkMaster")
                     if int(row.get("battleCharacterMasterId", 0)) == character_id and
                     int(row.get("keywordId", 0)) in keyword_ids]
        if len(talk_rows) != len(keyword_ids):
            raise ValueError("unknown private-talk keyword")
        max_talk_point = sum(max((int(value) for value in row.get("talkPoints", [])), default=0)
                             for row in talk_rows)
        if talk_point > max_talk_point or (talk_point and not keyword_ids):
            raise ValueError("private-talk points exceed the selected keywords")
        result = next((row for row in storage.load_master_rows("PrivateTalkResultMaster")
                       if int(row.get("talkPoint", -1)) == talk_point), None)
        if result is None:
            raise ValueError("unknown PrivateTalkResultMaster talk point")

        bond_gain = talk_point * int(result.get("bondValue", 0)) // 10000
        item = None
        if item_id:
            if item_count <= 0:
                raise ValueError("consumable count must be positive")
            item = next(row for row in storage.load_master_rows("ItemMaster")
                        if int(row["id"]) == item_id)
            bond_gain += int(item.get("exp", 0)) * item_count
        elif item_count:
            raise ValueError("consumable count has no item id")
        bond = _bond_record(save, character_id)
        new_bonds = int(bond.get("bonds", 0)) + bond_gain
        next_talk_level = int(bond.get("talk_level", 1))
        if bool(fields.get(6, 0)):
            next_talk_level += 1
            level_master = next((row for row in storage.load_master_rows("PrivateTalkLevelMaster")
                                 if int(row.get("keywordLevel", 0)) == next_talk_level), None)
            if level_master is None or _bond_level(new_bonds) < int(level_master.get("bondLevel", 99)):
                raise ValueError("bond level is too low for private-talk level up")
            level_up = next((row for row in storage.load_master_rows("PrivateTalkLevelUpMaster")
                             if int(row.get("battleCharacterMasterId", 0)) == character_id and
                             int(row.get("talkLevel", 0)) == next_talk_level), None)
            character_talk = next((row for row in storage.load_master_rows("PrivateTalkCharacterMaster")
                                   if int(row.get("battleCharacterMasterId", 0)) == character_id), None)
            if level_up is None or character_talk is None:
                raise ValueError("private-talk level-up is not configured for this Musicart")
        if item_id:
            if not _consume_contents(save, {item_id: item_count}):
                raise ValueError("insufficient refreshment")

        bonds = save.setdefault("bonds", {})
        bond = bonds.setdefault(str(character_id), {"bonds": 0, "talk_level": 1,
                                                    "created_at": now_ts})
        bond["bonds"] = int(bond.get("bonds", 0)) + bond_gain
        bond["updated_at"] = now_ts
        bond["talk_level"] = next_talk_level
        storage.update_save_data({"inventory": save.get("inventory", {}), "bonds": bonds})
    except (KeyError, OSError, StopIteration, TypeError, ValueError) as error:
        storage.log(f"[!] Rejected PrivateTalk/UseKeywordV1: {error}")
        return encode_string(1, common_pb) + encode_string(2, system_info)

    updated_common = refresh_common(common_pb, save, uid, now_ts)
    return encode_string(1, updated_common) + encode_string(2, system_info)


def _receive_bond_level_reward(request, save, uid, common_pb, system_info, now_ts, refresh_common):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    character_id, bond_level = int(fields.get(1, 0)), int(fields.get(2, 0))
    try:
        if not any(int(row.get("id", 0)) == character_id and int(row.get("unlocked", True))
                   for row in save.get("characters", [])):
            raise ValueError("Musicart is not owned")
        master = next(row for row in storage.load_master_rows("BondLevelRewardMaster")
                      if int(row.get("battleCharacterMasterId", 0)) == character_id and
                      int(row.get("bondLevel", 0)) == bond_level)
        bond = save.setdefault("bonds", {}).setdefault(str(character_id), {
            "bonds": 0, "talk_level": 1, "created_at": now_ts,
        })
        if bond_level < 1 or bond_level > _bond_level(int(bond.get("bonds", 0))):
            raise ValueError("bond level has not been reached")
        claimed = bond.setdefault("manual_received_levels", [])
        if not isinstance(claimed, list):
            raise ValueError("invalid bond reward claim state")
        if bond_level in [int(value) for value in claimed]:
            rewards = {}
        else:
            rewards = _content_counts(master.get("manualReceiveRewards", []))
            storage.apply_offline_rewards(save, rewards)
            claimed.append(bond_level)
            bond["updated_at"] = now_ts
            updates = {"bonds": save["bonds"], **storage.offline_reward_updates(save)}
            storage.update_save_data(updates)
    except (KeyError, OSError, StopIteration, TypeError, ValueError) as error:
        storage.log(f"[!] Rejected Bond/ReceiveBondLevelRewardV1: {error}")
        return encode_string(1, common_pb) + encode_int64_map(2, {}) + encode_string(3, system_info)
    updated_common = refresh_common(common_pb, save, uid, now_ts)
    return (encode_string(1, updated_common) + encode_int64_map(2, rewards) +
            encode_string(3, system_info))


def _give_gift(request, save, uid, common_pb, system_info, now_ts, refresh_common):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    character_id = int(fields.get(1, 0))
    gift_id, count = int(fields.get(2, 0)), int(fields.get(3, 1))
    try:
        if not any(int(row.get("id", 0)) == character_id and int(row.get("unlocked", True))
                   for row in save.get("characters", [])):
            raise ValueError("Musicart is not owned")
        gift = storage.get_master_row("CharacterGiftMaster", character_id)
        item = storage.get_master_row("ItemMaster", gift_id)
        if not gift or not item or int(item.get("contentType", 0)) != 123 or count <= 0:
            raise ValueError("unknown gift item or character")
        if not _consume_contents(save, {gift_id: count}):
            raise ValueError("gift item is not owned")
        bond = save.setdefault("bonds", {}).setdefault(str(character_id), {
            "bonds": 0, "talk_level": 1, "created_at": now_ts,
        })
        bond["bonds"] = int(bond.get("bonds", 0)) + int(item.get("exp", 0)) * count
        bond["updated_at"] = now_ts
        reaction = next((row for row in storage.load_master_rows("CharacterReactionMaster")
                         if int(row.get("charaID", 0)) == character_id and
                         int(row.get("actionType", 0)) == 3), {})
        reaction_pb = (
            encode_int(1, character_id) + encode_int(2, gift_id) +
            encode_string(3, str(gift.get("afterExpression") or reaction.get("actionFace", ""))) +
            encode_string(4, str(gift.get("afterBody") or reaction.get("actionBody", ""))) +
            encode_string(5, str(reaction.get("voice", "")))
        )
        storage.update_save_data({"inventory": save.get("inventory", {}), "bonds": save["bonds"]})
    except (KeyError, OSError, TypeError, ValueError) as error:
        storage.log(f"[!] Rejected Bond/GiveGiftV1: {error}")
        return encode_string(1, common_pb) + encode_string(2, system_info)
    updated_common = refresh_common(common_pb, save, uid, now_ts)
    return (encode_string(1, updated_common) + encode_string(2, reaction_pb) +
            encode_string(3, system_info))


def _bond_level(points):
    rows = sorted(storage.load_master_rows("BondsLvUpMaster"), key=lambda row: int(row["lv"]))
    return max((int(row["lv"]) for row in rows if int(row["exp"]) <= points), default=1)


def _player_bond_proto(uid, character_id, bond, now_ts):
    return (
        encode_string(1, str(uid)) + encode_int(3, int(character_id)) +
        encode_int(11, int(bond.get("bonds", 0))) +
        b"".join(encode_int(12, int(value)) for value in bond.get("achievement_ids", [])) +
        encode_int(13, int(bond.get("talk_level", 1))) +
        b"".join(encode_int(14, int(value)) for value in bond.get("auto_received_levels", [])) +
        b"".join(encode_int(15, int(value)) for value in bond.get("manual_received_levels", [])) +
        encode_int(91, int(bond.get("created_at", now_ts))) +
        encode_int(92, int(bond.get("updated_at", now_ts)))
    )


def _common_bonds_proto(save, uid, now_ts):
    return b"".join(
        encode_string(8, _player_bond_proto(uid, int(character["id"]),
                                            _bond_record(save, int(character["id"])), now_ts))
        for character in save.get("characters", [])
    )


def _harmony_soundcores(save):
    attributes = save.get("bonds_attributes")
    return attributes if isinstance(attributes, dict) else {}


def _bond_attribute_proto(uid, master_id, state, now_ts):
    return (encode_string(1, str(uid)) + encode_int(2, int(master_id)) +
            encode_int(11, int(state.get("plate_level", 1))) +
            encode_int(91, int(state.get("created_at", now_ts))) +
            encode_int(92, int(state.get("updated_at", now_ts))))


def _bond_get_data(save, uid, system_info, now_ts, character_id=None):
    owned = {int(row["id"]) for row in save.get("characters", [])}
    bond_rows = []
    selected = [character_id] if character_id is not None else sorted(owned)
    for current_id in selected:
        if current_id not in owned:
            continue
        bond_rows.append(_player_bond_proto(uid, current_id, _bond_record(save, current_id), now_ts))
    attributes = _harmony_soundcores(save)
    valid_attributes = {int(row["id"]): int(row["battleCharacterMasterId"])
                        for row in storage.load_master_rows("BondsAttributeMaster")}
    attribute_rows = [
        _bond_attribute_proto(uid, int(master_id), state, now_ts)
        for master_id, state in attributes.items()
        if int(master_id) in valid_attributes and valid_attributes[int(master_id)] in owned
        and (character_id is None or valid_attributes[int(master_id)] == character_id)
    ]
    unlocked_info_ids = [int(value) for value in save.get("unlocked_bonds_info_ids", [])]
    if character_id is not None:
        allowed_info_ids = {int(row["id"]) for row in storage.load_master_rows("BondsInfoMaster")
                            if int(row["battleCharacterMasterId"]) == character_id}
        unlocked_info_ids = [value for value in unlocked_info_ids if value in allowed_info_ids]
    return (
        b"".join(encode_string(1, row) for row in bond_rows) +
        b"".join(encode_string(2, row) for row in attribute_rows) +
        b"".join(encode_int(3, value) for value in unlocked_info_ids) +
        encode_string(4, system_info)
    )


def _bond_get_battle_character_data(save, uid, system_info, now_ts, character_id):
    owned = {int(row["id"]) for row in save.get("characters", [])}
    if character_id not in owned:
        return encode_string(4, system_info)
    response = encode_string(1, _player_bond_proto(uid, character_id,
                                                   _bond_record(save, character_id), now_ts))
    attributes = _harmony_soundcores(save)
    masters = {int(row["id"]): int(row["battleCharacterMasterId"])
               for row in storage.load_master_rows("BondsAttributeMaster")}
    response += b"".join(
        encode_string(2, _bond_attribute_proto(uid, int(master_id), state, now_ts))
        for master_id, state in attributes.items()
        if int(master_id) in masters and masters[int(master_id)] == character_id
    )
    info_ids = {int(row["id"]) for row in storage.load_master_rows("BondsInfoMaster")
                if int(row["battleCharacterMasterId"]) == character_id}
    response += b"".join(encode_int(3, int(value)) for value in save.get("unlocked_bonds_info_ids", [])
                          if int(value) in info_ids)
    return response + encode_string(4, system_info)


def _bond_unlock_attribute(request, save, uid, system_info, now_ts, common_pb, refresh_common=None):
    try:
        master_id = next(value for field, wire, value in protobuf_fields(request)
                         if field == 1 and wire == 0)
        master = next(row for row in storage.load_master_rows("BondsAttributeMaster")
                      if int(row["id"]) == master_id)
        character_id = int(master["battleCharacterMasterId"])
        if character_id not in {int(row["id"]) for row in save.get("characters", [])}:
            raise ValueError("Musicart is not owned")
        attributes = _harmony_soundcores(save)
        state = attributes.get(str(master_id))
        if state is None:
            state = {"plate_level": 1, "created_at": now_ts, "updated_at": now_ts}
            attributes[str(master_id)] = state
            save["bonds_attributes"] = attributes
            rewards = _content_counts(master.get("unlockRewardContents", []))
            storage.apply_offline_rewards(save, rewards)
            storage.update_save_data({"bonds_attributes": attributes, **storage.offline_reward_updates(save)})
        updated = _bond_attribute_proto(uid, master_id, state, now_ts)
    except (KeyError, StopIteration, TypeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected Bond/UnlockBondsAttributeV1: {error}")
        updated = b""
    updated_common = refresh_common(common_pb, save, uid, now_ts) if callable(refresh_common) else common_pb
    return encode_string(1, updated_common) + (encode_string(2, updated) if updated else b"") + encode_string(3, system_info)


def _bond_improve_attribute_plate(request, save, uid, system_info, now_ts, common_pb, refresh_common=None):
    try:
        master_id = next(value for field, wire, value in protobuf_fields(request)
                         if field == 1 and wire == 0)
        master = next(row for row in storage.load_master_rows("BondsAttributeMaster")
                      if int(row["id"]) == master_id)
        attributes = _harmony_soundcores(save)
        state = attributes[str(master_id)]
        current_level = int(state.get("plate_level", 1))
        plate = next(row for row in storage.load_master_rows("BondsAttributePlateMaster")
                     if int(row["plateId"]) == int(master["plateId"])
                     and int(row["plateLv"]) == current_level + 1)
        if not _consume_contents(save, _content_counts(plate.get("resourcesRequired", []))):
            raise ValueError("insufficient plate materials")
        state["plate_level"] = current_level + 1
        state["updated_at"] = now_ts
        storage.update_save_data({"bonds_attributes": attributes, "inventory": save["inventory"]})
        updated = _bond_attribute_proto(uid, master_id, state, now_ts)
    except (KeyError, StopIteration, TypeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected Bond/ImproveBondsAttributePlateV1: {error}")
        updated = b""
    updated_common = refresh_common(common_pb, save, uid, now_ts) if callable(refresh_common) else common_pb
    return encode_string(1, updated_common) + (encode_string(2, updated) if updated else b"") + encode_string(3, system_info)


def _bond_unlock_info(request, save, uid, system_info, now_ts, common_pb, refresh_common=None):
    try:
        info_id = next(int(value) for field, wire, value in protobuf_fields(request)
                       if field == 1 and wire == 0)
        master = next(row for row in storage.load_master_rows("BondsInfoMaster")
                      if int(row["id"]) == info_id)
        character_id = int(master["battleCharacterMasterId"])
        if character_id not in {int(row["id"]) for row in save.get("characters", [])}:
            raise ValueError("Musicart is not owned")
        unlocked = save.setdefault("unlocked_bonds_info_ids", [])
        if info_id not in unlocked:
            unlocked.append(info_id)
            rewards = _content_counts(master.get("rewardContents", []))
            if rewards:
                storage.apply_offline_rewards(save, rewards)
            storage.update_save_data({
                "unlocked_bonds_info_ids": unlocked,
                **storage.offline_reward_updates(save),
            })
    except (KeyError, StopIteration, TypeError, ValueError, OSError) as error:
        storage.log(f"[!] Rejected Bond/UnlockBondsInfoV1: {error}")
    updated_common = refresh_common(common_pb, save, uid, now_ts) if callable(refresh_common) else common_pb
    return encode_string(1, updated_common) + encode_string(2, system_info)


def _memory_quest_proto(row, uid, now_ts):
    return (
        encode_string(1, str(uid)) + encode_int(2, int(row["id"])) +
        encode_int(4, int(bool(row.get("star1", False)))) +
        encode_int(5, int(bool(row.get("star2", False)))) +
        encode_int(6, int(bool(row.get("star3", False)))) +
        encode_int(11, int(row.get("last_challenge_time", 0))) +
        encode_int(12, int(row.get("challenged_count", 0))) +
        encode_int(91, int(row.get("created_at", now_ts))) +
        encode_int(92, int(row.get("updated_at", now_ts)))
    )


def _memory_quest_chapter_proto(row, uid, now_ts):
    return (
        encode_string(1, str(uid)) + encode_int(2, int(row["id"])) +
        encode_int(3, int(row.get("received_star_reward_contents1_time", 0))) +
        encode_int(4, int(row.get("received_star_reward_contents2_time", 0))) +
        encode_int(5, int(row.get("received_star_reward_contents3_time", 0))) +
        encode_int(91, int(row.get("created_at", now_ts))) +
        encode_int(92, int(row.get("updated_at", now_ts)))
    )


def _memory_quest_get_data(save, uid, system_info, now_ts):
    quests = [_memory_quest_proto(row, uid, now_ts) for row in save.get("memory_quests", [])]
    chapters = [_memory_quest_chapter_proto(row, uid, now_ts) for row in save.get("memory_quest_chapters", [])]
    return (b"".join(encode_string(1, row) for row in quests) +
            b"".join(encode_string(2, row) for row in chapters) + encode_string(3, system_info))


def _memory_quest_start_battle(request, save, uid, system_info, now_ts):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    quest_id = int(fields.get(2, 0))
    battle_start = encode_string(1, "") + encode_int(2, int(now_ts) + max(quest_id, 0))
    return encode_string(1, battle_start) + encode_string(2, system_info)


def _update_memory_quest_record(save, quest_id, now_ts, star1=False, star2=False, star3=False):
    records = save.setdefault("memory_quests", [])
    record = next((row for row in records if int(row.get("id", 0)) == quest_id), None)
    is_first = record is None or int(record.get("challenged_count", 0)) == 0
    if record is None:
        record = {
            "id": quest_id,
            "star1": False,
            "star2": False,
            "star3": False,
            "last_challenge_time": 0,
            "challenged_count": 0,
            "created_at": now_ts,
        }
        records.append(record)
    record["star1"] = bool(record.get("star1", False) or star1)
    record["star2"] = bool(record.get("star2", False) or star2)
    record["star3"] = bool(record.get("star3", False) or star3)
    record["last_challenge_time"] = now_ts
    record["challenged_count"] = int(record.get("challenged_count", 0)) + 1
    record["updated_at"] = now_ts
    return record, is_first


def _memory_quest_finish(request, save, uid, common_pb, system_info, now_ts, refresh_common):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    quest_id = int(fields.get(1, 0))
    if quest_id <= 0:
        return encode_string(1, common_pb) + encode_string(6, system_info)
    quest_master = next((row for row in storage.load_master_rows("MemoryQuestMaster")
                         if int(row.get("id", 0)) == quest_id), {})
    record, is_first = _update_memory_quest_record(
        save, quest_id, now_ts,
        star1=bool(fields.get(2, 1)),
        star2=bool(fields.get(3, 1)),
        star3=bool(fields.get(4, 1)),
    )
    rewards = _content_counts(quest_master.get("rewards", []))
    first_rewards = _content_counts(quest_master.get("firstClearRewards", [])) if is_first else {}
    if rewards or first_rewards:
        storage.apply_offline_rewards(save, rewards, first_rewards)
    updates = {"memory_quests": save["memory_quests"], **storage.offline_reward_updates(save)}
    storage.update_save_data(updates)
    updated_common = refresh_common(common_pb, save, uid, now_ts)
    end_result = encode_int(1, 1) + encode_string(2, "") + encode_int(9, int(is_first))
    return (
        encode_string(1, updated_common) +
        encode_string(4, _memory_quest_proto(record, uid, now_ts)) +
        encode_int64_map(5, rewards) +
        encode_string(6, system_info) +
        encode_int(7, int(is_first)) +
        encode_int64_map(8, first_rewards) +
        encode_string(9, end_result)
    )


def _memory_quest_finish_skip(request, save, uid, common_pb, system_info, now_ts, refresh_common):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    quest_id = int(fields.get(1, 0))
    if quest_id <= 0:
        return encode_string(1, common_pb) + encode_string(4, system_info)
    quest_master = next((row for row in storage.load_master_rows("MemoryQuestMaster")
                         if int(row.get("id", 0)) == quest_id), {})
    record, _ = _update_memory_quest_record(save, quest_id, now_ts)
    rewards = _content_counts(quest_master.get("rewards", []))
    if rewards:
        storage.apply_offline_rewards(save, rewards)
    updates = {"memory_quests": save["memory_quests"], **storage.offline_reward_updates(save)}
    storage.update_save_data(updates)
    updated_common = refresh_common(common_pb, save, uid, now_ts)
    return (
        encode_string(1, updated_common) +
        encode_string(2, _memory_quest_proto(record, uid, now_ts)) +
        encode_int64_map(3, rewards) +
        encode_string(4, system_info)
    )


def _memory_quest_receive_chapter_reward_contents(request, save, uid, common_pb, system_info, now_ts, refresh_common):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    chapter_id = int(fields.get(1, 0))
    star_level = int(fields.get(2, 0))
    chapter_master = next((row for row in storage.load_master_rows("MemoryQuestChapterMaster")
                           if int(row.get("id", 0)) == chapter_id), None)
    if chapter_master is None or star_level not in (1, 2, 3):
        return encode_string(1, common_pb) + encode_string(3, system_info)

    chapters = save.setdefault("memory_quest_chapters", [])
    chapter_state = next((row for row in chapters if int(row.get("id", 0)) == chapter_id), None)
    if chapter_state is None:
        chapter_state = {
            "id": chapter_id,
            "received_star_reward_contents1_time": 0,
            "received_star_reward_contents2_time": 0,
            "received_star_reward_contents3_time": 0,
            "created_at": now_ts,
        }
        chapters.append(chapter_state)
    time_key = f"received_star_reward_contents{star_level}_time"
    if not int(chapter_state.get(time_key, 0)):
        rewards = _content_counts(chapter_master.get(f"starRewardContents{star_level}", []))
        if rewards:
            storage.apply_offline_rewards(save, rewards)
        chapter_state[time_key] = now_ts
        chapter_state["updated_at"] = now_ts
        storage.update_save_data({
            "memory_quest_chapters": chapters,
            **storage.offline_reward_updates(save),
        })
    updated_common = refresh_common(common_pb, save, uid, now_ts)
    return (
        encode_string(1, updated_common) +
        encode_string(2, _memory_quest_chapter_proto(chapter_state, uid, now_ts)) +
        encode_string(3, system_info)
    )
