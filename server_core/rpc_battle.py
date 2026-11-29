from . import storage
from .protocol import encode_int, encode_int64_map, encode_string, protobuf_fields
from .rpc_shared import _content_counts


def _record_current_section(request, save):
    fields = {field: value for field, wire_type, value in protobuf_fields(request) if wire_type == 0}
    chapter, section = fields.get(1), fields.get(2)
    if chapter is None or section is None:
        return False
    try:
        exists = any(int(row["chapter"]) == chapter and int(row["section"]) == section
                     for row in storage.load_master_rows("ChapterMaster"))
    except (OSError, KeyError, TypeError, ValueError) as error:
        storage.log(f"[!] Could not validate section {chapter}-{section}: {error}")
        return False
    if not exists:
        storage.log(f"[!] Ignoring unknown section {chapter}-{section}")
        return False
    progress = save.setdefault("progress", {})
    progress["current_chapter"] = chapter
    progress["current_section"] = section
    _record_chapter_flag(request, progress, chapter, section)
    storage.update_save_data({"progress": progress})
    return True


def _unlock_chapter(request, save):
    fields = {field: value for field, wire_type, value in protobuf_fields(request) if wire_type == 0}
    chapter = fields.get(1)
    if chapter is None:
        return False
    try:
        sections = [int(row["section"]) for row in storage.load_master_rows("ChapterMaster")
                    if int(row["chapter"]) == int(chapter)]
    except (OSError, KeyError, TypeError, ValueError) as error:
        storage.log(f"[!] Could not validate chapter {chapter}: {error}")
        return False
    if not sections:
        storage.log(f"[!] Ignoring unknown chapter {chapter}")
        return False
    progress = save.setdefault("progress", {})
    unlocked = progress.setdefault("unlocked_chapters", [])
    if int(chapter) not in unlocked:
        unlocked.append(int(chapter))
    progress["current_chapter"] = int(chapter)
    progress["current_section"] = min(sections)
    storage.update_save_data({"progress": progress})
    return True


def _build_chapter_status_messages(progress, uid):
    chapter_statuses = {
        (int(chapter), int(section)): 2
        for chapter, section in progress.get("cleared_sections", [])
    }
    chapter_statuses.setdefault((int(progress.get("current_chapter", 1)),
                                 int(progress.get("current_section", 1))), 1)
    unlocked_chapters = progress.get("unlocked_chapters", [])
    if unlocked_chapters:
        chapter_rows = storage.load_master_rows("ChapterMaster")
        for unlocked_chapter in unlocked_chapters:
            sections = [int(row["section"]) for row in chapter_rows if int(row["chapter"]) == int(unlocked_chapter)]
            if sections:
                chapter_statuses.setdefault((int(unlocked_chapter), min(sections)), 1)
    chapter_flags = progress.get("chapter_flags", {})
    for section_key in chapter_flags:
        try:
            chapter, section = map(int, section_key.split(":", 1))
            chapter_statuses.setdefault((chapter, section), 1)
        except (AttributeError, TypeError, ValueError):
            continue
    return [
        encode_string(1, str(uid)) + encode_int(2, chapter) +
        encode_int(3, section) + encode_int(4, status) +
        b"".join(encode_string(6, str(flag))
                 for flag in chapter_flags.get(f"{chapter}:{section}", []))
        for (chapter, section), status in sorted(chapter_statuses.items())
    ]


def _record_chapter_flag(request, progress, chapter, section, infer_single=False):
    try:
        section_flags = [str(row["flag"]) for row in storage.load_master_rows("AdvRewardMaster")
                         if row.get("flag") and int(row.get("chapter", -1)) == chapter
                         and int(row.get("section", -1)) == section]
        try:
            flag = next(value.decode("utf-8") for field, wire_type, value in protobuf_fields(request)
                        if field == 3 and wire_type == 2)
        except StopIteration:
            if not infer_single or len(section_flags) != 1:
                return False
            flag = section_flags[0]
        if not flag or flag not in section_flags:
            return False
    except (UnicodeDecodeError, OSError, KeyError, TypeError, ValueError) as error:
        storage.log(f"[!] Could not validate section flag {chapter}-{section}: {error}")
        return False

    flags_by_section = progress.setdefault("chapter_flags", {})
    flags = flags_by_section.setdefault(f"{chapter}:{section}", [])
    if flag in flags:
        return False
    flags.append(flag)
    return True


