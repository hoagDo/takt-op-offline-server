"""Gacha list, odds, history, and draw settlement from the restored masters."""

import secrets

# The pinned candidate repeats these banner configs under regional/reissue IDs.
_GACHA_DUPLICATES = {
    28: 17, 37: 15, 38: 16, 39: 24, 40: 15, 41: 16, 42: 21, 43: 22,
    1001: 1, 1002: 2, 1003: 3, 1004: 4, 1005: 5, 1007: 7, 1008: 8,
    1010: 10, 1011: 11, 1012: 12,
    1015: 15, 1016: 16, 1017: 17, 1018: 18, 1019: 19, 1020: 20,
    1021: 21, 1022: 22, 1023: 23, 1024: 24, 1025: 25, 1026: 26,
    1027: 27, 1029: 29, 1030: 30, 1031: 31, 1032: 32, 1036: 36,
    1037: 15, 1038: 16, 1039: 24,
}
# These two Equipment pools are Memory/Score banners; their client labels are patched separately.
_MEMORY_GACHA_IDS = {9}


def _is_playable_gacha(master):
    return int(master.get("kind", 0)) in (1, 2, 3) or int(master.get("id", 0)) in _MEMORY_GACHA_IDS

# Keep the master rows for history, but omit the user-selected cards from the live list.
def _canonical_gacha_id(gacha_id):
    gacha_id = int(gacha_id)
    return _GACHA_DUPLICATES.get(gacha_id, gacha_id)


def _banner_state(save, gacha_id):
    banners = save.get("gacha", {}).get("banners", {})
    histories = save.get("gacha", {}).get("history", [])
    aliases = [duplicate for duplicate, canonical in _GACHA_DUPLICATES.items()
               if canonical == gacha_id]
    candidates = []
    for banner_id in [gacha_id, *aliases]:
        state = banners.get(str(banner_id))
        if state:
            last_pull = max((int(row.get("created_at", 0)) for row in histories
                             if int(row.get("gacha_master_id", 0)) == banner_id), default=0)
            candidates.append((last_pull, int(state.get("pull_count", 0)),
                               banner_id == gacha_id, banner_id, state))
    return max(candidates, default=(0, 0, False, 0, {}))[-1]


def _banner_preference(save, gacha_id):
    preferences = save.get("gacha", {}).get("preferences", {})
    aliases = [duplicate for duplicate, canonical in _GACHA_DUPLICATES.items()
               if canonical == gacha_id]
    return next((int(preferences[str(banner_id)]) for banner_id in [gacha_id, *aliases]
                 if str(banner_id) in preferences), 0)


def _memory_ids(api):
    return {int(row["id"]) for row in api["load_master_rows"]("EquipmentMaster")}


def _memory_gacha_contents(gacha_id, odds, contents, memory_ids, memory_icons=None):
    if gacha_id not in _MEMORY_GACHA_IDS or not memory_ids:
        return contents
    memory_odds = [row for row in odds if int(row.get("gachaMasterId", 0)) == gacha_id]
    if not memory_odds:
        return contents
    sources = sorted((row for row in contents
                      if int(row.get("resourceId", 0)) in memory_ids),
                     key=lambda row: int(row["id"]))
    if not sources:
        return contents
    odd_ids = {int(row["id"]) for row in memory_odds}
    original = [row for row in contents
                if int(row.get("gachaOddMasterId", 0)) in odd_ids and
                int(row.get("resourceId", 0)) in memory_ids]
    templates = {int(odd["id"]): next(
        (row for row in original if int(row["gachaOddMasterId"]) == int(odd["id"])),
        next((row for row in sources if int(row.get("gachaOddMasterId", 0)) == int(odd["id"])),
             sources[0])) for odd in memory_odds}
    reserved_ids = {int(row["id"]) for row in original}
    used_ids = set()
    expanded = [row for row in contents
                if int(row.get("gachaOddMasterId", 0)) not in odd_ids]
    for odd in memory_odds:
        odd_id = int(odd["id"])
        guaranteed = bool(odd.get("isSsrPool"))
        existing = [row for row in original if int(row["gachaOddMasterId"]) == odd_id]
        for memory_id in sorted(memory_ids):
            source = next((row for row in existing
                           if int(row["resourceId"]) == memory_id and
                           int(row["id"]) not in used_ids), None)
            if source is None:
                source = next(row for row in sources
                              if int(row["id"]) not in reserved_ids | used_ids)
            row = dict(source)
            row.update(gachaOddMasterId=odd_id, resourceId=memory_id, weight=10,
                       resetGuarantee=guaranteed, resetCommonGuarantee=guaranteed,
                       displayUp=False)
            if memory_icons:
                row["showIcon"] = memory_icons.get(memory_id, row.get("showIcon", ""))
            if int(source.get("gachaOddMasterId", 0)) != odd_id:
                row["oddDisplay"] = templates[odd_id].get("oddDisplay", 0)
            used_ids.add(int(row["id"]))
            expanded.append(row)
    return expanded


