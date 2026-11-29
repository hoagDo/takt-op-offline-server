import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from protocol.codec import pack, unpack
from protocol.protobuf_utils import encode_int, encode_string, protobuf_fields
from server_core.protocol import BOOTSTRAP_COMMON_KEY
from server_core.rpc_api import (TakashoGenericRpcHandler, _record_current_section,
                                _record_finished_section,
                                _set_player_name, _set_profile_asset, _set_profile_deck,
                                _set_profile_home_background, _set_profile_icon,
                                _use_battle_character_exp, _use_item)


class StoryProgressionTests(unittest.TestCase):
    def test_shop_convert_gem_to_stone_returns_counts_and_updated_wallet(self):
        save = {
            "player": {"uid": "10001", "name": "Tester", "level": 60,
                       "free_gems": 5, "paid_gems": 10,
                       "free_stones": 2, "paid_stones": 3},
            "progress": {}, "inventory": {"items": []}, "characters": [],
            "equipments": [], "phonemes": [],
        }

        class Context:
            def set_code(self, _code):
                pass

        with patch("server_core.rpc_api.load_save_data", return_value=save), \
                patch("server_core.storage.update_save_data") as save_update, \
                patch("server_core.rpc_api.server_timestamp", return_value=1717200000):
            call = type("Call", (), {"method": "/takasho.schema.score.player_api.Shop/ConvertGemToStone"})()
            rpc = TakashoGenericRpcHandler().service(call)
            response = unpack(rpc.unary_unary(pack(encode_int(1, 7), BOOTSTRAP_COMMON_KEY), Context()),
                              BOOTSTRAP_COMMON_KEY)

        fields = list(protobuf_fields(response))
        self.assertIn((1, 0, 7), fields)
        self.assertIn((2, 0, 7), fields)
        common = next(value for field, wire, value in fields if field == 3 and wire == 2)
        wallet = next(value for field, wire, value in protobuf_fields(common) if field == 5 and wire == 2)
        resources = {}
        for field, wire, entry in protobuf_fields(wallet):
            if field == 1 and wire == 2:
                pair = {field: value for field, _wire, value in protobuf_fields(entry)}
                resources[int(pair[1])] = int(pair[2])
        self.assertEqual((resources[107000001], resources[108000001]), (8, 12))
        self.assertEqual((resources[201000001], resources[202000001],
                          resources[211000001], resources[212000001]), (8, 0, 3, 9))
        self.assertEqual(save["player"], {"uid": "10001", "name": "Tester", "level": 60,
                                          "free_gems": 0, "paid_gems": 8,
                                          "free_stones": 9, "paid_stones": 3})
        save_update.assert_called_once_with({"player": save["player"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "ChapterMaster": [{"chapter": 2, "section": 10, "firstClearRewards": []}],
        "AdvRewardMaster": [{"chapter": 2, "section": 10,
                             "flag": "story02_02_search01_140_1"}],
    }.get(name, []))
    @patch("server_core.rpc_api.server_timestamp", return_value=1717200000)
    @patch("server_core.rpc_api.load_save_data")
    def test_finish_section_persists_only_verified_adv_reward_flag_in_player_chapter(
            self, load_save, _time, _masters, save_update):
        save = {"player": {"uid": "10001", "level": 60}, "progress": {},
                "inventory": {"items": []}, "characters": []}
        load_save.return_value = save

        class Context:
            def set_code(self, _code):
                pass

        request = (encode_int(1, 2) + encode_int(2, 10) +
                   encode_string(3, "story02_02_search01_140_1"))
        call = type("Call", (), {"method": "/takasho.schema.score.player_api.Pve/FinishSectionV1"})()
        rpc = TakashoGenericRpcHandler().service(call)
        response = unpack(rpc.unary_unary(pack(request, BOOTSTRAP_COMMON_KEY), Context()),
                          BOOTSTRAP_COMMON_KEY)
        common = next(value for field, wire, value in protobuf_fields(response)
                      if field == 1 and wire == 2)
        chapters = [value for field, wire, value in protobuf_fields(common)
                    if field == 21 and wire == 2]
        self.assertEqual(len(chapters), 1)
        chapter = list(protobuf_fields(chapters[0]))
        self.assertIn((2, 0, 2), chapter)
        self.assertIn((3, 0, 10), chapter)
        self.assertIn((4, 0, 2), chapter)
        self.assertIn((6, 2, b"story02_02_search01_140_1"), chapter)
        self.assertEqual(save["progress"]["chapter_flags"], {
            "2:10": ["story02_02_search01_140_1"],
        })
        save_update.assert_called_once_with({"progress": save["progress"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "ChapterMaster": [{"chapter": 2, "section": 10, "firstClearRewards": []}],
        "AdvRewardMaster": [{"chapter": 2, "section": 10,
                             "flag": "story02_02_search01_140_1"}],
    }.get(name, []))
    def test_finished_single_flag_section_infers_flag_when_request_omits_it(self, _masters, save_update):
        save = {"player": {"free_stones": 60}, "progress": {
            "cleared_sections": [[2, 10]], "claimed_first_clear_rewards": [[2, 10]],
        }, "inventory": {"items": []}}
        request = encode_int(1, 2) + encode_int(2, 10)

        self.assertFalse(_record_finished_section(request, save))

        self.assertEqual(save["progress"]["chapter_flags"], {
            "2:10": ["story02_02_search01_140_1"],
        })
        self.assertEqual(save["player"]["free_stones"], 60)
        save_update.assert_called_once_with({"progress": save["progress"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "ChapterMaster": [{"chapter": 2, "section": 4, "firstClearRewards": []}],
        "AdvRewardMaster": [
            {"chapter": 2, "section": 4, "flag": "first"},
            {"chapter": 2, "section": 4, "flag": "second"},
        ],
    }.get(name, []))
    def test_finished_multi_flag_section_does_not_guess_flag(self, _masters, save_update):
        save = {"progress": {}, "player": {}, "inventory": {"items": []}}
        request = encode_int(1, 2) + encode_int(2, 4)

        self.assertTrue(_record_finished_section(request, save))

        self.assertEqual(save["progress"].get("chapter_flags", {}), {})
        save_update.assert_called_once_with({"progress": save["progress"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: [{
        "chapter": 1, "section": 1, "firstClearRewards": ["212000001:60"],
    }] if name == "ChapterMaster" else [])
    @patch("server_core.rpc_api.server_timestamp", return_value=1717200000)
    @patch("server_core.rpc_api.load_save_data")
    def test_finish_section_returns_schema_and_records_first_clear(self, load_save, _time, _masters, save_update):
        save = {
            "player": {"uid": "10001", "level": 60, "free_stones": 0},
            "progress": {"cleared_sections": []},
            "characters": [], "inventory": {"items": []}, "mails": [],
        }
        load_save.return_value = save

        class Context:
            def set_code(self, _code):
                pass

        call = type("Call", (), {"method": "/takasho.schema.score.player_api.Pve/FinishSectionV1"})()
        rpc = TakashoGenericRpcHandler().service(call)
        request = encode_int(1, 1) + encode_int(2, 1)
        response = unpack(rpc.unary_unary(pack(request, BOOTSTRAP_COMMON_KEY), Context()), BOOTSTRAP_COMMON_KEY)
        fields = list(protobuf_fields(response))

        self.assertEqual([(field, wire) for field, wire, _ in fields], [(1, 2), (2, 2), (3, 0)])
        self.assertEqual(fields[2][2], 1)
        self.assertEqual(save["progress"]["cleared_sections"], [[1, 1]])
        self.assertEqual(save["player"]["free_stones"], 60)
        save_update.assert_called_once_with({
            "progress": save["progress"], "player": save["player"], "inventory": save["inventory"],
        })

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", return_value=[{"chapter": 1, "section": 7}])
    def test_valid_section_updates_only_clone_progress(self, _masters, save_update):
        save = {"progress": {"tutorial_completed": True}}
        request = encode_int(1, 1) + encode_int(2, 7)
        self.assertTrue(_record_current_section(request, save))
        self.assertEqual(save["progress"], {"tutorial_completed": True, "current_chapter": 1, "current_section": 7})
        save_update.assert_called_once_with({"progress": save["progress"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", return_value=[{
        "chapter": 1, "section": 1, "firstClearRewards": ["212000001:60"],
    }])
    def test_finish_section_pays_first_clear_echomond_once(self, _masters, save_update):
        save = {"player": {"free_stones": 0}, "progress": {}, "inventory": {"items": []}}
        request = encode_int(1, 1) + encode_int(2, 1)

        self.assertTrue(_record_finished_section(request, save))
        self.assertEqual(save["player"]["free_stones"], 60)
        self.assertEqual(save["progress"]["claimed_first_clear_rewards"], [[1, 1]])
        self.assertFalse(_record_finished_section(request, save))
        self.assertEqual(save["player"]["free_stones"], 60)
        self.assertEqual(len(save_update.call_args_list), 2)

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: [{
        "chapter": 2, "section": 10, "firstClearRewards": ["212000001:60"],
    }] if name == "ChapterMaster" else [])
    def test_precleared_section_does_not_receive_first_clear_reward(self, _masters, save_update):
        save = {"player": {"free_stones": 0},
                "progress": {"cleared_sections": [[2, 10]]}, "inventory": {"items": []}}

        self.assertFalse(_record_finished_section(encode_int(1, 2) + encode_int(2, 10), save))

        self.assertEqual(save["player"]["free_stones"], 0)
        self.assertEqual(save["progress"]["claimed_first_clear_rewards"], [[2, 10]])
        save_update.assert_called_once_with({"progress": save["progress"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", return_value=[{"chapter": 1, "section": 1}])
    def test_unknown_section_is_ignored(self, _masters, save_update):
        save = {"progress": {"current_section": 1}}
        request = encode_int(1, 99) + encode_int(2, 99)
        self.assertFalse(_record_current_section(request, save))
        save_update.assert_not_called()

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows")
    def test_incomplete_request_is_ignored(self, masters, save_update):
        self.assertFalse(_record_current_section(encode_int(1, 1), {}))
        masters.assert_not_called()
        save_update.assert_not_called()

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", return_value=[{"content": "bad word"}])
    def test_set_name_rejects_profanity_master_match(self, _masters, save_update):
        player = {"name": "Conductor"}
        self.assertFalse(_set_player_name(encode_string(1, "bad word"), player))
        self.assertEqual(player["name"], "Conductor")
        save_update.assert_not_called()

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", return_value=[{"content": "bad word"}])
    def test_set_name_updates_player_for_clean_name(self, _masters, save_update):
        player = {"name": "Conductor"}
        self.assertTrue(_set_player_name(encode_string(1, "Alice"), player))
        self.assertEqual(player["name"], "Alice")
        save_update.assert_called_once_with({"player": player})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", return_value=[{"id": 101000002}])
    def test_profile_icon_persists_only_known_character_ids(self, _masters, save_update):
        save = {"player": {"avatar_id": 1001}}
        self.assertTrue(_set_profile_icon(encode_int(1, 101000002), save))
        self.assertEqual(save["player"]["avatar_id"], 101000002)
        save_update.assert_called_once_with({"player": save["player"]})

        save["player"]["avatar_id"] = 1001
        save_update.reset_mock()
        self.assertFalse(_set_profile_icon(encode_int(1, 101000003), save))
        self.assertEqual(save["player"]["avatar_id"], 1001)
        save_update.assert_not_called()

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", return_value=[{"id": 101000001}])
    def test_profile_deck_persists_four_validated_slots(self, _masters, save_update):
        save = {"player": {}}
        request = (encode_string(1, encode_int(1, 101000001)) +
                   encode_string(1, b"") + encode_string(1, b"") + encode_string(1, b""))

        self.assertTrue(_set_profile_deck(request, save))
        self.assertEqual(save["player"]["profile_deck"], [101000001, 0, 0, 0])
        save_update.assert_called_once_with({"player": save["player"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "ItemMaster": [],
        "BattleCharacterMaster": [{"id": 101000001}, {"id": 101000002}],
        "BackgroundMaster": [{"id": 116000001}, {"id": 116000002}],
        "IconFrameMaster": [{"id": 112000001}, {"id": 112000002}],
    }[name])
    @patch("server_core.rpc_api.server_timestamp", return_value=1717200000)
    @patch("server_core.rpc_api.load_save_data")
    def test_login_returns_owned_profile_assets_in_their_schema_fields(
            self, load_save, _time, _masters, save_update):
        load_save.return_value = {
            "player": {
                "uid": "10001", "avatar_id": 101000001, "frame_id": 112000001,
                "owned_icon_frames": [112000001, 112000002, 999],
                "owned_backgrounds": [116000001, 116000002, 999],
                "profile_deck": [101000001, 101000002, 0, 0],
                "home_background_id": 101000002,
            },
            "characters": [], "inventory": {"items": []}, "progress": {},
        }

        class Context:
            def set_code(self, _code):
                pass

        call = type("Call", (), {"method": "/takasho.schema.score.player_api.Login/LoginV1"})()
        rpc = TakashoGenericRpcHandler().service(call)
        response = unpack(rpc.unary_unary(pack(b"", BOOTSTRAP_COMMON_KEY), Context()), BOOTSTRAP_COMMON_KEY)
        login_fields = list(protobuf_fields(response))
        common = next(value for field, wire, value in login_fields if field == 11 and wire == 2)
        common_fields = list(protobuf_fields(common))
        player = next(value for field, wire, value in common_fields if field == 1 and wire == 2)
        player_fields = list(protobuf_fields(player))

        self.assertEqual([value for field, wire, value in player_fields if field == 7 and wire == 0],
                         [112000001, 112000002])
        self.assertEqual([value for field, wire, value in player_fields if field == 9 and wire == 0],
                         [116000001, 116000002])
        self.assertEqual([value for field, wire, value in player_fields if field == 8 and wire == 0], [0])
        self.assertEqual([value for field, wire, value in player_fields if field == 22 and wire == 0], [1717200000])
        self.assertEqual([value for field, wire, value in player_fields if field == 72 and wire == 0], [101000002])
        deck_rows = [value for field, wire, value in player_fields if field == 10 and wire == 2]
        deck_ids = [next(value for item_field, wire, value in protobuf_fields(row)
                         if item_field == 1 and wire == 0) for row in deck_rows]
        self.assertEqual(deck_ids, [101000001, 101000002])
        for field, expected in ((39, [116000001, 116000002]), (40, [112000001, 112000002])):
            rows = [value for item_field, wire, value in common_fields if item_field == field and wire == 2]
            ids = [next(value for item_field, wire, value in protobuf_fields(row)
                        if item_field == 2 and wire == 0) for row in rows]
            self.assertEqual(ids, expected)
        self.assertEqual(load_save.return_value["progress"]["login_rewards"]["login_days"], 1)
        save_update.assert_called_once_with({"progress": load_save.return_value["progress"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "IconFrameMaster": [{"id": 112000001}, {"id": 112000002}, {"id": 112000003}],
        "BackgroundMaster": [{"id": 116000001}, {"id": 116000002}],
    }[name])
    def test_profile_frame_and_background_selection_persist_owned_ids(self, _masters, save_update):
        save = {"player": {
            "owned_icon_frames": [112000001, 112000002],
            "owned_backgrounds": [116000001, 116000002],
        }}

        self.assertTrue(_set_profile_asset(encode_int(1, 112000002), save, "IconFrameMaster",
                                           "owned_icon_frames", "frame_id", "SetProfileIconFrameV1"))
        self.assertEqual(save["player"]["frame_id"], 112000002)
        self.assertTrue(_set_profile_asset(encode_int(1, 116000002), save, "BackgroundMaster",
                                           "owned_backgrounds", "background_id", "SetProfileBackgroundV1"))
        self.assertEqual(save["player"]["background_id"], 116000002)
        self.assertEqual(save_update.call_count, 2)

        save_update.reset_mock()
        self.assertFalse(_set_profile_asset(encode_int(1, 112000003), save, "IconFrameMaster",
                                            "owned_icon_frames", "frame_id", "SetProfileIconFrameV1"))
        self.assertFalse(_set_profile_asset(encode_int(1, 116000099), save, "BackgroundMaster",
                                            "owned_backgrounds", "background_id", "SetProfileBackgroundV1"))
        self.assertEqual(save["player"]["frame_id"], 112000002)
        self.assertEqual(save["player"]["background_id"], 116000002)
        save_update.assert_not_called()

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "BattleCharacterMaster": [{"id": 101000002}],
        "BackgroundMaster": [], "IconFrameMaster": [],
    }.get(name, []))
    @patch("server_core.rpc_api.server_timestamp", return_value=1717200000)
    @patch("server_core.rpc_api.load_save_data")
    def test_set_profile_own_background_uses_home_background_schema(
            self, load_save, _time, _masters, save_update):
        save = {
            "player": {"uid": "10001", "level": 60, "home_background_id": 0},
            "characters": [{"id": 101000002}], "inventory": {"items": []}, "progress": {},
        }
        load_save.return_value = save

        class Context:
            def set_code(self, _code):
                pass

        call = type("Call", (), {
            "method": "/takasho.schema.score.player_api.Player/SetProfileOwnBackgroundIdV1",
        })()
        rpc = TakashoGenericRpcHandler().service(call)
        response = unpack(rpc.unary_unary(
            pack(encode_int(1, 101000002), BOOTSTRAP_COMMON_KEY), Context()), BOOTSTRAP_COMMON_KEY)

        fields = list(protobuf_fields(response))
        self.assertEqual([(field, wire) for field, wire, _ in fields], [(1, 2)])
        system = next(value for field, wire, value in fields if field == 1 and wire == 2)
        self.assertEqual([value for field, wire, value in protobuf_fields(system)
                          if field == 2 and wire == 0], [1717200000])
        self.assertEqual(save["player"]["home_background_id"], 101000002)
        save_update.assert_called_once_with({"player": save["player"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", return_value=[{"id": 101000002}])
    def test_profile_own_background_rejects_unowned_character(self, _masters, save_update):
        save = {"player": {}, "characters": []}

        self.assertFalse(_set_profile_home_background(encode_int(1, 101000002), save))

        self.assertNotIn("home_background_id", save["player"])
        save_update.assert_not_called()

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "BadgeMaster": [{"id": 143000101}],
        "BackgroundMaster": [], "IconFrameMaster": [],
    }.get(name, []))
    @patch("server_core.rpc_api.server_timestamp", return_value=1717200000)
    @patch("server_core.rpc_api.load_save_data")
    def test_set_profile_badge_v2_empty_request_and_persists_badge_positions(
            self, load_save, _time, _masters, save_update):
        save = {
            "player": {"uid": "10001", "level": 60},
            "characters": [], "inventory": {"items": []}, "progress": {},
        }
        load_save.return_value = save

        class Context:
            def set_code(self, _code):
                pass

        def call(method, request):
            rpc = TakashoGenericRpcHandler().service(type("Call", (), {"method": method})())
            return unpack(rpc.unary_unary(pack(request, BOOTSTRAP_COMMON_KEY), Context()),
                          BOOTSTRAP_COMMON_KEY)

        method = "/takasho.schema.score.player_api.Player/SetProfileBadgeV2"
        empty_response = list(protobuf_fields(call(method, b"")))
        self.assertEqual([(field, wire) for field, wire, _ in empty_response], [(1, 2)])
        self.assertEqual(save["player"]["profile_badge_list"], [])

        badge = encode_int(1, 143000101) + encode_string(2, "0.25") + encode_string(3, "0.75")
        response = list(protobuf_fields(call(method, encode_string(1, badge))))
        self.assertEqual([(field, wire) for field, wire, _ in response], [(1, 2)])
        self.assertEqual(save["player"]["profile_badge_list"],
                         [{"id": 143000101, "x": "0.25", "y": "0.75"}])
        self.assertEqual(save["player"]["profile_badges"], [143000101])
        self.assertEqual(save_update.call_count, 2)

        save_update.reset_mock()
        login = list(protobuf_fields(call(
            "/takasho.schema.score.player_api.Login/LoginV1", b"")))
        common = next(value for field, wire, value in login if field == 11 and wire == 2)
        common_fields = list(protobuf_fields(common))
        player = next(value for field, wire, value in common_fields if field == 1 and wire == 2)
        player_fields = list(protobuf_fields(player))
        self.assertEqual([value for field, wire, value in player_fields if field == 61 and wire == 0],
                         [143000101])
        badge_rows = [value for field, wire, value in player_fields if field == 162 and wire == 2]
        badge_fields = list(protobuf_fields(badge_rows[0]))
        self.assertEqual(badge_fields, [(1, 0, 143000101), (2, 2, b"0.25"), (3, 2, b"0.75")])
        self.assertEqual(save["progress"]["login_rewards"]["login_days"], 1)
        save_update.assert_called_once_with({"progress": save["progress"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "ItemMaster": [{"id": 105000009, "contentType": 105, "dropMasterId": 105000009}],
        "DropMaster": [{"id": 105000009, "pickNum": 1,
                        "fixedDrop": ["103002023:1", "103002028:1", "103002033:1",
                                      "103002038:1", "103002050:1", "103002055:1"]}],
        "BackgroundMaster": [], "IconFrameMaster": [],
    }.get(name, []))
    @patch("server_core.rpc_api.server_timestamp", return_value=1717200000)
    @patch("server_core.rpc_api.load_save_data")
    def test_use_selectable_item_returns_selected_drop_and_consumes_box(
            self, load_save, _time, _masters, save_update):
        save = {
            "player": {"uid": "10001", "level": 60},
            "inventory": {"items": [{"id": 105000009, "count": 3}]},
            "characters": [], "progress": {},
        }
        load_save.return_value = save

        class Context:
            def set_code(self, _code):
                pass

        call = type("Call", (), {"method": "/takasho.schema.score.player_api.Player/UseItemV1"})()
        rpc = TakashoGenericRpcHandler().service(call)
        request = (encode_int(1, 105000009) + encode_int(2, 2) + encode_string(3, b"\x04"))
        response = unpack(rpc.unary_unary(pack(request, BOOTSTRAP_COMMON_KEY), Context()), BOOTSTRAP_COMMON_KEY)
        fields = list(protobuf_fields(response))

        self.assertEqual([(field, wire) for field, wire, _ in fields], [(1, 2), (3, 2), (4, 2)])
        drop = next(value for field, wire, value in fields if field == 3 and wire == 2)
        self.assertEqual(list(protobuf_fields(drop)), [(1, 0, 103002050), (2, 0, 2)])
        self.assertEqual(save["inventory"]["items"][0]["count"], 1)
        self.assertIn({"id": 103002050, "count": 2}, save["inventory"]["items"])
        save_update.assert_called_once_with({"player": save["player"], "inventory": save["inventory"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "ItemMaster": [{"id": 105000009, "contentType": 105, "dropMasterId": 105000009}],
        "DropMaster": [{"id": 105000009, "pickNum": 1, "fixedDrop": ["103002023:1"]}],
    }.get(name, []))
    def test_use_selectable_item_rejects_bad_index_without_consuming(self, _masters, save_update):
        save = {
            "player": {},
            "inventory": {"items": [{"id": 105000009, "count": 1}]},
        }

        rewards = _use_item(encode_int(1, 105000009) + encode_int(2, 1) +
                            encode_string(3, b"\x01"), save, 1717200000)

        self.assertEqual(rewards, {})
        self.assertEqual(save["inventory"]["items"][0]["count"], 1)
        save_update.assert_not_called()

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "ItemMaster": [{"id": 123000001, "contentType": 123, "exp": 30}],
        "PlayerLevelMaster": [{"level": 60, "staminaLimit": 240}],
        "GlobalConfigMaster": [{"id": 3, "data": 360}],
        "BackgroundMaster": [], "IconFrameMaster": [],
    }.get(name, []))
    @patch("server_core.rpc_api.server_timestamp", return_value=1717200000)
    @patch("server_core.rpc_api.load_save_data")
    def test_use_stamina_item_restores_stamina_and_returns_use_item_schema(
            self, load_save, _time, _masters, save_update):
        save = {
            "player": {"uid": "10001", "level": 60, "stamina": 100,
                       "stamina_updated_time": 1717200000},
            "inventory": {"items": [{"id": 123000001, "count": 2}]},
            "characters": [], "progress": {},
        }
        load_save.return_value = save

        class Context:
            def set_code(self, _code):
                pass

        call = type("Call", (), {"method": "/takasho.schema.score.player_api.Player/UseItemV1"})()
        rpc = TakashoGenericRpcHandler().service(call)
        request = encode_int(1, 123000001) + encode_int(2, 1)
        response = unpack(rpc.unary_unary(pack(request, BOOTSTRAP_COMMON_KEY), Context()), BOOTSTRAP_COMMON_KEY)
        fields = list(protobuf_fields(response))

        self.assertEqual([(field, wire) for field, wire, _ in fields], [(1, 2), (3, 2), (4, 2)])
        common = next(value for field, wire, value in fields if field == 1 and wire == 2)
        common_fields = list(protobuf_fields(common))
        player = next(value for field, wire, value in common_fields if field == 1 and wire == 2)
        player_fields = list(protobuf_fields(player))
        self.assertEqual([value for field, wire, value in player_fields if field == 21 and wire == 0], [130])
        drop = next(value for field, wire, value in fields if field == 3 and wire == 2)
        self.assertEqual(list(protobuf_fields(drop)), [(1, 0, 110000001), (2, 0, 30)])
        self.assertEqual(save["inventory"]["items"][0]["count"], 1)
        self.assertEqual(save["player"]["stamina_updated_time"], 1717200000)
        save_update.assert_called_once_with({"player": save["player"], "inventory": save["inventory"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "ItemMaster": [{"id": 123000001, "contentType": 123, "exp": 30}],
        "PlayerLevelMaster": [{"level": 60, "staminaLimit": 240}],
        "GlobalConfigMaster": [{"id": 3, "data": 360}],
    }.get(name, []))
    def test_use_stamina_item_at_limit_does_not_consume_item(self, _masters, save_update):
        save = {
            "player": {"level": 60, "stamina": 240, "stamina_updated_time": 1717200000},
            "inventory": {"items": [{"id": 123000001, "count": 1}]},
        }

        rewards = _use_item(encode_int(1, 123000001) + encode_int(2, 1), save, 1717200000)

        self.assertEqual(rewards, {})
        self.assertEqual(save["inventory"]["items"][0]["count"], 1)
        save_update.assert_not_called()

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "BattleCharacterMaster": [{"id": 101000002, "rarity": 3, "initialRank": 2,
                                   "initialGrade": 2, "initialLv": 1}],
        "CharacterLevelUpMaster": [
            {"lv": 1, "exp": 0}, {"lv": 2, "exp": 10}, {"lv": 3, "exp": 15},
            {"lv": 4, "exp": 20}, {"lv": 5, "exp": 25},
        ],
        "ItemMaster": [{"id": 114000001, "exp": 25}],
        "BackgroundMaster": [], "IconFrameMaster": [],
    }.get(name, []))
    @patch("server_core.rpc_api.server_timestamp", return_value=1717200000)
    @patch("server_core.rpc_api.load_save_data")
    def test_use_exp_item_updates_level_consumes_inventory_and_returns_schema(
            self, load_save, _time, _masters, save_update):
        save = {
            "player": {"uid": "10001", "level": 60},
            "characters": [{"id": 101000002, "level": 1, "rank": 2, "grade": 2}],
            "inventory": {"items": [{"id": 114000001, "count": 3}]},
            "progress": {},
        }
        load_save.return_value = save

        class Context:
            def set_code(self, _code):
                pass

        call = type("Call", (), {
            "method": "/takasho.schema.score.player_api.BattleCharacter/UseExpItemV1",
        })()
        rpc = TakashoGenericRpcHandler().service(call)
        item = encode_int(1, 114000001) + encode_int(2, 1)
        request = encode_string(1, item) + encode_int(2, 101000002)
        response = unpack(rpc.unary_unary(pack(request, BOOTSTRAP_COMMON_KEY), Context()), BOOTSTRAP_COMMON_KEY)
        fields = list(protobuf_fields(response))

        self.assertEqual([(field, wire) for field, wire, _ in fields], [(1, 0), (2, 2), (3, 2)])
        self.assertEqual(fields[0][2], 2)
        common = next(value for field, wire, value in fields if field == 2 and wire == 2)
        common_fields = list(protobuf_fields(common))
        character = next(value for field, wire, value in common_fields if field == 3 and wire == 2)
        character_fields = {field: value for field, wire, value in protobuf_fields(character) if wire == 0}
        self.assertEqual((character_fields[12], character_fields[13]), (3, 25))
        self.assertEqual((save["characters"][0]["level"], save["characters"][0]["exp"]), (3, 25))
        self.assertEqual(save["inventory"]["items"][0]["count"], 2)
        save_update.assert_called_once_with({"characters": save["characters"],
                                             "inventory": save["inventory"]})


if __name__ == "__main__":
    unittest.main()
