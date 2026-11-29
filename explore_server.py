"""Explore RPC state and protobuf responses, kept separate from the server transport."""

import copy


def explore_state(save, api):
    load_master_rows = api["load_master_rows"]
    state = copy.deepcopy(save.get("explore", {}))
    location_labels = {row.get("label") for row in load_master_rows("LocationMaster")}
    state.setdefault("energy", 100)
    state.setdefault("unlocked_scenes", [label for label in ("advBuilding[7]", "advBuilding[10]") if label in location_labels])
    state.setdefault("homepage_character_id", 101000003)
    state.setdefault("current_battle_characters", [])
    if "events" not in state:
        event = next((row for row in load_master_rows("ExploreEventMaster") if row.get("id") == 100101), None)
        if event:
            adv_ids = [row["id"] for row in load_master_rows("ExploreAdvMaster") if row.get("eventId") == event["id"]]
            state["events"] = [{"id": event["id"], "status": 1, "unlocked_adv_ids": adv_ids,
                                "history": [], "can_start": True, "finished_count": 0, "liked": False}]
        else:
            state["events"] = []
    if "free_explores" not in state:
        free = next((row for row in load_master_rows("ExploreFreeExploreMaster") if row.get("id") == 20003), None)
        state["free_explores"] = ([{"id": free["id"], "status": 1, "object_id": free.get("exploreObjectMasterId", 0),
                                    "point_id": free.get("explorePointMasterId", 0), "finished_count": 0}]
                                   if free else [])
    if not save.get("explore"):
        free_point_ids = {int(row.get("point_id", 0)) for row in state["free_explores"]}
        for point in load_master_rows("ExplorePointMaster"):
            if int(point.get("id", 0)) in free_point_ids and point.get("mapId") in location_labels:
                state["unlocked_scenes"].append(point["mapId"])
        state["unlocked_scenes"] = list(dict.fromkeys(state["unlocked_scenes"]))
    state.setdefault("flags", [])
    state.setdefault("bond_teabreak_characters", [])
    return state


def encode_explore_profile(save, uid, now_ts, api):
    load_master_rows = api["load_master_rows"]
    encode_string = api["encode_string"]
    encode_int = api["encode_int"]
    state = explore_state(save, api)
    current_characters = state["current_battle_characters"]
    if not current_characters:
        owned = [api["client_character_id"](row.get("id", 1001)) for row in save.get("characters", [])]
        points = load_master_rows("ExplorePointMaster")
        for character_id in owned:
            point = next((row for row in points if character_id in row.get("battleCharacterMasterIds", [])
                          and row.get("mapId") in state["unlocked_scenes"]), None)
            if point:
                current_characters.append({"character_id": character_id, "point_id": point["id"]})
                break
    profile = encode_string(2, str(uid)) + encode_int(11, int(state["energy"]))
    for character in current_characters:
        profile += encode_string(12, encode_int(1, int(character["character_id"])) + encode_int(2, int(character["point_id"])))
    for flag in state["flags"]:
        profile += encode_string(13, str(flag))
    for event in state["events"]:
        event_flags = state.get("event_flags", {}).get(str(event["id"]), [])
        event_pb = (encode_string(1, str(uid)) + encode_int(2, int(event["id"])) +
                    b"".join(encode_int(3, int(value)) for value in event.get("unlocked_adv_ids", [])) +
                    b"".join(encode_int(4, int(value)) for value in event.get("history", [])) +
                    encode_int(5, int(event.get("status", 1))) +
                    b"".join(encode_string(6, str(flag)) for flag in event_flags) +
                    encode_int(11, int(event.get("unlocked_at", now_ts))) +
                    encode_int(12, int(event.get("started_at", 0))) +
                    encode_int(18, int(event.get("finished_count", 0))) +
                    encode_int(19, int(bool(event.get("liked", False)))) +
                    encode_int(22, int(bool(event.get("can_start", False)))))
        profile += encode_string(21, event_pb)
    for free in state["free_explores"]:
        free_pb = (encode_string(1, str(uid)) + encode_int(2, int(free["id"])) +
                   encode_int(3, int(free.get("status", 1))) + encode_int(4, int(free.get("object_id", 0))) +
                   encode_int(5, int(free.get("point_id", 0))) + encode_int(16, int(free.get("finished_count", 0))))
        profile += encode_string(22, free_pb)
    profile += (encode_int(31, int(state["homepage_character_id"])) + encode_int(33, now_ts) + encode_int(34, now_ts) +
                b"".join(encode_string(37, scene) for scene in state["unlocked_scenes"]) +
                b"".join(encode_int(38, int(cid)) for cid in state["bond_teabreak_characters"]) +
                encode_int(91, 1688140800) + encode_int(92, now_ts))
    return profile