def _normalize_memory_preference(value, odds, contents, memory_ids):
    value = int(value)
    if value in memory_ids:
        return value
    memory_odd_ids = {int(row["id"]) for row in odds
                      if int(row.get("gachaMasterId", 0)) in _MEMORY_GACHA_IDS}
    return next((int(row["resourceId"]) for row in contents
                 if int(row.get("id", 0)) == value and
                 int(row.get("gachaOddMasterId", 0)) in memory_odd_ids and
                 int(row.get("resourceId", 0)) in memory_ids), 0)


def _request_ints(request, api):
    return {field: value for field, wire, value in api["protobuf_fields"](request) if wire == 0}


def _weighted_choice(rows, weight_key, randbelow=None):
    weighted = [(row, max(0, int(row.get(weight_key, 0)))) for row in rows]
    total = sum(weight for _, weight in weighted)
    if total <= 0:
        return None
    randbelow = randbelow or secrets.randbelow
    value = randbelow(total)
    for row, weight in weighted:
        if value < weight:
            return row
        value -= weight
    return None


def _parse_cost(value):
    try:
        item_id, count = value.split(":", 1)
        item_id, count = int(item_id), int(count)
    except (AttributeError, TypeError, ValueError):
        return {}
    return {item_id: count} if item_id > 0 and count > 0 else {}


def _special_count_kind(master):
    # Persistent banners use the common counter; time-limited banners use the special counter.
    return 1 if int(master.get("type", 1)) == 1 else 2


def _open_character_ids(api):
    characters = {int(row["id"]): row for row in api["load_master_rows"]("CharacterMaster")}
    return {int(row["id"]) for row in api["load_master_rows"]("BattleCharacterMaster")
            if int(row.get("isOpen", 0)) == 1 and
            not characters.get(int(row.get("characterMasterId", 0)), {}).get("isSecret", True)}


def _unreleased_featured_character(master, open_character_ids):
    return int(master.get("kind", 0)) == 1 and any(
        int(character_id) not in open_character_ids for character_id in master.get("upIconIds", []))


def _filter_unreleased_characters(contents, open_character_ids, character_content_ids):
    return [row for row in contents
            if int(row.get("resourceId", 0)) not in character_content_ids or
            int(row["resourceId"]) in open_character_ids]


def _choose_content(contents, odd, master, state, preferred_memory_id=0):
    if preferred_memory_id and odd.get("choose"):
        selected = next((row for row in contents
                         if int(row.get("resourceId", 0)) == preferred_memory_id), None)
        if selected:
            return selected
    positive = [row for row in contents if int(row.get("weight", 0)) > 0]
    up = [row for row in positive if row.get("displayUp")]
    regular = [row for row in positive if not row.get("displayUp")]
    if (master.get("upDisplay") and odd.get("canUpWeight") and up and regular and
            int(master.get("upWeightStartCount", 0)) > 0):
        total_up = sum(int(row["weight"]) for row in up)
        total = total_up + sum(int(row["weight"]) for row in regular)
        target = total_up * 10000 // total
        since_up = int(state.get("since_guarantee", 0))
        start = int(master.get("upWeightStartCount", 0))
        if since_up >= start:
            # The source stores the increment and cap in 1/10000 probability units.
            target = min(int(master.get("upWeightUpperLimit", 10000)),
                         target + (since_up - start + 1) * int(master.get("upWeightPercentage", 0)))
        group = up if secrets.randbelow(10000) < target else regular
        return _weighted_choice(group, "weight")
    return _weighted_choice(positive, "weight")


