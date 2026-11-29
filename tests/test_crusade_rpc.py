import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from protocol.codec import pack, unpack
from protocol.protobuf_utils import encode_int, protobuf_fields
from server_core.protocol import BOOTSTRAP_COMMON_KEY
from server_core.rpc_api import TakashoGenericRpcHandler


class CrusadeRpcTests(unittest.TestCase):
    def test_roster_is_returned_to_crusade_and_deck_selection_persists(self):
        masters = {
            "BattleCharacterMaster": [
                {"id": 101000001, "characterMasterId": 100000001, "initialHp": 275, "initialAp": 20},
                {"id": 101000002, "characterMasterId": 100000002, "initialHp": 226, "initialAp": 20},
            ],
            "CrusadeLevelMaster": [
                {"id": 101, "crusadeEnvironmentMasterId": 101, "crusadeMapShowMasterIds": [10011]},
            ],
            "CrusadeMapMaster": [
                {"id": 111001, "crusadeMapShowMasterId": 10011},
            ],
        }
        save = {
            "player": {"uid": "10001", "name": "Conductor", "level": 60,
                       "create_time": 1688140800, "profile_deck": [101000001]},
            "characters": [{"id": 101000001, "unlocked": True},
                           {"id": 101000002, "unlocked": True}],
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

        def nested(fields, field_number):
            return [value for field, wire, value in fields if field == field_number and wire == 2]

        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.load_master_rows", side_effect=lambda name: masters.get(name, [])),
              patch("server_core.storage.update_save_data") as save_update,
              patch("server_core.rpc_api._crusade_runtime", {})):
            info = call("/takasho.schema.score.player_api.Crusade/GetInfoV1",
                        encode_int(1, 1001) + encode_int(2, 101))
            map_info = list(protobuf_fields(nested(info, 1)[0]))
            player_crusade = list(protobuf_fields(nested(map_info, 3)[0]))
            self.assertEqual(next(v for f, _, v in player_crusade if f == 16), 1)
            self.assertEqual(next(v for f, _, v in player_crusade if f == 91), 1717200000)
            self.assertEqual(next(v for f, _, v in player_crusade if f == 92), 1717200000)
            statuses = [list(protobuf_fields(value)) for value in nested(player_crusade, 11)]
            self.assertEqual({next(v for f, _, v in row if f == 1) for row in statuses},
                             {100000001})
            self.assertTrue(all(next(v for f, _, v in row if f == 2) == 1 for row in statuses))

            team = call("/takasho.schema.score.player_api.Crusade/GetTeamInfoV1", encode_int(1, 1001))
            members = [list(protobuf_fields(value)) for value in nested(team, 1)]
            self.assertEqual(len(members), 2)

            selected = call("/takasho.schema.score.player_api.Crusade/SetDeckV1",
                            encode_int(1, 1001) + encode_int(2, 100000002))
            self.assertIn("1001", save["progress"]["crusade_teams"])
            self.assertEqual(save["progress"]["crusade_teams"]["1001"], [100000002])
            selected_info = list(protobuf_fields(nested(selected, 1)[0]))
            selected_ids = {next(v for f, _, v in protobuf_fields(value) if f == 1)
                            for value in nested(selected_info, 11)}
            self.assertEqual(selected_ids, {100000002})
            save_update.assert_called_once_with({"progress": save["progress"]})

    def test_move_saves_only_a_valid_next_node(self):
        masters = {
            "BattleCharacterMaster": [],
            "CrusadeLevelMaster": [{"id": 101, "crusadeEnvironmentMasterId": 101,
                                    "crusadeMapShowMasterIds": [10011]}],
            "CrusadeMapMaster": [
                {"id": 111001, "crusadeMapShowMasterId": 10011, "next": [111002],
                 "crusadeEventGroupMasterIds": [1]},
                {"id": 111002, "crusadeMapShowMasterId": 10011, "next": [],
                 "crusadeEventGroupMasterIds": [2]},
            ],
            "CrusadeEventGroupMaster": [
                {"id": 1, "crusadeEventMasterIds": [20001]},
                {"id": 2, "crusadeEventMasterIds": [20002]},
            ],
        }
        save = {"player": {"uid": "10001"}, "characters": [], "progress": {}}

        class Context:
            def set_code(self, _code):
                pass

        def move(target):
            rpc = TakashoGenericRpcHandler().service(type("Call", (), {
                "method": "/takasho.schema.score.player_api.Crusade/MoveV1",
            })())
            request = encode_int(1, target) + encode_int(2, 1001)
            return list(protobuf_fields(unpack(
                rpc.unary_unary(pack(request, BOOTSTRAP_COMMON_KEY), Context()), BOOTSTRAP_COMMON_KEY)))

        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.load_master_rows", side_effect=lambda name: masters.get(name, [])),
              patch("server_core.storage.update_save_data") as save_update,
              patch("server_core.rpc_api._crusade_runtime", {})):
            first = move(111001)
            self.assertEqual(save["progress"]["crusade"]["current_node"], 111001)
            self.assertEqual(next(value for field, wire, value in first if field == 3 and wire == 0), 20001)

            move(111003)
            self.assertEqual(save["progress"]["crusade"]["current_node"], 111001)
            self.assertEqual(save_update.call_count, 1)

    def test_crusade_events_return_option_data_and_persist_result_treasures(self):
        masters = {
            "BattleCharacterMaster": [],
            "CrusadeLevelMaster": [{"id": 101, "crusadeEnvironmentMasterId": 101,
                                    "crusadeMapShowMasterIds": [10011]}],
            "CrusadeMapMaster": [{"id": 111001, "crusadeMapShowMasterId": 10011,
                                  "next": [], "crusadeEventGroupMasterIds": [1]}],
            "CrusadeEventGroupMaster": [{"id": 1, "crusadeEventMasterIds": [20001]}],
            "CrusadeEventMaster": [{"id": 20001, "type": 5, "free": False,
                                    "eventItemIcon": "", "start": 0, "needChoose": True,
                                    "values": [200011, 901], "dropTreasureGroupMasterId": 0,
                                    "nextEvent": 0, "dropMasterId": 0, "hpRecoverValue": 0,
                                    "apRecoverValue": 0, "modeSuccesslAni": "", "modeFaillAni": "",
                                    "crusadePiont": 0}],
            "CrusadeEventOptionMaster": [{"id": 200011, "choose": 1,
                                           "appendTypeValue": [], "chooseValue": 10000,
                                           "appendValue": 0, "successResults": [501],
                                           "failResults": [502], "successAdv": 0,
                                           "specialSuccessAdv": 0, "failAdv": 0,
                                           "specialFailAdv": 0, "crusadePiont": 0}],
            "CrusadeBattleMaster": [{"id": 901, "battleStageId": 902, "battleStage2": 0,
                                     "recommendPlayerLevel": 20, "firstCost": [], "cost": [],
                                     "firstRewards": [], "rewards": [], "type": 0, "presetId": 0}],
            "CrusadeOptionResultMaster": [
                {"id": 501, "effectiveObject": 0, "effectType": 0, "effectValue": 0,
                 "treasureRandom": [700], "extraDrop": 0},
                {"id": 502, "effectiveObject": 1, "effectType": 5, "effectValue": 100,
                 "treasureRandom": [], "extraDrop": 0},
            ],
            "CrusadeTreasureGroupMaster": [{"id": 700, "treasureMasterIds": [3001, 3002]}],
            "CrusadeTreasureMaster": [{"id": 3001}, {"id": 3002}],
        }
        save = {"player": {"uid": "10001"}, "characters": [], "progress": {
            "crusade": {"type_id": 1001, "environment_id": 101, "current_node": 111001,
                        "current_event": 0, "treasures": []},
        }}

        class Context:
            def set_code(self, _code):
                pass

        def call(method, request):
            rpc = TakashoGenericRpcHandler().service(type("Call", (), {"method": method})())
            return list(protobuf_fields(unpack(
                rpc.unary_unary(pack(request, BOOTSTRAP_COMMON_KEY), Context()), BOOTSTRAP_COMMON_KEY)))

        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.load_master_rows", side_effect=lambda name: masters.get(name, [])),
              patch("server_core.storage.update_save_data") as save_update,
              patch("server_core.rpc_api._crusade_runtime", {})):
            start = call("/takasho.schema.score.player_api.Crusade/StartEventV1",
                         encode_int(1, 20001) + encode_int(2, 1001))
            event = next(value for field, wire, value in start if field == 3 and wire == 2)
            self.assertEqual(next(value for field, wire, value in protobuf_fields(event)
                                  if field == 1 and wire == 0), 20001)
            option = next(value for field, wire, value in protobuf_fields(event)
                          if field == 10 and wire == 2)
            self.assertEqual(next(value for field, wire, value in protobuf_fields(option)
                                  if field == 1 and wire == 0), 200011)
            battle = next(value for field, wire, value in protobuf_fields(event)
                          if field == 11 and wire == 2)
            self.assertEqual(next(value for field, wire, value in protobuf_fields(battle)
                                  if field == 1 and wire == 0), 901)

            finish = call("/takasho.schema.score.player_api.Crusade/FinishEventV1", encode_int(2, 1001))
            self.assertEqual(save["progress"]["crusade"]["treasures"], [3001])
            treasure_message = next(value for field, wire, value in finish if field == 2 and wire == 2)
            self.assertEqual([value for field, wire, value in protobuf_fields(treasure_message)
                              if field == 3 and wire == 0], [3001])
            result = next(value for field, wire, value in finish if field == 5 and wire == 2)
            self.assertIn((3, 0, 1), list(protobuf_fields(result)))
            self.assertEqual(save_update.call_count, 2)


if __name__ == "__main__":
    unittest.main()
