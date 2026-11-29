import sys
import unittest
from pathlib import Path
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from offline_roster import OFFLINE_CHARACTER_IDS, client_character_id
from protocol.protobuf_utils import protobuf_fields
from server_core.protocol import battle_characters_response
from server_core.config import SAVE_FILE
from server_core.storage import load_master_rows


class CharacterRosterTests(unittest.TestCase):
    def test_legacy_ids_map_to_matching_character_resources(self):
        self.assertEqual(
            [client_character_id(value) for value in range(1001, 1010)],
            [101000001, 101000004, 101000007, 101000030, 101000003,
             101000006, 101000021, 101000010, 101000015],
        )

    def test_roster_response_encodes_rarity_and_level_exp(self):
        response = battle_characters_response([{"id": 1002, "level": 37, "rank": 6}], "10001", 123)
        outer = list(protobuf_fields(response))
        self.assertEqual(len(outer), 1)
        entry = dict((field, value) for field, wire, value in protobuf_fields(outer[0][2]))
        master = next(row for row in load_master_rows("BattleCharacterMaster")
                      if int(row["id"]) == 101000004)
        level_exp = sum(int(row["exp"]) for row in load_master_rows("CharacterLevelUpMaster")
                        if int(row["lv"]) <= 37)
        self.assertEqual((entry[1], entry[3], entry[12], entry[13], entry[14], entry[17], entry[92]),
                         (b"10001", 101000004, int(master["rarity"]), level_exp, 5,
                          int(master["initialGrade"]), 123))

    def test_owned_and_legacy_characters_have_panel_master_rows(self):
        save = json.loads(Path(SAVE_FILE).read_text(encoding="utf-8"))
        owned_ids = {client_character_id(row["id"]) for row in save["characters"]}
        all_ids = owned_ids | set(OFFLINE_CHARACTER_IDS.values())
        battle_ids = {int(row["id"]) for row in load_master_rows("BattleCharacterMaster")}
        panel_rows = load_master_rows("CharacterPanelMaster")
        panel_ids = {int(row["battleCharacterMasterId"]) for row in panel_rows}
        panel_pages = {(int(row["battleCharacterMasterId"]), int(row["pageId"]))
                       for row in panel_rows}

        self.assertFalse(all_ids - battle_ids, "roster contains unknown battle characters")
        self.assertFalse(all_ids - panel_ids, "roster contains characters without panel master rows")
        missing_pages = {(character_id, page_id) for character_id in all_ids
                         for page_id in range(1, 13)} - panel_pages
        self.assertFalse(missing_pages, "roster characters lack panel page rows")


if __name__ == "__main__":
    unittest.main()