def _draw_one(master, odds, contents_by_odd, state, combo, combo_index, combo_has_sr,
              preferred_memory_id=0):
    odds_by_id = {int(row["id"]): row for row in odds}

    def has_contents(odd):
        return odd and any(int(row.get("weight", 0)) > 0
                           for row in contents_by_odd.get(int(odd["id"]), []))

    forced_id = 0
    ssr_count = int(master.get("ssrGuaranteedCount", 0))
    common_count = int(master.get("commonGuaranteedCount", 0))
    if ssr_count and int(state.get("since_guarantee", 0)) >= ssr_count - 1:
        forced_id = int(master.get("ssrGuaranteedGachaOddMasterId", 0))
    elif common_count and int(state.get("since_common", 0)) >= common_count - 1:
        forced_id = int(master.get("commonGuaranteedGachaOddMasterId", 0))
    if forced_id and has_contents(odds_by_id.get(forced_id)):
        odd = odds_by_id[forced_id]
    else:
        sr_count = int(master.get("srGuaranteedCount", 0))
        sr_due = sr_count and int(state.get("since_sr", 0)) >= sr_count - 1
        sr_due = sr_due or (combo and combo_index == 9 and not combo_has_sr)
        if sr_due:
            odd = _weighted_choice(
                [row for row in odds if has_contents(row)], "srGuaranteedWeight")
        else:
            first = int(state.get("pull_count", 0)) == 0
            if combo:
                weight_key = "firstComboWeight" if first else "comboWeight"
            else:
                weight_key = "firstSingleWeight" if first else "singleWeight"
            candidates = [row for row in odds if has_contents(row)]
            odd = _weighted_choice(candidates, weight_key)
            if odd is None and first:
                odd = _weighted_choice(candidates, "comboWeight" if combo else "singleWeight")
        if odd is None:
            return None

    content = _choose_content(contents_by_odd.get(int(odd["id"]), []), odd, master, state,
                              preferred_memory_id)
    if content is None:
        return None
    resource_id = int(content["resourceId"])
    is_ssr = bool(odd.get("isSsrPool"))
    is_sr_or_better = is_ssr or int(odd.get("srGuaranteedWeight", 0)) > 0
    is_up = bool(content.get("displayUp")) or resource_id in {
        int(value) for value in master.get("upIconIds", [])
    }
    state["pull_count"] = int(state.get("pull_count", 0)) + 1
    state["since_sr"] = 0 if is_sr_or_better else int(state.get("since_sr", 0)) + 1
    state["since_common"] = (0 if content.get("resetCommonGuarantee") or is_ssr
                             else int(state.get("since_common", 0)) + 1)
    state["since_guarantee"] = (
        0 if content.get("resetGuarantee") or is_up or (is_ssr and not master.get("upDisplay"))
        else int(state.get("since_guarantee", 0)) + 1
    )
    state["no_ssr_count"] = state["since_common"]
    return {"id": resource_id, "count": 1, "converted": {}, "is_sr": is_sr_or_better}


def _result_message(result, api):
    encode_int = api["encode_int"]
    encode_int64_map = api["encode_int64_map"]
    converted = {int(key): int(value) for key, value in result.get("converted", {}).items()}
    return (encode_int(1, int(result["id"])) + encode_int(2, int(result.get("count", 1))) +
            encode_int64_map(3, converted))


