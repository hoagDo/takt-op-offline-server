import copy
from calendar import monthrange
from datetime import datetime, timedelta, timezone
from . import storage
from .config import MASTERDATA_VERSION
from .protocol import encode_int, encode_int64_map, encode_string, protobuf_fields, repeated_ints
from .rpc_shared import _consume_contents, _content_counts


def _mission_points_proto(save, uid, now_ts):
    state = save.get("mission_points", {})
    points = state.get("points", {})
    received = state.get("received", {})
    player = save.get("player", {})
    point_fields = [encode_string(1, str(uid))]
    for category in range(1, 4):
        point_fields.append(encode_int(category + 1, int(points.get(str(category), 0))))
        point_fields.extend(encode_int(category + 4, int(reward_id))
                            for reward_id in received.get(str(category), []))
    point_fields.extend((
        encode_int(11, int(state.get("category1_refresh_at", 0))),
        encode_int(12, int(state.get("category2_refresh_at", 0))),
        encode_int(91, int(state.get("created_at", player.get("create_time", now_ts)))),
        encode_int(92, int(state.get("updated_at", now_ts))),
    ))
    return b"".join(point_fields)


def _mission_rpc_response(request, save, uid, system_info, now_ts, activity_mission_ids=None):
    categories = set(repeated_ints(request, 1))
    mission_masters = storage.load_master_rows("MissionMaster")
    daily_masters = storage.load_master_rows("DailyQuestMaster")
    progress = save.setdefault("progress", {})
    daily_state = progress.get("daily_quests", {})
    today = datetime.now().date().isoformat()
    quest_ids = {str(row["id"]) for row in daily_masters}
    quest_ids.update(str(row["id"]) for row in mission_masters
                     if int(row.get("missionCategory", 0)) == 1)
    if not isinstance(daily_state, dict) or daily_state.get("date") != today:
        daily_state = {
            "date": today,
            "points": 0,
            "claimed_points": [],
            "quests": {quest_id: {"progress": 0, "status": 0} for quest_id in quest_ids},
        }
        progress["daily_quests"] = daily_state
        storage.update_save_data({"progress": progress})
    else:
        quests = daily_state.get("quests")
        if not isinstance(quests, dict):
            quests = daily_state["quests"] = {}
        missing_quest_ids = quest_ids - quests.keys()
        if missing_quest_ids:
            quests.update({quest_id: {"progress": 0, "status": 0}
                           for quest_id in missing_quest_ids})
            storage.update_save_data({"progress": progress})

    mission_states = save.get("mission_records", {})
    missions = []
    for master in mission_masters:
        category = int(master.get("missionCategory", 0))
        if category not in categories:
            continue
        if (category in (7, 13, 14) and activity_mission_ids is not None and
                int(master["id"]) not in activity_mission_ids):
            continue
        if category == 1:
            state = daily_state.get("quests", {}).get(str(master["id"]), {})
            status = int(state.get("status", 0))
            receive_rewards_at = state.get("receive_rewards_at", now_ts if status == 2 else -1)
            can_receive = state.get("can_receive", status == 1)
        else:
            state = mission_states.get(str(master["id"]), {})
            receive_rewards_at = state.get("receive_rewards_at", -1)
            can_receive = state.get("can_receive", False)
        missions.append(
            encode_string(1, str(uid)) + encode_int(2, int(master["id"])) +
            encode_int(11, int(receive_rewards_at)) +
            encode_int(12, int(state.get("progress", 0))) +
            encode_int(13, int(bool(can_receive))) +
            encode_int(91, int(state.get("created_at", now_ts))) +
            encode_int(92, int(state.get("updated_at", now_ts)))
        )

    return (b"".join(encode_string(1, mission) for mission in missions) +
            encode_string(2, _mission_points_proto(save, uid, now_ts)) + encode_string(3, system_info))


def _record_mission_progress(save, now_ts, count=1):
    progress = save.setdefault("progress", {})
    daily_state = progress.get("daily_quests")
    changed = False
    if isinstance(daily_state, dict) and isinstance(daily_state.get("quests"), dict):
        masters = {str(int(row["id"])): row for row in storage.load_master_rows("MissionMaster")
                   if int(row.get("missionCategory", 0)) == 1}
        for qid, qstate in daily_state["quests"].items():
            if not isinstance(qstate, dict) or int(qstate.get("status", 0)) == 2:
                continue
            master = masters.get(qid)
            req = int(master.get("requiredTotalIndex", 1)) if master else 1
            cur = int(qstate.get("progress", 0)) + count
            qstate["progress"] = min(req, cur)
            if qstate["progress"] >= req:
                qstate["status"] = 1
                qstate["can_receive"] = True
            qstate["updated_at"] = now_ts
            changed = True
    if changed:
        storage.update_save_data({"progress": progress})


def _claim_single_mission(save, uid, master, now_ts):
    mission_id = int(master["id"])
    category = int(master.get("missionCategory", 0))
    progress = save.setdefault("progress", {})
    if category == 1:
        daily = progress.setdefault("daily_quests", {"date": datetime.now().date().isoformat(), "quests": {}})
        quests = daily.setdefault("quests", {})
        state = quests.setdefault(str(mission_id), {"progress": 0, "status": 0})
        if int(state.get("status", 0)) == 2 or int(state.get("receive_rewards_at", -1)) > 0:
            return None, {}
        state["status"] = 2
        state["can_receive"] = False
        state["receive_rewards_at"] = now_ts
        state["updated_at"] = now_ts
    else:
        records = save.setdefault("mission_records", {})
        state = records.setdefault(str(mission_id), {"progress": 0, "receive_rewards_at": -1, "can_receive": False})
        if int(state.get("receive_rewards_at", -1)) > 0:
            return None, {}
        state["can_receive"] = False
        state["receive_rewards_at"] = now_ts
        state["updated_at"] = now_ts
    rewards = _content_counts(master.get("rewards", []))
    get_point = int(master.get("getPoint", 0))
    if get_point > 0:
        mp = save.setdefault("mission_points", {})
        pts = mp.setdefault("points", {})
        cat_key = str(category if category in (1, 2, 3) else 1)
        pts[cat_key] = int(pts.get(cat_key, 0)) + get_point
        mp["updated_at"] = now_ts
    if rewards:
        storage.apply_offline_rewards(save, rewards)
    msg = (
        encode_string(1, str(uid)) + encode_int(2, mission_id) +
        encode_int(11, int(state.get("receive_rewards_at", now_ts))) +
        encode_int(12, int(state.get("progress", 0))) +
        encode_int(13, 0) +
        encode_int(91, int(state.get("created_at", now_ts))) +
        encode_int(92, now_ts)
    )
    return msg, rewards