def request_ints(request_bytes, api):
    return {field: value for field, wire, value in api["protobuf_fields"](request_bytes) if wire == 0}


def reward_map(entries):
    result = {}
    for entry in entries or []:
        try:
            item_id, count = entry.split(":", 1)
            result[int(item_id)] = int(count)
        except (AttributeError, ValueError):
            continue
    return result


def apply_event_bond_rewards(save, event_master, *reward_sets):
    character_id = int(event_master.get("battleCharacterMasterId", 0))
    bonds = {}
    if character_id <= 0:
        return bonds
    for rewards in reward_sets:
        bonds[121000002] = bonds.get(121000002, 0) + rewards.pop(121000002, 0)
    points = bonds.get(121000002, 0)
    if points:
        record = save.setdefault("bonds", {}).setdefault(str(character_id), {
            "bonds": 0, "talk_level": 1,
        })
        record["bonds"] = int(record.get("bonds", 0)) + points
    return bonds


def _complete_explore_adv(save, state, event_state, event_master, adv_master, event_id, adv_id, api):
    load_master_rows = api["load_master_rows"]
    if adv_id not in event_state["history"]:
        event_state["history"].append(adv_id)
        bond_rewards = reward_map(adv_master.get("bondRewards", []))
        apply_event_bond_rewards(save, event_master or {}, bond_rewards)
    unlocked = event_state.setdefault("unlocked_adv_ids", [])
    next_section = int(adv_master.get("sectionStart", 0)) + 1
    for row in load_master_rows("ExploreAdvMaster"):
        if row.get("eventId") == event_id and int(row.get("sectionStart", 0)) == next_section:
            next_id = int(row["id"])
            if next_id not in unlocked:
                unlocked.append(next_id)
    event_state["status"] = 2
    api["update_save_data"]({"explore": state, **({"bonds": save["bonds"]} if save.get("bonds") else {})})


