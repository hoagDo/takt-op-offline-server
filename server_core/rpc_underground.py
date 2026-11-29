from . import storage
from .config import MASTERDATA_VERSION
from .protocol import encode_int, encode_int64_map, encode_string, protobuf_fields, repeated_ints
from .rpc_shared import _content_counts


def _underground_conditions_met(conditions, player_level):
    for condition in conditions or []:
        try:
            condition_type, value = (int(part) for part in str(condition).split(":", 1))
        except (TypeError, ValueError):
            return False
        # shortcut: only type-1 level gates are evaluated; persist Underground event progress before supporting other conditions.
        if condition_type != 1 or player_level < value:
            return False
    return True


def _underground_section_messages(chapters, sections, events, player_level, chapter_ids=None,
                                  underground_state=None):
    chapter_by_id = {int(row["id"]): row for row in chapters}
    requested = set(chapter_ids or [])
    underground_state = underground_state or {}
    started = underground_state.get("started_sections", {})
    finished = underground_state.get("finished_events", {})
    events_by_section = {}
    for event in events:
        events_by_section.setdefault(int(event["undergroundSectionMasterId"]), []).append(event)

    messages = []
    for section in sections:
        section_id = int(section["id"])
        chapter_id = int(section["undergroundChapterMasterId"])
        if requested and chapter_id not in requested:
            continue
        chapter = chapter_by_id.get(chapter_id, {})
        unlocked = (
            _underground_conditions_met(chapter.get("unlockCondition"), player_level) and
            _underground_conditions_met(section.get("unlockCondition"), player_level) and
            not int(section.get("isexclude", 0))
        )
        visible_events = [event for event in events_by_section.get(section_id, [])
                          if event.get("show", True) and not event.get("hide", False)]
        total = sum(max(0, int(event.get("progressWeight", 0))) for event in visible_events)
        total2 = sum(max(0, int(event.get("progressWeight2", 0))) for event in visible_events)
        current = sum(max(0, int(event.get("progressWeight", 0))) for event in visible_events
                      if str(event["id"]) in finished)
        current2 = sum(max(0, int(event.get("progressWeight2", 0))) for event in visible_events
                       if str(event["id"]) in finished)
        # Keep the progress denominator nonzero for empty sections.
        total = max(1, total)
        messages.append(
            encode_int(1, section_id) + encode_int(2, int(unlocked)) +
            encode_int(3, int(str(section_id) in started)) + encode_int(4, current) +
            encode_int(5, total) + encode_int(6, int(current >= total)) +
            encode_int(7, current2) + encode_int(8, total2) +
            encode_int(9, chapter_id)
        )
    return messages


def _underground_event_message(uid, event, status, now_ts, finished_count=0, created_at=None):
    return (
        encode_string(1, str(uid)) + encode_int(2, int(event["id"])) +
        encode_int(3, status) + encode_int(81, finished_count) +
        encode_int(11, int(event.get("battleStageMasterId", 0))) +
        encode_int(90, now_ts) + encode_int(91, int(created_at or now_ts)) +
        encode_int(92, now_ts)
    )


def _underground_profile_message(save, uid, now_ts):
    profile_deck = [int(value) for value in save.get("player", {}).get("profile_deck", [])]
    return (encode_string(2, str(uid)) + encode_int(3, profile_deck[0] if profile_deck else 0) +
            b"".join(encode_int(21, value) for value in profile_deck) +
            encode_int(91, int(save.get("player", {}).get("create_time", 0))) +
            encode_int(92, now_ts))


def _underground_finished_event_ids(events, section_id, finished_events):
    return [int(row["id"]) for row in events
            if int(row["undergroundSectionMasterId"]) == section_id
            and str(row["id"]) in finished_events]


