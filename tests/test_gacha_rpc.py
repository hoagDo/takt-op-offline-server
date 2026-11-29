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
from server_core.storage import load_master_rows
import server_core.rpc_api as rpc_api
from gacha_server import (
    _available_response, _memory_gacha_contents, _weight_response, handle_gacha_rpc,
)


class GachaRpcTests(unittest.TestCase):
    def setUp(self):
        self.masters = {
            "GachaMaster": [
                {"id": 3, "kind": 1, "type": 2, "sortId": 10, "upDisplay": True,
                 "upIconIds": [101000003], "drawOneCost": ["115000001:1"],
                 "drawOneCost2": [], "drawOneCostDefaultIndex": 0,
                 "ssrGuaranteedGachaOddMasterId": 11, "ssrGuaranteedCount": 150,
                 "commonGuaranteedGachaOddMasterId": 10, "commonGuaranteedCount": 75,
                 "srGuaranteedCount": 10, "upWeightStartCount": 44,
                 "upWeightPercentage": 50, "upWeightUpperLimit": 10000,
                 "maximumCountPerDay": 99999, "limitType": 0, "limitCount": 0,
                 "hasDailyLlimit": False, "dailyLimitCost": [], "skipHistory": False},
                {"id": 4, "kind": 1, "type": 2, "sortId": 11,
                 "upIconIds": [101000007], "drawOneCost": ["115000001:1"],
                 "skipHistory": False},
                {"id": 5, "kind": 1, "type": 2, "sortId": 12,
                 "upIconIds": [101000008], "drawOneCost": ["115000001:1"],
                 "skipHistory": False},
                {"id": 9000, "kind": 4, "type": 1, "sortId": 0, "skipHistory": False},
            ],
            "GachaOddMaster": [
                {"id": 8, "gachaMasterId": 3, "firstSingleWeight": 0, "singleWeight": 895,
                 "firstComboWeight": 895, "comboWeight": 895, "srGuaranteedWeight": 0,
                 "isSsrPool": False, "canUpWeight": False, "choose": False},
                {"id": 9, "gachaMasterId": 3, "firstSingleWeight": 0, "singleWeight": 90,
                 "firstComboWeight": 90, "comboWeight": 90, "srGuaranteedWeight": 985,
                 "isSsrPool": False, "canUpWeight": False, "choose": False},
                {"id": 10, "gachaMasterId": 3, "firstSingleWeight": 0, "singleWeight": 15,
                 "firstComboWeight": 15, "comboWeight": 15, "srGuaranteedWeight": 15,
                 "isSsrPool": True, "canUpWeight": True, "choose": False},
                {"id": 11, "gachaMasterId": 3, "firstSingleWeight": 0, "singleWeight": 0,
                 "firstComboWeight": 0, "comboWeight": 0, "srGuaranteedWeight": 0,
                 "isSsrPool": True, "canUpWeight": False, "choose": False},
            ],
            "GachaContentMaster": [
                {"id": 801, "gachaOddMasterId": 8, "resourceId": 101000001, "weight": 100,
                 "resetGuarantee": False, "resetCommonGuarantee": False, "displayUp": False, "showIcon": ""},
                {"id": 802, "gachaOddMasterId": 8, "resourceId": 101000002, "weight": 100,
                 "resetGuarantee": False, "resetCommonGuarantee": False, "displayUp": False, "showIcon": ""},
                {"id": 901, "gachaOddMasterId": 9, "resourceId": 101000004, "weight": 100,
                 "resetGuarantee": False, "resetCommonGuarantee": False, "displayUp": False, "showIcon": ""},
                {"id": 902, "gachaOddMasterId": 9, "resourceId": 101000005, "weight": 100,
                 "resetGuarantee": False, "resetCommonGuarantee": False, "displayUp": False, "showIcon": ""},
                {"id": 1001, "gachaOddMasterId": 10, "resourceId": 101000003, "weight": 300,
                 "resetGuarantee": True, "resetCommonGuarantee": True, "displayUp": True, "showIcon": ""},
                {"id": 1003, "gachaOddMasterId": 10, "resourceId": 101000007, "weight": 100,
                 "resetGuarantee": False, "resetCommonGuarantee": True, "displayUp": False, "showIcon": ""},
                {"id": 1002, "gachaOddMasterId": 10, "resourceId": 101000006, "weight": 100,
                 "resetGuarantee": False, "resetCommonGuarantee": True, "displayUp": False, "showIcon": ""},
                {"id": 1101, "gachaOddMasterId": 11, "resourceId": 101000003, "weight": 100,
                 "resetGuarantee": True, "resetCommonGuarantee": True, "displayUp": False, "showIcon": ""},
            ],
            "CharacterMaster": [
                {"id": 100000001, "name": "Destiny", "isSecret": False},
                {"id": 100000002, "name": "Carmen", "isSecret": False},
                {"id": 100000003, "name": "Jupiter", "isSecret": False},
                {"id": 100000004, "name": "Twinkle", "isSecret": False},
                {"id": 100000005, "name": "Elise", "isSecret": False},
                {"id": 100000006, "name": "Clio", "isSecret": False},
                {"id": 100000008, "name": "Secret", "isSecret": True},
            ],
            "BattleCharacterMaster": [
                {"id": 101000001, "name": "Destiny", "isOpen": 1, "initialLv": 1,
                 "initialRank": 3, "initialGrade": 1, "characterMasterId": 100000001},
                {"id": 101000002, "name": "Carmen", "isOpen": 1, "initialLv": 1,
                 "initialRank": 3, "initialGrade": 1, "characterMasterId": 100000002},
                {"id": 101000003, "name": "Jupiter", "isOpen": 1, "initialLv": 1,
                 "initialRank": 3, "initialGrade": 1, "characterMasterId": 100000003},
                {"id": 101000004, "name": "Twinkle", "isOpen": 1, "initialLv": 1,
                 "initialRank": 3, "initialGrade": 1, "characterMasterId": 100000004},
                {"id": 101000005, "name": "Elise", "isOpen": 1, "initialLv": 1,
                 "initialRank": 3, "initialGrade": 1, "characterMasterId": 100000005},
                {"id": 101000006, "name": "Clio", "isOpen": 1, "initialLv": 1,
                 "initialRank": 3, "initialGrade": 1, "characterMasterId": 100000006},
                {"id": 101000007, "name": "Unreleased", "isOpen": 0, "initialLv": 1,
                 "initialRank": 3, "initialGrade": 1, "characterMasterId": 100000007},
                {"id": 101000008, "name": "Secret", "isOpen": 1, "initialLv": 1,
                 "initialRank": 3, "initialGrade": 1, "characterMasterId": 100000008},
            ],
            "ContentMaster": [
                {"id": 101000001, "contentTypeMasterId": 101},
                {"id": 101000002, "contentTypeMasterId": 101},
                {"id": 101000003, "contentTypeMasterId": 101},
                {"id": 101000004, "contentTypeMasterId": 101},
                {"id": 101000005, "contentTypeMasterId": 101},
                {"id": 101000006, "contentTypeMasterId": 101},
                {"id": 101000007, "contentTypeMasterId": 101},
                {"id": 101000008, "contentTypeMasterId": 101},
            ],
        }
        self.save = {
            "player": {"uid": "10001", "free_gems": 1000, "paid_gems": 1000,
                       "free_stones": 1000, "coins": 1000},
            "inventory": {"items": [{"id": 115000001, "count": 20}]},
            "characters": [],
        }

    def _call(self, method, request=b""):
        class Context:
            def set_code(self, _code):
                pass

        rpc = TakashoGenericRpcHandler().service(type("Call", (), {"method": method})())
        body = pack(request, BOOTSTRAP_COMMON_KEY) if request else b""
        return list(protobuf_fields(unpack(
            rpc.unary_unary(body, Context()), BOOTSTRAP_COMMON_KEY)))

    def _masters(self, name):
        return self.masters.get(name, [])

    def test_all_banner_rows_and_weight_table_are_returned(self):
        with (patch("server_core.rpc_api.load_save_data", return_value=self.save),
              patch("server_core.storage.load_master_rows", side_effect=self._masters),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000)):
            available = self._call("/takasho.schema.score.player_api.Gacha/GetAvailableV1")
            weights = self._call("/takasho.schema.score.player_api.Gacha/GetWeightV1", encode_int(1, 3))

        banners = [value for field, wire, value in available if field == 1 and wire == 2]
        self.assertEqual(len(banners), 1)
        self.assertEqual(next(value for field, wire, value in protobuf_fields(banners[0])
                              if field == 1 and wire == 0), 3)
        self.assertEqual(next(value for field, wire, value in protobuf_fields(banners[0])
                              if field == 10 and wire == 0), 2)
        odds = [value for field, wire, value in weights if field == 1 and wire == 2]
        self.assertEqual(len(odds), 4)
        ssr_contents = [value for field, wire, value in protobuf_fields(odds[-1])
                        if field == 2 and wire == 2]
        self.assertNotIn(1003, [next(value for field, wire, value in protobuf_fields(row)
                                     if field == 1 and wire == 0) for row in ssr_contents])
        self.assertEqual(sum(next(value for field, wire, value in protobuf_fields(row)
                                  if field == 3 and wire == 0) for row in odds), 1000)

    def test_memory_banner_lists_every_memory_and_rolls_the_selected_memory(self):
        api = vars(rpc_api)
        memory_ids = {int(row["id"]) for row in load_master_rows("EquipmentMaster")}
        self.save.update(
            equipments=[],
            inventory={"items": [{"id": 115000001, "count": 1}]},
            gacha={"banners": {"9": {"pull_count": 74, "since_guarantee": 74}},
                   "history": [], "preferences": {"9": 194}},
        )

        available = _available_response(self.save, "10001", b"", 1717200000, api)
        memory_banner = next(value for field, wire, value in protobuf_fields(available)
                             if field == 1 and wire == 2 and any(
                                 inner_field == 1 and inner_wire == 0 and inner_value == 9
                                 for inner_field, inner_wire, inner_value in protobuf_fields(value)))
        choices = [value for field, wire, value in protobuf_fields(memory_banner)
                   if field == 7 and wire == 2]
        choice_by_memory = {
            next(value for field, wire, value in protobuf_fields(choice) if field == 2 and wire == 0):
            next(value for field, wire, value in protobuf_fields(choice) if field == 1 and wire == 0)
            for choice in choices
        }
        content_ids = {int(row["id"]) for row in load_master_rows("GachaContentMaster")}
        self.assertEqual(set(choice_by_memory), memory_ids)
        self.assertTrue(set(choice_by_memory.values()) <= content_ids)
        choice_icons = {
            next(value for field, wire, value in protobuf_fields(choice) if field == 2 and wire == 0):
            next(value.decode("utf-8") for field, wire, value in protobuf_fields(choice)
                 if field == 3 and wire == 2)
            for choice in choices
        }
        job_icons = {row["iconAssetName"] for row in load_master_rows("JobMaster")}
        self.assertEqual(set(choice_icons), memory_ids)
        self.assertTrue(set(choice_icons.values()) <= job_icons)
        self.assertIn((8, 0, 194), list(protobuf_fields(memory_banner)))

        weights = _weight_response(encode_int(1, 9), b"", api)
        weight_odds = [value for field, wire, value in protobuf_fields(weights)
                       if field == 1 and wire == 2]
        self.assertEqual(len(weight_odds), 2)
        self.assertTrue(all(len([value for field, wire, value in protobuf_fields(odd)
                                 if field == 2 and wire == 2]) == len(memory_ids)
                            for odd in weight_odds))
        expanded = _memory_gacha_contents(9, load_master_rows("GachaOddMaster"),
                                          load_master_rows("GachaContentMaster"), memory_ids)
        for odd_id in (28, 29):
            self.assertEqual({int(row["resourceId"]) for row in expanded
                              if int(row["gachaOddMasterId"]) == odd_id}, memory_ids)

        selected_memory = max(memory_ids)
        selected_content_id = choice_by_memory[selected_memory]
        with patch("server_core.storage.update_save_data"):
            handle_gacha_rpc("/takasho.schema.score.player_api.Gacha/SetPreferV1",
                             encode_int(1, 9) + encode_int(2, selected_content_id), self.save,
                             "10001", b"", b"system", 1717200000, api)
            purchase = handle_gacha_rpc("/takasho.schema.score.player_api.Gacha/PurchaseV1",
                                        encode_int(1, 9), self.save, "10001", b"", b"system",
                                        1717200000, api)

        result = next(value for field, wire, value in protobuf_fields(purchase)
                      if field == 2 and wire == 2)
        self.assertEqual(next(value for field, wire, value in protobuf_fields(result)
                              if field == 1 and wire == 0), selected_memory)
        self.assertTrue(any(int(row["id"]) == selected_memory for row in self.save["equipments"]))

    def test_unreleased_feature_banner_is_hidden_and_direct_purchase_is_rejected(self):
        before = copy.deepcopy(self.save)
        with (patch("server_core.rpc_api.load_save_data", return_value=self.save),
              patch("server_core.storage.load_master_rows", side_effect=self._masters),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.update_save_data") as save_update):
            available = self._call("/takasho.schema.score.player_api.Gacha/GetAvailableV1")
            purchase = self._call("/takasho.schema.score.player_api.Gacha/PurchaseV1",
                                  encode_int(1, 4))

        banners = [value for field, wire, value in available if field == 1 and wire == 2]
        self.assertEqual(len(banners), 1)
        self.assertEqual(next(value for field, wire, value in protobuf_fields(banners[0])
                              if field == 1 and wire == 0), 3)
        self.assertFalse(any(field == 2 and wire == 2 for field, wire, _ in purchase))
        self.assertEqual(self.save, before)
        save_update.assert_not_called()

    def test_every_active_public_banner_is_listed_and_removed_cards_are_disabled(self):
        public_ids = {int(row["id"]) for row in load_master_rows("GachaMaster")
                      if int(row.get("kind", 0)) in (1, 2, 3) or
                      int(row["id"]) == 9} - {1033}
        masters = {int(row["id"]): row for row in load_master_rows("GachaMaster")}
        expected_ids = {9, 15, 16, 17, 21, 22, 24, 25, 26, 27, 29, 32, 35, 44}
        with (patch("server_core.rpc_api.load_save_data", return_value=self.save),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000)):
            response = self._call("/takasho.schema.score.player_api.Gacha/GetAvailableV1")
        rows = [value for field, wire, value in response if field == 1 and wire == 2]
        returned_ids = {next(value for field, wire, value in protobuf_fields(row)
                             if field == 1 and wire == 0) for row in rows}
        duplicates = {28, 37, 38, 39, 40, 41, 42, 43,
                      1001, 1002, 1003, 1004, 1005, 1007, 1008,
                      1010, 1011, 1012, 1015, 1016, 1017, 1018, 1019, 1020,
                      1021, 1022, 1023, 1024, 1025, 1026, 1027, 1029, 1030,
                      1031, 1032, 1036, 1037, 1038, 1039}
        self.assertEqual(public_ids, expected_ids)
        self.assertEqual(returned_ids, expected_ids)
        self.assertNotIn(1033, returned_ids)
        self.assertEqual(len(returned_ids), 14)
        self.assertTrue(all(int(row["kind"]) == 4 for banner_id, row in masters.items()
                            if banner_id not in expected_ids and banner_id != 1033))
        self.assertFalse(returned_ids & (duplicates | {2, 5, 23, 30, 31, 33, 34, 36, 40, 41, 47,
                                                        1009, 1013, 1014, 1034}))
        self.assertTrue({16, 24, 35, 44} <= returned_ids)
        self.assertEqual(masters[9]["toggleUnClickImages"], ["ImageBG0099"])
        self.assertEqual(masters[1033]["toggleUnClickImages"], ["ImageBG033"])

        content_character_ids = {int(row["id"]) for row in load_master_rows("ContentMaster")
                                 if int(row.get("contentTypeMasterId", 0)) == 101}
        featured_ids = [int(character_id) for banner_id in returned_ids
                        for character_id in masters[banner_id].get("upIconIds", [])
                        if int(character_id) in content_character_ids]
        self.assertEqual(len(featured_ids), len(set(featured_ids)))

    def test_2024_guarantee_banner_costs_match_the_three_choice_client_schema(self):
        masters = {int(row["id"]): row for row in load_master_rows("GachaMaster")}
        self.assertEqual(masters[1033]["drawOneCost"], masters[34]["drawOneCost"])
        self.assertEqual(masters[1034]["drawOneCost"], masters[33]["drawOneCost"])
        self.assertEqual(masters[1033]["drawOneCost2"], [])
        self.assertEqual(masters[1034]["drawOneCost2"], [])

    def test_rotation_duplicate_is_hidden_under_matching_limited_banner(self):
        self.save["gacha"] = {"preferences": {}, "banners": {
            "39": {"pull_count": 7, "since_sr": 0, "since_common": 7,
                   "since_guarantee": 7, "no_ssr_count": 7},
        }, "history": [{
            "id": "old-39", "player_id": "10001", "gacha_master_id": 39,
            "is_single": False, "is_combo": True, "is_daily_limit": False,
            "results": [{"id": 101000013, "count": 1, "converted": {}}],
            "created_at": 1717200000, "updated_at": 1717200000,
        }]}
        with (patch("server_core.rpc_api.load_save_data", return_value=self.save),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000)):
            available = self._call("/takasho.schema.score.player_api.Gacha/GetAvailableV1")
            histories = self._call("/takasho.schema.score.player_api.Gacha/GetHistoriesV1",
                                   encode_int(1, 24))

        banners = [value for field, wire, value in available if field == 1 and wire == 2]
        banner_ids = [next(value for field, wire, value in protobuf_fields(row)
                           if field == 1 and wire == 0) for row in banners]
        self.assertIn(24, banner_ids)
        self.assertNotIn(39, banner_ids)
        limited = banners[banner_ids.index(24)]
        self.assertEqual(next(value for field, wire, value in protobuf_fields(limited)
                              if field == 9 and wire == 0), 7)
        history = next(value for field, wire, value in histories if field == 1 and wire == 2)
        self.assertEqual(next(value for field, wire, value in protobuf_fields(history)
                              if field == 3 and wire == 0), 24)

    def test_rotation_alias_preserves_pity_and_shows_history_under_limited_id(self):
        self.save["gacha"] = {"preferences": {}, "banners": {
            "41": {"pull_count": 10, "since_sr": 0, "since_common": 10,
                     "since_guarantee": 10, "no_ssr_count": 10, "daily_count": 10,
                     "daily_key": "19875"},
        }, "history": [{
            "id": "old-41", "player_id": "10001", "gacha_master_id": 41,
            "is_single": False, "is_combo": True, "is_daily_limit": False,
            "results": [{"id": 101000022, "count": 1, "converted": {}}],
            "created_at": 1717200000, "updated_at": 1717200000,
        }]}
        with (patch("server_core.rpc_api.load_save_data", return_value=self.save),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000)):
            available = self._call("/takasho.schema.score.player_api.Gacha/GetAvailableV1")
            histories = self._call("/takasho.schema.score.player_api.Gacha/GetHistoriesV1",
                                   encode_int(1, 16))

        banners = [value for field, wire, value in available if field == 1 and wire == 2]
        banner_ids = [next(value for field, wire, value in protobuf_fields(row)
                           if field == 1 and wire == 0) for row in banners]
        limited = banners[banner_ids.index(16)]
        self.assertEqual(next(value for field, wire, value in protobuf_fields(limited)
                              if field == 9 and wire == 0), 10)
        history = next(value for field, wire, value in histories if field == 1 and wire == 2)
        self.assertEqual(next(value for field, wire, value in protobuf_fields(history)
                              if field == 3 and wire == 0), 16)

    def test_purchase_through_rotation_alias_uses_limited_banner_and_keeps_progress(self):
        self.save["gacha"] = {"preferences": {}, "banners": {
            "41": {"pull_count": 10, "since_sr": 0, "since_common": 10,
                     "since_guarantee": 10, "no_ssr_count": 10, "daily_count": 10,
                     "daily_key": "19875"},
        }, "history": [{
            "id": "old-41", "player_id": "10001", "gacha_master_id": 41,
            "is_single": False, "is_combo": True, "is_daily_limit": False,
            "results": [], "created_at": 1717200000, "updated_at": 1717200000,
        }]}
        with (patch("server_core.rpc_api.load_save_data", return_value=self.save),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.rpc_api._refresh_common_pb", return_value=encode_string(1, b"common")),
              patch("server_core.storage.update_save_data") as save_update,
              patch("gacha_server.secrets.randbelow", return_value=0)):
            response = self._call("/takasho.schema.score.player_api.Gacha/PurchaseV1",
                                  encode_int(1, 41))

        results = [value for field, wire, value in response if field == 2 and wire == 2]
        self.assertEqual(len(results), 1)
        self.assertEqual(self.save["inventory"]["items"][0]["count"], 19)
        self.assertEqual(self.save["gacha"]["banners"]["16"]["pull_count"], 11)
        self.assertEqual(self.save["gacha"]["history"][-1]["gacha_master_id"], 16)
        save_update.assert_called_once()

    def test_combo_uses_weighted_master_contents_charges_ticket_and_returns_typed_history(self):
        before = copy.deepcopy(self.save)

        def choose_middle(total):
            return 0 if total == 1000 else total // 2

        with (patch("server_core.rpc_api.load_save_data", return_value=self.save),
              patch("server_core.storage.load_master_rows", side_effect=self._masters),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.rpc_api._refresh_common_pb", return_value=encode_string(1, b"refreshed")),
              patch("server_core.storage.update_save_data") as save_update,
              patch("gacha_server.secrets.randbelow", side_effect=choose_middle)):
            response = self._call("/takasho.schema.score.player_api.Gacha/PurchaseV1",
                                  encode_int(1, 3) + encode_int(2, 1))
            histories = self._call("/takasho.schema.score.player_api.Gacha/GetHistoriesV1",
                                   encode_int(1, 3))

        common = next(value for field, wire, value in response if field == 1 and wire == 2)
        self.assertEqual(next(value for field, wire, value in protobuf_fields(common)
                              if field == 1 and wire == 2), b"refreshed")
        self.assertTrue(any(field == 3 and wire == 2 for field, wire, _ in protobuf_fields(common)))
        results = [value for field, wire, value in response if field == 2 and wire == 2]
        self.assertEqual(len(results), 10)
        result_ids = [next(value for field, wire, value in protobuf_fields(row)
                           if field == 1 and wire == 0) for row in results]
        self.assertNotEqual(set(result_ids), {101000001})
        self.assertTrue(set(result_ids).issubset({int(row["id"]) for row in self.save["characters"]}))
        self.assertEqual(self.save["inventory"]["items"][0]["count"], 10)
        self.assertEqual(save_update.call_count, 1)
        self.assertEqual(len(self.save["gacha"]["history"]), 1)
        history_rows = [value for field, wire, value in histories if field == 1 and wire == 2]
        self.assertEqual(len(history_rows), 1)
        stored_results = [value for field, wire, value in protobuf_fields(history_rows[0])
                          if field == 8 and wire == 2]
        self.assertEqual(len(stored_results), 10)
        self.assertNotEqual(self.save, before)

    def test_2024_banner_combo_consumes_aggregate_gems(self):
        self.save["player"].update(free_gems=5, paid_gems=2000)
        master = copy.deepcopy(self.masters["GachaMaster"][0])
        master.update(
            id=1033, kind=2, type=3, sortId=100, upDisplay=False, upIconIds=[],
            drawOneCost=[], drawOneCost2=["107000001:150"], drawOneCostDefaultIndex=3,
            ssrGuaranteedGachaOddMasterId=0, ssrGuaranteedCount=0,
            commonGuaranteedGachaOddMasterId=0, commonGuaranteedCount=0,
            srGuaranteedCount=10, upWeightStartCount=0, limitType=1, limitCount=10,
        )
        odd = copy.deepcopy(self.masters["GachaOddMaster"][0])
        odd.update(id=20001, gachaMasterId=1033, firstSingleWeight=10000,
                   singleWeight=10000, firstComboWeight=10000, comboWeight=10000,
                   srGuaranteedWeight=10000, isSsrPool=False, canUpWeight=False, choose=False)
        content = copy.deepcopy(self.masters["GachaContentMaster"][0])
        content.update(id=20002, gachaOddMasterId=20001, resourceId=101000001,
                       weight=10000, displayUp=False)
        self.masters["GachaMaster"].append(master)
        self.masters["GachaOddMaster"].append(odd)
        self.masters["GachaContentMaster"].append(content)

        with (patch("server_core.rpc_api.load_save_data", return_value=self.save),
              patch("server_core.storage.load_master_rows", side_effect=self._masters),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.rpc_api._refresh_common_pb", return_value=encode_string(1, b"common")),
              patch("server_core.storage.update_save_data") as save_update,
              patch("gacha_server.secrets.randbelow", return_value=0)):
            response = self._call("/takasho.schema.score.player_api.Gacha/PurchaseV1",
                                  encode_int(1, 1033) + encode_int(2, 1))

        results = [row for field, wire, row in response if field == 2 and wire == 2]
        self.assertEqual(len(results), 10)
        self.assertEqual((self.save["player"]["free_gems"],
                          self.save["player"]["paid_gems"]), (0, 505))
        save_update.assert_called_once()

    def test_ssr_pity_uses_the_configured_up_pool(self):
        self.save["gacha"] = {"history": [], "preferences": {}, "banners": {
            "3": {"pull_count": 149, "since_guarantee": 149, "since_common": 20,
                  "since_sr": 0, "no_ssr_count": 20, "daily_count": 0},
        }}
        with (patch("server_core.rpc_api.load_save_data", return_value=self.save),
              patch("server_core.storage.load_master_rows", side_effect=self._masters),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.rpc_api._refresh_common_pb", return_value=encode_string(1, b"common")),
              patch("server_core.storage.update_save_data"),
              patch("gacha_server.secrets.randbelow", return_value=0)):
            response = self._call("/takasho.schema.score.player_api.Gacha/PurchaseV1",
                                  encode_int(1, 3))
        result = next(value for field, wire, value in response if field == 2 and wire == 2)
        self.assertEqual(next(value for field, wire, value in protobuf_fields(result)
                              if field == 1 and wire == 0), 101000003)
        self.assertEqual(self.save["gacha"]["banners"]["3"]["since_guarantee"], 0)

    def test_up_weight_rises_from_the_masterdata_threshold(self):
        self.save["gacha"] = {"history": [], "preferences": {}, "banners": {
            "3": {"pull_count": 44, "since_guarantee": 44, "since_common": 0,
                  "since_sr": 0, "no_ssr_count": 0, "daily_count": 0},
        }}
        draws = iter((999, 5025, 0))
        with (patch("server_core.rpc_api.load_save_data", return_value=self.save),
              patch("server_core.storage.load_master_rows", side_effect=self._masters),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.rpc_api._refresh_common_pb", return_value=encode_string(1, b"common")),
              patch("server_core.storage.update_save_data"),
              patch("gacha_server.secrets.randbelow", side_effect=lambda _total: next(draws))):
            response = self._call("/takasho.schema.score.player_api.Gacha/PurchaseV1",
                                  encode_int(1, 3))
        result = next(value for field, wire, value in response if field == 2 and wire == 2)
        self.assertEqual(next(value for field, wire, value in protobuf_fields(result)
                              if field == 1 and wire == 0), 101000003)


if __name__ == "__main__":
    unittest.main()