def _history_message(history, api):
    encode_int = api["encode_int"]
    encode_string = api["encode_string"]
    encode_result = lambda result: _result_message(result, api)
    return (
        encode_string(1, str(history["id"])) + encode_string(2, str(history["player_id"])) +
        encode_int(3, int(history["gacha_master_id"])) +
        encode_int(4, int(bool(history.get("is_single")))) +
        encode_int(5, int(bool(history.get("is_combo")))) +
        encode_int(6, int(bool(history.get("is_daily_limit")))) +
        b"".join(encode_string(8, encode_result(result)) for result in history.get("results", [])) +
        encode_int(91, int(history.get("created_at", 0))) +
        encode_int(92, int(history.get("updated_at", 0)))
    )


def _refresh_common(common_pb, save, uid, now_ts, api):
    refresh = api.get("_refresh_common_pb")
    common = refresh(common_pb, save, uid, now_ts) if callable(refresh) else common_pb
    build_characters = api.get("battle_characters_response")
    if not callable(build_characters):
        return common
    preserved = bytearray()
    for field, wire, value in api["protobuf_fields"](common):
        if field == 3:
            continue
        if wire == 0:
            preserved.extend(api["encode_int"](field, value))
        elif wire == 2:
            preserved.extend(api["encode_string"](field, value))
        else:
            preserved.extend(api["encode_varint"]((field << 3) | wire) + value)
    return bytes(preserved) + build_characters(save.get("characters", []), uid, now_ts)


def _updates(save, state):
    updates = {key: save[key] for key in ("player", "inventory", "characters", "equipments")
               if key in save}
    updates["gacha"] = state
    return updates