def _record_finished_section(request, save):
    fields = {field: value for field, wire_type, value in protobuf_fields(request) if wire_type == 0}
    chapter, section = fields.get(1), fields.get(2)
    if chapter is None or section is None:
        return False
    try:
        chapter_master = next(row for row in storage.load_master_rows("ChapterMaster")
                              if int(row["chapter"]) == chapter and int(row["section"]) == section)
    except StopIteration:
        storage.log(f"[!] Ignoring unknown finished section {chapter}-{section}")
        return False
    except (OSError, KeyError, TypeError, ValueError) as error:
        storage.log(f"[!] Could not validate finished section {chapter}-{section}: {error}")
        return False

    progress = save.setdefault("progress", {})
    cleared = progress.setdefault("cleared_sections", [])
    first_clear = [chapter, section] not in cleared
    if first_clear:
        cleared.append([chapter, section])
        rewards = _claim_chapter_first_clear_rewards(progress, chapter_master)
    else:
        rewards = {}
        _mark_chapter_first_clear_rewards_handled(progress, chapter_master)
    progress["current_chapter"] = chapter
    progress["current_section"] = section
    _record_chapter_flag(request, progress, chapter, section, infer_single=True)
    updates = {"progress": progress}
    if rewards:
        storage.apply_offline_rewards(save, rewards)
        updates.update(storage.offline_reward_updates(save))
    storage.update_save_data(updates)
    return first_clear


def _claim_chapter_first_clear_rewards(progress, chapter_master):
    section = [int(chapter_master["chapter"]), int(chapter_master["section"])]
    claimed = progress.setdefault("claimed_first_clear_rewards", [])
    if section in claimed:
        return {}
    try:
        rewards = _content_counts(chapter_master.get("firstClearRewards", []))
    except (AttributeError, TypeError, ValueError) as error:
        storage.log(f"[!] Could not parse first-clear rewards for {section[0]}-{section[1]}: {error}")
        return {}
    claimed.append(section)
    return rewards


def _mark_chapter_first_clear_rewards_handled(progress, chapter_master):
    section = [int(chapter_master["chapter"]), int(chapter_master["section"])]
    claimed = progress.setdefault("claimed_first_clear_rewards", [])
    if section not in claimed:
        claimed.append(section)


def _settle_battle(request, save):
    fields = {field: value for field, wire_type, value in protobuf_fields(request) if wire_type == 0}
    try:
        battle = next(row for row in storage.load_master_rows("AdvBattleMaster")
                      if int(row["id"]) == fields.get(3)
                      and int(row["chapter"]) == fields.get(1)
                      and int(row["section"]) == fields.get(2))
    except (OSError, KeyError, StopIteration, TypeError, ValueError) as error:
        storage.log(f"[!] FinishBattle request did not match masterdata: {error}")
        return False, {}, False
    if fields.get(4) != 1:
        return False, {}, False

    progress = save.setdefault("progress", {})
    try:
        stage_id = int(battle.get("battleId", fields[3]))
        stage = next(row for row in storage.load_master_rows("BattleStageMaster")
                     if int(row["id"]) == stage_id)
        star_conditions = {int(row["id"]) for row in storage.load_master_rows("BattleStarConditionMaster")}
        configured_stars = [int(stage.get(f"star{star}Condition", 0)) for star in (1, 2, 3)]
        if stage.get("checkStarNum") and all(condition in star_conditions for condition in configured_stars):
            # shortcut: FinishBattle lacks turn and KO metrics, so a valid win credits all configured stars.
            achievements = progress.setdefault("battle_achievements", {})
            key = str(stage_id)
            saved = achievements.get(key, [])
            if isinstance(saved, dict):
                stars = sorted(set(int(value) for value in saved.get("stars", [])) | {1, 2, 3})
                saved["stars"] = stars
                saved["star_num"] = max(int(saved.get("star_num", 0)), len(stars))
            else:
                achievements[key] = sorted(
                    set(int(value) for value in saved) | {1, 2, 3}
                    if isinstance(saved, list) else {1, 2, 3}
                )
    except (OSError, KeyError, StopIteration, TypeError, ValueError) as error:
        storage.log(f"[!] Could not record battle stars for {fields.get(3)}: {error}")

    cleared = progress.setdefault("cleared_sections", [])
    section = [int(fields[1]), int(fields[2])]
    first_clear = section not in cleared
    if first_clear:
        cleared.append(section)

    rewards = {}
    try:
        drop_id = int(battle["dropMasterId"])
        drop = next(row for row in storage.load_master_rows("DropMaster") if int(row["id"]) == drop_id)
        rewards = {int(item_id): int(count)
                   for item_id, count in (entry.split(":", 1) for entry in drop.get("fixedDrop", []))}
    except (OSError, KeyError, StopIteration, TypeError, ValueError) as error:
        storage.log(f"[!] FinishBattle reward lookup failed: {error}")

    try:
        chapter_master = next(row for row in storage.load_master_rows("ChapterMaster")
                              if int(row["chapter"]) == section[0] and int(row["section"]) == section[1])
        if first_clear:
            first_clear_rewards = _claim_chapter_first_clear_rewards(progress, chapter_master)
        else:
            _mark_chapter_first_clear_rewards_handled(progress, chapter_master)
            first_clear_rewards = {}
        for item_id, count in first_clear_rewards.items():
            rewards[item_id] = rewards.get(item_id, 0) + count
    except (OSError, KeyError, StopIteration, TypeError, ValueError) as error:
        storage.log(f"[!] FinishBattle chapter reward lookup failed: {error}")

    storage.apply_offline_rewards(save, rewards)
    storage.update_save_data({"progress": progress, **storage.offline_reward_updates(save)})
    return True, rewards, first_clear


