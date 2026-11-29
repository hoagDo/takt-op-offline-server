import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from protocol.protobuf_utils import encode_int, encode_string, protobuf_fields
from server_core.rpc_api import (
    _battle_achievement_response,
    _battle_activities_response,
    _battle_activity_battle_response,
    _battle_activity_piot_response,
    _common_keywords_proto,
    _common_player_items,
    _user_battle_activity_info_response,
)


class ReportRuntimeFixTests(unittest.TestCase):
    @patch("server_core.rpc_player.storage.load_master_rows", return_value=[{"id": 103000051}])
    def test_common_response_includes_saved_items(self, _item_master):
        save = {"player": {"create_time": 10}, "inventory": {"items": [
            {"id": 103000051, "count": 5}, {"id": 106000001, "count": 0},
            {"id": 101000004, "count": 2},
        ]}}
        items = [value for field, wire, value in protobuf_fields(_common_player_items(save, "10001", 20))
                 if field == 2 and wire == 2]
        self.assertEqual(len(items), 1)
        fields = dict((field, value) for field, wire, value in protobuf_fields(items[0]) if wire == 0)
        self.assertEqual((fields[2], fields[3], fields[91], fields[92]), (103000051, 5, 10, 20))

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", return_value=[
        {"id": 118000150, "characterMasterIds": [100000001]},
    ])
    def test_keyword_reward_migrates_out_of_player_items_and_uses_keyword_schema(self, _masters, save_update):
        save = {"player": {"create_time": 10}, "inventory": {"items": [
            {"id": 118000150, "count": 1, "created_at": 11},
        ]}}

        keywords = [value for field, wire, value in
                    protobuf_fields(_common_keywords_proto(save, "10001", 20))
                    if field == 25 and wire == 2]
        player_items = [value for field, wire, value in
                        protobuf_fields(_common_player_items(save, "10001", 20))
                        if field == 2 and wire == 2]

        self.assertEqual(player_items, [])
        self.assertEqual(save["inventory"]["items"], [])
        self.assertEqual(save["inventory"]["keywords"][0]["id"], 118000150)
        self.assertEqual([(field, wire, value) for field, wire, value in protobuf_fields(keywords[0])], [
            (1, 2, b"10001"), (2, 0, 118000150), (3, 0, 100000001),
            (91, 0, 11), (92, 0, 20),
        ])
        save_update.assert_called_once_with({"inventory": save["inventory"]})

    @patch("server_core.storage.load_master_rows")
    def test_battle_activities_returns_only_active_master_rows(self, load_rows):
        load_rows.return_value = [
            {"id": 1, "name": "expired", "startTime": "2023-01-01 00:00:00",
             "endTime": "2023-02-01 00:00:00", "showStartTime": "2023-01-01 00:00:00",
             "showEndTime": "2023-02-01 00:00:00"},
            {"id": 3, "name": "active", "startTime": "2024-01-01 00:00:00",
             "endTime": "2025-01-01 00:00:00", "showStartTime": "2024-01-01 00:00:00",
             "showEndTime": "2025-01-01 00:00:00"},
        ]
        response = _battle_activities_response(encode_string(2, b"system"), 1717200000)
        rows = [value for field, wire, value in protobuf_fields(response) if field == 1 and wire == 2]
        self.assertEqual(len(rows), 1)
        info = dict((field, value) for field, wire, value in protobuf_fields(rows[0]))
        self.assertEqual((info[1], info[2]), (3, b"active"))
        self.assertEqual(load_rows.call_args.args, ("BattleActivityMaster",))

    @patch("server_core.storage.load_master_rows", return_value=[
        {"id": 10, "battleActivityMasterId": 3, "plotName": "plot", "sort": 2,
         "preBattleId": 0, "requireCondition": ["9:1:1"], "rewards": ["212000001:1"]},
    ])
    def test_battle_activity_piot_response_uses_verified_schema(self, _load_rows):
        response = _battle_activity_piot_response(encode_int(1, 3), b"system")
        rows = [value for field, wire, value in protobuf_fields(response) if field == 1 and wire == 2]
        self.assertEqual(len(rows), 1)
        fields = {field: value for field, wire, value in protobuf_fields(rows[0]) if wire == 0}
        self.assertEqual((fields[2], fields[3], fields[5], fields[7]), (10, 3, 2, 0))
        self.assertEqual([value for field, wire, value in protobuf_fields(rows[0]) if field == 8], [b"9:1:1"])

    @patch("server_core.storage.load_master_rows", return_value=[
        {"id": 20, "battleActivityMasterId": 3, "sort": 1, "stageId": 2,
         "stageType": 3, "questId": 1, "battleId": 1301011, "battleId_repeat": 0,
         "prePiotId": 10, "battleType": 1, "consume": ["103003030:1"],
         "rewards": ["212000001:10"], "dropId": [7]},
    ])
    def test_battle_activity_battle_config_is_read_only(self, _load_rows):
        response = _battle_activity_battle_response(encode_int(1, 3), b"system")
        rows = [value for field, wire, value in protobuf_fields(response) if field == 1 and wire == 2]
        fields = {field: value for field, wire, value in protobuf_fields(rows[0]) if wire == 0}
        self.assertEqual((fields[2], fields[30], fields[60], fields[120]), (20, 3, 1301011, 7))

    def test_battle_achievement_response_does_not_invent_saved_progress(self):
        request = encode_string(1, b"\xe9\x07\xea\x07")
        response = _battle_achievement_response(request, {"progress": {}}, "10001", b"system", 20)
        self.assertEqual(response, encode_string(2, b"system"))

    def test_battle_achievement_response_returns_saved_star_progress(self):
        request = encode_int(1, 10101)
        response = _battle_achievement_response(
            request, {"progress": {"battle_achievements": {"10101": [1, 2, 3]}}},
            "10001", b"system", 20,
        )
        achievement = next(value for field, wire, value in protobuf_fields(response)
                           if field == 1 and wire == 2)
        fields = list(protobuf_fields(achievement))
        self.assertEqual([value for field, wire, value in fields if field == 3 and wire == 0], [1, 2, 3])
        self.assertIn((4, 0, 3), fields)

    def test_user_activity_info_uses_schema_fields_and_is_empty(self):
        response = _user_battle_activity_info_response(b"common", b"system")
        fields = dict((field, value) for field, wire, value in protobuf_fields(response))
        self.assertEqual(fields, {7: b"system", 10: b"common"})


if __name__ == "__main__":
    unittest.main()
