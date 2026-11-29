import copy
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from protocol.codec import pack, unpack
from protocol.protobuf_utils import encode_int, encode_string, protobuf_fields
from server_core.protocol import BOOTSTRAP_COMMON_KEY
from server_core.rpc_api import TakashoGenericRpcHandler


class MissionRpcTests(unittest.TestCase):
    def setUp(self):
        self.save = {
            "player": {"uid": "10001", "level": 60, "create_time": 1688140800},
            "progress": {}, "characters": [], "inventory": {}, "mails": [],
        }
        self.before = copy.deepcopy(self.save)

    def call(self, method, request=b""):
        class Context:
            def set_code(self, _code):
                pass

        rpc = TakashoGenericRpcHandler().service(type("Call", (), {"method": method})())
        packed = pack(request, BOOTSTRAP_COMMON_KEY) if request else b""
        result = rpc.unary_unary(packed, Context())
        return list(protobuf_fields(unpack(result, BOOTSTRAP_COMMON_KEY)))

    def test_mission_response_matches_schema_and_does_not_write_progress(self):
        self.save["mission_records"] = {
            "100001": {"progress": 3, "can_receive": True, "receive_rewards_at": -1},
        }
        self.save["mission_points"] = {
            "points": {"1": 40}, "received": {"1": [1]},
        }
        self.save["progress"]["daily_quests"] = {
            "date": date.today().isoformat(), "points": 0, "claimed_points": [],
            "quests": {"100001": {
                "progress": 3, "can_receive": True, "receive_rewards_at": -1,
            }},
        }
        self.before = copy.deepcopy(self.save)
        masters = {
            "MissionMaster": [
                {"id": 100001, "missionCategory": 1},
                {"id": 200001, "missionCategory": 2},
                {"id": 900001, "missionCategory": 9},
                {"id": 300001, "missionCategory": 3},
            ],
        }
        with (patch("server_core.rpc_api.load_save_data", return_value=self.save),
              patch("server_core.storage.load_master_rows", side_effect=lambda name: masters.get(name, [])),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.update_save_data") as save_update):
            response = self.call(
                "/takasho.schema.score.player_api.Mission/GetAvailableV1",
                encode_string(1, bytes((1, 2, 9))),
            )

        missions = [value for field, wire, value in response if field == 1 and wire == 2]
        self.assertEqual(len(missions), 3)
        ids = [next(value for field, _, value in protobuf_fields(row) if field == 2) for row in missions]
        self.assertEqual(ids, [100001, 200001, 900001])
        unclaimed_at = next(value for field, _, value in protobuf_fields(missions[0]) if field == 11)
        self.assertEqual(unclaimed_at, 0xffffffffffffffff)
        mission_fields = {field: value for field, wire, value in protobuf_fields(missions[0]) if wire == 0}
        self.assertEqual((mission_fields[12], mission_fields[13]), (3, 1))
        point = next(value for field, wire, value in response if field == 2 and wire == 2)
        point_fields = list(protobuf_fields(point))
        self.assertIn((1, 2, b"10001"), point_fields)
        self.assertIn((2, 0, 40), point_fields)
        self.assertIn((5, 0, 1), point_fields)
        self.assertEqual(response[-1][0:2], (3, 2))
        save_update.assert_not_called()
        self.assertEqual(self.save, self.before)

    def test_stale_daily_quests_reset_and_persist_from_masterdata(self):
        self.save["progress"]["daily_quests"] = {
            "date": "2000-01-01", "points": 100, "claimed_points": [20, 40],
            "quests": {"100001": {"progress": 1, "status": 2}},
        }
        masters = {
            "MissionMaster": [{"id": 100001, "missionCategory": 1}],
            "DailyQuestMaster": [{"id": 10001}, {"id": 10002}],
        }
        with (patch("server_core.rpc_api.load_save_data", return_value=self.save),
              patch("server_core.storage.load_master_rows", side_effect=lambda name: masters.get(name, [])),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.update_save_data") as save_update):
            self.call(
                "/takasho.schema.score.player_api.Mission/GetAvailableV1",
                encode_string(1, bytes((1,))),
            )

        state = self.save["progress"]["daily_quests"]
        self.assertEqual(state["date"], date.today().isoformat())
        self.assertEqual((state["points"], state["claimed_points"]), (0, []))
        self.assertEqual(state["quests"], {
            "10001": {"progress": 0, "status": 0},
            "10002": {"progress": 0, "status": 0},
            "100001": {"progress": 0, "status": 0},
        })
        save_update.assert_called_once_with({"progress": self.save["progress"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "MissionPointRewardMaster": [{"id": 1, "missionCategory": 1, "targetPoint": 20,
                                      "rewards": ["212000001:10", "113000001:30"],
                                      "badgeMasterId": 0}],
        "MissionMaster": [], "BackgroundMaster": [], "IconFrameMaster": [],
        "EquipmentMaster": [], "ItemMaster": [],
    }.get(name, []))
    @patch("server_core.rpc_api.server_timestamp", return_value=1717200000)
    @patch("server_core.rpc_api.load_save_data")
    def test_point_reward_claim_checks_threshold_persists_and_pays_once(
            self, load_save, _time, _masters, save_update):
        self.save["player"]["free_stones"] = 0
        self.save["inventory"]["items"] = []
        self.save["mission_points"] = {"points": {"1": 20}, "received": {"1": []}}
        load_save.return_value = self.save

        response = self.call(
            "/takasho.schema.score.player_api.Mission/ReceivePointMissionRewardsV1",
            encode_int(1, 1),
        )

        self.assertEqual([(field, wire) for field, wire, _ in response], [(1, 2), (2, 2), (3, 2)])
        point = next(value for field, wire, value in response if field == 2 and wire == 2)
        self.assertIn((5, 0, 1), list(protobuf_fields(point)))
        self.assertEqual(self.save["mission_points"]["received"]["1"], [1])
        self.assertEqual(self.save["player"]["free_stones"], 10)
        self.assertEqual(self.save["player"]["exp"], 30)
        save_update.assert_called_once()

        save_update.reset_mock()
        self.call("/takasho.schema.score.player_api.Mission/ReceivePointMissionRewardsV1",
                  encode_int(1, 1))
        self.assertEqual(self.save["player"]["free_stones"], 10)
        save_update.assert_not_called()

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "MissionPointRewardMaster": [{"id": 1, "missionCategory": 1, "targetPoint": 20,
                                      "rewards": ["212000001:10"], "badgeMasterId": 0}],
        "MissionMaster": [], "BackgroundMaster": [], "IconFrameMaster": [],
        "EquipmentMaster": [], "ItemMaster": [],
    }.get(name, []))
    @patch("server_core.rpc_api.server_timestamp", return_value=1717200000)
    @patch("server_core.rpc_api.load_save_data")
    def test_point_reward_claim_rejects_ineligible_points(self, load_save, _time, _masters, save_update):
        self.save["player"]["free_stones"] = 4
        self.save["mission_points"] = {"points": {"1": 19}, "received": {"1": []}}
        load_save.return_value = self.save

        self.call("/takasho.schema.score.player_api.Mission/ReceivePointMissionRewardsV1",
                  encode_int(1, 1))

        self.assertEqual(self.save["player"]["free_stones"], 4)
        self.assertEqual(self.save["mission_points"]["received"]["1"], [])
        save_update.assert_not_called()

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "MissionPointRewardMaster": [{"id": 6, "missionCategory": 3, "targetPoint": 300,
                                      "rewards": ["212000001:200"], "badgeMasterId": 143000106}],
        "BadgeMaster": [{"id": 143000106}], "MissionMaster": [],
        "BackgroundMaster": [], "IconFrameMaster": [], "EquipmentMaster": [], "ItemMaster": [],
    }.get(name, []))
    @patch("server_core.rpc_api.server_timestamp", return_value=1717200000)
    @patch("server_core.rpc_api.load_save_data")
    def test_point_claim_returns_and_persists_masterdata_badge(self, load_save, _time, _masters, save_update):
        self.save["player"]["free_stones"] = 0
        self.save["mission_points"] = {"points": {"3": 300}, "received": {"3": []}}
        load_save.return_value = self.save

        response = self.call(
            "/takasho.schema.score.player_api.Mission/ReceivePointMissionRewardsV1",
            encode_int(1, 6),
        )

        common = next(value for field, wire, value in response if field == 1 and wire == 2)
        badge = next(value for field, wire, value in protobuf_fields(common) if field == 28 and wire == 2)
        badge_fields = list(protobuf_fields(badge))
        self.assertIn((2, 0, 143000106), badge_fields)
        self.assertEqual(self.save["badges"], [{
            "id": 143000106, "created_at": 1717200000, "updated_at": 1717200000,
        }])
        self.assertEqual(self.save["player"]["free_stones"], 200)
        save_update.assert_called_once()

    def test_battle_pass_uses_latest_region_season_after_expiry(self):
        masters = {
            "BattlePassSeasonMaster": [
                {"id": 6, "region": 1, "startTime": "20240215", "endTime": "20240316",
                 "expLevel": 100, "maxLevel": 50, "weekExplimit": 2000},
                {"id": 7, "region": 1, "startTime": "20240316", "endTime": "20240415",
                 "expLevel": 100, "maxLevel": 50, "weekExplimit": 2000},
                {"id": 211, "region": 3, "startTime": "20240325", "endTime": "20240425",
                 "expLevel": 100, "maxLevel": 50, "weekExplimit": 2000},
            ],
        }
        with (patch("server_core.rpc_api.load_save_data", return_value=self.save),
              patch("server_core.storage.load_master_rows", side_effect=lambda name: masters.get(name, [])),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.update_save_data") as save_update):
            response = self.call("/takasho.schema.score.player_api.BattlePass/GetBattlePassProfileV1")

        values = {field: value for field, wire, value in response if wire == 0}
        self.assertEqual(values[1], 7)
        self.assertGreater(values[6], 0)
        self.assertEqual(values.get(7, 0), 0)
        self.assertEqual(response[-1][0:2], (10, 2))
        save_update.assert_not_called()
        self.assertEqual(self.save, self.before)


if __name__ == "__main__":
    unittest.main()