def _receive_mission_rewards(request, save, uid, common_pb, system_info, now_ts, refresh_common, receive_all=False):
    masters = storage.load_master_rows("MissionMaster")
    claimed_msgs = []
    total_rewards = {}
    if receive_all:
        fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
        cat = int(fields.get(1, 0))
        daily_quests = save.get("progress", {}).get("daily_quests", {}).get("quests", {})
        records = save.get("mission_records", {})
        for master in masters:
            mcat = int(master.get("missionCategory", 0))
            if cat and mcat != cat:
                continue
            mid = str(int(master["id"]))
            if mcat == 1:
                st = daily_quests.get(mid, {})
                claimable = int(st.get("status", 0)) == 1 or bool(st.get("can_receive", False))
            else:
                st = records.get(mid, {})
                claimable = bool(st.get("can_receive", False)) and int(st.get("receive_rewards_at", -1)) <= 0
            if not claimable:
                continue
            msg, rw = _claim_single_mission(save, uid, master, now_ts)
            if msg:
                claimed_msgs.append(msg)
                for k, v in rw.items():
                    total_rewards[k] = total_rewards.get(k, 0) + v
    else:
        fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
        mission_id = int(fields.get(1, 0))
        master = next((row for row in masters if int(row["id"]) == mission_id), None)
        if master:
            msg, rw = _claim_single_mission(save, uid, master, now_ts)
            if msg:
                claimed_msgs.append(msg)
                total_rewards.update(rw)
    if claimed_msgs:
        updates = {
            "progress": save.get("progress", {}),
            "mission_records": save.get("mission_records", {}),
            "mission_points": save.get("mission_points", {}),
            **storage.offline_reward_updates(save),
        }
        storage.update_save_data(updates)
    updated_common = refresh_common(common_pb, save, uid, now_ts)
    resp = (
        encode_string(1, updated_common) +
        b"".join(encode_string(2, m) for m in claimed_msgs) +
        encode_string(3, _mission_points_proto(save, uid, now_ts)) +
        encode_string(4, system_info)
    )
    if receive_all:
        resp += encode_int64_map(5, total_rewards)
    return resp


def _activity_mission_rpc_response(request, save, uid, system_info, now_ts):
    categories = set(repeated_ints(request, 1))
    activity_categories = categories & {7, 13, 14}
    if not activity_categories:
        return _mission_rpc_response(request, save, uid, system_info, now_ts)

    activity_master_ids = {int(row["id"]) for row in storage.load_master_rows("ActivityMissionMaster")}
    region = int(save.get("player", {}).get("region", 1))
    activity_groups = {
        int(row.get("activityMissionMasterId", 0))
        for row in storage.load_master_rows("ActivityMaster")
        if int(row.get("activityMissionMasterId", 0)) in activity_master_ids and
        (not row.get("region") or region in {int(value) for value in row["region"]})
    }
    mission_ids = None
    if activity_groups:
        mission_ids = {
            int(row["missionMasterId"])
            for row in storage.load_master_rows("ActivityMissionEntryMaster")
            if int(row.get("activityMissionMasterId", 0)) in activity_groups
        }
    return _mission_rpc_response(request, save, uid, system_info, now_ts, mission_ids)


def _receive_point_mission_rewards(request, save, uid, now_ts):
    try:
        master_id = next(int(value) for field, wire, value in protobuf_fields(request)
                         if field == 1 and wire == 0)
        master = next(row for row in storage.load_master_rows("MissionPointRewardMaster")
                      if int(row["id"]) == master_id)
        category = int(master["missionCategory"])
        if category not in (1, 2, 3):
            raise ValueError(f"unsupported mission point category {category}")
    except (StopIteration, OSError, KeyError, TypeError, ValueError) as error:
        storage.log(f"[!] Rejected Mission/ReceivePointMissionRewardsV1: {error}")
        return _mission_points_proto(save, uid, now_ts)

    state = save.get("mission_points", {})
    points = state.get("points", {})
    received = state.get("received", {})
    category_key = str(category)
    claimed_ids = [int(value) for value in received.get(category_key, [])]
    if (master_id in claimed_ids or
            int(points.get(category_key, 0)) < int(master["targetPoint"])):
        return _mission_points_proto(save, uid, now_ts)

    state = save.setdefault("mission_points", {})
    state.setdefault("points", {})
    state.setdefault("received", {})
    claimed_ids = [int(value) for value in state["received"].get(category_key, [])]
    if master_id in claimed_ids:
        return _mission_points_proto(save, uid, now_ts)
    rewards = _content_counts(master.get("rewards", []))
    state["received"][category_key] = claimed_ids + [master_id]
    state.setdefault("created_at", int(save.get("player", {}).get("create_time", now_ts)))
    state["updated_at"] = now_ts

    badges = save.setdefault("badges", [])
    badge_id = int(master.get("badgeMasterId", 0))
    badge_added = False
    if badge_id and not any(int(badge.get("id", 0)) == badge_id for badge in badges):
        try:
            valid_badges = {int(row["id"]) for row in storage.load_master_rows("BadgeMaster")}
        except (OSError, KeyError, TypeError, ValueError) as error:
            storage.log(f"[!] Could not validate mission point badge {badge_id}: {error}")
            valid_badges = set()
        if badge_id in valid_badges:
            badges.append({"id": badge_id, "created_at": now_ts, "updated_at": now_ts})
            badge_added = True

    storage.apply_offline_rewards(save, rewards)
    updates = {"mission_points": state, **storage.offline_reward_updates(save)}
    if badge_added:
        updates["badges"] = badges
    storage.update_save_data(updates)
    return _mission_points_proto(save, uid, now_ts)


