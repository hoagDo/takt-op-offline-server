import grpc

from explore_server import handle_explore_rpc
from gacha_server import handle_gacha_rpc
from offline_roster import OFFLINE_CHARACTER_IDS, client_character_id
from .config import MASTERDATA_VERSION, server_timestamp
from .protocol import (BOOTSTRAP_COMMON_KEY, battle_characters_response, battle_deck_attrs_response, encode_int, encode_int64_map,
                       encode_player_target, encode_string, encode_varint, pack, protobuf_fields, repeated_ints, unpack)

from . import storage
from .storage import load_save_data
from .rpc_shared import _content_counts, _consume_contents
from .rpc_player import (
    _activate_character_panel, _common_badges_proto, _common_decks_proto, _common_equipments_proto,
    _common_keywords_proto, _common_phonemes_proto, _common_player_items,
    _convert_gem_to_stone, _engage_character, _equipment_decompose, _equipment_fit,
    _equipment_grade_up, _equipment_level_up, _equipment_lock,
    _equipment_rank_up, _equipment_wake_up, _equipment_wake_up_response,
    _migrate_legacy_equipment_items, _owned_profile_asset_ids, _phoneme_buff_gacha,
    _phoneme_buff_gacha_confirm, _phoneme_construct, _phoneme_construct_confirm,
    _phoneme_decompose, _phoneme_delete_buff, _phoneme_equip, _phoneme_equip_buff,
    _phoneme_grade_up, _phoneme_level_up, _phoneme_set_lock,
    _player_equipment_message, _player_phoneme_message, _exchange_equipment,
    _phoneme_suit, _rank_up_v2, _set_character_skills, _set_deck, _set_player_name, _set_profile_asset, _shop_purchase,
    _set_profile_badges_v1, _set_profile_badges_v2, _set_profile_deck,
    _set_adv_location, _set_disguise, _set_profile_home_background, _set_profile_icon, _purchase_stamina,
    _rank_up_v1, _use_battle_character_exp,
    _use_item, _wallet_cancel_bill, _wallet_claim_bill, _wallet_proto,
)
from .rpc_bond import (
    _bond_attribute_proto, _bond_get_battle_character_data, _bond_get_data,
    _bond_improve_attribute_plate, _bond_level, _bond_record, _bond_unlock_attribute,
    _bond_unlock_info, _common_bonds_proto, _give_gift, _memory_quest_finish, _memory_quest_finish_skip,
    _memory_quest_get_data, _memory_quest_receive_chapter_reward_contents,
    _memory_quest_start_battle, _player_bond_proto, _receive_bond_level_reward,
    _private_talk_use_keyword as _private_talk_use_keyword_impl,
)
from .rpc_battle import (
    _build_chapter_status_messages,
    _claim_chapter_first_clear_rewards, _crusade_character_master_ids,
    _crusade_can_move, _crusade_character_statuses, _crusade_event_id,
    _crusade_event_ids, _crusade_event_master, _crusade_event_proto,
    _crusade_event_resolution, _crusade_map_info, _crusade_map_nodes,
    _crusade_team_ids, _mark_chapter_first_clear_rewards_handled,
    _record_chapter_flag, _record_current_section, _record_finished_section,
    _settle_battle, _unlock_chapter,
)
from .rpc_mission import (
    _activity_checkin_status_response, _activity_get_all_checkin_rewards_response,
    _activity_mission_rpc_response,
    _level_reward_status_response, _battle_activities_response,
    _battle_activity_battle_response, _battle_activity_piot_response,
    _battle_achievement_response, _battle_pass_rpc_response,
    _daily_quest_finish, _daily_quest_get_available_response, _daily_quest_get_today_response,
    _daily_quest_start, _daily_quest_start_sweep, _daily_quest_sweep_finish, _daily_quest_sweep_status,
    _login_activity_response, _monthly_checkin_rpc_response,
    _master_activity_timestamp, _mission_points_proto, _mission_rpc_response,
    _purchase_battle_pass_level,
    _receive_all_battle_pass_rewards, _receive_battle_pass_level_reward,
    _receive_level_reward, _receive_login_reward, _receive_mission_rewards,
    _receive_point_mission_rewards, _record_login_day, _record_mission_progress,
    _user_battle_activity_info_response,
)
from .rpc_mail import _claim_mail_rewards, _local_mails, _player_mail_proto, _read_mail
from .rpc_minigame import handle_minigame_rpc
from .rpc_underground import (
    _underground_conditions_met, _underground_event_message,
    _underground_finish_battle as _underground_finish_battle_impl,
    _underground_finish_event, _underground_finished_event_ids,
    _underground_claim_event as _underground_claim_event_impl,
    _underground_profile_message, _underground_rpc_response,
    _underground_section_messages, _underground_start_battle, _underground_start_chapter,
    _underground_start_section,
)

# gacha_server and explore_server receive these storage hooks through globals().
def apply_offline_rewards(save, *reward_sets):
    return storage.apply_offline_rewards(save, *reward_sets)


def load_master_rows(name):
    return storage.load_master_rows(name)


def log(message):
    return storage.log(message)


def offline_reward_updates(save):
    return storage.offline_reward_updates(save)


def update_save_data(new_data):
    return storage.update_save_data(new_data)

# shortcut: Crusade context is process-local; persist it if a session must survive server restarts.
_crusade_runtime = {}


def _refresh_common_pb(common_pb, save, uid, now_ts):
    refreshed_fields = {2, 3, 4, 5, 8, 24, 25, 32, 34, 36}
    preserved = bytearray()
    for field, wire, value in protobuf_fields(common_pb):
        if field in refreshed_fields:
            continue
        if wire == 0:
            preserved.extend(encode_int(field, value))
        elif wire == 2:
            preserved.extend(encode_string(field, value))
        else:
            preserved.extend(encode_varint((field << 3) | wire) + value)
    return bytes(preserved) + (
        _common_player_items(save, uid, now_ts) +
        battle_characters_response(save.get("characters", []), uid, now_ts) +
        _common_equipments_proto(save, uid, now_ts) +
        encode_string(5, _wallet_proto(save.get("player", {}))) +
        _common_bonds_proto(save, uid, now_ts) +
        _common_decks_proto(save, uid, now_ts) +
        _common_keywords_proto(save, uid, now_ts) +
        _common_phonemes_proto(save, uid, now_ts) +
        encode_string(34, _monthly_pass_info_proto(save, uid)) +
        encode_string(36, b"")
    )


def _monthly_pass_info_proto(save, uid):
    state = save.get("progress", {}).get("monthly_pass", {})
    if not isinstance(state, dict):
        state = {}

    def sint64(field, value):
        value = int(value)
        return encode_varint((field << 3) | 0) + encode_varint((value << 1) ^ (value >> 63))

    return (encode_string(1, str(uid)) +
            sint64(2, state.get("last_received_at", 0)) +
            sint64(3, state.get("expire_at", 0)) +
            sint64(4, state.get("created_at", 0)) +
            sint64(5, state.get("updated_at", 0)))


def _private_talk_use_keyword(request, save, uid, common_pb, system_info, now_ts):
    return _private_talk_use_keyword_impl(request, save, uid, common_pb, system_info, now_ts, _refresh_common_pb)


def _underground_finish_battle(request, save, uid, common_pb, system_info, now_ts):
    return _underground_finish_battle_impl(request, save, uid, common_pb, system_info, now_ts, _refresh_common_pb)


def _underground_claim_event(request, save, uid, common_pb, system_info, now_ts):
    return _underground_claim_event_impl(request, save, uid, common_pb, system_info, now_ts, _refresh_common_pb)


def _scene_data_response(save):
    scene_data = save.get("progress", {}).get("scene_data", {})
    maps = scene_data.get("been_map_list", []) if isinstance(scene_data, dict) else []
    return b"".join(encode_string(1, value) for value in maps if isinstance(value, str))


def _receive_scene_data(request, save):
    progress = save.setdefault("progress", {})
    scene_data = progress.get("scene_data")
    if not isinstance(scene_data, dict):
        scene_data = {}
    old_maps = scene_data.get("been_map_list", [])
    if not isinstance(old_maps, list):
        old_maps = []
    maps = list(dict.fromkeys(value for value in old_maps
                              if isinstance(value, str) and value and len(value) <= 256))[:4096]
    known = set(maps)
    for field, wire, value in protobuf_fields(request):
        if field != 1 or wire != 2:
            continue
        try:
            map_label = value.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if map_label and len(map_label) <= 256 and map_label not in known and len(maps) < 4096:
            known.add(map_label)
            maps.append(map_label)
    if maps != old_maps:
        scene_data["been_map_list"] = maps
        progress["scene_data"] = scene_data
        storage.update_save_data({"progress": progress})
    return encode_int(1, 1)