def handle_explore_rpc(method, request_bytes, save, uid, common_pb, system_info, now_ts, api):
    load_master_rows = api["load_master_rows"]
    encode_string = api["encode_string"]
    encode_int = api["encode_int"]
    encode_int64_map = api["encode_int64_map"]
    apply_rewards = api["apply_offline_rewards"]
    protobuf_fields = api["protobuf_fields"]
    update_save_data = api["update_save_data"]
    rpc_name = method.rsplit("/", 1)[-1]
    if rpc_name.startswith("Explore") and rpc_name != "Explore":
        rpc_name = rpc_name[len("Explore"):]
    state = explore_state(save, api)
    request = request_ints(request_bytes, api)
    event_id = int(request.get(1, 0))
    adv_id = int(request.get(2, 0))
    profile = lambda: encode_explore_profile(save, uid, now_ts, api)
    event_state = next((row for row in state["events"] if int(row["id"]) == event_id), None)
    event_master = next((row for row in load_master_rows("ExploreEventMaster") if row.get("id") == event_id), None) if event_id else None
    adv_master = next((row for row in load_master_rows("ExploreAdvMaster") if row.get("id") == adv_id), None) if adv_id else None
    refresh_common = api.get("_refresh_common_pb")
    response_common = lambda: (refresh_common(common_pb, save, uid, now_ts)
                               if callable(refresh_common) else common_pb)

    if rpc_name.endswith("GetProfileV1"):
        return encode_string(1, response_common()) + encode_string(2, profile()) + encode_string(3, system_info)
    if rpc_name.endswith("HomepageScenesV1"):
        points = load_master_rows("ExploreHomepagePointMaster")
        response = bytearray()
        for show in load_master_rows("ExploreHomepageShowMaster"):
            detail = encode_int(1, int(show["id"])) + encode_int(2, int(show.get("characterType", 0)))
            for point in points:
                if point.get("homepageShowMasterId") == show["id"]:
                    location = encode_int(1, int(point.get("characterMasterId", 0))) + encode_int(2, int(point.get("pointMasterId", 0)))
                    detail += encode_string(3, location)
            response.extend(encode_string(1, detail))
        response.extend(encode_string(2, system_info))
        return bytes(response)
    if rpc_name.endswith("HomepageDailyV1"):
        response = b"".join(encode_string(1, encode_int(1, int(row["id"])))
                             for row in state["free_explores"] if int(row.get("status", 1)) == 1)
        response += b"".join(encode_string(2, scene) for scene in state["unlocked_scenes"])
        return response + encode_string(3, system_info)
    if rpc_name.endswith("StartEventV1"):
        if not event_state and event_master:
            linked = [row["id"] for row in load_master_rows("ExploreAdvMaster") if row.get("eventId") == event_id]
            event_state = {"id": event_id, "status": 1, "unlocked_adv_ids": linked, "history": [],
                           "can_start": True, "finished_count": 0, "liked": False}
            state["events"].append(event_state)
        if event_state and event_master and event_state.get("can_start"):
            event_state["status"] = 2
            event_state["started_at"] = now_ts
            event_maps = [event_master.get("initialMap"), *event_master.get("availableMap", [])]
            valid_maps = {row.get("label") for row in load_master_rows("LocationMaster")}
            state["unlocked_scenes"] = list(dict.fromkeys(
                [*state["unlocked_scenes"], *(label for label in event_maps if label in valid_maps)]
            ))
        update_save_data({"explore": state})
        return encode_string(1, response_common()) + encode_string(2, profile()) + encode_string(3, system_info)
    if rpc_name.endswith("FinishAdvV1"):
        if (event_state and int(event_state.get("status", 0)) == 2 and adv_master and
                adv_id in event_state.get("unlocked_adv_ids", []) and adv_master.get("eventId") == event_id):
            _complete_explore_adv(save, state, event_state, event_master, adv_master, event_id, adv_id, api)
        return encode_string(1, response_common()) + encode_string(2, profile()) + encode_string(3, system_info)
    if rpc_name.endswith("FinishEventV1"):
        rewards = {}
        first = {}
        if event_state and event_master and int(event_state.get("status", 0)) == 2:
            rewards = reward_map(event_master.get("rewards", []))
            first = (reward_map(event_master.get("firstTimeRewards", []))
                     if not event_state.get("finished_count", 0) else {})
            if not event_state.get("history"):
                advs = [row for row in load_master_rows("ExploreAdvMaster")
                        if int(row.get("eventId", 0)) == event_id and
                        int(row.get("id", 0)) in event_state.get("unlocked_adv_ids", [])]
                if len(advs) == 1:
                    event_state["history"].append(int(advs[0]["id"]))
            event_state["status"] = 3
            event_state["finished_count"] = int(event_state.get("finished_count", 0)) + 1
            event_state["can_start"] = False
            apply_event_bond_rewards(save, event_master, first, rewards)
            apply_rewards(save, first, rewards)
            updates = {"explore": state, **api["offline_reward_updates"](save)}
            if save.get("bonds"):
                updates["bonds"] = save["bonds"]
            update_save_data(updates)
        return (encode_string(1, response_common()) + encode_string(2, profile()) + encode_string(3, system_info) +
                encode_int64_map(4, first) + encode_int64_map(5, rewards))
    if rpc_name.endswith("FinishFreeExploreV1"):
        free_id = event_id
        free_master = next((row for row in load_master_rows("ExploreFreeExploreMaster") if row.get("id") == free_id), None)
        free_state = next((row for row in state["free_explores"] if int(row["id"]) == free_id), None)
        rewards = reward_map(free_master.get("rewards", [])) if free_master and free_state else {}
        first = reward_map(free_master.get("firstTimeRewards", [])) if free_master and free_state and not free_state.get("finished_count", 0) else {}
        if free_state and free_master:
            free_state["finished_count"] = int(free_state.get("finished_count", 0)) + 1
            limit = int(free_master.get("limitCount", 0))
            free_state["status"] = 3 if limit and free_state["finished_count"] >= limit else 1
            apply_rewards(save, first, rewards)
            update_save_data({"explore": state, **api["offline_reward_updates"](save)})
        return (encode_string(1, response_common()) + encode_string(2, profile()) + encode_string(3, system_info) +
                encode_int64_map(4, first) + encode_int64_map(5, rewards))
    if rpc_name.endswith("SetFlagsV1"):
        values = [value.decode("utf-8", errors="replace") for field, wire, value in protobuf_fields(request_bytes) if field == 2 and wire == 2]
        state["event_flags"] = {**state.get("event_flags", {}), str(event_id): values}
        update_save_data({"explore": state})
        return encode_string(1, profile()) + encode_string(2, system_info)
    if rpc_name.endswith("UpdateGlobalFlagsV1"):
        flags = set(state["flags"])
        for field, wire, value in protobuf_fields(request_bytes):
            if wire == 2 and field == 1:
                flags.add(value.decode("utf-8", errors="replace"))
            elif wire == 2 and field == 2:
                flags.discard(value.decode("utf-8", errors="replace"))
        state["flags"] = sorted(flags)
        update_save_data({"explore": state})
        return encode_string(1, profile()) + encode_string(2, system_info)
    if rpc_name.endswith("ToggleLikeV1"):
        if event_state:
            event_state["liked"] = bool(request.get(2, 0))
            update_save_data({"explore": state})
        return encode_string(1, profile()) + encode_string(2, system_info)
    if rpc_name.endswith("WatchSpecialTeabreakStoryV1"):
        if event_id and event_id not in state["bond_teabreak_characters"]:
            state["bond_teabreak_characters"].append(event_id)
            update_save_data({"explore": state})
        return encode_string(1, profile()) + encode_string(2, system_info)
    if rpc_name.endswith("StartAdvBattleV1"):
        if event_state and adv_master and adv_master.get("eventId") == event_id:
            event_state["current_battle_stage_id"] = int(adv_master.get("advBattleId", 0))
            update_save_data({"explore": state})
        battle_start = encode_string(1, "") + encode_int(2, int(now_ts) + max(adv_id, 0))
        return (encode_string(1, common_pb) + encode_string(2, profile()) + encode_string(3, system_info) + encode_string(5, battle_start))
    if rpc_name.endswith("FinishAdvBattleV1"):
        params = next((value for field, wire, value in protobuf_fields(request_bytes) if field == 4 and wire == 2), b"")
        won = bool(request_ints(params, api).get(17, 0))
        if event_state and adv_master and adv_master.get("eventId") == event_id and won:
            _complete_explore_adv(save, state, event_state, event_master, adv_master, event_id, adv_id, api)
        end_result = encode_int(1, 1) + encode_string(2, "") + encode_int(9, int(won))
        return encode_string(1, response_common()) + encode_string(2, profile()) + encode_string(3, system_info) + encode_string(6, end_result)
    if rpc_name.endswith("GiftV1"):
        character_id = int(request.get(1, 0))
        item_id = int(request.get(2, 0))
        owned = any(int(row.get("id", 0)) == character_id and int(row.get("unlocked", True))
                    for row in save.get("characters", []))
        item = next((row for row in load_master_rows("ItemMaster") if int(row.get("id", 0)) == item_id), None)
        consume_contents = api.get("_consume_contents")
        if owned and item and int(item.get("contentType", 0)) == 123 and callable(consume_contents) and consume_contents(save, {item_id: 1}):
            bond = save.setdefault("bonds", {}).setdefault(str(character_id), {
                "bonds": 0, "talk_level": 1, "created_at": now_ts,
            })
            bond["bonds"] = int(bond.get("bonds", 0)) + int(item.get("exp", 0))
            bond["updated_at"] = now_ts
            update_save_data({"inventory": save.get("inventory", {}), "bonds": save["bonds"]})
        return encode_string(1, response_common()) + encode_string(2, system_info)
    return encode_string(1, common_pb) + encode_string(2, profile()) + encode_string(3, system_info)
