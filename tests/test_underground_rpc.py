import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from protocol.codec import pack, unpack
from protocol.protobuf_utils import encode_int, encode_string, protobuf_fields
from server_core.protocol import BOOTSTRAP_COMMON_KEY
from server_core.rpc_api import TakashoGenericRpcHandler


class UndergroundRpcTests(unittest.TestCase):
    def test_read_routes_return_masterdata_without_saving(self):
        masters = {
            "UndergroundChapterMaster": [
                {"id": 1, "undergroundLevelMasterId": 1, "unlockCondition": []},
                {"id": 2, "undergroundLevelMasterId": 1, "unlockCondition": ["1:15"]},
                {"id": 3, "undergroundLevelMasterId": 2, "unlockCondition": ["202:1001"]},
            ],
            "UndergroundSectionMaster": [
                {"id": 1001, "undergroundChapterMasterId": 1, "unlockCondition": [], "isexclude": 0},
                {"id": 1002, "undergroundChapterMasterId": 1, "unlockCondition": ["202:1001"], "isexclude": 0},
                {"id": 2001, "undergroundChapterMasterId": 2, "unlockCondition": [], "isexclude": 1},
                {"id": 3001, "undergroundChapterMasterId": 3, "unlockCondition": [], "isexclude": 0},
            ],
            "UndergroundEventMaster": [
                {"id": 1, "undergroundSectionMasterId": 1001, "progressWeight": 2,
                 "progressWeight2": 0, "show": True, "hide": False},
                {"id": 2, "undergroundSectionMasterId": 1001, "progressWeight": 3,
                 "progressWeight2": 1, "show": True, "hide": False},
                {"id": 3, "undergroundSectionMasterId": 1001, "progressWeight": 50,
                 "progressWeight2": 50, "show": False, "hide": False},
            ],
        }
        save = {"player": {"uid": "10001", "level": 60, "avatar_id": 1001,
                           "create_time": 1688140800}, "progress": {}}
        before = copy.deepcopy(save)

        class Context:
            def set_code(self, _code):
                pass

        def call(method, request=b""):
            rpc = TakashoGenericRpcHandler().service(type("Call", (), {"method": method})())
            packed = pack(request, BOOTSTRAP_COMMON_KEY) if request else b""
            return list(protobuf_fields(unpack(rpc.unary_unary(packed, Context()), BOOTSTRAP_COMMON_KEY)))

        def row(fields, tag):
            return next(value for field, wire, value in fields if field == tag and wire == 2)

        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.load_master_rows", side_effect=lambda name: masters.get(name, [])),
              patch("server_core.storage.update_save_data") as save_update):
            profile = call("/takasho.schema.score.player_api.Underground/GetProfileV1", encode_int(1, 1))
            self.assertEqual([field for field, _, _ in profile], [1, 2, 2, 3, 3, 11])
            profile_fields = list(protobuf_fields(row(profile, 1)))
            self.assertEqual(next(value for field, _, value in profile_fields if field == 2), b"10001")
            chapters = [value for field, wire, value in profile if field == 3 and wire == 2]
            self.assertEqual(len(chapters), 2)
            self.assertTrue(all(next(value for field, _, value in protobuf_fields(chapter) if field == 3) == 1
                                for chapter in chapters))

            all_chapters = call("/takasho.schema.score.player_api.Underground/GetAllChaptersV1")
            self.assertEqual(all_chapters[-1][:2], (11, 2))
            section_rows = [value for field, wire, value in all_chapters if field == 1 and wire == 2]
            by_id = {next(value for field, _, value in protobuf_fields(section) if field == 1): section
                     for section in section_rows}
            self.assertEqual(len(by_id), 4)
            self.assertEqual(next(value for field, _, value in protobuf_fields(by_id[1001]) if field == 2), 1)
            self.assertEqual(next(value for field, _, value in protobuf_fields(by_id[1002]) if field == 2), 0)
            self.assertEqual(next(value for field, _, value in protobuf_fields(by_id[2001]) if field == 2), 0)
            self.assertEqual(next(value for field, _, value in protobuf_fields(by_id[1001]) if field == 3), 0)
            self.assertEqual(next(value for field, _, value in protobuf_fields(by_id[1001]) if field == 5), 5)
            self.assertEqual(next(value for field, _, value in protobuf_fields(by_id[1001]) if field == 8), 1)

            chapter = call("/takasho.schema.score.player_api.Underground/GetChapterV1", encode_int(1, 1))
            chapter_sections = [value for field, wire, value in chapter if field == 2 and wire == 2]
            self.assertEqual(len(chapter_sections), 2)
            self.assertEqual(next(value for field, _, value in protobuf_fields(row(chapter, 1)) if field == 2), 1)
            save_update.assert_not_called()
        self.assertEqual(save, before)

    def test_start_section_consumes_cost_once_and_finishes_typed_event(self):
        masters = {
            "UndergroundChapterMaster": [
                {"id": 1, "undergroundLevelMasterId": 1, "unlockCondition": []},
            ],
            "UndergroundSectionMaster": [
                {"id": 1001, "undergroundChapterMasterId": 1, "unlockCondition": [],
                 "startCostContents": ["110000001:40"], "isexclude": 0},
            ],
            "UndergroundEventMaster": [
                {"id": 100110, "undergroundSectionMasterId": 1001,
                 "battleStageMasterId": 0, "show": False, "hide": False,
                 "progressWeight": 0, "progressWeight2": 0},
            ],
            "PlayerLevelMaster": [{"level": 60, "staminaLimit": 240}],
            "GlobalConfigMaster": [{"id": 3, "data": 360}],
        }
        save = {
            "player": {"uid": "10001", "level": 60, "stamina": 240,
                       "stamina_updated_time": 1717200000, "create_time": 1688140800,
                       "profile_deck": [101000001]},
            "inventory": {"items": []},
            "progress": {},
        }

        class Context:
            def set_code(self, _code):
                pass

        def call(method, request):
            rpc = TakashoGenericRpcHandler().service(type("Call", (), {"method": method})())
            return list(protobuf_fields(unpack(
                rpc.unary_unary(pack(request, BOOTSTRAP_COMMON_KEY), Context()),
                BOOTSTRAP_COMMON_KEY,
            )))

        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.load_master_rows", side_effect=lambda name: masters.get(name, [])),
              patch("server_core.storage.update_save_data") as save_update):
            started = call("/takasho.schema.score.player_api.Underground/StartSectionV1",
                           encode_int(1, 1001))
            event = next(value for field, wire, value in started if field == 1 and wire == 2)
            self.assertEqual(next(value for field, _, value in protobuf_fields(event) if field == 2), 100110)
            self.assertTrue(any(field == 11 and wire == 2 for field, wire, _ in started))
            self.assertTrue(any(field == 12 and wire == 2 for field, wire, _ in started))
            self.assertEqual(save["player"]["stamina"], 200)
            self.assertIn("1001", save["progress"]["underground"]["started_sections"])

            call("/takasho.schema.score.player_api.Underground/StartSectionV1", encode_int(1, 1001))
            self.assertEqual(save["player"]["stamina"], 200)

            finished = call("/takasho.schema.score.player_api.Underground/FinishEventV1",
                            encode_int(1, 100110))
            event = next(value for field, wire, value in finished if field == 2 and wire == 2)
            self.assertEqual(next(value for field, _, value in protobuf_fields(event) if field == 3), 1)
            self.assertIn((3, 0, 100110), finished)
            self.assertEqual([field for field, _, _ in finished][-2:], [11, 12])
            self.assertEqual(save["progress"]["underground"]["finished_events"]["100110"]["finished_count"], 1)
            self.assertEqual(save_update.call_count, 3)

    def test_battle_result_and_event_claim_pay_rewards_once(self):
        masters = {
            "UndergroundEventMaster": [
                {"id": 100103, "undergroundSectionMasterId": 1001, "type": 1,
                 "battleStageMasterId": 1000107, "rewards": [],
                 "firstClearRewards": ["106000001:50", "103001015:3"],
                 "repeatable": False},
                {"id": 100105, "undergroundSectionMasterId": 1001, "type": 2,
                 "battleStageMasterId": 0, "rewards": ["106000001:5000", "103001007:3"],
                 "firstClearRewards": [], "repeatable": False},
            ],
        }
        save = {
            "player": {"uid": "10001", "level": 60, "create_time": 1688140800,
                       "coins": 100, "free_stones": 0, "free_gems": 0},
            "characters": [], "inventory": {"items": []},
            "progress": {"underground": {"started_sections": {
                "1001": {"started_at": 1717200000},
            }, "finished_events": {}}},
        }

        class Context:
            def set_code(self, _code):
                pass

        def call(method, request):
            rpc = TakashoGenericRpcHandler().service(type("Call", (), {"method": method})())
            return list(protobuf_fields(unpack(
                rpc.unary_unary(pack(request, BOOTSTRAP_COMMON_KEY), Context()),
                BOOTSTRAP_COMMON_KEY,
            )))

        battle = "/takasho.schema.score.player_api.Underground/"
        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.load_master_rows", side_effect=lambda name: masters.get(name, [])),
              patch("server_core.storage.update_save_data") as save_update):
            started = call(battle + "StartBattleV1", encode_int(1, 100103))
            self.assertEqual([(field, wire) for field, wire, _ in started],
                             [(1, 2), (2, 2), (3, 2), (4, 2)])
            self.assertEqual(save["progress"]["underground"]["started_sections"]["1001"]["battle_event_id"], 100103)

            battle_end = encode_int(17, 1)
            finished = call(battle + "FinishBattleV1",
                            encode_int(1, 100103) + encode_string(4, battle_end))
            self.assertEqual([(field, wire) for field, wire, _ in finished],
                             [(1, 2), (2, 2), (11, 2), (12, 0), (13, 2)])
            end_result = next(value for field, wire, value in finished if field == 11 and wire == 2)
            end_fields = list(protobuf_fields(end_result))
            self.assertIn((1, 0, 1), end_fields)
            first_reward = next(value for field, wire, value in end_fields if field == 7 and wire == 2)
            self.assertEqual(list(protobuf_fields(first_reward)), [(1, 0, 106000001), (2, 0, 50)])
            self.assertEqual(save["player"]["coins"], 150)
            self.assertEqual(save["inventory"]["items"], [{"id": 103001015, "count": 3}])
            battle_state = save["progress"]["underground"]["finished_events"]["100103"]
            self.assertEqual(battle_state["pending_claims"], 0)
            self.assertEqual(battle_state["claimed_count"], 1)

            claimed = call(battle + "ClaimEventV1", encode_int(1, 100103))
            self.assertEqual([(field, wire) for field, wire, _ in claimed],
                             [(1, 2), (2, 2), (3, 2), (4, 0), (11, 2), (12, 2)])
            claim_rewards = next(value for field, wire, value in claimed if field == 3 and wire == 2)
            self.assertEqual(list(protobuf_fields(claim_rewards)), [])
            self.assertEqual(save["player"]["coins"], 150)
            self.assertEqual(save["inventory"]["items"], [{"id": 103001015, "count": 3}])

            call(battle + "ClaimEventV1", encode_int(1, 100103))
            self.assertEqual(save["player"]["coins"], 150)
            self.assertEqual(save["inventory"]["items"], [{"id": 103001015, "count": 3}])

            call(battle + "ClaimEventV1", encode_int(1, 100105))
            self.assertEqual(save["player"]["coins"], 5150)
            self.assertEqual(save["inventory"]["items"], [
                {"id": 103001015, "count": 3}, {"id": 103001007, "count": 3},
            ])
            call(battle + "ClaimEventV1", encode_int(1, 100105))
            self.assertEqual(save["player"]["coins"], 5150)
            self.assertEqual(save_update.call_count, 6)


if __name__ == "__main__":
    unittest.main()