def _crusade_character_master_ids(save):
    battle_masters = {int(row["id"]): row for row in storage.load_master_rows("BattleCharacterMaster")}
    return sorted({
        int(battle_masters[int(character["id"])]["characterMasterId"])
        for character in save.get("characters", [])
        if int(character.get("id", 0)) in battle_masters
        and int(character.get("unlocked", True))
    })


def _crusade_character_statuses(save, character_ids=None):
    requested = set(_crusade_character_master_ids(save) if character_ids is None else character_ids)
    battle_masters = {}
    for row in storage.load_master_rows("BattleCharacterMaster"):
        character_id = int(row.get("characterMasterId", 0))
        if character_id in requested:
            battle_masters.setdefault(character_id, row)
    return [
        encode_int(1, character_id) + encode_int(2, 1) + encode_int(3, 1) +
        encode_int(4, int(row.get("initialHp", 1))) +
        encode_int(5, int(row.get("initialAp", 0)))
        for character_id, row in sorted(battle_masters.items())
    ]


def _crusade_team_ids(save, type_id):
    teams = save.get("progress", {}).get("crusade_teams", {})
    owned = set(_crusade_character_master_ids(save))
    if str(type_id) in teams:
        return [int(value) for value in teams[str(type_id)] if int(value) in owned]
    battle_masters = {int(row["id"]): row for row in storage.load_master_rows("BattleCharacterMaster")}
    profile_deck = save.get("player", {}).get("profile_deck", [])
    selected = {
        int(battle_masters[int(character_id)]["characterMasterId"])
        for character_id in profile_deck if int(character_id) in battle_masters
    }
    selected.update(int(row["characterMasterId"]) for row in battle_masters.values()
                    if int(row.get("isLeader", 0)) and int(row["characterMasterId"]) in owned)
    return sorted(selected or owned)


def _crusade_map_info(uid, type_id, env_id, now_ts, node_id=0, save=None, status=1, event_id=0):
    level = next(row for row in storage.load_master_rows("CrusadeLevelMaster")
                 if int(row["crusadeEnvironmentMasterId"]) == env_id)
    map_show_id = int(level["crusadeMapShowMasterIds"][0])
    nodes = [row for row in storage.load_master_rows("CrusadeMapMaster")
             if int(row["crusadeMapShowMasterId"]) == map_show_id]
    map_ids = [int(row["id"]) for row in nodes]
    crusade = save.get("progress", {}).get("crusade", {}) if save is not None else {}
    if save is not None:
        node_id = int(crusade.get("current_node", node_id))
        event_id = int(event_id or crusade.get("current_event", 0))
    character_statuses = (_crusade_character_statuses(save, _crusade_team_ids(save, type_id))
                          if save is not None else [])
    player_crusade = (
        encode_string(1, str(uid)) + encode_int(2, type_id) +
        encode_int(3, int(level["id"])) + encode_int(4, map_show_id) +
        encode_int(5, node_id) +
        (encode_int(6, event_id) if event_id else b"") +
        encode_int(10, now_ts) +
        b"".join(encode_string(11, status) for status in character_statuses) +
        encode_int(16, status) + encode_int(18, 1) + encode_int(19, 3) +
        encode_int(22, 1) + encode_int(23, env_id) +
        encode_int(91, now_ts) + encode_int(92, now_ts) +
        (encode_int(14, node_id) if node_id else b"")
    )
    treasure_ids = [int(value) for value in crusade.get("treasures", [])]
    treasure = (encode_string(1, str(uid)) + encode_int(2, type_id) +
                b"".join(encode_int(3, treasure_id) for treasure_id in treasure_ids))
    unlock = encode_int(1, env_id) + encode_int(2, int(level["id"]))
    map_info = (
        encode_int64_map(1, {map_id: int(map_id == (node_id or min(map_ids))) for map_id in map_ids}) +
        encode_string(3, player_crusade) + encode_string(4, treasure) +
        encode_string(5, unlock)
    )
    return map_info, player_crusade