def _underground_start_section(request, save, uid, common_pb, system_info, now_ts):
    section_id = next((value for field, wire, value in protobuf_fields(request)
                       if field == 1 and wire == 0), 0)
    chapters = storage.load_master_rows("UndergroundChapterMaster")
    sections = storage.load_master_rows("UndergroundSectionMaster")
    events = storage.load_master_rows("UndergroundEventMaster")
    player = save.get("player", {})
    section = next((row for row in sections if int(row["id"]) == section_id), None)
    chapter = next((row for row in chapters
                    if section and int(row["id"]) == int(section["undergroundChapterMasterId"])), None)
    if (section is None or chapter is None or int(section.get("isexclude", 0)) or
            not _underground_conditions_met(chapter.get("unlockCondition"), int(player.get("level", 0))) or
            not _underground_conditions_met(section.get("unlockCondition"), int(player.get("level", 0)))):
        storage.log(f"[!] Rejected Underground/StartSectionV1: unknown or locked section {section_id}")
        return encode_string(11, common_pb) + encode_string(12, system_info)

    progress = save.setdefault("progress", {})
    underground = progress.setdefault("underground", {})
    started_sections = underground.setdefault("started_sections", {})
    section_state = started_sections.setdefault(str(section_id), {"finished_events": []})
    if not section_state.get("started_at"):
        try:
            costs = [tuple(int(part) for part in item.split(":"))
                     for item in section.get("startCostContents", [])]
            # shortcut: all current Underground section costs are stamina; add other wallets if MasterData introduces them.
            if any(item_id != 110000001 or amount < 0 for item_id, amount in costs):
                raise ValueError("unsupported Underground section cost")
            stamina_cost = sum(amount for _, amount in costs)
            if stamina_cost:
                level = int(player.get("level", 1))
                level_data = next(row for row in storage.load_master_rows("PlayerLevelMaster")
                                  if int(row.get("level", row.get("id", 0))) == level)
                limit = int(level_data["staminaLimit"])
                cycle = int(next(row["data"] for row in storage.load_master_rows("GlobalConfigMaster")
                                 if int(row.get("id", 0)) == 3))
                if cycle <= 0:
                    raise ValueError("invalid stamina recovery cycle")
                updated_at = int(player.get("stamina_updated_time", now_ts))
                elapsed = max(0, now_ts - updated_at)
                stamina = min(limit, int(player.get("stamina", 0)) + elapsed // cycle)
                if stamina < stamina_cost:
                    raise ValueError("insufficient stamina")
                player["stamina"] = stamina - stamina_cost
                player["stamina_updated_time"] = (
                    now_ts if stamina >= limit else now_ts - elapsed % cycle
                )
            section_state["started_at"] = now_ts
        except (KeyError, StopIteration, TypeError, ValueError) as error:
            started_sections.pop(str(section_id), None)
            storage.log(f"[!] Rejected Underground/StartSectionV1: {error}")
            return encode_string(11, common_pb) + encode_string(12, system_info)

    finished_events = underground.setdefault("finished_events", {})
    event_messages = [
        encode_string(1, _underground_event_message(
            uid, event, 1 if str(event["id"]) in finished_events else 0, now_ts,
            int(finished_events.get(str(event["id"]), {}).get("finished_count", 0)),
            section_state["started_at"]
        ))
        for event in events if int(event["undergroundSectionMasterId"]) == section_id
    ]
    storage.update_save_data({"player": player, "progress": progress})
    return b"".join(event_messages) + encode_string(11, common_pb) + encode_string(12, system_info)


def _underground_start_battle(request, save, uid, common_pb, system_info, now_ts):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    event_id = int(fields.get(1, 0))
    event = next((row for row in storage.load_master_rows("UndergroundEventMaster")
                  if int(row["id"]) == event_id), None)
    section_id = int(event.get("undergroundSectionMasterId", 0)) if event else 0
    started = save.get("progress", {}).get("underground", {}).get("started_sections", {})
    section_state = started.get(str(section_id))
    if (event is None or int(event.get("type", 0)) != 1 or
            not int(event.get("battleStageMasterId", 0)) or not section_state):
        storage.log(f"[!] Rejected Underground/StartBattleV1: event {event_id} is not a battle in a started section")
        return encode_string(1, common_pb) + encode_string(2, system_info)

    section_state["battle_event_id"] = event_id
    storage.update_save_data({"progress": save["progress"]})
    state = save.get("progress", {}).get("underground", {}).get("finished_events", {}).get(str(event_id), {})
    event_message = _underground_event_message(
        uid, event, 2 if int(state.get("claimed_count", 0)) else int(bool(state.get("finished_count", 0))),
        now_ts, int(state.get("finished_count", 0)), section_state.get("started_at")
    )
    battle_start_result = encode_string(1, MASTERDATA_VERSION) + encode_int(2, now_ts)
    return (encode_string(1, common_pb) + encode_string(2, system_info) +
            encode_string(3, battle_start_result) + encode_string(4, event_message))


def _underground_finish_battle(request, save, uid, common_pb, system_info, now_ts, refresh_common):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    event_id = int(fields.get(1, 0))
    event = next((row for row in storage.load_master_rows("UndergroundEventMaster")
                  if int(row["id"]) == event_id), None)
    section_id = int(event.get("undergroundSectionMasterId", 0)) if event else 0
    section_state = save.get("progress", {}).get("underground", {}).get("started_sections", {}).get(str(section_id))
    end_param = next((value for field, wire, value in protobuf_fields(request)
                      if field == 4 and wire == 2), b"")
    end_fields = {field: value for field, wire, value in protobuf_fields(end_param) if wire == 0}
    successful = bool(end_fields.get(17, 0))
    if (event is None or int(event.get("type", 0)) != 1 or not section_state or
            int(section_state.get("battle_event_id", 0)) != event_id):
        storage.log(f"[!] Rejected Underground/FinishBattleV1: event {event_id} was not started")
        successful = False

    underground = save.get("progress", {}).get("underground", {})
    finished_events = underground.get("finished_events", {})
    state = finished_events.get(str(event_id), {})
    first_clear_available = not int(state.get("claimed_count", 0))
    first_rewards = _content_counts(event.get("firstClearRewards", [])) if successful and first_clear_available else {}
    repeatable = bool(event and event.get("repeatable", False))
    rewards = _content_counts(event.get("rewards", [])) if successful and (repeatable or first_clear_available) else {}
    is_first_finish = not int(state.get("finished_count", 0))
    if successful:
        finished_events = underground.setdefault("finished_events", {})
        state = finished_events.setdefault(str(event_id), {"finished_count": 0, "claimed_count": 0,
                                                            "pending_claims": 0})
        if not int(state.get("finished_count", 0)) or repeatable:
            state["finished_count"] = int(state.get("finished_count", 0)) + 1
        if first_clear_available or repeatable:
            state["claimed_count"] = int(state.get("claimed_count", 0)) + 1
        state["pending_claims"] = 0
        state["status"] = 2
        state["updated_at"] = now_ts
        storage.apply_offline_rewards(save, rewards, first_rewards)
        storage.update_save_data({"progress": save["progress"], **storage.offline_reward_updates(save)})

    result = (encode_int(1, int(successful)) + encode_string(2, "") +
              encode_int64_map(6, rewards) + encode_int64_map(7, first_rewards) +
              encode_int(9, int(successful and is_first_finish)) +
              b"".join(encode_int(10, int(value)) for field, wire, value in
                       protobuf_fields(end_param) if field == 18 and wire == 0))
    state = finished_events.get(str(event_id), {})
    event_message = (_underground_event_message(
        uid, event, 2 if int(state.get("claimed_count", 0)) else int(bool(state.get("finished_count", 0))),
        now_ts, int(state.get("finished_count", 0)), section_state.get("started_at") if section_state else None
    ) if event else b"")
    finished_ids = (_underground_finished_event_ids(
        storage.load_master_rows("UndergroundEventMaster"), section_id, finished_events
    ) if section_id else [])
    response_common = refresh_common(common_pb, save, uid, now_ts) if successful else common_pb
    return (encode_string(1, response_common) + encode_string(2, system_info) + encode_string(11, result) +
            b"".join(encode_int(12, value) for value in finished_ids) +
            (encode_string(13, event_message) if event_message else b""))


def _underground_finish_event(request, save, uid, common_pb, system_info, now_ts):
    event_id = next((value for field, wire, value in protobuf_fields(request)
                     if field == 1 and wire == 0), 0)
    event = next((row for row in storage.load_master_rows("UndergroundEventMaster")
                  if int(row["id"]) == event_id), None)
    progress = save.setdefault("progress", {})
    underground = progress.setdefault("underground", {})
    started = underground.setdefault("started_sections", {})
    if event is None or str(event["undergroundSectionMasterId"]) not in started:
        storage.log(f"[!] Rejected Underground/FinishEventV1: event {event_id} is not in a started section")
        return encode_string(11, common_pb) + encode_string(12, system_info)

    finished_events = underground.setdefault("finished_events", {})
    state = finished_events.setdefault(str(event_id), {"finished_count": 0, "claimed_count": 0})
    if not int(state.get("finished_count", 0)) or bool(event.get("repeatable", False)):
        state["finished_count"] = int(state.get("finished_count", 0)) + 1
    state["updated_at"] = now_ts
    section_state = started[str(event["undergroundSectionMasterId"])]
    finished_ids = _underground_finished_event_ids(
        storage.load_master_rows("UndergroundEventMaster"), int(event["undergroundSectionMasterId"]), finished_events
    )
    player_event = _underground_event_message(
        uid, event, 2 if int(state.get("claimed_count", 0)) else 1,
        now_ts, state["finished_count"], section_state["started_at"]
    )
    storage.update_save_data({"progress": progress})
    return (encode_string(1, _underground_profile_message(save, uid, now_ts)) + encode_string(2, player_event) +
            b"".join(encode_int(3, value) for value in finished_ids) +
            encode_string(11, common_pb) + encode_string(12, system_info))


def _underground_claim_event(request, save, uid, common_pb, system_info, now_ts, refresh_common):
    event_id = next((value for field, wire, value in protobuf_fields(request)
                     if field == 1 and wire == 0), 0)
    event = next((row for row in storage.load_master_rows("UndergroundEventMaster")
                  if int(row["id"]) == event_id), None)
    section_id = int(event.get("undergroundSectionMasterId", 0)) if event else 0
    progress = save.setdefault("progress", {})
    underground = progress.setdefault("underground", {})
    started = underground.setdefault("started_sections", {})
    if event is None or str(section_id) not in started or int(event.get("type", 0)) == 0:
        storage.log(f"[!] Rejected Underground/ClaimEventV1: event {event_id} is not claimable in a started section")
        return encode_string(11, common_pb) + encode_string(12, system_info)

    finished_events = underground.setdefault("finished_events", {})
    state = finished_events.get(str(event_id), {})
    repeatable = bool(event.get("repeatable", False))
    claimed_count = int(state.get("claimed_count", 0))
    pending_claims = int(state.get("pending_claims", 0))
    if (int(event.get("type", 0)) == 1 and pending_claims <= 0 and
            not (claimed_count and not repeatable)):
        storage.log(f"[!] Rejected Underground/ClaimEventV1: battle event {event_id} has no unclaimed win")
        return encode_string(11, common_pb) + encode_string(12, system_info)

    first = _content_counts(event.get("firstClearRewards", [])) if claimed_count == 0 else {}
    rewards = (_content_counts(event.get("rewards", []))
               if repeatable or claimed_count == 0 else {})
    if claimed_count == 0 or repeatable:
        storage.apply_offline_rewards(save, rewards, first)
        state["claimed_count"] = claimed_count + 1
        state["claimed_at"] = now_ts
    if int(event.get("type", 0)) == 1 and pending_claims:
        state["pending_claims"] = pending_claims - 1
    state["finished_count"] = max(1, int(state.get("finished_count", 0)))
    state["updated_at"] = now_ts
    state["status"] = 2
    finished_events[str(event_id)] = state
    section_state = started[str(section_id)]
    finished_ids = _underground_finished_event_ids(
        storage.load_master_rows("UndergroundEventMaster"), section_id, finished_events
    )
    player_event = _underground_event_message(
        uid, event, 2, now_ts, state["finished_count"], section_state.get("started_at")
    )
    storage.update_save_data({"progress": progress, **storage.offline_reward_updates(save)})
    rewards_message = encode_int64_map(1, rewards) + encode_int64_map(2, first)
    updated_common = refresh_common(common_pb, save, uid, now_ts)
    return (encode_string(1, _underground_profile_message(save, uid, now_ts)) +
            encode_string(2, player_event) + encode_string(3, rewards_message) +
            b"".join(encode_int(4, value) for value in finished_ids) +
            encode_string(11, updated_common) + encode_string(12, system_info))


def _underground_rpc_response(method, request, save, uid, system_info, now_ts):
    chapters = storage.load_master_rows("UndergroundChapterMaster")
    sections = storage.load_master_rows("UndergroundSectionMaster")
    events = storage.load_master_rows("UndergroundEventMaster")
    player = save.get("player", {})
    player_level = int(player.get("level", 0))
    underground_state = save.get("progress", {}).get("underground", {})

    if method.endswith(".Underground/GetAllChaptersV1"):
        return (b"".join(encode_string(1, message) for message in
                         _underground_section_messages(chapters, sections, events, player_level,
                                                       repeated_ints(request, 1), underground_state)) +
                encode_string(11, system_info))

    request_fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    if method.endswith(".Underground/GetChapterV1"):
        chapter_id = int(request_fields.get(1, 0))
        chapter = next((row for row in chapters if int(row["id"]) == chapter_id), None)
        response = b""
        if chapter is not None:
            unlocked = _underground_conditions_met(chapter.get("unlockCondition"), player_level)
            chapter_message = (
                encode_string(1, str(uid)) + encode_int(2, chapter_id) +
                encode_int(3, int(unlocked)) + encode_int(91, int(player.get("create_time", 0))) +
                encode_int(92, now_ts)
            )
            response = (encode_string(1, chapter_message) +
                        b"".join(encode_string(2, message) for message in
                                 _underground_section_messages(chapters, sections, events,
                                                               player_level, [chapter_id],
                                                               underground_state)))
        return response + encode_string(11, system_info)

    level_id = int(request_fields.get(1, 1))
    level_chapters = [row for row in chapters
                      if int(row.get("undergroundLevelMasterId", 0)) == level_id]
    profile = (encode_string(2, str(uid)) +
               encode_int(91, int(player.get("create_time", 0))) + encode_int(92, now_ts))
    sections_by_chapter = {}
    events_by_section = {}
    for section in sections:
        sections_by_chapter.setdefault(int(section["undergroundChapterMasterId"]), []).append(int(section["id"]))
    for event in events:
        events_by_section.setdefault(int(event["undergroundSectionMasterId"]), []).append(event)
    progress_rows = []
    chapter_rows = []
    for chapter in level_chapters:
        chapter_id = int(chapter["id"])
        unlocked = _underground_conditions_met(chapter.get("unlockCondition"), player_level)
        chapter_rows.append(
            encode_string(1, str(uid)) + encode_int(2, chapter_id) + encode_int(3, int(unlocked)) +
            encode_int(91, int(player.get("create_time", 0))) + encode_int(92, now_ts)
        )
        chapter_events = [event for section_id in sections_by_chapter.get(chapter_id, [])
                          for event in events_by_section.get(section_id, [])
                          if event.get("show", True) and not event.get("hide", False)]
        total = max(1, sum(max(0, int(event.get("progressWeight", 0))) for event in chapter_events))
        finished_events = underground_state.get("finished_events", {})
        completed_weight = sum(
            max(0, int(event.get("progressWeight", 0)))
            for event in chapter_events
            if int(finished_events.get(str(event["id"]), {}).get("finished_count", 0)) > 0
        )
        progress_rows.append(encode_int(1, chapter_id) + encode_int(2, completed_weight) + encode_int(3, total))
    return (encode_string(1, profile) +
            b"".join(encode_string(2, row) for row in progress_rows) +
            b"".join(encode_string(3, row) for row in chapter_rows) +
            encode_string(11, system_info))


def _underground_start_chapter(request, save, uid, common_pb, system_info, now_ts):
    request_fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    chapter_id = int(request_fields.get(1, 0))
    chapter = next((row for row in storage.load_master_rows("UndergroundChapterMaster")
                    if int(row["id"]) == chapter_id), None)
    player = save.get("player", {})
    player_level = int(player.get("level", 0))
    if chapter is None or not _underground_conditions_met(chapter.get("unlockCondition"), player_level):
        storage.log(f"[!] Rejected Underground/StartChapterV1: chapter {chapter_id} is unavailable")
        return encode_string(11, common_pb) + encode_string(12, system_info)
    progress = save.setdefault("progress", {})
    underground = progress.setdefault("underground", {})
    started_chapters = underground.setdefault("started_chapters", {})
    chapter_state = started_chapters.setdefault(str(chapter_id), {"started_at": now_ts})
    chapter_state["updated_at"] = now_ts
    storage.update_save_data({"progress": progress})
    chapter_message = (
        encode_string(1, str(uid)) + encode_int(2, chapter_id) +
        encode_int(3, 1) + encode_int(91, int(player.get("create_time", 0))) +
        encode_int(92, now_ts)
    )
    return encode_string(1, chapter_message) + encode_string(11, common_pb) + encode_string(12, system_info)
