import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from protocol.codec import pack, unpack
from protocol.protobuf_utils import encode_int, protobuf_fields
from server_core.protocol import BOOTSTRAP_COMMON_KEY
from server_core.rpc_api import TakashoGenericRpcHandler
from server_core.rpc_mission import (_activity_checkin_status_response,
                                     _activity_get_all_checkin_rewards_response)


class ActivityCheckinRpcTests(unittest.TestCase):
    def test_get_all_checkin_rewards_returns_initialized_player_record(self):
        save = {"player": {"uid": "10001"}, "progress": {}}

        class Context:
            def set_code(self, _code):
                pass

        method = "/takasho.schema.score.player_api.Activity/GetAllCheckInRewardsV1"
        rpc = TakashoGenericRpcHandler().service(type("Call", (), {"method": method})())
        request = pack(encode_int(1, 200001), BOOTSTRAP_COMMON_KEY)
        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.update_save_data") as save_update):
            response = list(protobuf_fields(unpack(rpc.unary_unary(request, Context()),
                                                  BOOTSTRAP_COMMON_KEY)))

        self.assertEqual([field for field, _, _ in response], [1, 2, 3])
        checkin = next(value for field, wire, value in response if field == 2 and wire == 2)
        fields = list(protobuf_fields(checkin))
        self.assertIn((1, 2, b"10001"), fields)
        self.assertIn((2, 0, 200001), fields)
        save_update.assert_not_called()

    def test_checkin_status_initializes_current_month_and_returns_saved_days(self):
        save = {"player": {"uid": "10001", "create_time": 1688140800}, "progress": {}}

        class Context:
            def set_code(self, _code):
                pass

        method = "/takasho.schema.score.player_api.Activity/GetCheckInStatusV1"
        rpc = TakashoGenericRpcHandler().service(type("Call", (), {"method": method})())
        request = pack(encode_int(1, 200001), BOOTSTRAP_COMMON_KEY)
        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.storage.load_master_rows", side_effect=lambda name: {
                  "ActivityCheckInMaster": [{"id": 200001}],
                  "MonthlyCheckinRewardsMaster": [
                      {"id": 1301, "month": 10, "date": 1, "rewards": []},
                      {"id": 1331, "month": 10, "date": 31, "rewards": []},
                  ],
              }.get(name, [])),
              patch("server_core.rpc_mission.datetime") as clock,
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.update_save_data") as save_update):
            clock.now.return_value = datetime(2026, 10, 26)
            response = list(protobuf_fields(unpack(rpc.unary_unary(request, Context()), BOOTSTRAP_COMMON_KEY)))

        self.assertEqual([field for field, _, _ in response], [1, 2])
        checkin = next(value for field, wire, value in response if field == 1 and wire == 2)
        values = {field: value for field, wire, value in protobuf_fields(checkin) if wire == 0}
        player_id = next(value for field, wire, value in protobuf_fields(checkin) if field == 1 and wire == 2)
        self.assertEqual(player_id, b"10001")
        self.assertEqual(values[2], 200001)
        self.assertEqual(values[4], 0)
        self.assertEqual(values[92], 1717200000)
        self.assertEqual(save["progress"]["monthly_checkin"], {
            "month": 10, "year": 2026, "signed_days": [], "claimed_today": False,
        })
        save_update.assert_called_once_with({"progress": save["progress"]})

    def test_checkin_status_keeps_valid_days_and_marks_today(self):
        save = {"player": {}, "progress": {"monthly_checkin": {
            "month": 10, "year": 2026, "signed_days": [1, 26, 32], "claimed_today": False,
        }}}
        request = encode_int(1, 200001)
        with (patch("server_core.storage.load_master_rows", side_effect=lambda name: {
                  "ActivityCheckInMaster": [{"id": 200001}],
                  "MonthlyCheckinRewardsMaster": [
                      {"id": 1301, "month": 10, "date": 1},
                      {"id": 1326, "month": 10, "date": 26},
                  ],
              }.get(name, [])),
              patch("server_core.rpc_mission.datetime") as clock,
              patch("server_core.storage.update_save_data") as save_update):
            clock.now.return_value = datetime(2026, 10, 26)
            response = _activity_checkin_status_response(request, save, "10001", b"system", 20)

        checkin = next(value for field, wire, value in protobuf_fields(response) if field == 1 and wire == 2)
        fields = list(protobuf_fields(checkin))
        self.assertEqual([value for field, wire, value in fields if field == 3 and wire == 0], [1, 26])
        self.assertIn((4, 0, 1), fields)
        save_update.assert_called_once_with({"progress": save["progress"]})

    def test_checkin_status_resets_old_month(self):
        save = {"progress": {"monthly_checkin": {
            "month": 9, "year": 2026, "signed_days": [1, 26], "claimed_today": True,
        }}}
        request = encode_int(1, 200001)
        with (patch("server_core.storage.load_master_rows", side_effect=lambda name: {
                  "ActivityCheckInMaster": [{"id": 200001}],
                  "MonthlyCheckinRewardsMaster": [{"id": 1301, "month": 10, "date": 1}],
              }.get(name, [])),
              patch("server_core.rpc_mission.datetime") as clock,
              patch("server_core.storage.update_save_data") as save_update):
            clock.now.return_value = datetime(2026, 10, 26)
            _activity_checkin_status_response(request, save, "10001", b"system", 20)

        self.assertEqual(save["progress"]["monthly_checkin"], {
            "month": 10, "year": 2026, "signed_days": [], "claimed_today": False,
        })
        save_update.assert_called_once_with({"progress": save["progress"]})

    def test_level_reward_status_returns_only_claimed_master_levels(self):
        save = {"player": {"uid": "10001"}, "progress": {"claimed_level_rewards": [5, 15, 60]}}

        class Context:
            def set_code(self, _code):
                pass

        method = "/takasho.schema.score.player_api.Activity/GetLevelRewardStatusV1"
        rpc = TakashoGenericRpcHandler().service(type("Call", (), {"method": method})())
        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.storage.load_master_rows", side_effect=lambda name: (
                  [{"id": i, "requirePlayerLevel": level, "rewards": []}
                   for i, level in enumerate((5, 10, 15, 20, 25, 30, 35), 1)]
                  if name == "LevelRewardMaster" else [])),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.update_save_data") as save_update):
            response = list(protobuf_fields(unpack(
                rpc.unary_unary(b"", Context()), BOOTSTRAP_COMMON_KEY)))

        self.assertEqual([value for field, wire, value in response if field == 1 and wire == 0], [5, 15])
        self.assertEqual([field for field, _, _ in response][-1], 2)
        save_update.assert_not_called()


if __name__ == "__main__":
    unittest.main()