def _crusade_map_nodes(env_id):
    level = next(row for row in storage.load_master_rows("CrusadeLevelMaster")
                 if int(row["crusadeEnvironmentMasterId"]) == env_id)
    map_show_id = int(level["crusadeMapShowMasterIds"][0])
    return [row for row in storage.load_master_rows("CrusadeMapMaster")
            if int(row["crusadeMapShowMasterId"]) == map_show_id]


def _crusade_can_move(current_node, target_node, nodes):
    node_ids = {int(row["id"]) for row in nodes}
    if target_node not in node_ids:
        return False
    if current_node == 0:
        incoming = {int(next_id) for row in nodes for next_id in row.get("next", [])}
        roots = node_ids - incoming
        return target_node in (roots or {min(node_ids)})
    current = next((row for row in nodes if int(row["id"]) == current_node), None)
    return current is not None and target_node in {int(value) for value in current.get("next", [])}


def _crusade_event_ids(node_id):
    node = next((row for row in storage.load_master_rows("CrusadeMapMaster")
                 if int(row["id"]) == node_id), None)
    if node is None:
        return []
    group_ids = {int(value) for value in node.get("crusadeEventGroupMasterIds", [])}
    return [int(event_id) for group in storage.load_master_rows("CrusadeEventGroupMaster")
            if int(group["id"]) in group_ids for event_id in group.get("crusadeEventMasterIds", [])]


def _crusade_event_id(node_id):
    events = _crusade_event_ids(node_id)
    # shortcut: chooses the first event in multi-event groups; use the game seed rule for randomized nodes.
    return int(events[0]) if events else 0


def _crusade_event_master(event_id):
    return next((row for row in storage.load_master_rows("CrusadeEventMaster")
                 if int(row["id"]) == event_id), None)


def _crusade_event_options(event):
    options = storage.load_master_rows("CrusadeEventOptionMaster")
    by_id = {int(row["id"]): row for row in options}
    option_ids = [int(value) for value in event.get("values", []) if int(value) in by_id]
    if not option_ids:
        prefix = str(int(event["id"]))
        option_ids = [option_id for option_id in by_id if str(option_id).startswith(prefix)]
    return [by_id[option_id] for option_id in sorted(set(option_ids))]


def _crusade_event_option_proto(option):
    return (
        encode_int(1, int(option["id"])) + encode_int(2, int(option.get("choose", 0))) +
        b"".join(encode_int(3, int(value)) for value in option.get("appendTypeValue", [])) +
        encode_int(4, int(option.get("chooseValue", 0))) +
        encode_int(5, int(option.get("appendValue", 0))) +
        b"".join(encode_int(6, int(value)) for value in option.get("successResults", [])) +
        b"".join(encode_int(7, int(value)) for value in option.get("failResults", [])) +
        encode_int(8, int(option.get("successAdv", 0))) +
        encode_int(9, int(option.get("specialSuccessAdv", 0))) +
        encode_int(10, int(option.get("failAdv", 0))) +
        encode_int(11, int(option.get("specialFailAdv", 0))) +
        encode_int(12, int(option.get("crusadePiont", 0)))
    )


def _crusade_battle_proto(battle):
    return (
        encode_int(1, int(battle["id"])) + encode_int(2, int(battle.get("battleStageId", 0))) +
        encode_int(3, int(battle.get("battleStage2", 0))) +
        encode_int(4, int(battle.get("recommendPlayerLevel", 0))) +
        b"".join(encode_string(5, str(value)) for value in battle.get("firstCost", [])) +
        b"".join(encode_string(6, str(value)) for value in battle.get("cost", [])) +
        b"".join(encode_string(7, str(value)) for value in battle.get("firstRewards", [])) +
        b"".join(encode_string(8, str(value)) for value in battle.get("rewards", [])) +
        encode_int(9, int(battle.get("type", 0))) + encode_int(10, int(battle.get("presetId", 0)))
    )


