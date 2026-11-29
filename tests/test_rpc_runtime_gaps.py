import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from protocol.codec import pack, unpack
from protocol.protobuf_utils import encode_int, encode_string, protobuf_fields
from server_core.config import MASTERDATA_VERSION
from server_core.protocol import BOOTSTRAP_COMMON_KEY
from server_core.rpc_api import TakashoGenericRpcHandler
from server_core.rpc_mission import (_daily_quest_get_available_response,
                                    _daily_quest_get_today_response,
                                    _login_activity_response,
                                    _monthly_checkin_rpc_response)
try:
    from scripts.audit_masterdata_integration import _classify_rpc, _rpc_dispatch_branches
except ImportError:
    _classify_rpc = _rpc_dispatch_branches = None


class RpcRuntimeGapTests(unittest.TestCase):
    class Context:
        def set_code(self, _code):
            pass

    def call(self, method, request=b""):
        handler = TakashoGenericRpcHandler().service(type("Call", (), {"method": method})())
        packed = pack(request, BOOTSTRAP_COMMON_KEY) if request else b""
        response = handler.unary_unary(packed, self.Context())
        return unpack(response, BOOTSTRAP_COMMON_KEY)

    def test_activity_mission_status_uses_mission_response_schema(self):
        save = {"player": {"uid": "10001", "create_time": 1688140800}, "progress": {}}
        masters = {
            "MissionMaster": [{"id": 700001, "missionCategory": 7}],
            "DailyQuestMaster": [],
        }
        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.storage.load_master_rows", side_effect=lambda name: masters.get(name, [])),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.update_save_data")):
            response = list(protobuf_fields(self.call(
                "/takasho.schema.score.player_api.Activity/GetMissionStatusV1",
                encode_int(1, 7),
            )))

        missions = [value for field, wire, value in response if field == 1 and wire == 2]
        self.assertEqual(len(missions), 1)
        self.assertIn((2, 0, 700001), list(protobuf_fields(missions[0])))
        self.assertEqual([field for field, _, _ in response], [1, 2, 3])

    def test_activity_mission_status_is_limited_to_region_activity_entries(self):
        save = {"player": {"uid": "10001", "region": 1}, "progress": {}}
        masters = {
            "MissionMaster": [
                {"id": 700001, "missionCategory": 7},
                {"id": 700002, "missionCategory": 7},
            ],
            "DailyQuestMaster": [],
            "ActivityMissionMaster": [{"id": 7000001}],
            "ActivityMaster": [{"id": 1, "activityMissionMasterId": 7000001, "region": [1, 2]}],
            "ActivityMissionEntryMaster": [
                {"id": 1, "activityMissionMasterId": 7000001, "missionMasterId": 700001},
            ],
        }
        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.storage.load_master_rows", side_effect=lambda name: masters.get(name, [])),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.update_save_data")):
            response = list(protobuf_fields(self.call(
                "/takasho.schema.score.player_api.Activity/GetMissionStatusV1",
                encode_int(1, 7),
            )))

        missions = [value for field, wire, value in response if field == 1 and wire == 2]
        self.assertEqual([next(value for field, _, value in protobuf_fields(row)
                               if field == 2 and isinstance(value, int))
                          for row in missions], [700001])

    def test_battle_character_bond_reward_rpc_alias_uses_existing_handler(self):
        save = {"player": {"uid": "10001"}, "progress": {}, "inventory": {"items": []}}
        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.rpc_api._receive_bond_level_reward", return_value=b"bond-result") as receive):
            response = self.call(
                "/takasho.schema.score.player_api.BattleCharacter/ReceiveBondLevelRewardV1")

        receive.assert_called_once()
        self.assertEqual(response, b"bond-result")

    def test_scene_data_round_trip_merges_map_labels_without_duplicates(self):
        save = {
            "player": {"uid": "10001", "name": "Conductor", "level": 1, "create_time": 1688140800},
            "inventory": {"items": [], "keywords": []}, "characters": [],
            "equipments": [], "phonemes": [], "bonds": [], "badges": [], "mails": [],
            "progress": {"scene_data": {"been_map_list": ["advBuilding[7]"]}},
        }
        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.update_save_data") as save_update):
            fetched = list(protobuf_fields(self.call(
                "/takasho.schema.score.player_api.SceneData/GetSceneData")))
            received = list(protobuf_fields(self.call(
                "/takasho.schema.score.player_api.SceneData/ReceiveSceneData",
                encode_string(1, "advBuilding[7]") +
                encode_string(1, "advBuilding[15]") +
                encode_string(1, "advBuilding[15]"),
            )))

        self.assertEqual([value for field, wire, value in fetched if field == 1 and wire == 2],
                         [b"advBuilding[7]"])
        self.assertEqual(received, [(1, 0, 1)])
        self.assertEqual(save["progress"]["scene_data"]["been_map_list"],
                         ["advBuilding[7]", "advBuilding[15]"])
        save_update.assert_called_once_with({"progress": save["progress"]})

    def test_shop_purchase_rpc_rejects_unconverted_real_money_without_mutation(self):
        save = {
            "player": {"uid": "10001", "name": "Conductor", "level": 1,
                       "coins": 5000, "free_gems": 400, "create_time": 1688140800},
            "inventory": {"items": [{"id": 128000003, "count": 2}], "keywords": []},
            "characters": [], "equipments": [], "phonemes": [], "bonds": [], "badges": [],
            "progress": {},
        }
        before = {key: value.copy() if isinstance(value, dict) else value for key, value in save.items()}
        product = {"id": 42001, "shopMasterId": 38, "show": True, "purchaseLimit": 1,
                   "costType": 2, "costId": 999000001, "rmbPrice": 1, "rebateContent": 0}
        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.get_master_row", return_value=product),
              patch("server_core.storage.update_save_data") as save_update):
            response = list(protobuf_fields(self.call(
                "/takasho.schema.score.player_api.Shop/PurchaseV1",
                encode_int(1, 42001) + encode_int(2, 1),
            )))

        self.assertFalse(any(field == 2 and wire == 2 for field, wire, _ in response))
        self.assertEqual(response[-2][0:2], (3, 2))
        self.assertEqual(response[-1], (4, 2, b""))
        self.assertEqual(save["player"]["coins"], before["player"]["coins"])
        self.assertEqual(save["inventory"], before["inventory"])
        save_update.assert_not_called()

    def test_daily_quest_get_available_returns_master_chapters(self):
        with patch("server_core.storage.load_master_rows", side_effect=lambda name: {
            "DailyQuestChapterMaster": [{
                "id": 4, "dailyQuestTypeMasterId": 3,
                "openWeekdays": [1, 3, 5], "requireStageId": 29,
            }],
        }.get(name, [])):
            response = _daily_quest_get_available_response(b"system")

        fields = list(protobuf_fields(response))
        self.assertEqual([field for field, _, _ in fields], [1, 2])
        chapter = next(value for field, wire, value in fields if field == 1 and wire == 2)
        chapter_fields = list(protobuf_fields(chapter))
        self.assertIn((1, 2, MASTERDATA_VERSION.encode()), chapter_fields)
        self.assertIn((2, 0, 4), chapter_fields)
        self.assertIn((3, 0, 3), chapter_fields)
        self.assertEqual([value for field, wire, value in chapter_fields if field == 4 and wire == 0],
                         [1, 3, 5])
        self.assertIn((5, 0, 29), chapter_fields)

    def test_daily_quest_get_today_returns_player_records_and_preserves_mission_state(self):
        save = {
            "player": {"uid": "10001", "create_time": 1688140800},
            "progress": {"daily_quests": {"date": "kept", "quests": {"x": {"progress": 2}}}},
        }
        masters = {
            "DailyQuestMaster": [{"id": 101}, {"id": 202}],
            "DailyQuestTypeMaster": [{"id": 3, "dropRewardTimes": 2}],
        }
        with (patch("server_core.storage.load_master_rows", side_effect=lambda name: masters.get(name, [])),
              patch("server_core.storage.update_save_data") as save_update):
            response = _daily_quest_get_today_response(save, "10001", b"system", 1717200000)

        fields = list(protobuf_fields(response))
        records = [value for field, wire, value in fields if field == 1 and wire == 2]
        self.assertEqual(len(records), 2)
        record_fields = list(protobuf_fields(records[0]))
        self.assertIn((1, 2, b"10001"), record_fields)
        self.assertIn((8, 0, 0), record_fields)
        self.assertIn((91, 0, 1688140800), record_fields)
        multiplier = next(value for field, wire, value in fields if field == 2 and wire == 2)
        self.assertEqual(list(protobuf_fields(multiplier)), [(1, 0, 3), (2, 0, 2)])
        self.assertEqual([field for field, _, _ in fields][-1], 10)
        self.assertEqual(save["progress"]["daily_quests"]["date"], "kept")
        self.assertEqual(set(save["progress"]["daily_quest_records"]["records"]), {"101", "202"})
        save_update.assert_called_once_with({"progress": save["progress"]})

    def test_daily_quest_runtime_methods_use_the_new_handlers(self):
        save = {
            "player": {"uid": "10001", "level": 60, "region": 1, "create_time": 1688140800},
            "progress": {}, "inventory": {"items": [], "keywords": []},
            "equipments": [], "phonemes": [], "characters": [], "bonds": [], "badges": [], "mails": [],
        }
        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.update_save_data")):
            today = list(protobuf_fields(self.call(
                "/takasho.schema.score.player_api.DailyQuest/GetToday")))
            available = list(protobuf_fields(self.call(
                "/takasho.schema.score.player_api.DailyQuest/GetAvailable")))

        self.assertEqual(len([value for field, wire, value in today if field == 1 and wire == 2]), 149)
        self.assertIn((4, 2), [(field, wire) for field, wire, _ in today])
        chapters = [value for field, wire, value in available if field == 1 and wire == 2]
        self.assertEqual(len(chapters), 11)
        self.assertEqual(available[-1][0:2], (2, 2))

    def test_monthly_checkin_returns_safe_status_and_signed_day_count(self):
        class FixedDate(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 10, 26)

        save = {"progress": {"monthly_checkin": {
            "month": 10, "year": 2026, "signed_days": [1, 26, 32], "claimed_today": False,
        }}}
        with (patch("server_core.rpc_mission.datetime", FixedDate),
              patch("server_core.storage.load_master_rows", side_effect=lambda name: {
                  "MonthlyCheckinRewardsMaster": [
                      {"id": 1001, "month": 10, "date": 1},
                      {"id": 1026, "month": 10, "date": 26},
                  ],
              }.get(name, [])),
              patch("server_core.storage.update_save_data")):
            response = list(protobuf_fields(_monthly_checkin_rpc_response(
                save, b"common", b"system")))

        values = {field: value for field, wire, value in response if wire == 0}
        self.assertEqual(values[1], 0)
        self.assertEqual(values[3], 2)
        self.assertIn((9, 2, b"common"), response)
        self.assertIn((10, 2, b"system"), response)

    def test_login_activity_lists_only_current_master_activities(self):
        now = 1717200000
        save = {"progress": {"login_rewards": {"last_login_date": "2024-05-31"}}}
        masters = {
            "LoginActivityMaster": [
                {"id": 1, "startTime": "202405010000", "endTime": "202406302359",
                 "permanentType": 1, "displayType": 2, "sortId": 5},
                {"id": 2, "startTime": "202301010000", "endTime": "202401010000",
                 "permanentType": 0, "displayType": 1, "sortId": 6},
            ],
            "LoginRewardMaster": [
                {"id": 11, "loginActivityMasterId": 1},
                {"id": 12, "loginActivityMasterId": 1},
                {"id": 21, "loginActivityMasterId": 2},
            ],
        }
        with patch("server_core.storage.load_master_rows",
                   side_effect=lambda name: masters.get(name, [])):
            response = list(protobuf_fields(_login_activity_response(save, b"system", now)))

        activities = [value for field, wire, value in response if field == 1 and wire == 2]
        self.assertEqual(len(activities), 1)
        fields = list(protobuf_fields(activities[0]))
        self.assertIn((1, 0, 1), fields)
        self.assertEqual([value for field, wire, value in fields if field == 4 and wire == 0], [11, 12])
        self.assertEqual([field for field, _, _ in response], [1, 2])
        self.assertEqual(response[-1], (2, 2, b"system"))

    def test_runtime_audit_recognizes_fixed_routes_and_remaining_fallbacks(self):
        if _classify_rpc is None or _rpc_dispatch_branches is None:
            self.skipTest("Optional audit_masterdata_integration script not included in clean release")
        branches = _rpc_dispatch_branches({"DailyQuestMaster"})
        method = "/takasho.schema.score.player_api.DailyQuest/GetToday"
        self.assertEqual(_classify_rpc(method, branches)[0], "exact")
        self.assertEqual(
            _classify_rpc("/takasho.schema.score.player_api.Activity/GetMissionStatusV1", branches)[0],
            "exact",
        )
        self.assertEqual(
            _classify_rpc("/takasho.schema.score.player_api.SceneData/GetSceneData", branches)[0],
            "exact",
        )


if __name__ == "__main__":
    unittest.main()
