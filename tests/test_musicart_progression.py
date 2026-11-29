import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from explore_server import handle_explore_rpc
from protocol.codec import pack, unpack
from protocol.protobuf_utils import encode_int, encode_int64_map, encode_string, protobuf_fields
from server_core.protocol import BOOTSTRAP_COMMON_KEY, battle_characters_response
from server_core.rpc_api import (TakashoGenericRpcHandler, _bond_get_battle_character_data,
                                _bond_get_data, _bond_improve_attribute_plate,
                                _bond_unlock_attribute, _common_bonds_proto,
                                _common_equipments_proto,
                                _common_phonemes_proto, _private_talk_use_keyword,
                                _player_equipment_message, _refresh_common_pb,
                                _equipment_fit, _equipment_grade_up, _equipment_level_up,
                                _equipment_rank_up, _equipment_wake_up, _rank_up_v1,
                                _memory_quest_get_data,
                                _activate_character_panel, _convert_gem_to_stone,
                                _phoneme_equip, _phoneme_suit,
                                _rank_up_v2, _wallet_proto)
from server_core.storage import apply_offline_rewards, offline_reward_updates


class MusicartProgressionTests(unittest.TestCase):
    def _call_rpc(self, method, request, save, masters):
        class Context:
            def set_code(self, _code):
                pass

        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.rpc_api.server_timestamp", return_value=123),
              patch("server_core.storage.load_master_rows", side_effect=lambda name: masters.get(name, [])),
              patch("server_core.storage.update_save_data"),
              patch("server_core.rpc_api._owned_profile_asset_ids", return_value={
                  "owned_backgrounds": [], "owned_icon_frames": [],
              }),
              patch("server_core.rpc_api._common_badges_proto", return_value=b""),
              patch("server_core.rpc_api._wallet_proto", return_value=b""),
              patch("server_core.rpc_api.battle_characters_response", return_value=b""),
              patch("server_core.rpc_api._migrate_legacy_equipment_items"),
              patch("server_core.rpc_api._common_keywords_proto", return_value=b""),
              patch("server_core.rpc_api._common_player_items", return_value=b""),
              patch("server_core.rpc_api._common_equipments_proto", return_value=b""),
              patch("server_core.rpc_api._common_bonds_proto", return_value=b""),
              patch("server_core.rpc_api._common_phonemes_proto", return_value=b"")):
            rpc = TakashoGenericRpcHandler().service(type("Call", (), {"method": method})())
            result = rpc.unary_unary(pack(request, BOOTSTRAP_COMMON_KEY), Context())
        return list(protobuf_fields(unpack(result, BOOTSTRAP_COMMON_KEY)))

    def test_wake_up_list_contains_only_client_renderable_exchange_targets(self):
        masters = {
            "EquipmentExchangeMaster": [
                {"id": 102011010, "unchangedEquipments": ["102011016:1"]},
                {"id": 102011011, "unchangedEquipments": ["102011020:1"]},
                {"id": 102011084, "unchangedEquipments": []},
            ],
            "EquipmentMaster": [{"id": 102011010}, {"id": 102011011}],
        }
        response = self._call_rpc(
            "/takasho.schema.score.player_api.Equipment/GetAvailableWakeUpV1", b"",
            {"player": {"uid": "10001"}, "characters": [], "equipments": [],
             "inventory": {"items": []}}, masters,
        )
        wake_up_ids = [value for field, wire, value in response if field == 1 and wire == 0]
        self.assertEqual(wake_up_ids, [102011010, 102011011])
        self.assertTrue(any(field == 2 and wire == 2 for field, wire, _value in response))

    def test_wake_up_consumes_only_client_eligible_equipment_and_returns_client_schema(self):
        target_id, cost_id = 102011010, 102011016
        save = {"player": {"uid": "10001"}, "characters": [], "inventory": {"items": []},
                "equipments": [
                    {"id": cost_id, "player_equipment_id": "cost-1", "battle_character_master_id": 0},
                    {"id": cost_id, "player_equipment_id": "cost-2", "battle_character_master_id": 0},
                    {"id": cost_id, "player_equipment_id": "locked", "battle_character_master_id": 0,
                     "is_lock": True},
                    {"id": cost_id, "player_equipment_id": "equipped", "battle_character_master_id": 101000001},
                ]}
        response = self._call_rpc(
            "/takasho.schema.score.player_api.Equipment/WakeUpV1", encode_int(1, target_id), save,
            {"EquipmentExchangeMaster": [{"id": target_id, "unchangedEquipments": [f"{cost_id}:2"]}],
             "EquipmentMaster": [{"id": target_id, "initialGrade": 2, "initialRank": 1}]},
        )

        self.assertEqual([(field, wire) for field, wire, _ in response],
                         [(1, 2), (2, 2), (2, 2), (3, 2)])
        deleted_ids = [next(value.decode() for field, wire, value in protobuf_fields(message)
                            if field == 2 and wire == 2)
                       for field, wire, message in response if field == 2 and wire == 2]
        self.assertEqual(deleted_ids, ["cost-1", "cost-2"])
        self.assertEqual([row["player_equipment_id"] for row in save["equipments"][:2]],
                         ["locked", "equipped"])
        created = next(row for row in save["equipments"] if row["id"] == target_id)
        self.assertEqual(created["grade"], 2)

    def test_wake_up_rejects_insufficient_cost_without_changing_equipment(self):
        target_id = 102011010
        save = {"equipments": [
            {"id": 102011016, "player_equipment_id": "locked", "is_lock": True},
        ]}
        before = copy.deepcopy(save)
        masters = {
            "EquipmentExchangeMaster": [{"id": target_id, "unchangedEquipments": ["102011016:1"]}],
            "EquipmentMaster": [{"id": target_id}],
        }
        with (patch("server_core.storage.load_master_rows", side_effect=lambda name: masters.get(name, [])),
              patch("server_core.storage.update_save_data") as save_update,
              patch("server_core.storage.log")):
            self.assertEqual(_equipment_wake_up(encode_int(1, target_id), save), [])

        self.assertEqual(save, before)
        save_update.assert_not_called()

    def test_client_schema_routes_do_not_use_universal_common_response(self):
        save = {"player": {"uid": "10001"}, "characters": [], "equipments": [],
                "inventory": {"items": []}}
        questionnaire = self._call_rpc(
            "/takasho.schema.score.player_api.Questionnaire/GetQuestionnairesV1", b"", save, {})
        self.assertEqual([(field, wire) for field, wire, _ in questionnaire], [(2, 2)])
        for route in ("LgkV1", "CthRtpV1"):
            response = self._call_rpc(
                f"/takasho.schema.score.player_api.BattleServer/{route}", b"", save, {})
            self.assertEqual(response, [])

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", return_value=[{
        "id": 5, "battleCharacterMasterId": 101000001, "rank": 2, "subRank": 1,
        "prevRank": 2, "needVoiceRange": "103002100:0",
        "requireContents": ["103000501:10"], "voiceRange": "103002100:10",
    }])
    def test_rank_up_uses_master_costs_and_persists_scale_points(self, _masters, save_update):
        save = {
            "characters": [{"id": 101000001, "rank": 5, "activated_sub_rank_ids": []}],
            "inventory": {"items": [{"id": 103000501, "count": 50}]},
        }

        self.assertTrue(_rank_up_v2(encode_int(1, 101000001) + encode_int(2, 5), save))

        self.assertEqual(save["characters"][0]["activated_sub_rank_ids"], [5])
        self.assertEqual({item["id"]: item["count"] for item in save["inventory"]["items"]},
                         {103000501: 40, 103002100: 10})
        save_update.assert_called_once_with({"characters": save["characters"],
                                             "inventory": save["inventory"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", return_value=[{
        "id": 5, "battleCharacterMasterId": 101000001, "rank": 2, "subRank": 1,
        "prevRank": 2, "needVoiceRange": "103002100:0",
        "requireContents": ["103000501:10"], "voiceRange": "103002100:10",
    }])
    def test_rank_up_rejects_missing_materials_without_mutation(self, _masters, save_update):
        save = {"characters": [{"id": 101000001, "rank": 5}],
                "inventory": {"items": [{"id": 103000501, "count": 0}]}}

        self.assertFalse(_rank_up_v2(encode_int(1, 101000001) + encode_int(2, 5), save))

        self.assertNotIn("activated_sub_rank_ids", save["characters"][0])
        self.assertEqual(save["inventory"]["items"][0]["count"], 0)
        save_update.assert_not_called()

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", return_value=[{
        "id": 1, "battleCharacterMasterId": 101000001, "pageId": 1,
        "requireBattleCharacterLv": 0, "getBattleCharacterGrade": 0,
        "requireCharacterPanelMasterIds": [],
        "requireContents": ["103001015:1", "106000001:1200"],
    }])
    def test_scale_activation_consumes_panel_material_and_gold(self, _masters, save_update):
        save = {
            "player": {"coins": 100060439},
            "characters": [{"id": 101000001, "level": 60, "grade": 5}],
            "inventory": {"items": [{"id": 103001015, "count": 1003}]},
        }

        self.assertTrue(_activate_character_panel(
            encode_int(1, 101000001) + encode_int(2, 1), save))

        self.assertEqual(save["characters"][0]["activated_character_panel_master_ids"], [1])
        self.assertEqual(save["inventory"]["items"][0]["count"], 1002)
        self.assertEqual(save["player"]["coins"], 100059239)
        save_update.assert_called_once_with({"characters": save["characters"],
                                             "inventory": save["inventory"],
                                             "player": save["player"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", return_value=[{"id": 1, "buffSkill": 61401}])
    def test_scale_suit_equip_and_unequip_updates_character_slots(self, _masters, save_update):
        save = {"characters": [{"id": 101000001}]}
        request = encode_int(1, 101000001) + encode_int(2, 1) + encode_int(3, 6)

        self.assertTrue(_phoneme_suit(request, save))
        self.assertEqual(save["characters"][0]["suits"], [0, 0, 0, 0, 0, 0, 1])
        self.assertEqual(save["characters"][0]["suit_buff_ids"], [61401])
        self.assertTrue(_phoneme_suit(encode_int(1, 101000001) + encode_int(2, 1), save,
                                      equip=False))
        self.assertEqual(save["characters"][0]["suits"][6], 0)
        self.assertEqual(save["characters"][0]["suit_buff_ids"], [])
        self.assertEqual(save_update.call_count, 2)

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", return_value=[{"id": 129400011}])
    def test_phoneme_equip_assigns_slot_and_replaces_existing_phoneme(self, _masters, save_update):
        save = {
            "characters": [{"id": 101000001}],
            "phonemes": [
                {"player_phoneme_id": "old", "phoneme_master_id": 129400001,
                 "battle_character_master_id": 101000001, "equipped_slot_position_index": 0},
                {"player_phoneme_id": "new", "phoneme_master_id": 129400011},
            ],
        }
        request = encode_string(1, "new") + encode_int(2, 101000001) + encode_int(3, 0)

        self.assertTrue(_phoneme_equip(request, save))

        self.assertEqual(save["phonemes"][0]["battle_character_master_id"], 0)
        self.assertEqual(save["phonemes"][1]["battle_character_master_id"], 101000001)
        self.assertEqual(save["phonemes"][1]["equipped_slot_position_index"], 0)
        save_update.assert_called_once_with({"phonemes": save["phonemes"]})

    def test_common_response_phonemes_include_equipped_shape_slots(self):
        save = {"phonemes": [{"player_phoneme_id": "type-2", "phoneme_master_id": 129400001,
                              "battle_character_master_id": 101000001,
                              "equipped_slot_position_index": 0, "grade": 1}]}

        field, wire, message = next(protobuf_fields(_common_phonemes_proto(save, "10001", 123)))
        fields = {field: value for field, _wire, value in protobuf_fields(message)}

        self.assertEqual((field, wire), (32, 2))
        self.assertEqual(fields[2], b"type-2")
        self.assertEqual(fields[3], 129400001)
        self.assertEqual(fields[31], b"{}")
        self.assertEqual(fields[39], b"{}")
        self.assertEqual(fields[8], 101000001)
        self.assertEqual(fields[9], 0)

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "BondsAttributeMaster": [{"id": 1, "battleCharacterMasterId": 101000001,
                                  "plateId": 101, "requireBondsLevel": 6,
                                  "unlockRewardContents": []}],
        "BondsAttributePlateMaster": [{"id": 2, "plateId": 101, "plateLv": 2,
                                       "resourcesRequired": []}],
    }[name])
    def test_harmony_unlocks_without_bond_gate_and_improve_uses_plate_master(self, _masters, save_update):
        save = {
            "characters": [{"id": 101000001}],
            "bonds": {"101000001": {"bonds": 0, "talk_level": 1}},
            "inventory": {"items": []},
        }

        response = _bond_unlock_attribute(encode_int(1, 1), save, "10001", b"common", 123, b"")
        fields = list(protobuf_fields(response))
        self.assertEqual([field for field, _wire, _value in fields], [1, 2, 3])
        self.assertEqual(save["bonds_attributes"]["1"]["plate_level"], 1)

        response = _bond_improve_attribute_plate(encode_int(1, 1), save, "10001", b"common", 124, b"")
        fields = list(protobuf_fields(response))
        self.assertEqual([field for field, _wire, _value in fields], [1, 2, 3])
        self.assertEqual(save["bonds_attributes"]["1"]["plate_level"], 2)
        self.assertEqual(save_update.call_count, 2)

    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "BondsAttributeMaster": [{"id": 1, "battleCharacterMasterId": 101000001}],
        "BondsInfoMaster": [{"id": 1, "battleCharacterMasterId": 101000001}],
    }[name])
    def test_harmony_data_returns_owned_bond_points_and_attribute(self, _masters):
        save = {
            "characters": [{"id": 101000001}],
            "bonds": {"101000001": {"bonds": 135, "talk_level": 2}},
            "bonds_attributes": {"1": {"plate_level": 2}},
            "unlocked_bonds_info_ids": [1],
        }

        response = _bond_get_data(save, "10001", b"system", 123)
        fields = list(protobuf_fields(response))
        bond = next(value for field, _wire, value in fields if field == 1)
        self.assertIn((11, 0, 135), list(protobuf_fields(bond)))
        self.assertEqual([value for field, wire, value in fields if field == 3 and wire == 0], [1])

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "BondsAttributeMaster": [
            {"id": 1, "battleCharacterMasterId": 101000001},
            {"id": 2, "battleCharacterMasterId": 101000001},
            {"id": 3, "battleCharacterMasterId": 101000002},
        ],
        "BondsInfoMaster": [],
    }[name])
    def test_harmony_get_data_returns_only_soundcores_already_in_save(self, _masters, save_update):
        save = {"characters": [{"id": 101000001}, {"id": 101000002}],
                "bonds": {"101000001": {"bonds": 0}, "101000002": {"bonds": 0}},
                "bonds_attributes": {"1": {"plate_level": 1}}}

        response = _bond_get_data(save, "10001", b"system", 123)

        attributes = [value for field, wire, value in protobuf_fields(response)
                      if field == 2 and wire == 2]
        self.assertEqual(len(attributes), 1)
        self.assertEqual({field: value for field, _wire, value in protobuf_fields(attributes[0])}[2], 1)

        character_response = _bond_get_battle_character_data(
            save, "10001", b"system", 123, 101000001)
        character_attributes = [value for field, wire, value in protobuf_fields(character_response)
                               if field == 2 and wire == 2]
        self.assertEqual(len(character_attributes), 1)
        self.assertEqual({field: value for field, _wire, value in protobuf_fields(character_attributes[0])}[2], 1)
        self.assertEqual(set(save["bonds_attributes"]), {"1"})
        save_update.assert_not_called()

    def test_login_common_bonds_contains_first_encounter_progress(self):
        save = {"characters": [{"id": 101000001}],
                "bonds": {"101000001": {"bonds": 400, "talk_level": 1}}}

        fields = list(protobuf_fields(_common_bonds_proto(save, "10001", 123)))

        self.assertEqual([field for field, _wire, _value in fields], [8])
        bond = next(value for _field, _wire, value in fields)
        self.assertIn((11, 0, 400), list(protobuf_fields(bond)))

    def test_login_wallet_includes_resource_map_used_by_character_scale(self):
        fields = list(protobuf_fields(_wallet_proto({
            "coins": 100060439, "paid_gems": 999999, "free_gems": 1005239,
            "paid_stones": 1234, "free_stones": 5678,
        })))
        resources = {}
        for field, wire, entry in fields:
            if field == 1 and wire == 2:
                pair = dict((field, value) for field, _wire, value in protobuf_fields(entry))
                resources[int(pair[1])] = int(pair[2])
        self.assertEqual(resources[106000001], 100060439)
        self.assertEqual(resources[201000001], 999999)
        self.assertEqual(resources[202000001], 1005239)
        self.assertEqual(resources[211000001], 1234)
        self.assertEqual(resources[212000001], 5678)
        self.assertEqual(resources[107000001], 2005238)
        self.assertEqual(resources[108000001], 6912)
        scalars = {field: value for field, wire, value in fields if wire == 0}
        self.assertEqual((scalars[12], scalars[13], scalars[21], scalars[22]),
                         (999999, 1005239, 1234, 5678))

    @patch("server_core.storage.update_save_data")
    def test_convert_gem_to_stone_uses_free_gems_before_paid(self, save_update):
        save = {"player": {"free_gems": 5, "paid_gems": 10, "free_stones": 2}}

        self.assertEqual(_convert_gem_to_stone(encode_int(1, 7), save), (7, 7))

        self.assertEqual(save["player"], {"free_gems": 0, "paid_gems": 8, "free_stones": 9})
        save_update.assert_called_once_with({"player": save["player"]})

    @patch("server_core.storage.update_save_data")
    def test_convert_gem_to_stone_rejects_insufficient_balance(self, save_update):
        save = {"player": {"free_gems": 5, "paid_gems": 10, "free_stones": 2}}

        self.assertEqual(_convert_gem_to_stone(encode_int(1, 16), save), (0, 0))

        self.assertEqual(save["player"], {"free_gems": 5, "paid_gems": 10, "free_stones": 2})
        save_update.assert_not_called()

    def test_login_common_includes_owned_memory_equipment(self):
        equipment = {"id": 102010006, "player_equipment_id": "10001-102010006",
                     "grade": 1, "rank": 1, "exp": 0}

        fields = list(protobuf_fields(_common_equipments_proto({"equipments": [equipment]},
                                                                "10001", 123)))

        self.assertEqual([field for field, _wire, _value in fields], [4])
        player_equipment = {field: value for field, _wire, value in protobuf_fields(fields[0][2])}
        self.assertEqual(player_equipment[2], b"10001-102010006")
        self.assertEqual(player_equipment[3], 102010006)

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "EquipmentMaster": [{"id": 102011063, "rarity": 4, "maxLevel": 60}],
        "ItemMaster": [{"id": 117000001, "exp": 30}],
        "EquipmentGradeUpMaster": [{"equipmentMasterId": 102011063, "grade": 1,
                                     "levelCap": 10}],
        "EquipmentLevelUpMaster": [{"level": 1, "expSSR": 0},
                                   {"level": 2, "expSSR": 20},
                                   {"level": 3, "expSSR": 23}],
    }[name])
    def test_memory_level_up_consumes_exp_and_gold_and_persists(self, _masters, save_update):
        save = {
            "player": {"coins": 100060439},
            "equipments": [{"id": 102011063, "player_equipment_id": "offline-102011063",
                            "exp": 0, "level": 1, "grade": 1, "rank": 1}],
            "inventory": {"items": [{"id": 117000001, "count": 999}]},
        }
        request = (encode_string(1, "offline-102011063") +
                   encode_string(2, encode_int(1, 117000001) + encode_int(2, 1)))

        self.assertEqual(_equipment_level_up(request, save, 123), 1)

        self.assertEqual(save["equipments"][0]["exp"], 30)
        self.assertEqual(save["equipments"][0]["level"], 2)
        self.assertEqual(save["inventory"]["items"][0]["count"], 998)
        self.assertEqual(save["player"]["coins"], 100060199)
        save_update.assert_called_once_with({"equipments": save["equipments"],
                                             "inventory": save["inventory"],
                                             "player": save["player"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "EquipmentMaster": [{"id": 102011079, "initialGrade": 1, "initialRank": 1}],
        "EquipmentGradeUpMaster": [
            {"equipmentMasterId": 102011079, "grade": 1, "levelCap": 10},
            {"equipmentMasterId": 102011079, "grade": 2, "levelCap": 20,
             "requireContents": ["103002055:6"]},
        ],
    }[name])
    def test_memory_grade_up_consumes_master_requirements_at_level_cap(self, _masters, save_update):
        save = {
            "player": {"coins": 100},
            "equipments": [{"id": 102011079, "player_equipment_id": "memory-main",
                            "grade": 1, "rank": 1, "level": 10, "exp": 0}],
            "inventory": {"items": [{"id": 103002055, "count": 6}]},
        }

        self.assertTrue(_equipment_grade_up(encode_string(1, "memory-main"), save, 123))

        self.assertEqual(save["equipments"][0]["grade"], 2)
        self.assertEqual(save["equipments"][0]["level"], 10)
        self.assertEqual(save["inventory"]["items"][0]["count"], 0)
        save_update.assert_called_once_with({"equipments": save["equipments"],
                                            "inventory": save["inventory"],
                                            "player": save["player"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "EquipmentMaster": [{"id": 102011079, "initialRank": 1}],
        "EquipmentRankUpMaster": [{
            "equipmentMasterId": 102011079, "rank": 2,
            "requireEquipments": ["102011079:1"], "requireContents": ["135000002:3"],
        }],
    }[name])
    def test_memory_rank_up_consumes_selected_duplicate_and_returns_deleted_id(self, _masters, save_update):
        main = {"id": 102011079, "player_equipment_id": "memory-main", "rank": 1,
                "battle_character_master_id": 101000001}
        duplicate = {"id": 102011079, "player_equipment_id": "memory-duplicate", "rank": 1}
        save = {"player": {"coins": 100}, "equipments": [main, duplicate],
                "inventory": {"items": [{"id": 135000002, "count": 3}]}}
        request = encode_string(1, "memory-main") + encode_string(3, "memory-duplicate")

        deleted = _equipment_rank_up(request, save, 123)

        self.assertEqual([item["player_equipment_id"] for item in deleted], ["memory-duplicate"])
        deleted_fields = dict((field, value) for field, _wire, value in
                              protobuf_fields(_player_equipment_message(deleted[0], "10001", 123)))
        self.assertEqual((deleted_fields[2], deleted_fields[3]), (b"memory-duplicate", 102011079))
        self.assertEqual(main["rank"], 2)
        self.assertEqual(save["equipments"], [main])
        self.assertEqual(save["inventory"]["items"][0]["count"], 0)
        save_update.assert_called_once_with({"equipments": save["equipments"],
                                            "inventory": save["inventory"],
                                            "player": save["player"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "EquipmentMaster": [{"id": 102011079, "initialRank": 1}],
        "EquipmentRankUpMaster": [{
            "equipmentMasterId": 102011079, "rank": 2,
            "requireEquipments": ["102011079:1"], "requireContents": ["135000002:3"],
        }],
    }[name])
    def test_memory_rank_up_auto_selects_required_unlocked_duplicate(self, _masters, save_update):
        main = {"id": 102011079, "player_equipment_id": "memory-main", "rank": 1,
                "battle_character_master_id": 101000001}
        locked = {"id": 102011079, "player_equipment_id": "memory-locked", "rank": 1,
                  "battle_character_master_id": 0, "is_lock": True}
        duplicate = {"id": 102011079, "player_equipment_id": "memory-duplicate", "rank": 1,
                     "battle_character_master_id": 0, "is_lock": False}
        save = {"player": {"coins": 100}, "equipments": [main, locked, duplicate],
                "inventory": {"items": [{"id": 135000002, "count": 3}]}}
        request = (encode_string(1, "memory-main") +
                   encode_string(2, encode_int(1, 135000002) + encode_int(2, 3)))

        deleted = _equipment_rank_up(request, save, 123)

        self.assertEqual([item["player_equipment_id"] for item in deleted], ["memory-duplicate"])
        self.assertEqual(main["rank"], 2)
        self.assertEqual(save["equipments"], [main, locked])
        self.assertEqual(save["inventory"]["items"][0]["count"], 0)
        save_update.assert_called_once_with({"equipments": save["equipments"],
                                            "inventory": save["inventory"],
                                            "player": save["player"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", return_value=[{
        "battleCharacterMasterId": 101000001, "rank": 2, "requireContents": ["103000501:30"],
    }])
    def test_musicart_star_up_uses_character_rank_master_and_persists(self, _masters, save_update):
        save = {"characters": [{"id": 101000001, "rank": 1}],
                "inventory": {"items": [{"id": 103000501, "count": 30}]},
                "player": {"coins": 0}}

        self.assertTrue(_rank_up_v1(encode_int(1, 101000001), save, 123))

        self.assertEqual(save["characters"][0]["rank"], 2)
        self.assertEqual(save["inventory"]["items"][0]["count"], 0)
        save_update.assert_called_once_with({"characters": save["characters"],
                                            "inventory": save["inventory"],
                                            "player": save["player"]})

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "EquipmentMaster": [{"id": 102011079, "initialGrade": 1, "initialRank": 1}],
        "EquipmentGradeUpMaster": [{"equipmentMasterId": 102011079, "grade": 1, "levelCap": 10},
                                    {"equipmentMasterId": 102011079, "grade": 2, "levelCap": 20,
                                     "requireContents": ["103002055:6"]}],
        "EquipmentRankUpMaster": [{"equipmentMasterId": 102011079, "rank": 2,
                                    "requireEquipments": ["102011079:1"],
                                    "requireContents": ["135000002:3"]}],
        "CharacterRankUpMaster": [{"battleCharacterMasterId": 101000001, "rank": 2,
                                    "requireContents": ["103000501:30"]}],
    }[name])
    def test_upgrade_material_shortage_leaves_each_save_unchanged(self, _masters, save_update):
        grade_save = {"player": {"coins": 0},
                      "equipments": [{"id": 102011079, "player_equipment_id": "main",
                                      "grade": 1, "level": 10}],
                      "inventory": {"items": [{"id": 103002055, "count": 5}]}}
        rank_save = {"player": {"coins": 0},
                     "equipments": [{"id": 102011079, "player_equipment_id": "main", "rank": 1},
                                    {"id": 102011079, "player_equipment_id": "fodder"}],
                     "inventory": {"items": [{"id": 135000002, "count": 2}]}}
        star_save = {"characters": [{"id": 101000001, "rank": 1}],
                     "inventory": {"items": [{"id": 103000501, "count": 29}]}}
        originals = [copy.deepcopy(save) for save in (grade_save, rank_save, star_save)]

        self.assertFalse(_equipment_grade_up(encode_string(1, "main"), grade_save, 123))
        self.assertIsNone(_equipment_rank_up(
            encode_string(1, "main") + encode_string(3, "fodder"), rank_save, 123
        ))
        self.assertFalse(_rank_up_v1(encode_int(1, 101000001), star_save, 123))

        self.assertEqual([grade_save, rank_save, star_save], originals)
        save_update.assert_not_called()

    def test_upgrade_rpcs_dispatch_and_return_their_generated_response_shapes(self):
        grade_save = {"player": {"uid": "10001", "coins": 0},
                      "equipments": [{"id": 102011079, "player_equipment_id": "memory-main",
                                      "grade": 1, "rank": 1, "level": 10}],
                      "inventory": {"items": [{"id": 103002055, "count": 6}]}}
        grade_response = self._call_rpc(
            "/takasho.schema.score.player_api.Equipment/GradeUpV1",
            encode_string(1, "memory-main"), grade_save,
            {"EquipmentMaster": [{"id": 102011079, "initialGrade": 1}],
             "EquipmentGradeUpMaster": [
                 {"equipmentMasterId": 102011079, "grade": 1, "levelCap": 10},
                 {"equipmentMasterId": 102011079, "grade": 2, "levelCap": 20,
                  "requireContents": ["103002055:6"]},
             ]},
        )
        self.assertEqual([field for field, _wire, _value in grade_response], [1, 2])
        self.assertEqual(grade_save["equipments"][0]["grade"], 2)

        rank_save = {"player": {"uid": "10001", "coins": 0},
                     "equipments": [
                         {"id": 102011079, "player_equipment_id": "memory-main", "rank": 1},
                         {"id": 102011079, "player_equipment_id": "memory-fodder", "rank": 1},
                     ],
                     "inventory": {"items": [{"id": 135000002, "count": 3}]}}
        rank_response = self._call_rpc(
            "/takasho.schema.score.player_api.Equipment/RankUpV1",
            encode_string(1, "memory-main"), rank_save,
            {"EquipmentMaster": [{"id": 102011079, "initialRank": 1}],
             "EquipmentRankUpMaster": [{
                 "equipmentMasterId": 102011079, "rank": 2,
                 "requireEquipments": ["102011079:1"], "requireContents": ["135000002:3"],
             }]},
        )
        self.assertEqual([field for field, _wire, _value in rank_response], [1, 2, 3])
        deleted = next(value for field, wire, value in rank_response if field == 2 and wire == 2)
        deleted_fields = dict((field, value) for field, _wire, value in protobuf_fields(deleted))
        self.assertEqual(deleted_fields[2], b"memory-fodder")
        self.assertEqual(rank_save["equipments"][0]["rank"], 2)
        self.assertEqual(len(rank_save["equipments"]), 1)

        character_save = {"player": {"uid": "10001", "coins": 0},
                          "characters": [{"id": 101000001, "rank": 1}],
                          "equipments": [],
                          "inventory": {"items": [{"id": 103000501, "count": 30}]}}
        character_response = self._call_rpc(
            "/takasho.schema.score.player_api.BattleCharacter/RankUpV1",
            encode_int(1, 101000001), character_save,
            {"CharacterRankUpMaster": [{
                "battleCharacterMasterId": 101000001, "rank": 2,
                "requireContents": ["103000501:30"],
            }]},
        )
        self.assertEqual([field for field, _wire, _value in character_response], [1, 2])
        self.assertEqual(character_save["characters"][0]["rank"], 2)

    @patch("server_core.storage.update_save_data")
    @patch("server_core.storage.load_master_rows", return_value=[
        {"id": 102010006, "position": 1}, {"id": 102011063, "position": 1},
    ])
    def test_memory_fit_persists_character_slot_and_replaces_previous_card(self, _masters, save_update):
        save = {
            "characters": [{"id": 101000001}],
            "equipments": [
                {"id": 102010006, "player_equipment_id": "old-card", "battle_character_master_id": 101000001},
                {"id": 102011063, "player_equipment_id": "new-card", "battle_character_master_id": 0},
            ],
        }
        request = encode_string(1, "new-card") + encode_int(2, 101000001) + encode_int(3, 1)

        self.assertTrue(_equipment_fit(request, save))

        self.assertEqual(save["equipments"][0]["battle_character_master_id"], 0)
        self.assertEqual(save["equipments"][1]["battle_character_master_id"], 101000001)
        common_rows = list(protobuf_fields(_common_equipments_proto(save, "10001", 123)))
        new_equipment = next(value for _field, _wire, value in common_rows
                             if b"new-card" in value)
        equipment_fields = {field: value for field, _wire, value in protobuf_fields(new_equipment)}
        self.assertEqual(equipment_fields[4], 101000001)
        save_update.assert_called_once_with({"equipments": save["equipments"]})

    def test_empty_memory_quest_master_state_returns_valid_empty_response(self):
        response = _memory_quest_get_data({}, "10001", b"system", 123)
        self.assertEqual(list(protobuf_fields(response)), [(3, 2, b"system")])

    @patch("server_core.storage.load_master_rows", side_effect=lambda name: {
        "BattleCharacterMaster": [{"id": 101000001, "initialRank": 5, "initialLv": 1,
                                    "rarity": 4, "initialGrade": 1}],
        "CharacterLevelUpMaster": [{"lv": 1, "exp": 0}],
    }[name])
    def test_login_character_message_includes_activated_range_and_scale_state(self, _masters):
        response = battle_characters_response([{
            "id": 101000001, "rank": 5, "activated_sub_rank_ids": [2],
            "activated_character_panel_master_ids": [1],
            "suits": [0, 0, 1], "suit_buff_ids": [61401],
        }], "10001", 123)
        entry = next(value for field, wire, value in protobuf_fields(response) if field == 3 and wire == 2)
        fields = list(protobuf_fields(entry))
        self.assertEqual([value for field, wire, value in fields if field == 15 and wire == 0], [2])
        self.assertEqual([value for field, wire, value in fields if field == 16 and wire == 0], [1])
        self.assertEqual([value for field, wire, value in fields if field == 70 and wire == 0], [1])
        self.assertEqual([value for field, wire, value in fields if field == 71 and wire == 0], [61401])

    def test_explore_first_time_rewards_persist_bond_keyword_and_equipment_once(self):
        save = {
            "player": {}, "characters": [{"id": 101000001}], "inventory": {"items": []},
            "explore": {"events": [{"id": 100101, "status": 2, "can_start": True,
                                      "finished_count": 0, "unlocked_adv_ids": [20010101], "history": []}],
                        "free_explores": [], "unlocked_scenes": [], "flags": [],
                        "bond_teabreak_characters": [], "current_battle_characters": []},
        }
        tables = {
            "ExploreEventMaster": [{"id": 100101, "battleCharacterMasterId": 101000001,
                                    "firstTimeRewards": ["121000002:400", "118000150:1", "102010007:1"],
                                    "rewards": [], "initialMap": "", "availableMap": []}],
            "ExploreAdvMaster": [{"id": 20010101, "eventId": 100101}],
            "LocationMaster": [], "ExplorePointMaster": [],
            "ExploreFreeExploreMaster": [], "ExploreHomepagePointMaster": [],
            "ExploreHomepageShowMaster": [],
        }
        save_update = Mock(side_effect=lambda updates: save.update(updates))
        api = {
            "load_master_rows": lambda name: tables[name],
            "encode_string": encode_string, "encode_int": encode_int,
            "encode_int64_map": encode_int64_map, "apply_offline_rewards": apply_offline_rewards,
            "offline_reward_updates": offline_reward_updates,
            "protobuf_fields": protobuf_fields, "update_save_data": save_update,
            "_refresh_common_pb": _refresh_common_pb,
            "client_character_id": lambda value: value,
        }
        method = "/takasho.schema.score.player_api.Explore/FinishEventV1"
        request = encode_int(1, 100101)
        stale_bond = (encode_string(1, "10001") + encode_int(3, 101000001) + encode_int(11, 0))
        common_pb = encode_string(8, stale_bond)

        response = handle_explore_rpc(method, request, save, "10001", common_pb, b"system", 123, api)
        self.assertTrue(response)
        self.assertEqual(save["bonds"]["101000001"]["bonds"], 400)
        self.assertEqual(save["inventory"]["items"], [])
        self.assertEqual(save["inventory"]["keywords"], [{"id": 118000150}])
        self.assertEqual(save["equipments"][0]["id"], 102010007)
        self.assertEqual(save["explore"]["events"][0]["finished_count"], 1)
        self.assertEqual(save["explore"]["events"][0]["history"], [20010101])
        response_common = next(value for field, wire, value in protobuf_fields(response)
                               if field == 1 and wire == 2)
        player_bond = next(value for field, wire, value in protobuf_fields(response_common)
                           if field == 8 and wire == 2)
        self.assertIn((11, 0, 400), list(protobuf_fields(player_bond)))

        handle_explore_rpc(method, request, save, "10001", common_pb, b"system", 124, api)
        self.assertEqual(save["bonds"]["101000001"]["bonds"], 400)
        self.assertEqual(save["explore"]["events"][0]["finished_count"], 1)

    def test_private_talk_consumes_refreshment_and_returns_first_encounter_progress(self):
        save = {
            "player": {"uid": "10001", "coins": 0, "free_gems": 0, "free_stones": 0},
            "characters": [{"id": 101000001}],
            "inventory": {"items": [{"id": 127000015, "count": 999}]},
        }
        tables = {
            "BattleCharacterMaster": [{"id": 101000001}],
            "ItemMaster": [{"id": 127000015, "contentType": 127, "exp": 66}],
            "PrivateTalkMaster": [],
            "PrivateTalkResultMaster": [{"talkPoint": 0, "bondValue": 10000}],
        }
        save_update = Mock()
        stale_bond = (encode_string(1, "10001") + encode_int(3, 101000001) +
                      encode_int(11, 0) + encode_int(13, 1))
        request = encode_int(2, 101000001) + encode_int(3, 127000015) + encode_int(4, 1)

        with (patch("server_core.storage.load_master_rows", side_effect=lambda name: tables.get(name, [])),
              patch("server_core.storage.update_save_data", save_update)):
            response = _private_talk_use_keyword(
                request, save, "10001", encode_string(8, stale_bond), b"system", 123
            )
            self.assertEqual([(field, wire) for field, wire, _ in protobuf_fields(response)],
                             [(1, 2), (2, 2)])
            common = next(value for field, wire, value in protobuf_fields(response) if field == 1)
            bond = next(value for field, wire, value in protobuf_fields(common) if field == 8)
            self.assertIn((11, 0, 66), list(protobuf_fields(bond)))
            item = next(value for field, wire, value in protobuf_fields(common) if field == 2)
            self.assertIn((2, 0, 127000015), list(protobuf_fields(item)))
            self.assertIn((3, 0, 998), list(protobuf_fields(item)))
            self.assertEqual(save["bonds"]["101000001"]["bonds"], 66)
            self.assertEqual(save["inventory"]["items"][0]["count"], 998)

            invalid = encode_int(2, 101000001) + encode_int(3, 127000015) + encode_int(4, 999)
            _private_talk_use_keyword(invalid, save, "10001", b"", b"system", 124)
            self.assertEqual(save["bonds"]["101000001"]["bonds"], 66)
            self.assertEqual(save["inventory"]["items"][0]["count"], 998)
            save_update.assert_called_once()


if __name__ == "__main__":
    unittest.main()