def _crusade_event_proto(event):
    battle_ids = {int(row["id"]): row for row in storage.load_master_rows("CrusadeBattleMaster")}
    battles = [battle_ids[int(value)] for value in event.get("values", []) if int(value) in battle_ids]
    options = _crusade_event_options(event)
    return (
        encode_int(1, int(event["id"])) + encode_int(2, int(event.get("type", 0))) +
        encode_int(3, int(bool(event.get("free", False)))) +
        encode_string(4, str(event.get("eventItemIcon", ""))) +
        encode_int(5, int(event.get("start", 0))) +
        encode_int(6, int(bool(event.get("needChoose", False)))) +
        b"".join(encode_int(7, int(value)) for value in event.get("values", [])) +
        encode_int(8, int(event.get("dropTreasureGroupMasterId", 0))) +
        encode_int(9, int(event.get("nextEvent", 0))) +
        b"".join(encode_string(10, _crusade_event_option_proto(option)) for option in options) +
        b"".join(encode_string(11, _crusade_battle_proto(battle)) for battle in battles)
    )


def _crusade_add_treasure_groups(save, group_ids):
    progress = save.setdefault("progress", {})
    crusade = progress.setdefault("crusade", {})
    treasures = crusade.setdefault("treasures", [])
    valid_ids = {int(row["id"]) for row in storage.load_master_rows("CrusadeTreasureMaster")}
    groups = {int(row["id"]): row for row in storage.load_master_rows("CrusadeTreasureGroupMaster")}
    added = []
    for group_id in group_ids:
        group = groups.get(int(group_id))
        if not group:
            continue
        # shortcut: treasure groups have no supplied RNG seed; choose the first valid relic until a crusade seed is saved.
        treasure_id = next((int(value) for value in group.get("treasureMasterIds", [])
                            if int(value) in valid_ids), None)
        if treasure_id is not None and treasure_id not in treasures:
            treasures.append(treasure_id)
            added.append(treasure_id)
    return added


def _crusade_event_resolution(save, uid, event, option_id, current_node):
    options = _crusade_event_options(event)
    selected = next((row for row in options if int(row["id"]) == option_id), None) if option_id else None
    if option_id and selected is None:
        return None, []
    if selected is None and options:
        # shortcut: FinishEvent omits the selected option; use the first configured option until the request includes it.
        selected = options[0]

    success = True
    results = []
    group_ids = []
    if selected:
        chance = max(0, min(10000, int(selected.get("chooseValue", 10000))))
        try:
            uid_value = int(uid)
        except (TypeError, ValueError):
            uid_value = sum(str(uid).encode("utf-8"))
        # shortcut: FinishEvent provides no RNG seed, so derive a stable roll until the game seed is available.
        roll = (uid_value + int(event["id"]) + int(selected["id"]) + int(current_node)) % 10000
        success = roll < chance
        result_ids = selected.get("successResults" if success else "failResults", [])
        result_masters = {int(row["id"]): row for row in storage.load_master_rows("CrusadeOptionResultMaster")}
        results = [result_masters[int(result_id)] for result_id in result_ids
                   if int(result_id) in result_masters]
        group_ids = [int(group_id) for result in results for group_id in result.get("treasureRandom", [])]
    if success and int(event.get("dropTreasureGroupMasterId", 0)):
        group_ids.append(int(event["dropTreasureGroupMasterId"]))
    added = _crusade_add_treasure_groups(save, group_ids) if group_ids else []

    result_proto = (
        encode_int(1, int(event["id"])) +
        (encode_int(2, int(selected["id"])) if selected else b"") +
        encode_int(3, int(success)) +
        b"".join(encode_string(4,
                               encode_int(1, int(result["id"])) +
                               encode_int(2, int(result.get("effectiveObject", 0))) +
                               encode_int(3, int(result.get("effectType", 0))) +
                               encode_int(4, int(result.get("effectValue", 0))) +
                               b"".join(encode_int(5, int(value))
                                       for value in result.get("treasureRandom", [])) +
                               encode_int(6, int(result.get("extraDrop", 0))))
                 for result in results)
    )
    return result_proto, added