def _activity_checkin_status_response(request, save, uid, system_info, now_ts):
    master_ids = repeated_ints(request, 1)
    checkin_id = master_ids[0] if master_ids else 0
    if not any(int(row["id"]) == checkin_id for row in storage.load_master_rows("ActivityCheckInMaster")):
        return encode_string(2, system_info)

    state = _monthly_checkin_state(save)
    player = save.get("player", {})
    checkin = (
        encode_string(1, str(uid)) + encode_int(2, checkin_id) +
        b"".join(encode_int(3, day) for day in state["signed_days"]) +
        encode_int(4, int(state["claimed_today"])) +
        encode_int(91, int(player.get("create_time", 0))) + encode_int(92, now_ts)
    )
    return encode_string(1, checkin) + encode_string(2, system_info)


def _activity_get_all_checkin_rewards_response(request, uid, common_pb, system_info):
    checkin_ids = repeated_ints(request, 1)
    player_checkin = encode_string(1, str(uid))
    if checkin_ids:
        player_checkin += encode_int(2, checkin_ids[0])
    return (encode_string(1, common_pb) + encode_string(2, player_checkin) +
            encode_string(3, system_info))


def _monthly_checkin_state(save):
    today = datetime.now()
    days_in_month = monthrange(today.year, today.month)[1]
    rewards = [row for row in storage.load_master_rows("MonthlyCheckinRewardsMaster")
               if int(row.get("month", -1)) == today.month
               and 1 <= int(row.get("date", 0)) <= days_in_month]
    if not rewards:
        rewards = [row for row in storage.load_master_rows("MonthlyCheckinRewardsMaster")
                   if int(row.get("month", -1)) == 0
                   and 1 <= int(row.get("date", 0)) <= days_in_month]
    valid_days = {int(row["date"]) for row in rewards}
    progress = save.setdefault("progress", {})
    state = progress.get("monthly_checkin")
    changed = False
    if not isinstance(state, dict) or (int(state.get("month", 0)), int(state.get("year", 0))) != (
            today.month, today.year):
        state = {"month": today.month, "year": today.year, "signed_days": [], "claimed_today": False}
        progress["monthly_checkin"] = state
        changed = True
    else:
        previous_days = state.get("signed_days", [])
        if type(previous_days) is int:
            previous_days = range(1, previous_days + 1)
        signed_days = set()
        for day in previous_days if isinstance(previous_days, (list, tuple, range, set)) else ():
            try:
                day = int(day)
            except (TypeError, ValueError):
                continue
            if day in valid_days:
                signed_days.add(day)
        signed_days = sorted(signed_days)
        claimed_today = today.day in signed_days
        if state.get("signed_days") != signed_days or state.get("claimed_today") != claimed_today:
            state["signed_days"] = signed_days
            state["claimed_today"] = claimed_today
            changed = True
    if changed:
        storage.update_save_data({"progress": progress})
    return state


def _monthly_checkin_rpc_response(save, common_pb, system_info):
    state = _monthly_checkin_state(save)
    return (
        encode_int(1, 0) + encode_int64_map(2, {}) +
        encode_int(3, len(state["signed_days"])) +
        encode_int(4, int(state.get("last_received_at", 0))) +
        encode_int(5, 0) + encode_int(6, 0) + encode_int64_map(7, {}) +
        encode_int(8, int(state.get("last_monthly_pass_received_at", 0))) +
        encode_string(9, common_pb) + encode_string(10, system_info)
    )


def _daily_quest_records(save, now_ts):
    progress = save.setdefault("progress", {})
    masters = storage.load_master_rows("DailyQuestMaster")
    master_ids = {str(int(row["id"])) for row in masters}
    today = datetime.fromtimestamp(now_ts, timezone.utc).date().isoformat()
    state = progress.get("daily_quest_records")
    if not isinstance(state, dict):
        state = {}
    previous = state.get("records", {})
    if not isinstance(previous, dict):
        previous = {}
    same_day = state.get("date") == today
    created_at = int(save.get("player", {}).get("create_time", now_ts))
    records = {}
    for record_id in master_ids:
        old = previous.get(record_id, {})
        if not isinstance(old, dict):
            old = {}
        stars = old.get("stars", [])
        afk_characters = old.get("afk_characters", [])
        db_afk_characters = old.get("db_afk_characters", [])
        record = dict(old)
        record.update({
            "normal_count": int(old.get("normal_count", 0)) if same_day else 0,
            "last_normal_timestamp": int(old.get("last_normal_timestamp", 0)) if same_day else 0,
            "skip_count": int(old.get("skip_count", 0)) if same_day else 0,
            "last_skip_timestamp": int(old.get("last_skip_timestamp", 0)) if same_day else 0,
            "already_three_star": bool(old.get("already_three_star", False)),
            "least_battle_time": int(old.get("least_battle_time", 0)),
            "stars": [int(value) for value in stars
                      if isinstance(value, (int, str)) and str(value).lstrip("-").isdigit()]
                if isinstance(stars, list) else [],
            "afk_characters": afk_characters if isinstance(afk_characters, list) else [],
            "db_afk_characters": db_afk_characters if isinstance(db_afk_characters, list) else [],
            "created_at": int(old.get("created_at", created_at)),
            "updated_at": int(old.get("updated_at", now_ts)),
        })
        records[record_id] = record

    type_rows = storage.load_master_rows("DailyQuestTypeMaster")
    default_multipliers = {str(int(row["id"])): int(row.get("dropRewardTimes", 0))
                           for row in type_rows}
    existing_multipliers = state.get("remain_multiplier_times", {})
    if not isinstance(existing_multipliers, dict):
        existing_multipliers = {}
    multipliers = {key: int(existing_multipliers.get(key, count))
                   for key, count in default_multipliers.items()}
    sweep = state.get("sweep", {})
    if not isinstance(sweep, dict):
        sweep = {}
    normalized = dict(state) if same_day else {}
    normalized.update({
        "date": today,
        "records": records,
        "remain_multiplier_times": multipliers,
        "remain_skip_times": int(state.get("remain_skip_times", 0)) if same_day else 0,
        "sweep": sweep if same_day else {},
    })
    if state != normalized:
        progress["daily_quest_records"] = normalized
        storage.update_save_data({"progress": progress})
    return progress["daily_quest_records"]


