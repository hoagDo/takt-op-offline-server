import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from protocol.protobuf_utils import encode_int, encode_string, protobuf_fields
from server_core.rpc_bond import _bond_unlock_info
from server_core.rpc_player import (
    _common_decks_proto,
    _common_phonemes_proto,
    _engage_character,
    _equipment_decompose,
    _equipment_lock,
    _phoneme_level_up,
    _set_character_skills,
    _set_deck,
)
from server_core.storage import load_master_rows


class Group2MusicartsTests(unittest.TestCase):
    def test_set_deck_persists_and_encodes(self):
        save = {"decks": {}}
        req = encode_int(2, 1) + encode_int(3, 1001) + encode_int(3, 1002) + encode_int(4, 1001)
        with patch("server_core.storage.update_save_data"):
            self.assertTrue(_set_deck(req, save, 500))
        self.assertEqual(save["decks"]["1"]["battle_character_master_ids"], [1001, 1002])
        self.assertEqual(save["decks"]["1"]["leader_id"], 1001)
        proto = _common_decks_proto(save, "10001", 500)
        self.assertTrue(any(f == 24 and w == 2 for f, w, _ in protobuf_fields(proto)))

    def test_set_skills_and_engage_character(self):
        save = {"characters": [{"id": 101000001, "level": 1}]}
        with patch("server_core.storage.update_save_data"):
            self.assertTrue(_set_character_skills(
                encode_int(1, 101000001) + encode_int(2, 2001) + encode_int(2, 2002),
                save, 501,
            ))
            ok, ts = _engage_character(encode_int(1, 101000001), save, 502)
        self.assertTrue(ok)
        self.assertEqual(ts, 502)
        self.assertEqual(save["characters"][0]["skill_ids"], [2001, 2002])
        self.assertTrue(save["characters"][0]["engaged"])

    def test_bond_unlock_info_persists(self):
        row = load_master_rows("BondsInfoMaster")[0]
        info_id = int(row["id"])
        char_id = int(row["battleCharacterMasterId"])
        save = {"characters": [{"id": char_id}], "inventory": {"items": []}}
        with patch("server_core.storage.update_save_data"):
            _bond_unlock_info(
                encode_int(1, info_id), save, "10001", b"sys", 503, b"c", lambda c, *_: c,
            )
        self.assertIn(info_id, save["unlocked_bonds_info_ids"])

    def test_equipment_lock_and_decompose(self):
        eq_id = int(load_master_rows("EquipmentMaster")[0]["id"])
        save = {
            "player": {"coins": 0},
            "equipments": [
                {"player_equipment_id": "eq1", "id": eq_id, "battle_character_master_id": 0},
                {"player_equipment_id": "eq2", "id": eq_id, "battle_character_master_id": 0},
            ],
        }
        with patch("server_core.storage.update_save_data"):
            self.assertTrue(_equipment_lock(encode_string(1, "eq1") + encode_int(2, 1), save, 504))
            deleted = _equipment_decompose(encode_string(1, "eq1") + encode_string(1, "eq2"), save)
        self.assertEqual([d["player_equipment_id"] for d in deleted], ["eq2"])
        self.assertEqual([e["player_equipment_id"] for e in save["equipments"]], ["eq1"])
        self.assertGreater(save["player"]["coins"], 0)

    def test_phoneme_level_up_and_encode(self):
        ph_id = int(load_master_rows("PhonemeMaster")[0]["id"])
        save = {
            "phonemes": [
                {"player_phoneme_id": "ph1", "phoneme_master_id": ph_id, "exp": 0, "battle_character_master_id": 0},
                {"player_phoneme_id": "ph2", "phoneme_master_id": ph_id, "exp": 0, "battle_character_master_id": 0},
            ],
            "inventory": {"items": []},
        }
        with patch("server_core.storage.update_save_data"):
            deleted, grade_changed = _phoneme_level_up(
                encode_string(1, "ph1") + encode_string(3, "ph2"), save, 505,
            )
        self.assertEqual(len(deleted), 1)
        self.assertEqual(grade_changed, 1)
        self.assertGreater(save["phonemes"][0]["exp"], 0)
        proto = _common_phonemes_proto(save, "10001", 505)
        self.assertTrue(any(f == 32 and w == 2 for f, w, _ in protobuf_fields(proto)))
