import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from protocol.protobuf_utils import encode_int, protobuf_fields
from server_core.protocol import BOOTSTRAP_COMMON_KEY
from config import MASTERDATA_VERSION
from server_core.rpc_api import TakashoGenericRpcHandler, _record_finished_section, _settle_battle
from protocol.codec import unpack


def request(result):
    return b"".join(encode_int(field, value) for field, value in enumerate((1, 10, 1000104, result), 1))


class BattleSettlementTests(unittest.TestCase):
    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.apply_offline_rewards", return_value=({"coins": 10}, {"items": []}))
    @patch("server_core.storage.load_master_rows")
    def test_win_applies_fixed_drops_and_records_first_clear(self, masters, apply_rewards, save_update):
        masters.side_effect = lambda name: {
            "AdvBattleMaster": [{"id": 1000104, "chapter": 1, "section": 10, "dropMasterId": 77}],
            "DropMaster": [{"id": 77, "fixedDrop": ["106000001:3000", "212000001:30"]}],
            "ChapterMaster": [{"chapter": 1, "section": 10, "firstClearRewards": []}],
        }[name]
        save = {"progress": {}}
        result, rewards, first_clear = _settle_battle(request(1), save)
        self.assertTrue(result)
        self.assertTrue(first_clear)
        self.assertEqual(rewards, {106000001: 3000, 212000001: 30})
        self.assertEqual(save["progress"]["cleared_sections"], [[1, 10]])
        apply_rewards.assert_called_once_with(save, rewards)
        save_update.assert_called_once()

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows")
    def test_chapter_first_clear_reward_is_paid_once_across_battle_and_section_finish(self, masters, _save_update):
        masters.side_effect = lambda name: {
            "AdvBattleMaster": [{"id": 1000104, "chapter": 1, "section": 10, "dropMasterId": 77}],
            "DropMaster": [{"id": 77, "fixedDrop": ["212000001:30"]}],
            "ChapterMaster": [{"id": 11, "chapter": 1, "section": 10,
                               "firstClearRewards": ["212000001:60"]}],
            "AdvRewardMaster": [],
        }.get(name, [])
        save = {"player": {"free_stones": 0}, "inventory": {"items": []}, "progress": {}}

        success, first_rewards, first_clear = _settle_battle(request(1), save)
        self.assertTrue(success)
        self.assertTrue(first_clear)
        self.assertEqual(first_rewards, {212000001: 90})
        self.assertEqual(save["player"]["free_stones"], 90)

        self.assertFalse(_record_finished_section(encode_int(1, 1) + encode_int(2, 10), save))
        self.assertEqual(save["player"]["free_stones"], 90)

        _, repeat_rewards, repeat_first_clear = _settle_battle(request(1), save)
        self.assertFalse(repeat_first_clear)
        self.assertEqual(repeat_rewards, {212000001: 30})
        self.assertEqual(save["player"]["free_stones"], 120)

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.apply_offline_rewards")
    @patch("server_core.storage.load_master_rows", return_value=[{"id": 1000104, "chapter": 1, "section": 10}])
    def test_defeat_never_pays_or_saves(self, _masters, apply_rewards, save_update):
        self.assertEqual(_settle_battle(request(2), {"progress": {}}), (False, {}, False))
        apply_rewards.assert_not_called()
        save_update.assert_not_called()

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.apply_offline_rewards", return_value=({}, {}))
    @patch("server_core.storage.load_master_rows")
    def test_win_records_three_stars_for_a_configured_stage(self, masters, _apply_rewards, save_update):
        masters.side_effect = lambda name: {
            "AdvBattleMaster": [{"id": 10, "chapter": 1, "section": 10,
                                 "battleId": 1100701, "dropMasterId": 77}],
            "DropMaster": [{"id": 77, "fixedDrop": []}],
            "ChapterMaster": [{"chapter": 1, "section": 10, "firstClearRewards": []}],
            "BattleStageMaster": [{"id": 1100701, "checkStarNum": True,
                                    "star1Condition": 1, "star2Condition": 2, "star3Condition": 3}],
            "BattleStarConditionMaster": [{"id": 1}, {"id": 2}, {"id": 3}],
        }.get(name, [])
        battle_request = (encode_int(1, 1) + encode_int(2, 10) +
                          encode_int(3, 10) + encode_int(4, 1))
        save = {"progress": {}}

        success, _rewards, _first_clear = _settle_battle(battle_request, save)

        self.assertTrue(success)
        self.assertEqual(save["progress"]["battle_achievements"], {"1100701": [1, 2, 3]})
        self.assertEqual(save_update.call_args.args[0]["progress"], save["progress"])

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.apply_offline_rewards")
    @patch("server_core.storage.load_master_rows")
    def test_precleared_battle_does_not_pay_first_clear_rewards(self, masters, apply_rewards, _save_update):
        masters.side_effect = lambda name: {
            "AdvBattleMaster": [{"id": 1000104, "chapter": 2, "section": 10, "dropMasterId": 77}],
            "DropMaster": [{"id": 77, "fixedDrop": []}],
            "ChapterMaster": [{"chapter": 2, "section": 10,
                               "firstClearRewards": ["212000001:60"]}],
        }[name]
        save = {"player": {"free_stones": 0},
                "progress": {"cleared_sections": [[2, 10]]}, "inventory": {"items": []}}

        battle_request = (encode_int(1, 2) + encode_int(2, 10) +
                          encode_int(3, 1000104) + encode_int(4, 1))
        success, rewards, first_clear = _settle_battle(battle_request, save)

        self.assertTrue(success)
        self.assertFalse(first_clear)
        self.assertEqual(rewards, {})
        self.assertEqual(save["player"]["free_stones"], 0)
        self.assertEqual(save["progress"]["claimed_first_clear_rewards"], [[2, 10]])
        apply_rewards.assert_called_once_with(save, {})

    @patch("server_core.rpc_api.server_timestamp", return_value=1717200000)
    @patch("server_core.rpc_api.load_save_data", return_value={"player": {"uid": "10001"}})
    def test_set_deck_returns_common_response_and_system(self, _save, _time):
        class Call:
            method = "/takasho.schema.score.player_api.Player/SetDeckV1"

        class Context:
            def set_code(self, _code):
                pass

        rpc = TakashoGenericRpcHandler().service(Call())
        response = unpack(rpc.unary_unary(b"", Context()), BOOTSTRAP_COMMON_KEY)
        fields = list(protobuf_fields(response))
        self.assertEqual([(field, wire) for field, wire, _ in fields], [(1, 2), (2, 2)])
        common = next(value for field, _, value in fields if field == 1)
        self.assertEqual({field for field, _, _ in protobuf_fields(common)}, {1, 5, 6, 21, 34, 36})

    @patch("server_core.rpc_api.server_timestamp", return_value=1717200000)
    @patch("server_core.rpc_api.load_save_data", return_value={"player": {"uid": "10001"}})
    def test_set_adv_location_returns_common_response_and_system(self, _save, _time):
        class Call:
            method = "/takasho.schema.score.player_api.Player/SetAdvLocationV1"

        class Context:
            def set_code(self, _code):
                pass

        rpc = TakashoGenericRpcHandler().service(Call())
        response = unpack(rpc.unary_unary(b"", Context()), BOOTSTRAP_COMMON_KEY)
        fields = list(protobuf_fields(response))
        self.assertEqual([(field, wire) for field, wire, _ in fields], [(1, 2), (2, 2)])
        common = next(value for field, _, value in fields if field == 1)
        self.assertEqual({field for field, _, _ in protobuf_fields(common)}, {1, 5, 6, 21, 34, 36})

    @patch("server_core.rpc_api.server_timestamp", return_value=1717200000)
    @patch("server_core.rpc_api.load_save_data", return_value={"player": {"uid": "10001"}})
    def test_start_battle_returns_version_and_seed(self, _save, _time):
        class Call:
            method = "/takasho.schema.score.player_api.Pve/StartBattleV1"

        class Context:
            def set_code(self, _code):
                pass

        rpc = TakashoGenericRpcHandler().service(Call())
        response = unpack(rpc.unary_unary(b"", Context()), BOOTSTRAP_COMMON_KEY)
        fields = list(protobuf_fields(response))
        self.assertEqual([(field, wire) for field, wire, _ in fields], [(1, 2), (2, 2), (3, 2)])
        result = next(value for field, _, value in fields if field == 3)
        self.assertEqual(list(protobuf_fields(result)), [
            (1, 2, MASTERDATA_VERSION.encode()), (2, 0, 1717200000),
        ])

    @patch("server_core.rpc_api.server_timestamp", return_value=1717200000)
    @patch("server_core.rpc_api.load_save_data", return_value={"player": {"uid": "10001"}})
    def test_home_initialization_rpcs_return_their_schema_fields(self, _save, _time):
        class Context:
            def set_code(self, _code):
                pass

        for method, expected in (
            ("/takasho.schema.score.player_api.Utils/PingV1", [(1, 2)]),
            ("/takasho.schema.score.player_api.Crm/GetCrmGiftV1", [(2, 2)]),
            ("/takasho.schema.score.player_api.Reddot/GetReddotInfoV1", [(90, 2)]),
        ):
            with self.subTest(method=method):
                call = type("Call", (), {"method": method})()
                rpc = TakashoGenericRpcHandler().service(call)
                response = unpack(rpc.unary_unary(b"", Context()), BOOTSTRAP_COMMON_KEY)
                self.assertEqual(
                    [(field, wire) for field, wire, _ in protobuf_fields(response)], expected,
                )

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.apply_offline_rewards")
    @patch("server_core.storage.load_master_rows", return_value=[])
    def test_unmatched_battle_never_pays(self, _masters, apply_rewards, save_update):
        self.assertEqual(_settle_battle(request(1), {"progress": {}}), (False, {}, False))
        apply_rewards.assert_not_called()
        save_update.assert_not_called()


if __name__ == "__main__":
    unittest.main()