def _daily_quest_player_proto(uid, master_id, record):
    message = (
        encode_string(1, str(uid)) + encode_int(2, master_id) +
        encode_int(4, int(record["normal_count"])) +
        encode_int(5, int(record["last_normal_timestamp"])) +
        encode_int(6, int(record["skip_count"])) +
        encode_int(7, int(record["last_skip_timestamp"])) +
        encode_int(8, int(record["already_three_star"])) +
        encode_int(9, int(record["least_battle_time"])) +
        b"".join(encode_int(10, star) for star in record["stars"]) +
        encode_int(91, int(record["created_at"])) +
        encode_int(92, int(record["updated_at"]))
    )
    message += b"".join(
        encode_string(100, encode_int(1, int(character.get("battle_character_id", 0))) +
                      encode_int(2, int(character.get("rank", 0))) +
                      encode_int(3, int(character.get("level", 0))))
        for character in record["afk_characters"] if isinstance(character, dict)
    )
    message += b"".join(encode_string(101, str(value)) for value in record["db_afk_characters"])
    return message


def _daily_quest_get_today_response(save, uid, system_info, now_ts):
    state = _daily_quest_records(save, now_ts)
    records = b"".join(
        encode_string(1, _daily_quest_player_proto(uid, int(record_id), record))
        for record_id, record in sorted(state["records"].items(), key=lambda pair: int(pair[0]))
    )
    sweep = state["sweep"]
    return (
        records + encode_int64_map(2, {int(key): int(value)
                                       for key, value in state["remain_multiplier_times"].items()}) +
        encode_int(3, int(state["remain_skip_times"])) + encode_string(4, system_info) +
        encode_int(5, int(sweep.get("daily_quest_id", 0))) +
        encode_int(6, int(sweep.get("status", 0))) +
        encode_int(7, int(sweep.get("start_at", 0))) +
        encode_int(8, int(sweep.get("end_at", 0))) +
        encode_int(9, int(sweep.get("times", 0))) +
        encode_int(10, int(sweep.get("finished_count", 0)))
    )


def _daily_quest_start(request, save, system_info, now_ts):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    quest_id = int(fields.get(2, 0))
    battle_start = encode_string(1, "") + encode_int(2, int(now_ts) + max(quest_id, 0))
    return encode_string(1, battle_start) + encode_string(2, system_info)


def _daily_quest_finish(request, save, uid, common_pb, system_info, now_ts, refresh_common):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    quest_id = int(fields.get(1, 0))
    successful = bool(fields.get(3, 1))
    master = next((row for row in storage.load_master_rows("DailyQuestMaster")
                   if int(row["id"]) == quest_id), None)
    state = _daily_quest_records(save, now_ts)
    record = state["records"].get(str(quest_id))
    if master is None or record is None:
        return encode_string(1, common_pb) + encode_string(5, system_info)
    is_first = not bool(record.get("already_three_star", False)) and int(record.get("normal_count", 0)) == 0
    rewards = {}
    first_rewards = {}
    if successful:
        record["normal_count"] = int(record.get("normal_count", 0)) + 1
        record["last_normal_timestamp"] = now_ts
        record["already_three_star"] = True
        record["stars"] = [1, 2, 3]
        record["updated_at"] = now_ts
        coins = int(master.get("gameMoney", 0))
        if coins > 0:
            rewards[106000001] = coins
        first_rewards = _content_counts(master.get("firstClearRewardContents", [])) if is_first else {}
        storage.apply_offline_rewards(save, rewards, first_rewards)
        _record_mission_progress(save, now_ts)
        storage.update_save_data({"progress": save["progress"], **storage.offline_reward_updates(save)})
    updated_common = refresh_common(common_pb, save, uid, now_ts)
    end_result = encode_int(1, int(successful)) + encode_string(2, "") + encode_int(9, int(is_first))
    return (
        encode_string(1, updated_common) +
        encode_string(2, _daily_quest_player_proto(uid, quest_id, record)) +
        encode_int64_map(3, rewards) +
        encode_int(4, 0) +
        encode_string(5, system_info) +
        encode_int(6, int(is_first)) +
        encode_int64_map(7, first_rewards) +
        encode_string(8, end_result)
    )


def _daily_quest_sweep_info_proto(sweep):
    return (
        encode_int(1, int(sweep.get("daily_quest_id", 0))) +
        encode_int(2, int(sweep.get("status", 0))) +
        encode_int(3, int(sweep.get("start_at", 0))) +
        encode_int(4, int(sweep.get("end_at", 0))) +
        encode_int(5, int(sweep.get("times", 0)))
    )


def _daily_quest_start_sweep(request, save, uid, common_pb, system_info, now_ts):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    quest_id = int(fields.get(1, 0))
    times = max(1, int(fields.get(2, 1)))
    state = _daily_quest_records(save, now_ts)
    sweep = state["sweep"] = {
        "daily_quest_id": quest_id,
        "status": 1,
        "start_at": now_ts,
        "end_at": now_ts,
        "times": times,
        "finished_count": times,
    }
    storage.update_save_data({"progress": save["progress"]})
    return (encode_string(1, common_pb) + encode_string(2, _daily_quest_sweep_info_proto(sweep)) +
            encode_string(3, system_info))


def _daily_quest_sweep_status(save, system_info, now_ts):
    state = _daily_quest_records(save, now_ts)
    sweep = state["sweep"]
    return (encode_string(1, _daily_quest_sweep_info_proto(sweep)) +
            encode_int(2, int(sweep.get("finished_count", 0))) +
            encode_string(4, system_info))