def _available_response(save, uid, system_info, now_ts, api):
    load_master_rows = api["load_master_rows"]
    encode_int = api["encode_int"]
    encode_string = api["encode_string"]
    masters = [row for row in load_master_rows("GachaMaster") if _is_playable_gacha(row)]
    open_character_ids = _open_character_ids(api)
    odd_rows = load_master_rows("GachaOddMaster")
    content_rows = load_master_rows("GachaContentMaster")
    memory_rows = load_master_rows("EquipmentMaster")
    memory_ids = {int(row["id"]) for row in memory_rows}
    job_icons = {int(row["id"]): str(row.get("iconAssetName", ""))
                 for row in load_master_rows("JobMaster")}
    memory_icons = {int(row["id"]): job_icons[int(row["equipableJobs"][0])]
                    for row in memory_rows if row.get("equipableJobs") and
                    int(row["equipableJobs"][0]) in job_icons}
    character_content_ids = {int(row["id"]) for row in load_master_rows("ContentMaster")
                             if int(row.get("contentTypeMasterId", 0)) == 101}
    day = str(int(now_ts) // 86400)
    response = bytearray()
    for master in sorted(masters, key=lambda row: (int(row.get("sortId", 0)), int(row["id"]))):
        if _unreleased_featured_character(master, open_character_ids):
            continue
        gacha_id = int(master["id"])
        # Archived row 1033 is absent from the shipped client lookup and crashes GachaAccessor.
        if _canonical_gacha_id(gacha_id) != gacha_id or gacha_id == 1033:
            continue
        banner_state = _banner_state(save, gacha_id)
        banner_odds = [row for row in odd_rows if int(row.get("gachaMasterId", 0)) == gacha_id]
        banner_contents = _memory_gacha_contents(gacha_id, odd_rows, content_rows,
                                                 memory_ids, memory_icons)
        details = b"".join(encode_int(6, int(row["id"])) for row in banner_odds)
        choose_items = []
        choose_odd_ids = {int(row["id"]) for row in banner_odds if row.get("choose")}
        choose_items = _filter_unreleased_characters(
            [row for row in banner_contents if int(row.get("gachaOddMasterId", 0)) in choose_odd_ids],
            open_character_ids, character_content_ids)
        items = b"".join(encode_string(7,
            encode_int(1, int(row["id"])) + encode_int(2, int(row["resourceId"])) +
            encode_string(3, str(row.get("showIcon", "")))) for row in choose_items)
        limit_count = int(master.get("limitCount", 0))
        used = int(banner_state.get("pull_count", 0))
        max_daily = int(master.get("maximumCountPerDay", 0))
        if int(master.get("limitType", 0)) in (1, 5) and limit_count:
            available = max(0, limit_count - used)
        elif 0 < max_daily < 99999:
            daily_used = (int(banner_state.get("daily_count", 0))
                          if banner_state.get("daily_key") == day else 0)
            available = max(0, max_daily - daily_used)
        else:
            available = max_daily or 99999
        gacha = (
            encode_int(1, gacha_id) + encode_int(2, int(now_ts) - 86400) +
            encode_int(3, int(now_ts) + 315360000) + encode_int(4, available) +
            encode_int(5, int(bool(master.get("hasDailyLlimit")))) + details + items +
            encode_int(8, _banner_preference(save, gacha_id)) +
            encode_int(9, int(banner_state.get("no_ssr_count", 0))) +
            encode_int(10, _special_count_kind(master)) + encode_string(11, system_info)
        )
        response.extend(encode_string(1, gacha))
    return bytes(response) + encode_string(2, system_info)


def _weight_response(request, system_info, api):
    fields = _request_ints(request, api)
    gacha_id = _canonical_gacha_id(fields.get(1, 0))
    master = next((row for row in api["load_master_rows"]("GachaMaster")
                   if int(row["id"]) == gacha_id), None)
    open_character_ids = _open_character_ids(api)
    if not master or _unreleased_featured_character(master, open_character_ids):
        return api["encode_string"](2, system_info)
    odds = [row for row in api["load_master_rows"]("GachaOddMaster")
            if int(row.get("gachaMasterId", 0)) == gacha_id]
    contents = api["load_master_rows"]("GachaContentMaster")
    memory_ids = _memory_ids(api) if gacha_id in _MEMORY_GACHA_IDS else set()
    contents = _memory_gacha_contents(gacha_id, odds, contents, memory_ids)
    character_content_ids = {int(row["id"]) for row in api["load_master_rows"]("ContentMaster")
                             if int(row.get("contentTypeMasterId", 0)) == 101}
    encode_int = api["encode_int"]
    encode_string = api["encode_string"]
    response = bytearray()
    for odd in odds:
        row_contents = _filter_unreleased_characters(
            [row for row in contents if int(row.get("gachaOddMasterId", 0)) == int(odd["id"])],
            open_character_ids, character_content_ids)
        content_messages = b"".join(encode_string(2,
            encode_int(1, int(row["id"])) + encode_int(2, int(row.get("weight", 0))))
            for row in row_contents)
        response.extend(encode_string(1,
            encode_int(1, int(odd["id"])) + content_messages +
            encode_int(3, int(odd.get("singleWeight", 0)))))
    return bytes(response) + encode_string(2, system_info)


def _history_response(request, save, system_info, api):
    fields = _request_ints(request, api)
    gacha_id = _canonical_gacha_id(fields.get(1, 0))
    masters = {int(row["id"]): row for row in api["load_master_rows"]("GachaMaster")}
    history = save.get("gacha", {}).get("history", [])
    rows = []
    for row in reversed(history):
        original_id = int(row.get("gacha_master_id", 0))
        if bool(masters.get(original_id, {}).get("skipHistory")):
            continue
        if gacha_id and _canonical_gacha_id(original_id) != gacha_id:
            continue
        normalized = dict(row)
        normalized["gacha_master_id"] = _canonical_gacha_id(original_id)
        rows.append(normalized)
    return (b"".join(api["encode_string"](1, _history_message(row, api)) for row in rows) +
            api["encode_string"](2, system_info))


def _grant_result(save, result, battle_character_masters, now_ts, api):
    resource_id = int(result["id"])
    character = battle_character_masters.get(resource_id)
    if character:
        owned = {int(row.get("id", 0)) for row in save.setdefault("characters", [])}
        if resource_id not in owned:
            save["characters"].append({
                "id": resource_id, "name": str(character.get("name", "")),
                "level": int(character.get("initialLv", 1)),
                "rank": int(character.get("initialRank", 1)),
                "grade": int(character.get("initialGrade", 1)),
                "affinity": 0, "unlocked": True,
                "suits": [0] * 7, "suit_buff_ids": [], "activated_sub_rank_ids": [],
                "activated_character_panel_master_ids": [],
            })
        return
    api["apply_offline_rewards"](save, {resource_id: int(result.get("count", 1))})


def _purchase_response(request, save, uid, common_pb, system_info, now_ts, api):
    fields = _request_ints(request, api)
    gacha_id = _canonical_gacha_id(fields.get(1, 0))
    combo = bool(fields.get(2, 0))
    daily = bool(fields.get(3, 0))
    day = str(int(now_ts) // 86400)
    masters = {int(row["id"]): row for row in api["load_master_rows"]("GachaMaster")}
    master = masters.get(gacha_id)
    state = save.get("gacha", {})
    history = state.get("history", [])
    banner = dict(_banner_state(save, gacha_id))
    daily_used = int(banner.get("daily_count", 0)) if banner.get("daily_key") == day else 0
    count = 10 if combo else 1
    rejected = None
    open_character_ids = _open_character_ids(api)
    if not master or not _is_playable_gacha(master):
        rejected = "unknown or non-playable banner"
    elif _unreleased_featured_character(master, open_character_ids):
        rejected = "banner features an unreleased character"
    elif daily and not master.get("hasDailyLlimit"):
        rejected = "daily draw is unavailable for this banner"
    elif (int(master.get("limitType", 0)) in (1, 5) and int(master.get("limitCount", 0)) and
          int(banner.get("pull_count", 0)) + count > int(master["limitCount"])):
        rejected = "banner draw limit reached"
    elif (int(master.get("maximumCountPerDay", 0)) > 0 and
          daily_used + count > int(master["maximumCountPerDay"])):
        rejected = "daily draw limit reached"

    odds = [row for row in api["load_master_rows"]("GachaOddMaster")
            if int(row.get("gachaMasterId", 0)) == gacha_id] if master else []
    contents = api["load_master_rows"]("GachaContentMaster") if master else []
    memory_ids = _memory_ids(api) if gacha_id in _MEMORY_GACHA_IDS and master else set()
    contents = _memory_gacha_contents(gacha_id, odds, contents, memory_ids)
    preferred_memory_id = (_normalize_memory_preference(
        _banner_preference(save, gacha_id), odds, contents, memory_ids)
        if gacha_id in _MEMORY_GACHA_IDS else 0)
    character_content_ids = {int(row["id"]) for row in api["load_master_rows"]("ContentMaster")
                             if int(row.get("contentTypeMasterId", 0)) == 101} if master else set()
    contents = _filter_unreleased_characters(contents, open_character_ids, character_content_ids)
    contents_by_odd = {}
    for row in contents:
        contents_by_odd.setdefault(int(row.get("gachaOddMasterId", 0)), []).append(row)
    if not rejected and not any(contents_by_odd.get(int(row["id"])) for row in odds):
        rejected = "banner has no weighted content"

    results = []
    working_banner = {"pull_count": 0, "since_sr": 0, "since_common": 0,
                      "since_guarantee": 0, "no_ssr_count": 0, "daily_count": 0,
                      **banner}
    if not rejected:
        combo_has_sr = False
        for index in range(count):
            result = _draw_one(master, odds, contents_by_odd, working_banner,
                               combo, index, combo_has_sr, preferred_memory_id)
            if result is None:
                rejected = "banner has no selectable weighted content"
                break
            combo_has_sr = combo_has_sr or bool(result.pop("is_sr"))
            results.append(result)

    if not rejected:
        if daily:
            costs = {}
            for value in master.get("dailyLimitCost", []):
                for item_id, item_count in _parse_cost(value).items():
                    costs[item_id] = costs.get(item_id, 0) + item_count
            cost_options = [costs] if costs else []
        else:
            cost_options = [_parse_cost(value) for value in
                            [*master.get("drawOneCost", []), *master.get("drawOneCost2", [])]]
            cost_options = [option for option in cost_options if option]
        selected_cost = None
        for option in cost_options:
            scaled = {item_id: amount * (1 if daily else count)
                      for item_id, amount in option.items()}
            if api["_consume_contents"](save, scaled):
                selected_cost = scaled
                break
        if cost_options and selected_cost is None:
            rejected = "insufficient gacha currency"

    if rejected:
        api["log"](f"[!] Rejected Gacha/PurchaseV1 for banner {gacha_id}: {rejected}")
        common = _refresh_common(common_pb, save, uid, now_ts, api)
        return (api["encode_string"](1, common) + api["encode_string"](3, system_info) +
                api["encode_int"](4, int(banner.get("since_common", 0))) +
                api["encode_int"](5, _special_count_kind(master) if master else 1))

    state.setdefault("banners", {})
    state.setdefault("history", [])
    state.setdefault("preferences", {})
    working_banner["daily_count"] = daily_used + count
    working_banner["daily_key"] = day
    state["banners"][str(gacha_id)] = working_banner
    battle_character_masters = {int(row["id"]): row
                                 for row in api["load_master_rows"]("BattleCharacterMaster")}
    for result in results:
        _grant_result(save, result, battle_character_masters, now_ts, api)
    history_id = f"offline-{uid}-{gacha_id}-{int(now_ts)}-{len(history) + 1}"
    if not master.get("skipHistory"):
        state["history"].append({
            "id": history_id, "player_id": str(uid), "gacha_master_id": gacha_id,
            "is_single": not combo, "is_combo": combo, "is_daily_limit": daily,
            "results": [{key: value for key, value in result.items() if key != "is_sr"}
                        for result in results],
            "created_at": int(now_ts), "updated_at": int(now_ts), "daily_key": day,
        })
    save["gacha"] = state
    api["update_save_data"](_updates(save, state))
    common = _refresh_common(common_pb, save, uid, now_ts, api)
    response = api["encode_string"](1, common)
    response += b"".join(api["encode_string"](2, _result_message(result, api)) for result in results)
    response += (api["encode_string"](3, system_info) +
                 api["encode_int"](4, int(working_banner.get("no_ssr_count", 0))) +
                 api["encode_int"](5, _special_count_kind(master)))
    return response


def handle_gacha_rpc(method, request, save, uid, common_pb, system_info, now_ts, api):
    name = method.rsplit("/", 1)[-1]
    if name == "GetAvailableV1":
        return _available_response(save, uid, system_info, now_ts, api)
    if name == "GetWeightV1":
        return _weight_response(request, system_info, api)
    if name == "GetHistoriesV1":
        return _history_response(request, save, system_info, api)
    if name == "SetPreferV1":
        fields = _request_ints(request, api)
        gacha_id, content_id = _canonical_gacha_id(fields.get(1, 0)), int(fields.get(2, 0))
        selected_id = content_id
        if gacha_id in _MEMORY_GACHA_IDS:
            odds = api["load_master_rows"]("GachaOddMaster")
            contents = api["load_master_rows"]("GachaContentMaster")
            memory_ids = _memory_ids(api)
            contents = _memory_gacha_contents(gacha_id, odds, contents, memory_ids)
            choose_odd_ids = {int(row["id"]) for row in odds
                              if int(row.get("gachaMasterId", 0)) == gacha_id and row.get("choose")}
            options = {int(row["id"]): int(row["resourceId"]) for row in contents
                       if int(row.get("gachaOddMasterId", 0)) in choose_odd_ids}
            selected_id = (content_id if content_id in options else
                           next((item_id for item_id, resource_id in options.items()
                                 if resource_id == content_id), 0))
            valid = not content_id or bool(selected_id)
        else:
            content_ids = {int(row["id"])
                           for row in api["load_master_rows"]("GachaContentMaster")}
            valid = not content_id or content_id in content_ids
        if gacha_id and valid:
            state = save.setdefault("gacha", {"banners": {}, "history": [], "preferences": {}})
            state.setdefault("preferences", {})[str(gacha_id)] = selected_id
            api["update_save_data"]({"gacha": state})
        return api["encode_string"](1, system_info)
    if name == "PurchaseV1":
        return _purchase_response(request, save, uid, common_pb, system_info, now_ts, api)
    return api["encode_string"](1, common_pb) + api["encode_string"](2, system_info)
