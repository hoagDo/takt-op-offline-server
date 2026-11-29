import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server
from protocol.protobuf_utils import encode_int, protobuf_fields
from server_core.rpc_api import (_common_equipments_proto, _migrate_legacy_equipment_items,
                                 _record_finished_section)


class MasterdataInventoryTests(unittest.TestCase):
    def test_decrypted_masterdata_is_complete_and_loadable(self):
        files = list(Path(server.MASTERDATA_DIR).glob("*.json"))
        self.assertEqual(len(files), 241)
        for path in files:
            with self.subTest(master=path.name):
                self.assertIsInstance(json.loads(path.read_text(encoding="utf-8-sig")), list)

        for name in ("ChapterMaster", "AdvBattleMaster", "DropMaster", "BattleCharacterMaster",
                     "ExploreEventMaster", "LocationMaster", "MapObjectLocationMaster",
                     "TargetMaster", "BattleActivityMaster"):
            with self.subTest(table=name):
                self.assertTrue(server.load_master_rows(name))

    def test_server_masterdata_matches_recovered_client_lookup_keys(self):
        map_path = Path(__file__).resolve().parents[1] / "artifacts" / "client_masterdata_keys_20261027.json"
        if not map_path.exists():
            self.skipTest("Optional client lookup-key artifact is not present in this checkout")
        bindings = json.loads(map_path.read_text(encoding="utf-8-sig"))
        missing = []
        for binding in bindings:
            path = Path(server.MASTERDATA_DIR) / f"{binding['table']}.json"
            if not path.exists():
                missing.append(binding["table"])
                continue
            rows = json.loads(path.read_text(encoding="utf-8-sig"))
            key = binding["key_field"]
            field_type = binding["fields"][key]
            keys = []
            for index, row in enumerate(rows):
                with self.subTest(table=binding["table"], row=index):
                    self.assertIn(key, row)
                    value = row[key]
                    if field_type in ("System.Int32", "System.Int64"):
                        self.assertIs(type(value), int)
                        if field_type == "System.Int32":
                            self.assertGreaterEqual(value, -(2 ** 31))
                            self.assertLess(value, 2 ** 31)
                        else:
                            self.assertGreaterEqual(value, -(2 ** 63))
                            self.assertLess(value, 2 ** 63)
                    elif field_type == "System.String":
                        self.assertIsInstance(value, str)
                    else:
                        self.fail(f"Unsupported client key type {field_type} for {binding['table']}")
                    keys.append(value)
            self.assertEqual(len(keys), len(set(keys)), binding["table"])

        self.assertEqual(missing, ["StoryFollowerFreeMaster"])

    def test_known_chapter_one_route_links_to_stage_and_drop(self):
        chapter = next(row for row in server.load_master_rows("ChapterMaster") if row["id"] == 11)
        zone = next(row for row in server.load_master_rows("BattleZoneMaster") if row["id"] == chapter["battleZoneId"])
        zone_event_id = zone["endConditionEvent"][0]
        zone_event = next(row for row in server.load_master_rows("BattleZoneEventMaster") if row["id"] == zone_event_id)
        self.assertEqual(zone_event["battleZoneMasterId"], zone["id"])

        battle_id = zone_event["battleZoneBattleMasterId"]
        adv_battle = next(row for row in server.load_master_rows("AdvBattleMaster") if row["id"] == battle_id)
        self.assertEqual((adv_battle["chapter"], adv_battle["section"]), (chapter["chapter"], chapter["section"]))
        stage = next(row for row in server.load_master_rows("BattleStageMaster") if row["id"] == adv_battle["battleId"])
        drop = next(row for row in server.load_master_rows("DropMaster") if row["id"] == adv_battle["dropMasterId"])
        self.assertTrue(stage["enemySetting"])
        self.assertTrue(drop["fixedDrop"])

    @patch("server_core.storage.update_save_data")
    def test_chapter_two_four_first_clear_grants_memory_as_player_equipment(self, save_update):
        chapter = next(row for row in server.load_master_rows("ChapterMaster")
                       if (row["chapter"], row["section"]) == (2, 4))
        memory_id, memory_count = next(
            (int(entry.split(":", 1)[0]), int(entry.split(":", 1)[1]))
            for entry in chapter["firstClearRewards"] if int(entry.split(":", 1)[0]) // 1_000_000 == 102
        )
        self.assertEqual((memory_id, memory_count), (102010007, 1))
        self.assertTrue(any(int(row["id"]) == memory_id
                            for row in server.load_master_rows("EquipmentMaster")))
        self.assertFalse(any(int(row["id"]) == memory_id
                             for row in server.load_master_rows("ItemMaster")))
        save = {"player": {"create_time": 10}, "inventory": {"items": []}, "progress": {}}
        request = encode_int(1, 2) + encode_int(2, 4)

        self.assertTrue(_record_finished_section(request, save))
        self.assertEqual(len(save["equipments"]), 1)
        self.assertEqual(save["equipments"][0]["id"], memory_id)
        self.assertNotIn(memory_id, [int(item["id"]) for item in save["inventory"]["items"]])
        self.assertEqual(save_update.call_args_list[0].args[0]["equipments"], save["equipments"])
        equipment_message = next(value for field, wire, value in
                                 protobuf_fields(_common_equipments_proto(save, "10001", 20))
                                 if field == 4 and wire == 2)
        equipment_fields = {field: value for field, wire, value in protobuf_fields(equipment_message)}
        self.assertEqual(equipment_fields[3], memory_id)
        self.assertTrue(equipment_fields[2])

        self.assertFalse(_record_finished_section(request, save))
        self.assertEqual(len(save["equipments"]), 1)

    @patch("server_core.storage.update_save_data")
    def test_legacy_memory_player_item_migrates_to_equipment(self, save_update):
        save = {"player": {}, "inventory": {"items": [{"id": 102010007, "count": 1}]}}

        _migrate_legacy_equipment_items(save)

        self.assertEqual(save["inventory"]["items"], [])
        self.assertEqual(save["equipments"][0]["id"], 102010007)
        self.assertEqual(save_update.call_args.args[0]["equipments"], save["equipments"])

if __name__ == "__main__":
    unittest.main()