def _daily_quest_sweep_finish(save, uid, common_pb, system_info, now_ts, refresh_common):
    state = _daily_quest_records(save, now_ts)
    sweep = state["sweep"]
    quest_id = int(sweep.get("daily_quest_id", 0))
    times = max(1, int(sweep.get("times", 1)))
    master = next((row for row in storage.load_master_rows("DailyQuestMaster")
                   if int(row["id"]) == quest_id), None)
    rewards = {}
    if master:
        coins = int(master.get("gameMoney", 0)) * times
        if coins > 0:
            rewards[106000001] = coins
            storage.apply_offline_rewards(save, rewards)
        record = state["records"].get(str(quest_id))
        if isinstance(record, dict):
            record["skip_count"] = int(record.get("skip_count", 0)) + times
            record["last_skip_timestamp"] = now_ts
            record["updated_at"] = now_ts
    sweep["status"] = 0
    storage.update_save_data({"progress": save["progress"], **storage.offline_reward_updates(save)})
    updated_common = refresh_common(common_pb, save, uid, now_ts)
    return (encode_string(1, updated_common) + encode_string(2, _daily_quest_sweep_info_proto(sweep)) +
            encode_int64_map(3, rewards) + encode_string(4, system_info))


def _daily_quest_get_available_response(system_info):
    chapters = []
    for row in sorted(storage.load_master_rows("DailyQuestChapterMaster"),
                      key=lambda item: int(item["id"])):
        chapter = (
            encode_string(1, MASTERDATA_VERSION) + encode_int(2, int(row["id"])) +
            encode_int(3, int(row.get("dailyQuestTypeMasterId", 0))) +
            b"".join(encode_int(4, int(day)) for day in row.get("openWeekdays", [])) +
            encode_int(5, int(row.get("requireStageId", 0)))
        )
        chapters.append(encode_string(1, chapter))
    return b"".join(chapters) + encode_string(2, system_info)


def _login_activity_timestamp(value):
    try:
        return int(datetime.strptime(str(value), "%Y%m%d%H%M").replace(
            tzinfo=timezone(timedelta(hours=8))).timestamp())
    except (TypeError, ValueError, OverflowError):
        return 0


def _login_activity_response(save, system_info, now_ts):
    rewards = storage.load_master_rows("LoginRewardMaster")
    login_state = save.get("progress", {}).get("login_rewards", {})
    if not isinstance(login_state, dict):
        login_state = {}
    last_login = 0
    try:
        last_login = int(datetime.strptime(str(login_state.get("last_login_date", "")), "%Y-%m-%d")
                         .replace(tzinfo=timezone.utc).timestamp())
    except (TypeError, ValueError, OverflowError):
        pass

    activities = []
    for row in storage.load_master_rows("LoginActivityMaster"):
        start = _login_activity_timestamp(row.get("startTime"))
        end = _login_activity_timestamp(row.get("endTime"))
        if not start or not end or not start <= now_ts < end:
            continue
        activity = (
            encode_int(1, int(row["id"])) +
            encode_int(2, int(row.get("permanentType", 0))) +
            encode_int(3, int(row.get("displayType", 0))) +
            b"".join(encode_int(4, int(reward["id"])) for reward in rewards
                     if int(reward.get("loginActivityMasterId", 0)) == int(row["id"])) +
            encode_int(5, last_login) + encode_int(6, int(row.get("sortId", 0))) +
            encode_int(11, start) + encode_int(12, end)
        )
        activities.append(encode_string(1, activity))
    return b"".join(activities) + encode_string(2, system_info)


def _level_reward_status_response(save, system_info):
    levels = {int(row["requirePlayerLevel"]) for row in storage.load_master_rows("LevelRewardMaster")}
    claimed = sorted({int(level) for level in save.get("progress", {}).get("claimed_level_rewards", [])
                      if int(level) in levels})
    return b"".join(encode_int(1, level) for level in claimed) + encode_string(2, system_info)


def _battle_pass_timestamp(value):
    try:
        return int(datetime.strptime(str(value), "%Y%m%d").replace(tzinfo=timezone.utc).timestamp())
    except (TypeError, ValueError, OverflowError):
        return 0


def _battle_pass_season(save, now_ts):
    seasons = storage.load_master_rows("BattlePassSeasonMaster")
    region = int(save.get("player", {}).get("region", 1))
    regional = [row for row in seasons if int(row.get("region", 0)) == region]
    candidates = regional or seasons
    if not candidates:
        return None

    active = [row for row in candidates
              if _battle_pass_timestamp(row.get("startTime")) <= now_ts <
              _battle_pass_timestamp(row.get("endTime"))]
    # shortcut: use the newest supplied season after its window expires; choose a time-matching master when one exists.
    return max(active or candidates, key=lambda row: int(row["id"]))