class TakashoGenericRpcHandler(grpc.GenericRpcHandler):
    def service(self, handler_call_details):
        method = handler_call_details.method
        storage.log(f"[gRPC REQUEST] Incoming RPC: {method}")

        def handle_unary(request_bytes, context):
            storage.log(f"[gRPC EXECUTE] {method} (Payload bytes: {len(request_bytes)}) Hex: {request_bytes.hex()}")
            decrypted_req = b""
            try:
                if len(request_bytes) >= 32 and len(request_bytes) % 16 == 0:
                    decrypted_req = unpack(request_bytes, BOOTSTRAP_COMMON_KEY)
                    storage.log(f"[gRPC DECRYPTED] {method} ({len(decrypted_req)} bytes): {decrypted_req.hex()}")
            except Exception as e:
                storage.log(f"[gRPC UNPACK FAILED] {method}: {e}")

            save = load_save_data()
            player = save.get("player", {})
            progress = save.get("progress", {})
            uid = player.get("uid", "10001")
            name = player.get("name", "Conductor")
            now_ts = server_timestamp()
            if method.endswith(".Login/LoginV1"):
                _record_login_day(save, now_ts)
            use_item_rewards = {}
            battle_character_delta = 0
            equipment_rank_deleted = None
            equipment_wake_up_deleted = None
            equipment_decompose_deleted = None
            phoneme_level_up_deleted = None
            phoneme_level_up_delta = 0
            phoneme_decompose_deleted = None
            phoneme_decompose_rewards = {}
            engage_result = (False, 0)
            if method.endswith(".Player/SetNameV1") and _set_player_name(decrypted_req, player):
                name = player["name"]
            elif method.endswith(".Player/SetDeckV1"):
                _set_deck(decrypted_req, save, now_ts)
            elif method.endswith(".Player/SetProfileIconV1"):
                _set_profile_icon(decrypted_req, save)
            elif method.endswith(".Player/SetProfileIconFrameV1"):
                _set_profile_asset(decrypted_req, save, "IconFrameMaster", "owned_icon_frames",
                                   "frame_id", "SetProfileIconFrameV1")
            elif method.endswith(".Player/SetProfileBackgroundV1"):
                _set_profile_asset(decrypted_req, save, "BackgroundMaster", "owned_backgrounds",
                                   "background_id", "SetProfileBackgroundV1")
            elif method.endswith(".Player/SetProfileOwnBackgroundIdV1"):
                _set_profile_home_background(decrypted_req, save)
            elif method.endswith(".Player/SetProfileBadgeV1"):
                _set_profile_badges_v1(decrypted_req, save)
            elif method.endswith(".Player/SetProfileBadgeV2"):
                _set_profile_badges_v2(decrypted_req, save)
            elif method.endswith(".Player/SetProfileDeckV1"):
                _set_profile_deck(decrypted_req, save)
            elif method.endswith(".Player/SetDisguiseV1"):
                _set_disguise(decrypted_req, save, now_ts)
            elif method.endswith(".Player/SetAdvLocationV1"):
                _set_adv_location(decrypted_req, save)
            elif method.endswith(".Player/UseItemV1"):
                use_item_rewards = _use_item(decrypted_req, save, now_ts)
            elif method.endswith(".BattleCharacter/UseExpItemV1"):
                battle_character_delta = _use_battle_character_exp(decrypted_req, save)
            elif method.endswith(".BattleCharacter/RankUpV1"):
                _rank_up_v1(decrypted_req, save, now_ts)
            elif method.endswith(".BattleCharacter/RankUpV2"):
                _rank_up_v2(decrypted_req, save)
            elif method.endswith(".BattleCharacter/ActivatePanelV1"):
                _activate_character_panel(decrypted_req, save)
            elif method.endswith(".BattleCharacter/SetSkillsV1"):
                _set_character_skills(decrypted_req, save, now_ts)
            elif method.endswith(".BattleCharacter/EngagedV1"):
                engage_result = _engage_character(decrypted_req, save, now_ts)
            elif method.endswith(".Equipment/LevelUpV1"):
                equipment_level_delta = _equipment_level_up(decrypted_req, save, now_ts)
            elif method.endswith(".Equipment/GradeUpV1"):
                _equipment_grade_up(decrypted_req, save, now_ts)
            elif method.endswith(".Equipment/RankUpV1"):
                equipment_rank_deleted = _equipment_rank_up(decrypted_req, save, now_ts)
            elif method.endswith(".Equipment/WakeUpV1"):
                _migrate_legacy_equipment_items(save)
                equipment_wake_up_deleted = _equipment_wake_up(decrypted_req, save)
            elif method.endswith(".Equipment/FitV1"):
                _equipment_fit(decrypted_req, save)
            elif method.endswith(".Equipment/LockV1"):
                _equipment_lock(decrypted_req, save, now_ts)
            elif method.endswith(".Equipment/DecomposeV1"):
                equipment_decompose_deleted = _equipment_decompose(decrypted_req, save)
            elif method.endswith(".Phoneme/EquipV1"):
                _phoneme_equip(decrypted_req, save)
            elif method.endswith(".Phoneme/EquipSuit"):
                _phoneme_suit(decrypted_req, save)
            elif method.endswith(".Phoneme/UnEquipSuit"):
                _phoneme_suit(decrypted_req, save, equip=False)
            elif method.endswith(".Phoneme/LevelUpV1"):
                phoneme_level_up_deleted, phoneme_level_up_delta = _phoneme_level_up(decrypted_req, save, now_ts)
            elif method.endswith(".Phoneme/GradeUpV1"):
                _phoneme_grade_up(decrypted_req, save, now_ts)
            elif method.endswith(".Phoneme/LockV1"):
                _phoneme_set_lock(decrypted_req, save, True, now_ts)
            elif method.endswith(".Phoneme/UnLockV1"):
                _phoneme_set_lock(decrypted_req, save, False, now_ts)
            elif method.endswith(".Phoneme/DecomposeV1"):
                phoneme_decompose_deleted, phoneme_decompose_rewards = _phoneme_decompose(decrypted_req, save)
            elif method.endswith(".Phoneme/ConstructV1"):
                _phoneme_construct(decrypted_req, save, now_ts)
            elif method.endswith(".Phoneme/ConstructConfirmV1"):
                _phoneme_construct_confirm(decrypted_req, save, now_ts)
            elif method.endswith(".Phoneme/BuffGachaV1"):
                _phoneme_buff_gacha(decrypted_req, save, now_ts)
            elif method.endswith(".Phoneme/BuffGachaConfirmV1"):
                _phoneme_buff_gacha_confirm(decrypted_req, save, now_ts)
            elif method.endswith(".Phoneme/EquipBuffV1"):
                _phoneme_equip_buff(decrypted_req, save, now_ts)
            elif method.endswith(".Phoneme/DeleteBuffV1"):
                _phoneme_delete_buff(decrypted_req, save, now_ts)
            mission_point_response = None
            if method.endswith(".Mission/ReceivePointMissionRewardsV1"):
                mission_point_response = _receive_point_mission_rewards(decrypted_req, save, uid, now_ts)
            gem_conversion_response = None
            if method.endswith(".Shop/ConvertGemToStone"):
                gem_conversion_response = _convert_gem_to_stone(decrypted_req, save)
            level = player.get("level", 60)
            first_section_clear = False
            if method.endswith((".Pve/StartSectionV1", ".Pve/UpdateSectionV1")):
                _record_current_section(decrypted_req, save)
                progress = save.get("progress", {})
            elif method.endswith(".Pve/FinishSectionV1"):
                first_section_clear = _record_finished_section(decrypted_req, save)
                progress = save.get("progress", {})
            elif method.endswith(".Pve/UnlockChapterV1"):
                _unlock_chapter(decrypted_req, save)
                progress = save.get("progress", {})

            rewards = {}
            successful = False
            first_clear = False
            mail_rows, mail_rewards = [], {}
            if method.endswith(".Pve/FinishBattleV1"):
                successful, rewards, first_clear = _settle_battle(decrypted_req, save)
                if successful:
                    _record_mission_progress(save, now_ts)
            elif method.endswith((".Mail/GetMails", ".Mail/GetMailsV1")):
                mail_rows = _local_mails(save, uid, now_ts)
            elif method.endswith((".Mail/OpenMail", ".Mail/OpenMailV1")):
                mail_rows = _read_mail(decrypted_req, save, uid, now_ts)
            elif method.endswith((".Mail/ReceiveRewards", ".Mail/ReceiveRewardsV1")):
                mail_rows, mail_rewards = _claim_mail_rewards(decrypted_req, save, uid, now_ts)
            elif method.endswith((".Mail/ReceiveAllRewards", ".Mail/ReceiveAllRewardsV1")):
                mail_rows, mail_rewards = _claim_mail_rewards(decrypted_req, save, uid, now_ts, claim_all=True)

            # Takasho.Schema.Score.ResourceCn.System.V1.SystemInfo:
            # Field 1: Maintenance (message, omit when false)
            # Field 2: ServerTime (int64)
            # Field 4: ServerTimezone (int64 = 8 for UTC+8)
            # Field 9: Shutdown (bool = 0)
            system_info = (
                encode_int(2, now_ts) +
                encode_int(4, 8) +
                encode_int(9, 0)
            )

            # Common Player message
            profile_icon_id = client_character_id(int(player.get("avatar_id", 1001)))
            profile_icon_frame = int(player.get("frame_id", 112000001))
            if profile_icon_frame == 1:
                profile_icon_frame = 112000001
            created_at = int(player.get("create_time", 1688140800))
            owned_profile_assets = _owned_profile_asset_ids(player)
            profile_decks_pb = b"".join(
                encode_string(10, encode_int(1, client_character_id(int(character_id))))
                for character_id in player.get("profile_deck", [])[:4]
                if int(character_id) > 0
            )
            profile_badges_pb = b"".join(encode_int(61, int(badge_id))
                                           for badge_id in player.get("profile_badges", []))
            profile_badge_list_pb = b"".join(
                encode_string(162, encode_int(1, int(badge["id"])) +
                              encode_string(2, str(badge.get("x", ""))) +
                              encode_string(3, str(badge.get("y", ""))))
                for badge in player.get("profile_badge_list", [])
            )
            player_pb = (
                encode_string(1, str(uid)) +
                encode_int(2, int(player.get("exp", 999999))) +
                encode_int(5, profile_icon_id) +
                encode_int(6, profile_icon_frame) +
                b"".join(encode_int(7, frame_id) for frame_id in owned_profile_assets["owned_icon_frames"]) +
                encode_int(8, int(player.get("background_id", 0))) +
                b"".join(encode_int(9, background_id) for background_id in owned_profile_assets["owned_backgrounds"]) +
                profile_decks_pb +
                profile_badges_pb +
                profile_badge_list_pb +
                encode_int(21, int(player.get("stamina", 999))) +
                encode_int(22, int(player.get("stamina_updated_time", now_ts))) +
                encode_int(72, int(player.get("home_background_id", 0))) +
                encode_string(31, str(name)) +
                (encode_string(51, str(player["adv_location"])) if player.get("adv_location") else b"") +
                encode_int(91, created_at) +
                encode_int(92, now_ts)
            )
            backgrounds_pb = b"".join(
                encode_string(39, encode_string(1, str(uid)) + encode_int(2, background_id) +
                              encode_int(91, created_at) + encode_int(92, now_ts))
                for background_id in owned_profile_assets["owned_backgrounds"]
            )
            icon_frames_pb = b"".join(
                encode_string(40, encode_string(1, str(uid)) + encode_int(2, frame_id) +
                              encode_int(91, created_at) + encode_int(92, now_ts))
                for frame_id in owned_profile_assets["owned_icon_frames"]
            )
            badges_pb = _common_badges_proto(save, uid, now_ts)

            # Common Wallet message
            wallet_pb = _wallet_proto(player)

            # Common TutorialInfo message (features 1..100 unlocked/completed)
            feature_ids_pb = b"".join(encode_int(3, i) for i in range(1, 101))
            tutorial_pb = (
                encode_string(1, str(uid)) +
                encode_int(2, 999) +
                feature_ids_pb
            )

            # Return the current unlocked chapter and only mark explicit clears as completed.
            chapter_status_messages = _build_chapter_status_messages(progress, uid)
            chapters_pb = b"".join(encode_string(21, msg) for msg in chapter_status_messages)

            # Common BattleCharacters list
            chars_pb = battle_characters_response(save.get("characters", []), uid, now_ts)
            _migrate_legacy_equipment_items(save)
            keywords_pb = _common_keywords_proto(save, uid, now_ts)

            # CommonResponse: 25=Keywords, 28=Badges, 39=Backgrounds, 40=IconFrames.
            common_pb = (
                encode_string(1, player_pb) +
                _common_player_items(save, uid, now_ts) +
                chars_pb +
                _common_equipments_proto(save, uid, now_ts) +
                encode_string(5, wallet_pb) +
                encode_string(6, tutorial_pb) +
                _common_bonds_proto(save, uid, now_ts) +
                _common_phonemes_proto(save, uid, now_ts) +
                _common_decks_proto(save, uid, now_ts) +
                chapters_pb +
                keywords_pb +
                backgrounds_pb +
                icon_frames_pb +
                badges_pb +
                encode_string(34, _monthly_pass_info_proto(save, uid)) +
                encode_string(36, b"")
            )

            # BattleCharacters available list
            avail_chars_pb = b""
            for c in save.get("characters", []):
                cid = client_character_id(c.get("id", 1001))
                avail_chars_pb += encode_int(1, int(cid))
            if not avail_chars_pb:
                for cid in OFFLINE_CHARACTER_IDS.values():
                    avail_chars_pb += encode_int(1, int(cid))

            # PlayerExplore:
            # Field 2: player_id, 11: energy, 12: current_battle_characters, 31: homepage_show_character, 37: unlocked_scenes, 91: created_at, 92: updated_at
            explore_pb = (
                encode_string(2, str(uid)) +
                encode_int(11, 100) +
                encode_int(12, client_character_id(1001)) +
                encode_int(31, client_character_id(1001)) +
                encode_int(37, 1) +
                encode_int(91, 1688140800) +
                encode_int(92, now_ts)
            )

            # Response crafting based on verified Protobuf schema
            if "Authorize" in method:
                # SystemAuthorizeCnV1.Types.Response (TypeDef 4682):
                # Field 1: session_token (string), Field 2: player_id (string)
                resp = (
                    encode_string(1, "OFFLINE_SESSION_TOKEN_10001") +
                    encode_string(2, str(uid))
                )
            elif "AdjustServerTime" in method or "ServerTime" in method:
                # ServerTimePingResponse: 1: server_timestamp_utc (now), 2: drift
                resp = encode_int(1, now_ts) + encode_int(2, 0)
            elif "Shutdown" in method:
                # Takasho.Schema.Score.PlayerApi.ShutdownV1.Types.Response (TypeDef 4122)
                # Field 1: shutdown_enable = False (0)
                resp = (
                    encode_int(1, 0) +
                    encode_int(2, 0) +
                    encode_int(3, 0) +
                    encode_int(4, 0)
                )
            elif method.endswith("/LoginV1"):
                # Takasho.Schema.Score.PlayerApi.LoginV1.Types.Response:
                # Field 4: is_new_player = False, Field 11: common, Field 12: system, Field 13: h5_announcement_url
                resp = (
                    encode_int(4, 0) +
                    encode_string(11, common_pb) +
                    encode_string(12, system_info) +
                    encode_string(13, "https://lcx-prod-dot-score.mobage.world/announcement")
                )
            elif "PopGift" in method:
                # PopGiftGetListV1.Types.Response:
                # Field 3: system
                resp = encode_string(3, system_info)
            elif method.endswith(".LoginActivity/GetLoginActivityV1"):
                resp = _login_activity_response(save, system_info, now_ts)
            elif method.endswith((".Mail/GetMails", ".Mail/GetMailsV1")):
                resp = (b"".join(encode_string(1, _player_mail_proto(mail, uid))
                                for mail in mail_rows) + encode_string(2, system_info))
            elif method.endswith((".Mail/OpenMail", ".Mail/OpenMailV1")):
                resp = (b"".join(encode_string(1, _player_mail_proto(mail, uid))
                                for mail in mail_rows) + encode_string(2, system_info))
            elif method.endswith((".Mail/ReceiveRewards", ".Mail/ReceiveRewardsV1",
                                  ".Mail/ReceiveAllRewards", ".Mail/ReceiveAllRewardsV1")):
                resp = (
                    b"".join(encode_string(1, _player_mail_proto(mail, uid))
                             for mail in mail_rows) +
                    encode_int64_map(2, mail_rewards) +
                    encode_string(11, common_pb) + encode_string(12, system_info)
                )
            elif method.endswith(".Activity/GetCheckInStatusV1"):
                resp = _activity_checkin_status_response(decrypted_req, save, uid, system_info, now_ts)
            elif method.endswith(".Activity/GetAllCheckInRewardsV1"):
                resp = _activity_get_all_checkin_rewards_response(
                    decrypted_req, uid, common_pb, system_info)
            elif method.endswith(".Activity/GetLevelRewardStatusV1"):
                resp = _level_reward_status_response(save, system_info)
            elif method.endswith(".Activity/ReceiveLevelRewardV1"):
                resp = _receive_level_reward(decrypted_req, save, uid, common_pb,
                                             system_info, now_ts, _refresh_common_pb)
            elif method.endswith(".Activity/ReceiveLoginRewardV1"):
                resp = _receive_login_reward(decrypted_req, save, uid, common_pb,
                                             system_info, now_ts, _refresh_common_pb)
            elif method.endswith(".Activity/GetMissionStatusV1"):
                resp = _activity_mission_rpc_response(decrypted_req, save, uid, system_info, now_ts)
            elif method.endswith(".Activity/ReceiveMissionRewardsV1"):
                resp = _receive_mission_rewards(decrypted_req, save, uid, common_pb, system_info,
                                                now_ts, _refresh_common_pb, receive_all=False)
            elif method.endswith(".Activity/ReceiveAllMissionRewardsV1"):
                resp = _receive_mission_rewards(decrypted_req, save, uid, common_pb, system_info,
                                                now_ts, _refresh_common_pb, receive_all=True)
            elif method.endswith(".Questionnaire/GetQuestionnairesV1"):
                # The client stores an empty GlobalQuestionnairesWithUrls list when field 1 is absent.
                resp = encode_string(2, system_info)
            elif method.endswith(".BattleActivity/GetBattleActivities"):
                resp = _battle_activities_response(system_info, now_ts)
            elif method.endswith(".BattleActivity/GetBattleActivityPiotConfig"):
                resp = _battle_activity_piot_response(decrypted_req, system_info)
            elif method.endswith(".BattleActivity/GetBattleActivityBattleConfig"):
                resp = _battle_activity_battle_response(decrypted_req, system_info)
            elif method.endswith(".BattleActivity/GetUserBattleActivityInfo"):
                resp = _user_battle_activity_info_response(common_pb, system_info)
            elif method.endswith(".BattleAchievement/GetV1"):
                resp = _battle_achievement_response(decrypted_req, save, uid, system_info, now_ts)
            elif "Activity" in method:
                # OpActivityGetAvailableV1.Types.Response:
                # Field 10: system, Field 11: domain
                resp = (
                    encode_string(10, system_info) +
                    encode_string(11, "https://lcx-prod-dot-score.mobage.world")
                )
            elif ".Gacha/" in method:
                resp = handle_gacha_rpc(method, decrypted_req, save, uid, common_pb,
                                        system_info, now_ts, globals())
            elif method.endswith(".Crusade/GetTeamInfoV1"):
                members = _crusade_character_statuses(save)
                resp = (b"".join(encode_string(1, member) for member in members) +
                        encode_string(2, system_info))
            elif method.endswith(".Crusade/SetDeckV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req)
                                  if wire == 0}
                type_id = int(request_fields.get(1, 1001))
                selected = repeated_ints(decrypted_req, 2)
                owned = set(_crusade_character_master_ids(save))
                if len(selected) == len(set(selected)) and all(character_id in owned for character_id in selected):
                    progress.setdefault("crusade_teams", {})[str(type_id)] = selected
                    storage.update_save_data({"progress": progress})
                else:
                    storage.log("[!] Rejected Crusade/SetDeckV1: duplicate or unowned Musicart")
                crusade = save.get("progress", {}).get("crusade", {})
                current_type, env_id, node_id = _crusade_runtime.get(
                    uid, (int(crusade.get("type_id", type_id)),
                          int(crusade.get("environment_id", 101)),
                          int(crusade.get("current_node", 0)))
                )
                _, player_crusade = _crusade_map_info(
                    uid, current_type, env_id, now_ts, node_id, save,
                    status=2 if node_id else 1,
                    event_id=int(crusade.get("current_event", 0)),
                )
                resp = encode_string(1, player_crusade) + encode_string(2, system_info)
            elif method.endswith(".Crusade/GetInfoV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req) if wire == 0}
                type_id, env_id = int(request_fields.get(1, 1001)), int(request_fields.get(2, 101))
                crusade = save.get("progress", {}).get("crusade", {})
                node_id = int(crusade.get("current_node", 0))
                _crusade_runtime[uid] = (type_id, env_id, node_id)
                info, _ = _crusade_map_info(
                    uid, type_id, env_id, now_ts, node_id, save, status=1,
                    event_id=int(crusade.get("current_event", 0)),
                )
                resp = encode_string(1, info) + encode_int(2, env_id) + encode_string(3, system_info)
            elif method.endswith(".Crusade/EnterV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req) if wire == 0}
                type_id, env_id = int(request_fields.get(1, 1001)), int(request_fields.get(2, 101))
                progress = save.setdefault("progress", {})
                crusade = progress.get("crusade")
                changed = not isinstance(crusade, dict)
                if changed:
                    crusade = progress["crusade"] = {}
                if (crusade.get("type_id", type_id) != type_id or
                        crusade.get("environment_id", env_id) != env_id):
                    crusade.update(current_node=0, current_event=0,
                                   type_id=type_id, environment_id=env_id)
                    changed = True
                for key, value in (("current_node", 0), ("current_event", 0),
                                   ("treasures", []), ("type_id", type_id),
                                   ("environment_id", env_id)):
                    if key not in crusade:
                        crusade[key] = value
                        changed = True
                if not isinstance(crusade.get("treasures"), list):
                    crusade["treasures"] = []
                    changed = True
                node_id = int(crusade["current_node"])
                event_id = int(crusade["current_event"])
                if changed:
                    storage.update_save_data({"progress": progress})
                _crusade_runtime[uid] = (type_id, env_id, node_id)
                info, _ = _crusade_map_info(
                    uid, type_id, env_id, now_ts, node_id, save, status=1, event_id=event_id
                )
                resp = encode_string(1, info) + encode_string(2, common_pb) + encode_string(3, system_info)
            elif method.endswith(".Crusade/StartEventV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req) if wire == 0}
                crusade = save.setdefault("progress", {}).setdefault("crusade", {})
                type_id = int(request_fields.get(2, crusade.get("type_id", 1001)))
                current_type, env_id, runtime_node = _crusade_runtime.get(
                    uid, (type_id, int(crusade.get("environment_id", 101)),
                          int(crusade.get("current_node", 0)))
                )
                node_id = int(crusade.get("current_node", runtime_node))
                event_id = int(request_fields.get(1, crusade.get("current_event", 0) or
                                                  _crusade_event_id(node_id)))
                event_ids = set(_crusade_event_ids(node_id))
                event = _crusade_event_master(event_id)
                event_data = b""
                if event and event_id in event_ids:
                    crusade.update(type_id=current_type, environment_id=env_id,
                                   current_node=node_id, current_event=event_id)
                    storage.update_save_data({"progress": save["progress"]})
                    event_data = _crusade_event_proto(event)
                else:
                    storage.log(f"[!] Rejected Crusade/StartEventV1 event {event_id} at node {node_id}")
                _crusade_runtime[uid] = (current_type, env_id, node_id)
                _, info = _crusade_map_info(uid, current_type, env_id, now_ts, node_id, save,
                                             status=5, event_id=event_id if event_data else 0)
                resp = (encode_string(1, info) + encode_string(2, system_info) +
                        (encode_string(3, event_data) if event_data else b"") +
                        encode_string(4, common_pb))
            elif method.endswith(".Crusade/FinishEventV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req) if wire == 0}
                crusade = save.setdefault("progress", {}).setdefault("crusade", {})
                type_id = int(request_fields.get(2, crusade.get("type_id", 1001)))
                current_type, env_id, runtime_node = _crusade_runtime.get(
                    uid, (type_id, int(crusade.get("environment_id", 101)),
                          int(crusade.get("current_node", 0)))
                )
                node_id = int(crusade.get("current_node", runtime_node))
                event_id = int(crusade.get("current_event", 0) or _crusade_event_id(node_id))
                event = _crusade_event_master(event_id)
                event_result = b""
                if event:
                    event_result, _ = _crusade_event_resolution(
                        save, uid, event, int(request_fields.get(1, 0)), node_id,
                    )
                    if event_result is not None:
                        crusade["current_event"] = int(event.get("nextEvent", 0))
                        storage.update_save_data({"progress": save["progress"]})
                    else:
                        storage.log(f"[!] Rejected Crusade/FinishEventV1 option at event {event_id}")
                _crusade_runtime[uid] = (current_type, env_id, node_id)
                _, info = _crusade_map_info(uid, current_type, env_id, now_ts, node_id, save,
                                             status=7, event_id=event_id)
                treasures = (encode_string(1, str(uid)) + encode_int(2, current_type) +
                             b"".join(encode_int(3, int(value))
                                      for value in crusade.get("treasures", [])))
                resp = (encode_string(1, info) + encode_string(2, treasures) +
                        encode_string(3, common_pb) + encode_string(4, system_info) +
                        (encode_string(5, event_result) if event_result else b""))
            elif method.endswith(".Crusade/MoveV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req) if wire == 0}
                progress = save.setdefault("progress", {})
                crusade = progress.setdefault("crusade", {})
                type_id = int(request_fields.get(2, crusade.get("type_id", 1001)))
                current_type, env_id, runtime_node = _crusade_runtime.get(
                    uid, (type_id, int(crusade.get("environment_id", 101)),
                          int(crusade.get("current_node", 0)))
                )
                current_node = int(crusade.get("current_node", runtime_node))
                target_node = int(request_fields.get(1, 0))
                nodes = _crusade_map_nodes(env_id)
                if _crusade_can_move(current_node, target_node, nodes):
                    crusade.update(type_id=type_id, environment_id=env_id,
                                   current_node=target_node,
                                   current_event=_crusade_event_id(target_node))
                    current_node = target_node
                    storage.update_save_data({"progress": progress})
                else:
                    storage.log(f"[!] Rejected Crusade/MoveV1 node {target_node} from {current_node}")
                _crusade_runtime[uid] = (type_id, env_id, current_node)
                event_id = int(crusade.get("current_event", 0))
                _, player_crusade = _crusade_map_info(uid, type_id, env_id, now_ts, current_node, save,
                                                       status=2, event_id=event_id)
                resp = (encode_string(1, player_crusade) + encode_string(2, system_info) +
                        encode_int(3, event_id) +
                        encode_string(4, common_pb))
            elif method.endswith(".Crusade/StartBattleV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req) if wire == 0}
                crusade = save.setdefault("progress", {}).setdefault("crusade", {})
                type_id = int(request_fields.get(2, crusade.get("type_id", 1001)))
                battle_id = int(request_fields.get(3, 0))
                env_id = int(crusade.get("environment_id", 101))
                node_id = int(crusade.get("current_node", 0))
                crusade["current_battle_id"] = battle_id
                storage.update_save_data({"progress": save["progress"]})
                _, player_crusade = _crusade_map_info(uid, type_id, env_id, now_ts, node_id, save, status=5)
                battle_start = encode_string(1, "") + encode_int(2, int(now_ts) + max(battle_id, 0))
                resp = (encode_string(1, battle_start) + encode_string(2, player_crusade) +
                        encode_string(3, system_info) + encode_string(4, common_pb))
            elif method.endswith(".Crusade/FinishBattleV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req) if wire == 0}
                crusade = save.setdefault("progress", {}).setdefault("crusade", {})
                type_id = int(request_fields.get(2, crusade.get("type_id", 1001)))
                battle_id = int(request_fields.get(3, crusade.get("current_battle_id", 0)))
                env_id = int(crusade.get("environment_id", 101))
                node_id = int(crusade.get("current_node", 0))
                battle = next((row for row in storage.load_master_rows("CrusadeBattleMaster")
                               if int(row["id"]) == battle_id), {})
                cleared_battles = crusade.setdefault("cleared_battles", [])
                is_first = battle_id and battle_id not in cleared_battles
                if is_first:
                    cleared_battles.append(battle_id)
                rw = _content_counts(battle.get("rewards", []))
                frw = _content_counts(battle.get("firstRewards", [])) if is_first else {}
                if rw or frw:
                    storage.apply_offline_rewards(save, rw, frw)
                crusade["current_event"] = 0
                storage.update_save_data({"progress": save["progress"], **storage.offline_reward_updates(save)})
                updated_common = _refresh_common_pb(common_pb, save, uid, now_ts)
                _, player_crusade = _crusade_map_info(uid, type_id, env_id, now_ts, node_id, save, status=7)
                end_result = (encode_int(1, 1) + encode_string(2, "") +
                              encode_int64_map(6, rw) + encode_int64_map(7, frw) + encode_int(9, int(is_first)))
                resp = (encode_string(1, end_result) + encode_string(2, updated_common) +
                        encode_string(3, player_crusade) + encode_string(4, system_info))
            elif method.endswith(".Crusade/ChooseOptionV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req) if wire == 0}
                crusade = save.setdefault("progress", {}).setdefault("crusade", {})
                type_id = int(request_fields.get(2, crusade.get("type_id", 1001)))
                env_id = int(crusade.get("environment_id", 101))
                node_id = int(crusade.get("current_node", 0))
                crusade["current_event"] = 0
                storage.update_save_data({"progress": save["progress"]})
                _, player_crusade = _crusade_map_info(uid, type_id, env_id, now_ts, node_id, save, status=2)
                resp = encode_string(1, player_crusade) + encode_string(3, common_pb) + encode_string(4, system_info)
            elif method.endswith(".Crusade/ChooseLevelV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req) if wire == 0}
                crusade = save.setdefault("progress", {}).setdefault("crusade", {})
                level_id = int(request_fields.get(1, 0))
                type_id = int(request_fields.get(2, crusade.get("type_id", 1001)))
                node_id = int(request_fields.get(3, 0))
                level = next((row for row in storage.load_master_rows("CrusadeLevelMaster")
                              if int(row["id"]) == level_id), None)
                env_id = int(level.get("crusadeEnvironmentMasterId", crusade.get("environment_id", 101))) if level else int(crusade.get("environment_id", 101))
                crusade.update(type_id=type_id, environment_id=env_id, current_node=node_id, current_event=0)
                storage.update_save_data({"progress": save["progress"]})
                _crusade_runtime[uid] = (type_id, env_id, node_id)
                _, player_crusade = _crusade_map_info(uid, type_id, env_id, now_ts, node_id, save, status=2)
                resp = encode_string(1, player_crusade) + encode_string(2, system_info) + encode_string(3, common_pb)
            elif method.endswith(".Crusade/FinishMapV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req) if wire == 0}
                crusade = save.setdefault("progress", {}).setdefault("crusade", {})
                type_id = int(request_fields.get(1, crusade.get("type_id", 1001)))
                env_id = int(crusade.get("environment_id", 101))
                node_id = int(crusade.get("current_node", 0))
                _, player_crusade = _crusade_map_info(uid, type_id, env_id, now_ts, node_id, save, status=3)
                resp = encode_string(1, common_pb) + encode_string(2, player_crusade) + encode_string(3, system_info)
            elif method.endswith(".Crusade/ReceiveRewardsV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req) if wire == 0}
                crusade = save.setdefault("progress", {}).setdefault("crusade", {})
                type_id = int(request_fields.get(1, crusade.get("type_id", 1001)))
                env_id = int(crusade.get("environment_id", 101))
                node_id = int(crusade.get("current_node", 0))
                _, player_crusade = _crusade_map_info(uid, type_id, env_id, now_ts, node_id, save, status=3)
                resp = (encode_string(1, player_crusade) + encode_int64_map(2, {}) +
                        encode_string(3, common_pb) + encode_string(4, system_info))
            elif method.endswith(".Crusade/RestartV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req) if wire == 0}
                crusade = save.setdefault("progress", {}).setdefault("crusade", {})
                type_id = int(request_fields.get(1, crusade.get("type_id", 1001)))
                env_id = int(crusade.get("environment_id", 101))
                crusade.update(current_node=0, current_event=0, treasures=[])
                storage.update_save_data({"progress": save["progress"]})
                _crusade_runtime[uid] = (type_id, env_id, 0)
                _, player_crusade = _crusade_map_info(uid, type_id, env_id, now_ts, 0, save, status=1)
                resp = encode_string(1, player_crusade) + encode_string(3, common_pb) + encode_string(4, system_info)
            elif method.endswith(".Crusade/StartSweepV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req) if wire == 0}
                crusade = save.setdefault("progress", {}).setdefault("crusade", {})
                crusade["sweep"] = {
                    "type_id": int(request_fields.get(1, crusade.get("type_id", 1001))),
                    "battle_id": int(request_fields.get(2, 0)),
                    "times": max(1, int(request_fields.get(3, 1))),
                    "status": 1,
                }
                storage.update_save_data({"progress": save["progress"]})
                sweep_pb = encode_int(1, crusade["sweep"]["battle_id"]) + encode_int(2, 1) + encode_int(5, crusade["sweep"]["times"])
                resp = encode_string(1, sweep_pb) + encode_string(98, common_pb) + encode_string(99, system_info)
            elif method.endswith(".Crusade/FinishSweepV1"):
                crusade = save.setdefault("progress", {}).setdefault("crusade", {})
                sweep = crusade.get("sweep", {})
                battle_id = int(sweep.get("battle_id", 0))
                times = max(1, int(sweep.get("times", 1)))
                battle = next((row for row in storage.load_master_rows("CrusadeBattleMaster")
                               if int(row["id"]) == battle_id), {})
                rw = {k: v * times for k, v in _content_counts(battle.get("rewards", [])).items()}
                if rw:
                    storage.apply_offline_rewards(save, rw)
                sweep["status"] = 0
                storage.update_save_data({"progress": save["progress"], **storage.offline_reward_updates(save)})
                updated_common = _refresh_common_pb(common_pb, save, uid, now_ts)
                sweep_pb = encode_int(1, battle_id) + encode_int(2, 0) + encode_int(5, times)
                resp = (encode_int64_map(1, rw) + encode_int(2, times) + encode_string(3, sweep_pb) +
                        encode_string(98, updated_common) + encode_string(99, system_info))
            elif method.endswith((".Underground/GetProfileV1", ".Underground/GetAllChaptersV1",
                                  ".Underground/GetChapterV1")):
                resp = _underground_rpc_response(method, decrypted_req, save, uid, system_info, now_ts)
            elif method.endswith(".Underground/StartSectionV1"):
                resp = _underground_start_section(decrypted_req, save, uid, common_pb, system_info, now_ts)
            elif method.endswith(".Underground/StartChapterV1"):
                resp = _underground_start_chapter(decrypted_req, save, uid, common_pb, system_info, now_ts)
            elif method.endswith(".Underground/FinishEventV1"):
                resp = _underground_finish_event(decrypted_req, save, uid, common_pb, system_info, now_ts)
            elif method.endswith(".Underground/ClaimEventV1"):
                resp = _underground_claim_event(decrypted_req, save, uid, common_pb, system_info, now_ts)
            elif method.endswith(".Underground/StartBattleV1"):
                resp = _underground_start_battle(decrypted_req, save, uid, common_pb, system_info, now_ts)
            elif method.endswith(".Underground/FinishBattleV1"):
                resp = _underground_finish_battle(decrypted_req, save, uid, common_pb, system_info, now_ts)
            elif method.endswith(".Mission/GetAvailableV1"):
                resp = _mission_rpc_response(decrypted_req, save, uid, system_info, now_ts)
            elif method.endswith(".Mission/ReceiveMissionRewardsV1"):
                resp = _receive_mission_rewards(decrypted_req, save, uid, common_pb, system_info,
                                                now_ts, _refresh_common_pb, receive_all=False)
            elif method.endswith(".Mission/ReceiveAllMissionRewardsV1"):
                resp = _receive_mission_rewards(decrypted_req, save, uid, common_pb, system_info,
                                                now_ts, _refresh_common_pb, receive_all=True)
            elif method.endswith(".Mission/ReceivePointMissionRewardsV1"):
                resp = (encode_string(1, common_pb) + encode_string(2, mission_point_response) +
                        encode_string(3, system_info))
            elif method.endswith(".Shop/ConvertGemToStone"):
                subtract_gem_count, add_stone_count = gem_conversion_response
                resp = (encode_int(1, subtract_gem_count) + encode_int(2, add_stone_count) +
                        encode_string(3, common_pb) + encode_string(4, system_info))
            elif method.endswith(".BattlePass/GetBattlePassProfileV1"):
                resp = _battle_pass_rpc_response(save, system_info, now_ts)
            elif method.endswith(".BattlePass/PurchaseLevelV1"):
                resp = _purchase_battle_pass_level(decrypted_req, save, uid, common_pb,
                                                   system_info, now_ts, _refresh_common_pb)
            elif method.endswith((".BattlePass/ReceiveLevelRewardV1", ".BattlePass/ClaimRewardV1")):
                resp = _receive_battle_pass_level_reward(decrypted_req, save, uid, common_pb,
                                                         system_info, now_ts, _refresh_common_pb)
            elif method.endswith(".BattlePass/ReceiveAllBattlePassRewardsV1"):
                resp = _receive_all_battle_pass_rewards(save, uid, common_pb, system_info,
                                                         now_ts, _refresh_common_pb)
            elif method.endswith(".Shop/GetShopInfoV1"):
                shops = [row for row in storage.load_master_rows("ShopMaster")
                         if row.get("shopDisplay") and int(row.get("requirePlayerLevel", 0)) <= int(level)]
                resp = (b"".join(encode_string(1, encode_int(1, int(row["id"]))) for row in shops) +
                        encode_string(2, system_info))
            elif method.endswith(".Shop/GetShopProductsInfoV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req)
                                  if wire == 0}
                shop_id = int(request_fields.get(1, 0))
                progress = save.get("progress", {})
                purchased = progress.get("shop_purchases", {}) if isinstance(progress, dict) else {}
                products = [row for row in storage.load_master_rows("ShopProductMaster")
                            if int(row.get("shopMasterId", 0)) == shop_id and row.get("show")]
                resp = (
                    b"".join(
                        encode_string(
                            1,
                            encode_int(1, int(row["id"])) +
                            encode_int(2, int(purchased.get(str(row["id"]), 0)) if isinstance(purchased, dict) else 0) +
                            encode_int(5, int(bool(row.get("rebateContent", 0)))) +
                            encode_int(6, shop_id) +
                            encode_int(7, int(row.get("purchaseLimit", 0)))
                        )
                        for row in products
                    ) +
                    encode_string(2, system_info)
                )
            elif method.endswith(".Shop/PurchaseV1"):
                resp = _shop_purchase(decrypted_req, save, common_pb, system_info, uid,
                                      now_ts, _refresh_common_pb)
            elif method.endswith((".Wallet/ClaimBillV1", ".Shop/WalletClaimBillV1")):
                resp = _wallet_claim_bill(decrypted_req, save, common_pb, system_info, uid,
                                          now_ts, _refresh_common_pb)
            elif method.endswith((".Wallet/CancelBillV1", ".Shop/WalletCancelBillV1")):
                resp = _wallet_cancel_bill(decrypted_req, save, common_pb, system_info, uid,
                                           now_ts, _refresh_common_pb)
            elif method.endswith((".Player/PurchaseStaminaV1", ".Shop/PurchaseStaminaV1")):
                resp = _purchase_stamina(decrypted_req, save, uid, common_pb,
                                         system_info, now_ts, _refresh_common_pb)
            elif method.endswith(".Shop/ExchangeEquipmentV1"):
                resp = _exchange_equipment(decrypted_req, save, uid, common_pb,
                                           system_info, now_ts, _refresh_common_pb)
            elif "Shop" in method:
                resp = encode_string(2, system_info)
            elif "BcsOftsV1" in method:
                resp = battle_deck_attrs_response(decrypted_req)
            elif method.endswith(".Utils/PingV1"):
                # UtilsPingV1.Types.Response: System=1.
                resp = encode_string(1, system_info)
            elif method.endswith((".BattleServer/LgkV1", ".BattleServer/CthRtpV1")):
                # LgkV1 uses default Message/CheckLevel; CthRtpV1 has an empty response schema.
                resp = b""
            elif method.endswith(".Crm/GetCrmGiftV1"):
                # GetCrmGiftV1.Types.Response: repeated SendGiftId=1, System=2.
                resp = encode_string(2, system_info)
            elif method.endswith(".Reddot/GetReddotInfoV1"):
                # ReddotGetReddotInfoV1.Types.Response: boolean flags default false, System=90.
                resp = encode_string(90, system_info)
            elif (method.endswith((".Minigame/FinishTurtleGameV1", ".Teabreak/MakeDrinkV1",
                                   ".Teabreak/ServeDrinkV1")) or
                  ("Finish" in method and (".Puzzle/" in method or ".Minigame/" in method))):
                resp = handle_minigame_rpc(method, decrypted_req, save, uid, common_pb,
                                           system_info, now_ts, globals())
            elif "Explore" in method:
                resp = handle_explore_rpc(method, decrypted_req, save, uid, common_pb, system_info, now_ts, globals())
            elif method.endswith(".PrivateTalk/UseKeywordV1"):
                resp = _private_talk_use_keyword(decrypted_req, save, uid, common_pb, system_info, now_ts)
            elif method.endswith(".BattleCharacter/UseExpItemV1"):
                # UseExpItemV1: DeltaLevel=1, Common=2, System=3.
                resp = (encode_int(1, battle_character_delta) + encode_string(2, common_pb) +
                        encode_string(3, system_info))
            elif method.endswith(".BattleCharacter/RankUpV1"):
                resp = encode_string(1, common_pb) + encode_string(2, system_info)
            elif method.endswith(".BattleCharacter/RankUpV2"):
                resp = encode_string(1, common_pb) + encode_string(2, system_info)
            elif method.endswith(".BattleCharacter/ActivatePanelV1"):
                resp = encode_string(1, common_pb) + encode_string(2, system_info)
            elif method.endswith(".BattleCharacter/SetSkillsV1"):
                resp = encode_string(1, common_pb) + encode_string(2, system_info)
            elif method.endswith(".BattleCharacter/EngagedV1"):
                resp = (encode_string(1, common_pb) + encode_string(2, system_info) +
                        encode_int(3, int(engage_result[0])) + encode_int(4, int(engage_result[1])))
            elif method.endswith(".Equipment/LevelUpV1"):
                resp = (encode_string(1, common_pb) + encode_int(3, equipment_level_delta) +
                        encode_string(4, system_info))
            elif method.endswith(".Equipment/GradeUpV1"):
                resp = encode_string(1, common_pb) + encode_string(2, system_info)
            elif method.endswith(".Equipment/RankUpV1"):
                deleted = equipment_rank_deleted or []
                resp = (encode_string(1, common_pb) +
                        b"".join(encode_string(2, _player_equipment_message(item, uid, now_ts))
                                 for item in deleted) +
                        encode_string(3, system_info))
            elif method.endswith(".Equipment/GetAvailableWakeUpV1"):
                resp = _equipment_wake_up_response(system_info)
            elif method.endswith(".Equipment/WakeUpV1"):
                deleted = equipment_wake_up_deleted or []
                resp = (encode_string(1, common_pb) +
                        b"".join(encode_string(2, _player_equipment_message(item, uid, now_ts))
                                 for item in deleted) +
                        encode_string(3, system_info))
            elif method.endswith(".Equipment/FitV1"):
                resp = encode_string(1, common_pb) + encode_string(2, system_info)
            elif method.endswith(".Equipment/LockV1"):
                resp = encode_string(1, common_pb) + encode_string(2, system_info)
            elif method.endswith(".Equipment/DecomposeV1"):
                deleted = equipment_decompose_deleted or []
                resp = (encode_string(1, common_pb) +
                        b"".join(encode_string(2, _player_equipment_message(item, uid, now_ts))
                                 for item in deleted) +
                        encode_string(3, system_info))
            elif method.endswith(".BattleCharacter/GetBondLevelRewardInfoV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req)
                                  if wire == 0}
                bond = _bond_record(save, int(request_fields.get(1, 0)))
                resp = (encode_int(1, int(bond.get("bonds", 0))) +
                        encode_string(98, common_pb) + encode_string(99, system_info))
            elif method.endswith((".Bond/ReceiveBondLevelRewardV1",
                                   ".BattleCharacter/ReceiveBondLevelRewardV1")):
                resp = _receive_bond_level_reward(decrypted_req, save, uid, common_pb,
                                                  system_info, now_ts, _refresh_common_pb)
            elif method.endswith((".Bond/GiveGiftV1", ".BattleCharacter/GiveGiftV1")):
                resp = _give_gift(decrypted_req, save, uid, common_pb,
                                  system_info, now_ts, _refresh_common_pb)
            elif method.endswith((".Phoneme/EquipV1", ".Phoneme/EquipSuit", ".Phoneme/UnEquipSuit",
                                  ".Phoneme/GradeUpV1", ".Phoneme/LockV1", ".Phoneme/UnLockV1",
                                  ".Phoneme/ConstructV1", ".Phoneme/ConstructConfirmV1",
                                  ".Phoneme/BuffGachaV1", ".Phoneme/BuffGachaConfirmV1",
                                  ".Phoneme/EquipBuffV1", ".Phoneme/DeleteBuffV1")):
                resp = encode_string(1, common_pb) + encode_string(2, system_info)
            elif method.endswith(".Phoneme/LevelUpV1"):
                deleted = phoneme_level_up_deleted or []
                resp = (encode_string(1, common_pb) +
                        b"".join(encode_string(2, _player_phoneme_message(item, uid, now_ts))
                                 for item in deleted) +
                        encode_int(3, int(phoneme_level_up_delta)) +
                        encode_string(4, system_info))
            elif method.endswith(".Phoneme/DecomposeV1"):
                deleted = phoneme_decompose_deleted or []
                resp = (encode_string(1, common_pb) +
                        encode_string(2, system_info) +
                        b"".join(encode_string(3, _player_phoneme_message(item, uid, now_ts))
                                 for item in deleted) +
                        encode_int64_map(4, phoneme_decompose_rewards))
            elif method.endswith(".Bond/GetDataV1"):
                resp = _bond_get_data(save, uid, system_info, now_ts)
            elif method.endswith(".Bond/GetBattleCharacterDataV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req)
                                  if wire == 0}
                resp = _bond_get_battle_character_data(save, uid, system_info, now_ts,
                                                       int(request_fields.get(1, 0)))
            elif method.endswith(".Bond/UnlockBondsAttributeV1"):
                resp = _bond_unlock_attribute(decrypted_req, save, uid, system_info, now_ts, common_pb, _refresh_common_pb)
            elif method.endswith(".Bond/ImproveBondsAttributePlateV1"):
                resp = _bond_improve_attribute_plate(decrypted_req, save, uid, system_info,
                                                      now_ts, common_pb, _refresh_common_pb)
            elif method.endswith(".Bond/UnlockBondsInfoV1"):
                resp = _bond_unlock_info(decrypted_req, save, uid, system_info, now_ts, common_pb, _refresh_common_pb)
            elif method.endswith(".MemoryQuest/GetDataV1"):
                resp = _memory_quest_get_data(save, uid, system_info, now_ts)
            elif method.endswith(".MemoryQuest/StartBattleV1"):
                resp = _memory_quest_start_battle(decrypted_req, save, uid, system_info, now_ts)
            elif method.endswith(".MemoryQuest/FinishV1"):
                resp = _memory_quest_finish(decrypted_req, save, uid, common_pb, system_info, now_ts, _refresh_common_pb)
            elif method.endswith(".MemoryQuest/FinishSkipV1"):
                resp = _memory_quest_finish_skip(decrypted_req, save, uid, common_pb, system_info, now_ts, _refresh_common_pb)
            elif method.endswith(".MemoryQuest/ReceiveChapterRewardContentsV1"):
                resp = _memory_quest_receive_chapter_reward_contents(
                    decrypted_req, save, uid, common_pb, system_info, now_ts, _refresh_common_pb
                )
            elif method.endswith(".Pve/GetChapterStatusV1"):
                resp = b"".join(encode_string(1, msg) for msg in chapter_status_messages) + encode_string(2, system_info)
            elif method.endswith(".Pve/UnlockChapterV1"):
                resp = encode_string(1, common_pb) + encode_string(2, system_info)
            elif method.endswith(".SceneData/GetSceneData"):
                resp = _scene_data_response(save)
            elif method.endswith(".SceneData/ReceiveSceneData"):
                resp = _receive_scene_data(decrypted_req, save)
            elif "AvailableCharacter" in method or "BattleCharacter" in method:
                # AvailableCharacterV1.Types.Response:
                # Field 1: available_character_ids, Field 99: system
                resp = (
                    avail_chars_pb +
                    encode_string(99, system_info)
                )
            elif method.endswith(".DailyQuest/GetAvailable"):
                resp = _daily_quest_get_available_response(system_info)
            elif method.endswith(".DailyQuest/GetToday"):
                resp = _daily_quest_get_today_response(save, uid, system_info, now_ts)
            elif method.endswith(".DailyQuest/StartV1"):
                resp = _daily_quest_start(decrypted_req, save, system_info, now_ts)
            elif method.endswith(".DailyQuest/FinishV1"):
                resp = _daily_quest_finish(decrypted_req, save, uid, common_pb, system_info,
                                            now_ts, _refresh_common_pb)
            elif method.endswith(".DailyQuest/StartSweepV1"):
                resp = _daily_quest_start_sweep(decrypted_req, save, uid, common_pb, system_info, now_ts)
            elif method.endswith(".DailyQuest/SweepStatusV1"):
                resp = _daily_quest_sweep_status(save, system_info, now_ts)
            elif method.endswith(".DailyQuest/SweepFinishV1"):
                resp = _daily_quest_sweep_finish(save, uid, common_pb, system_info, now_ts, _refresh_common_pb)
            elif method.endswith(".BattleZone/EnterBattleZoneV1"):
                resp = encode_string(1, common_pb) + encode_string(2, system_info)
            elif method.endswith(".BattleZone/StartBattleV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req) if wire == 0}
                battle_id = int(request_fields.get(1, 0))
                battle_start = encode_string(1, "") + encode_int(2, int(now_ts) + max(battle_id, 0))
                resp = encode_string(1, battle_start) + encode_string(2, common_pb)
            elif method.endswith(".BattleZone/FinishBattleV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req) if wire == 0}
                battle_id = int(request_fields.get(1, 0))
                master = next((row for row in storage.load_master_rows("BattleZoneBattleMaster")
                               if int(row["id"]) == battle_id), {})
                cleared = progress.setdefault("battle_zone_cleared", [])
                is_first = battle_id and battle_id not in cleared
                frw = _content_counts(master.get("firstClearRewards", [])) if is_first else {}
                if is_first:
                    cleared.append(battle_id)
                if frw:
                    storage.apply_offline_rewards(save, frw)
                storage.update_save_data({"progress": progress, **storage.offline_reward_updates(save)})
                updated_common = _refresh_common_pb(common_pb, save, uid, now_ts)
                end_result = encode_int(1, 1) + encode_string(2, "") + encode_int64_map(7, frw) + encode_int(9, int(is_first))
                resp = encode_string(1, updated_common) + encode_string(2, system_info) + encode_string(3, end_result)
            elif method.endswith(".BattleZone/OpenChestsV1"):
                request_fields = {field: value for field, wire, value in protobuf_fields(decrypted_req) if wire == 0}
                chest_id = int(request_fields.get(1, 0))
                master = next((row for row in storage.load_master_rows("BattleZoneChestMaster")
                               if int(row["id"]) == chest_id), {})
                opened = progress.setdefault("battle_zone_chests", [])
                if chest_id and chest_id not in opened:
                    opened.append(chest_id)
                    rw = _content_counts(master.get("chestRewards", []))
                    if rw:
                        storage.apply_offline_rewards(save, rw)
                    storage.update_save_data({"progress": progress, **storage.offline_reward_updates(save)})
                updated_common = _refresh_common_pb(common_pb, save, uid, now_ts)
                resp = encode_string(1, updated_common) + encode_string(2, system_info)
            elif method.endswith(".BattleZone/ReachStageV1"):
                resp = encode_string(1, common_pb) + encode_string(2, system_info)
            elif method.endswith(".MasterSection/GetTodayV1"):
                ms_pb = encode_string(1, str(uid)) + encode_int(2, 1)
                resp = encode_string(1, ms_pb) + encode_int(2, 1) + encode_string(5, system_info)
            elif method.endswith(".MasterSection/StartBattleV1"):
                ms_pb = encode_string(1, str(uid)) + encode_int(2, 1)
                resp = encode_string(1, ms_pb) + encode_string(2, system_info)
            elif method.endswith(".MasterSection/FinishBattleV1"):
                ms_pb = encode_string(1, str(uid)) + encode_int(2, 1)
                end_result = encode_int(1, 1) + encode_string(2, "")
                resp = encode_string(1, ms_pb) + encode_string(2, end_result) + encode_string(3, common_pb) + encode_string(5, system_info)
            elif method.endswith(".MasterSection/GetRankV1"):
                resp = encode_string(3, system_info)
            elif method.endswith(".MonthlyCheckin/GetListAndCheckinV1"):
                resp = _monthly_checkin_rpc_response(save, common_pb, system_info)
            elif "Checkin" in method:
                # Preserve the existing empty response for unrelated check-in methods.
                resp = encode_string(2, system_info)
            elif "Yidun" in method or "BasicCheck" in method:
                # YidunBasicCheck.Types.Response:
                # Field 2: sdk_resp_data, Field 3: system
                resp = (
                    encode_string(2, "OK") +
                    encode_string(3, system_info)
                )
            elif "Target" in method:
                if "UnlockTarget" in method or "FinishTarget" in method:
                    targets = progress.setdefault("targets", {})
                    masters = {int(row["id"]): row for row in storage.load_master_rows("TargetMaster")}
                    player_targets = []
                    changed = False
                    for target_id in repeated_ints(decrypted_req, 1):
                        if target_id not in masters:
                            continue
                        target = targets.setdefault(str(target_id), {
                            "status": 1, "receive_rewards_at": 0, "progress": 0,
                            "created_at": now_ts, "updated_at": now_ts,
                        })
                        if "FinishTarget" in method:
                            if int(target.get("status", 1)) != 2:
                                rw = _content_counts(masters[target_id].get("rewards", []))
                                if rw:
                                    storage.apply_offline_rewards(save, rw)
                                target["receive_rewards_at"] = now_ts
                            target["status"] = 2
                            for next_id, next_master in masters.items():
                                if target_id in [int(x) for x in next_master.get("previousTargetIds", [])]:
                                    if str(next_id) not in targets:
                                        next_target = targets[str(next_id)] = {
                                            "status": 1, "receive_rewards_at": 0, "progress": 0,
                                            "created_at": now_ts, "updated_at": now_ts,
                                        }
                                        player_targets.append(encode_string(2, encode_player_target(uid, next_id, next_target, now_ts)))
                        target["updated_at"] = now_ts
                        player_targets.append(encode_string(2, encode_player_target(uid, target_id, target, now_ts)))
                        changed = True
                    if changed:
                        storage.update_save_data({"progress": progress, **storage.offline_reward_updates(save)})
                    resp = b"".join(player_targets) + encode_string(3, system_info)
                else:
                    # TargetRefreshTargetListV1.Types.Response: common=1, repeated PlayerTarget=2, system=3.
                    targets = progress.get("targets", {})
                    if not targets:
                        masters = {int(row["id"]): row for row in storage.load_master_rows("TargetMaster")}
                        if 1 in masters:
                            targets = progress["targets"] = {"1": {
                                "status": 1, "receive_rewards_at": 0, "progress": 0,
                                "created_at": now_ts, "updated_at": now_ts,
                            }}
                            storage.update_save_data({"progress": progress})
                    player_targets = b"".join(
                        encode_string(2, encode_player_target(uid, target_id, target, now_ts))
                        for target_id, target in targets.items()
                    )
                    resp = (
                        encode_string(1, common_pb) +
                        player_targets +
                        encode_string(3, system_info)
                    )
            elif method.endswith((".Pve/StartSectionV1", ".Pve/UpdateSectionV1")):
                resp = encode_string(1, common_pb) + encode_string(2, system_info)
            elif method.endswith(".Pve/FinishSectionV1"):
                resp = (encode_string(1, common_pb) + encode_string(2, system_info) +
                        encode_int(3, int(first_section_clear)))
            elif method.endswith(".Pve/StartBattleV1"):
                battle_start_result = encode_string(1, MASTERDATA_VERSION) + encode_int(2, now_ts)
                resp = (encode_string(1, common_pb) + encode_string(2, system_info) +
                        encode_string(3, battle_start_result))
            elif method.endswith(".Pve/FinishBattleV1"):
                battle_end_result = (
                    encode_int(1, int(successful)) +
                    encode_string(2, "") +
                    encode_int64_map(6, rewards) +
                    encode_int(9, int(first_clear))
                )
                resp = (
                    encode_string(1, common_pb) +
                    encode_int64_map(3, rewards) +
                    encode_string(4, system_info) +
                    encode_int(5, int(first_clear)) +
                    encode_string(7, battle_end_result)
                )
            elif method.endswith(".Player/UseItemV1"):
                # UseItemV1: Common=1, PlayerLevelUp=2, DroppedContents=3, System=4.
                resp = (encode_string(1, common_pb) + encode_int64_map(3, use_item_rewards) +
                        encode_string(4, system_info))
            elif method.endswith(".Player/SetProfileOwnBackgroundIdV1"):
                # The shipped SetProfileHomeBackgroundIdV1 response has System=1 only.
                resp = encode_string(1, system_info)
            elif method.endswith((".Player/SetProfileBadgeV1", ".Player/SetProfileBadgeV2")):
                # Both shipped badge setters return System=1 only.
                resp = encode_string(1, system_info)
            elif method.endswith((".Player/SetDeckV1", ".Player/SetProfileIconV1", ".Player/SetProfileIconFrameV1", ".Player/SetProfileBackgroundV1", ".Player/SetProfileDeckV1", ".Player/SetDisguiseV1", ".Player/SetAdvLocationV1", ".Player/SetNameV1")):
                # Player update responses: Common=1, System=2.
                resp = encode_string(1, common_pb) + encode_string(2, system_info)
            elif "Player" in method:
                # PlayerResponse: 1: uid, 2: name, 3: level, 4: exp
                resp = (
                    encode_string(1, str(uid)) +
                    encode_string(2, str(name)) +
                    encode_int(3, int(level)) +
                    encode_int(4, 999999)
                )
            elif "Wallet" in method:
                # WalletResponse: 1: stamina, 2: free_gems, 3: paid_gems, 4: coins
                resp = (
                    encode_int(1, int(player.get("stamina", 999))) +
                    encode_int(2, int(player.get("free_gems", 999999))) +
                    encode_int(3, int(player.get("paid_gems", 999999))) +
                    encode_int(4, int(player.get("coins", 99999999)))
                )
            elif "Tutorial" in method:
                resp = encode_string(1, tutorial_pb)
            else:
                # Universal fallback
                resp = encode_string(1, common_pb) + encode_string(2, system_info)

            if context is not None:
                context.set_code(grpc.StatusCode.OK)
            return pack(resp, BOOTSTRAP_COMMON_KEY)

        return grpc.unary_unary_rpc_method_handler(handle_unary)