def _battle_pass_rpc_response(save, system_info, now_ts):
    season = _battle_pass_season(save, now_ts)
    if season is None:
        return encode_int(6, 1) + encode_int(7, 1) + encode_string(10, system_info)
    season_id = int(season["id"])
    exp_per_level = max(1, int(season.get("expLevel", 100)))
    max_level = max(1, int(season.get("maxLevel", 50)))
    exp_limit = max(1, exp_per_level * max_level)
    start_ts = _battle_pass_timestamp(season.get("startTime"))
    end_ts = _battle_pass_timestamp(season.get("endTime"))
    if end_ts <= now_ts:
        start_ts = max(0, int(now_ts) - 7 * 86400)
        end_ts = int(now_ts) + 30 * 86400
    progress = save.get("progress", {}) if isinstance(save.get("progress"), dict) else {}
    state = progress.get("battle_pass") if isinstance(progress.get("battle_pass"), dict) else {}
    exp = int(state.get("exp", 0))
    current_level = int(state.get("level", exp // exp_per_level + 1))
    owned_stages = {int(value) for value in state.get("purchased_stage_ids", [])}
    stages = [row for row in storage.load_master_rows("BattlePassSeasonStageMaster")
              if int(row.get("battlePassSeasonId", 0)) == season_id]
    stage_level = max(
        (int(row.get("stageLevel", 1)) for row in stages if int(row["id"]) in owned_stages),
        default=1,
    )
    claimed_keys = {str(v) for v in state.get("claimed_level_rewards", [])}
    level_by_key = {}
    if claimed_keys:
        region = int(season.get("region", 0))
        for row in storage.load_master_rows("BattlePassLevelMaster"):
            if int(row.get("region", 0)) == region:
                level_by_key[f"{season_id}:{int(row.get('stageId', 0))}:{int(row.get('expLevel', 0))}"] = int(row["id"])
    received_ids = [level_by_key[k] for k in claimed_keys if k in level_by_key]
    return (
        encode_int(1, season_id) +
        encode_int(2, stage_level) +
        encode_int(3, start_ts) +
        encode_int(4, end_ts) +
        encode_int(5, exp) +
        encode_int(6, exp_limit) +
        encode_int(7, int(state.get("weekly_exp", 0))) +
        encode_int(8, current_level) +
        b"".join(encode_int(9, rid) for rid in received_ids) +
        encode_string(10, system_info)
    )


def _receive_battle_pass_level_reward(request, save, uid, common_pb, system_info, now_ts, refresh_common):
    fields = [(field, value) for field, wire, value in protobuf_fields(request) if wire == 0]
    progress = save.setdefault("progress", {})
    state = progress.get("battle_pass")
    if not isinstance(state, dict):
        state = progress["battle_pass"] = {}
    season = _battle_pass_season(save, now_ts)
    if season is None:
        return encode_string(1, common_pb) + encode_int64_map(2, {}) + encode_string(3, system_info)

    season_id = int(season["id"])
    stages = [row for row in storage.load_master_rows("BattlePassSeasonStageMaster")
              if int(row.get("battlePassSeasonId", 0)) == season_id]
    stage_ids = {int(row["id"]) for row in stages}
    requested_stage = next((int(value) for _, value in fields if int(value) in stage_ids), 0)
    stage = next((row for row in stages if int(row["id"]) == requested_stage), None)
    if stage is None:
        stage = next((row for row in stages if int(row.get("stageLevel", 0)) == 1), None)
    level = next((int(value) for _, value in fields
                  if int(value) != requested_stage and 1 <= int(value) <= int(season.get("maxLevel", 0))), 0)
    try:
        if stage is None or level < 1:
            raise ValueError("unknown Battle Pass stage or level")
        stage_id = int(stage["id"])
        if (int(stage.get("stageLevel", 1)) > 1 and
                stage_id not in {int(value) for value in state.get("purchased_stage_ids", [])}):
            raise ValueError("premium Battle Pass stage is not owned")
        current_level = int(state.get("level", int(state.get("exp", 0)) //
                                            max(1, int(season.get("expLevel", 1))) + 1))
        if level > current_level:
            raise ValueError("Battle Pass level has not been reached")
        reward = next(row for row in storage.load_master_rows("BattlePassLevelMaster")
                      if int(row.get("region", 0)) == int(season.get("region", 0)) and
                      int(row.get("stageId", 0)) == stage_id and
                      int(row.get("expLevel", 0)) == level)
        claimed = state.setdefault("claimed_level_rewards", [])
        claim_key = f"{season_id}:{stage_id}:{level}"
        if claim_key in [str(value) for value in claimed]:
            rewards = {}
        else:
            rewards = _content_counts(reward.get("rewards", []))
            storage.apply_offline_rewards(save, rewards)
            claimed.append(claim_key)
            state["season_id"] = season_id
            storage.update_save_data({"progress": progress, **storage.offline_reward_updates(save)})
    except (KeyError, OSError, StopIteration, TypeError, ValueError) as error:
        storage.log(f"[!] Rejected BattlePass/ReceiveLevelRewardV1: {error}")
        return encode_string(1, common_pb) + encode_int64_map(2, {}) + encode_string(3, system_info)

    updated_common = refresh_common(common_pb, save, uid, now_ts)
    return (encode_string(1, updated_common) + encode_int64_map(2, rewards) +
            encode_string(3, system_info))


def _receive_level_reward(request, save, uid, common_pb, system_info, now_ts, refresh_common):
    fields = {field: value for field, wire, value in protobuf_fields(request) if wire == 0}
    reward_id = int(fields.get(1, 0))
    master = next((row for row in storage.load_master_rows("LevelRewardMaster")
                   if int(row["id"]) == reward_id), None)
    player_level = int(save.get("player", {}).get("level", 1))
    progress = save.setdefault("progress", {})
    claimed = progress.setdefault("claimed_level_rewards", [])
    if master and player_level >= int(master.get("requirePlayerLevel", 0)) and reward_id not in claimed:
        rewards = _content_counts(master.get("rewards", []))
        storage.apply_offline_rewards(save, rewards)
        claimed.append(reward_id)
        storage.update_save_data({"progress": progress, **storage.offline_reward_updates(save)})
    updated_common = refresh_common(common_pb, save, uid, now_ts)
    claimed_msgs = b"".join(
        encode_string(2, encode_string(1, str(uid)) + encode_int(2, int(cid)))
        for cid in claimed
    )
    return encode_string(1, updated_common) + claimed_msgs + encode_string(3, system_info)


def _receive_all_battle_pass_rewards(save, uid, common_pb, system_info, now_ts, refresh_common):
    progress = save.setdefault("progress", {})
    state = progress.setdefault("battle_pass", {})
    seasons = sorted(storage.load_master_rows("BattlePassSeasonMaster"), key=lambda row: int(row["id"]))
    season = seasons[0] if seasons else None
    if season is None:
        return encode_string(4, common_pb) + encode_string(5, system_info)
    season_id = int(season["id"])
    current_level = int(state.get("level", int(state.get("exp", 0)) //
                                        max(1, int(season.get("expLevel", 1))) + 1))
    owned_stages = {int(value) for value in state.get("purchased_stage_ids", [])}
    stage_levels = {int(row["id"]): int(row.get("stageLevel", 1))
                    for row in storage.load_master_rows("BattlePassSeasonStageMaster")
                    if int(row.get("region", 0)) == int(season.get("region", 0))}
    claimed = state.setdefault("claimed_level_rewards", [])
    claimed_set = {str(v) for v in claimed}
    total_rewards = {}
    received_ids = []
    for row in storage.load_master_rows("BattlePassLevelMaster"):
        if int(row.get("region", 0)) != int(season.get("region", 0)):
            continue
        stage_id = int(row.get("stageId", 0))
        level = int(row.get("expLevel", 0))
        if level > current_level:
            continue
        if stage_levels.get(stage_id, 1) > 1 and stage_id not in owned_stages:
            continue
        claim_key = f"{season_id}:{stage_id}:{level}"
        if claim_key in claimed_set:
            continue
        rw = _content_counts(row.get("rewards", []))
        for k, v in rw.items():
            total_rewards[k] = total_rewards.get(k, 0) + v
        claimed.append(claim_key)
        claimed_set.add(claim_key)
        received_ids.append(int(row["id"]))
    if total_rewards or received_ids:
        storage.apply_offline_rewards(save, total_rewards)
        state["season_id"] = season_id
        storage.update_save_data({"progress": progress, **storage.offline_reward_updates(save)})
    updated_common = refresh_common(common_pb, save, uid, now_ts)
    return (
        encode_int(1, season_id) +
        encode_int64_map(2, total_rewards) +
        b"".join(encode_int(3, rid) for rid in received_ids) +
        encode_string(4, updated_common) +
        encode_string(5, system_info)
    )


def _purchase_battle_pass_level(request, save, uid, common_pb, system_info, now_ts, refresh_common):
    fields = {field: int(value) for field, wire, value in protobuf_fields(request) if wire == 0}
    level_count = int(fields.get(1, 0))
    season = _battle_pass_season(save, now_ts)
    season_id = int(season["id"]) if season is not None else 0
    if season is None or level_count <= 0:
        return (encode_int(1, season_id) + encode_int(2, 0) +
                encode_string(3, common_pb) + encode_string(4, system_info))

    max_level = int(season.get("maxLevel", 0))
    exp_per_level = max(1, int(season.get("expLevel", 100)))
    progress = save.setdefault("progress", {})
    state = progress.get("battle_pass")
    if not isinstance(state, dict):
        state = {}
    current_level = int(state.get("level", int(state.get("exp", 0)) // exp_per_level + 1))
    target_level = current_level + level_count
    if target_level > max_level:
        storage.log(f"[!] Rejected BattlePass/PurchaseLevelV1 count={level_count}: exceeds maxLevel={max_level}")
        return (encode_int(1, season_id) + encode_int(2, 0) +
                encode_string(3, common_pb) + encode_string(4, system_info))

    unit_cost = _content_counts(season.get("purchaseCost", []))
    total_cost = {item_id: amount * level_count for item_id, amount in unit_cost.items() if amount > 0}
    working = copy.deepcopy(save)
    if total_cost and not _consume_contents(working, total_cost):
        storage.log(f"[!] Rejected BattlePass/PurchaseLevelV1 count={level_count}: insufficient currency")
        return (encode_int(1, season_id) + encode_int(2, 0) +
                encode_string(3, common_pb) + encode_string(4, system_info))

    save.clear()
    save.update(working)
    progress = save.setdefault("progress", {})
    state = progress.setdefault("battle_pass", {})
    state["season_id"] = season_id
    state["level"] = target_level
    state["exp"] = max(int(state.get("exp", 0)), (target_level - 1) * exp_per_level)
    storage.update_save_data({"progress": progress, **storage.offline_reward_updates(save)})
    updated_common = refresh_common(common_pb, save, uid, now_ts)
    return (encode_int(1, season_id) + encode_int(2, 1) +
            encode_string(3, updated_common) + encode_string(4, system_info))


def _record_login_day(save, now_ts):
    progress = save.setdefault("progress", {})
    state = progress.get("login_rewards")
    if not isinstance(state, dict):
        state = progress["login_rewards"] = {}
    today = datetime.fromtimestamp(now_ts, timezone.utc).date().isoformat()
    if state.get("last_login_date") != today:
        state["login_days"] = int(state.get("login_days", 0)) + 1
        state["last_login_date"] = today
        state.setdefault("claimed_reward_ids", [])
        storage.update_save_data({"progress": progress})
    return state


def _apply_login_rewards(save, rewards):
    characters = save.setdefault("characters", [])
    owned = {int(row.get("id", 0)) for row in characters}
    character_masters = {int(row["id"]): row for row in storage.load_master_rows("BattleCharacterMaster")}
    items = {}
    for item_id, count in rewards.items():
        character = character_masters.get(int(item_id))
        if character:
            if int(count) > 0 and int(item_id) not in owned:
                characters.append({
                    "id": int(item_id), "name": str(character.get("name", "")),
                    "level": int(character.get("initialLv", 1)),
                    "rank": int(character.get("initialRank", 1)),
                    "grade": int(character.get("initialGrade", 1)), "affinity": 0,
                    "unlocked": True, "suits": [0] * 7, "suit_buff_ids": [],
                    "activated_sub_rank_ids": [], "activated_character_panel_master_ids": [],
                })
        else:
            items[int(item_id)] = int(count)
    storage.apply_offline_rewards(save, items)


def _receive_login_reward(request, save, uid, common_pb, system_info, now_ts, refresh_common):
    fields = [(field, int(value)) for field, wire, value in protobuf_fields(request) if wire == 0]
    reward_rows = storage.load_master_rows("LoginRewardMaster")
    activities = {int(row["id"]): row for row in storage.load_master_rows("LoginActivityMaster")}
    activity_id = next((value for _, value in fields if value in activities), 0)
    if activity_id:
        max_day = max((int(row.get("day", 0)) for row in reward_rows
                       if int(row.get("loginActivityMasterId", 0)) == activity_id), default=0)
        day = next((value for _, value in fields if value != activity_id and 1 <= value <= max_day), 0)
        reward = next((row for row in reward_rows
                       if int(row.get("loginActivityMasterId", 0)) == activity_id and
                       int(row.get("day", 0)) == day), None)
        if reward is None:
            reward_id = next((value for _, value in fields
                              if any(int(row.get("id", 0)) == value and
                                     int(row.get("loginActivityMasterId", 0)) == activity_id
                                     for row in reward_rows)), 0)
            reward = next((row for row in reward_rows if int(row.get("id", 0)) == reward_id), None)
    else:
        reward_id = next((value for _, value in fields
                          if any(int(row.get("id", 0)) == value for row in reward_rows)), 0)
        reward = next((row for row in reward_rows if int(row.get("id", 0)) == reward_id), None)
        activity_id = int(reward.get("loginActivityMasterId", 0)) if reward else 0

    try:
        if not reward or activity_id not in activities:
            raise ValueError("unknown login reward")
        state = _record_login_day(save, now_ts)
        day = int(reward["day"])
        if day > int(state.get("login_days", 0)):
            raise ValueError("cumulative login day has not been reached")
        claimed = state.setdefault("claimed_reward_ids", [])
        reward_id = int(reward["id"])
        if reward_id in [int(value) for value in claimed]:
            rewards = {}
        else:
            rewards = _content_counts(reward.get("rewards", []))
            _apply_login_rewards(save, rewards)
            claimed.append(reward_id)
            storage.update_save_data({"progress": save["progress"],
                                      **storage.offline_reward_updates(save)})
    except (KeyError, OSError, TypeError, ValueError) as error:
        storage.log(f"[!] Rejected Activity/ReceiveLoginRewardV1: {error}")
        return encode_string(1, common_pb) + encode_int64_map(2, {}) + encode_string(3, system_info)

    updated_common = refresh_common(common_pb, save, uid, now_ts)
    return (encode_string(1, updated_common) + encode_int64_map(2, rewards) +
            encode_string(3, system_info))


def _master_activity_timestamp(value):
    try:
        return int(datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone(timedelta(hours=8))).timestamp())
    except (TypeError, ValueError, OverflowError):
        return 0


def _battle_activities_response(system_info, now_ts):
    response = []
    for row in storage.load_master_rows("BattleActivityMaster"):
        start = _master_activity_timestamp(row.get("startTime"))
        end = _master_activity_timestamp(row.get("endTime"))
        show_start = _master_activity_timestamp(row.get("showStartTime")) or start
        show_end = _master_activity_timestamp(row.get("showEndTime")) or end
        if not (start <= now_ts < end and show_start <= now_ts < show_end):
            continue
        activity = (
            encode_int(1, int(row["id"])) + encode_string(2, str(row.get("name", ""))) +
            encode_int(3, start) + encode_int(4, end) +
            encode_int(5, show_start) + encode_int(6, show_end)
        )
        response.append(encode_string(1, activity))
    return b"".join(response) + encode_string(2, system_info)


def _battle_activity_piot_response(request, system_info):
    activity_ids = repeated_ints(request, 1)
    activity_id = activity_ids[0] if activity_ids else 0
    response = []
    for row in storage.load_master_rows("BattleActivityPiotMaster"):
        if int(row.get("battleActivityMasterId", 0)) != activity_id:
            continue
        piot = (
            encode_string(1, MASTERDATA_VERSION) + encode_int(2, int(row["id"])) +
            encode_int(3, activity_id) + encode_string(4, str(row.get("plotName", ""))) +
            encode_int(5, int(row.get("sort", 0))) + encode_int(7, int(row.get("preBattleId", 0))) +
            b"".join(encode_string(8, str(value)) for value in row.get("requireCondition", [])) +
            b"".join(encode_string(90, str(value)) for value in row.get("rewards", []))
        )
        response.append(encode_string(1, piot))
    return b"".join(response) + encode_string(2, system_info)


def _battle_activity_battle_response(request, system_info):
    activity_ids = repeated_ints(request, 1)
    activity_id = activity_ids[0] if activity_ids else 0
    response = []
    for row in storage.load_master_rows("BattleActivityBattleMaster"):
        if int(row.get("battleActivityMasterId", 0)) != activity_id:
            continue
        battle = (
            encode_string(1, MASTERDATA_VERSION) + encode_int(2, int(row["id"])) +
            encode_int(30, activity_id) +
            (encode_string(40, str(row["battleName"])) if row.get("battleName") else b"") +
            encode_int(50, int(row.get("sort", 0))) + encode_int(51, int(row.get("stageId", 0))) +
            encode_int(52, int(row.get("stageType", 0))) + encode_int(53, int(row.get("questId", 0))) +
            encode_int(60, int(row.get("battleId", 0))) +
            encode_int(65, int(row.get("battleId_repeat", 0))) +
            encode_int(70, int(row.get("prePiotId", 0))) +
            b"".join(encode_string(80, str(value)) for value in row.get("requireCondition", [])) +
            b"".join(encode_string(90, str(value)) for value in row.get("rewards", [])) +
            encode_int(100, int(row.get("battleType", 0))) +
            b"".join(encode_string(110, str(value)) for value in row.get("consume", [])) +
            b"".join(encode_int(120, int(value)) for value in row.get("dropId", []))
        )
        response.append(encode_string(1, battle))
    return b"".join(response) + encode_string(2, system_info)


def _user_battle_activity_info_response(common_pb, system_info):
    return (encode_string(7, system_info) + encode_string(10, common_pb))


def _battle_achievement_response(request, save, uid, system_info, now_ts):
    stored = save.get("progress", {}).get("battle_achievements", {})
    player = save.get("player", {})
    created_at = int(player.get("create_time", 1688140800))
    master_ids = {int(row["id"]) for row in storage.load_master_rows("BattleAchievementMaster")}
    response = []
    for stage_id in repeated_ints(request, 1):
        state = stored.get(str(stage_id))
        if isinstance(state, list):
            achievements = [int(value) for value in state]
            star_num = len(set(achievements).intersection((1, 2, 3)))
        elif isinstance(state, dict):
            stars = [int(value) for value in state.get("stars", [])]
            achievements = [int(value) for value in state.get("achievements", [])
                            if int(value) in master_ids]
            if not state.get("achievements"):
                achievements = stars
            star_num = int(state.get("star_num", len(set(stars))))
        else:
            continue
        achievement = (
            encode_string(1, str(uid)) + encode_int(2, stage_id) +
            b"".join(encode_int(3, value) for value in achievements) +
            encode_int(4, star_num) +
            encode_int(91, int(state.get("created_at", created_at) if isinstance(state, dict) else created_at)) +
            encode_int(92, int(state.get("updated_at", now_ts) if isinstance(state, dict) else now_ts))
        )
        response.append(encode_string(1, achievement))
    return b"".join(response) + encode_string(2, system_info)
