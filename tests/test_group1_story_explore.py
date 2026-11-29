import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from explore_server import encode_explore_profile, handle_explore_rpc
from protocol.protobuf_utils import encode_int, encode_int64_map, encode_string, protobuf_fields
from server_core.rpc_battle import _build_chapter_status_messages, _unlock_chapter
from server_core.rpc_bond import _memory_quest_finish, _memory_quest_start_battle
from server_core.rpc_minigame import _minigame_level
from server_core.rpc_player import _set_adv_location
from server_core.rpc_underground import _underground_start_chapter
from server_core.storage import apply_offline_rewards, load_master_rows, offline_reward_updates


class Group1StoryExploreTests(unittest.TestCase):
    def test_set_adv_location_persists_player_and_progress(self):
        save = {"player": {}, "progress": {}}
        writes = []
        with patch("server_core.storage.update_save_data", side_effect=writes.append):
            ok = _set_adv_location(encode_string(1, "dorm_hall"), save)
        self.assertTrue(ok)
        self.assertEqual(save["player"]["adv_location"], "dorm_hall")
        self.assertEqual(save["progress"]["adv_location"], "dorm_hall")
        self.assertEqual(len(writes), 1)

    def test_unlock_chapter_validates_and_builds_status(self):
        chapter = int(load_master_rows("ChapterMaster")[0]["chapter"])
        save = {"progress": {"current_chapter": 1, "current_section": 1}}
        writes = []
        with patch("server_core.storage.update_save_data", side_effect=writes.append):
            self.assertFalse(_unlock_chapter(encode_int(1, 999999), save))
            self.assertTrue(_unlock_chapter(encode_int(1, chapter), save))
        self.assertIn(chapter, save["progress"]["unlocked_chapters"])
        msgs = _build_chapter_status_messages(save["progress"], "10001")
        self.assertTrue(any(
            dict((f, v) for f, w, v in protobuf_fields(m) if w == 0).get(2) == chapter
            for m in msgs
        ))

    def test_explore_event_flags_and_profile(self):
        save = {"player": {"level": 50}, "explore": {"events": []}, "characters": [], "bonds": {}, "inventory": {"items": []}}
        api = {
            "protobuf_fields": protobuf_fields,
            "encode_int": encode_int,
            "encode_int64_map": encode_int64_map,
            "encode_string": encode_string,
            "load_master_rows": load_master_rows,
            "apply_offline_rewards": apply_offline_rewards,
            "offline_reward_updates": offline_reward_updates,
            "update_save_data": save.update,
            "log": lambda *_: None,
            "_refresh_common_pb": lambda c, *_: c,
        }
        event_id = int(load_master_rows("ExploreEventMaster")[0]["id"])
        handle_explore_rpc(
            "/takasho.schema.score.player_api.Explore/StartEventV1",
            encode_int(1, event_id), save, "10001", b"c", b"s", 100, api,
        )
        self.assertIn(event_id, [e["id"] for e in save["explore"]["events"]])
        handle_explore_rpc(
            "/takasho.schema.score.player_api.Explore/SetFlagsV1",
            encode_int(1, event_id) + encode_string(2, "flag_a"), save, "10001", b"c", b"s", 101, api,
        )
        prof = encode_explore_profile(save, "10001", 101, api)
        ev_blobs = [v for f, w, v in protobuf_fields(prof) if f == 21 and w == 2]
        self.assertTrue(any(
            b"flag_a" in [v for f, w, v in protobuf_fields(b) if f == 6 and w == 2]
            for b in ev_blobs
        ))

    def test_minigame_drink_making_mapping(self):
        rows = load_master_rows("PuzzleDrinkMakingMaster")
        self.assertTrue(rows)
        row_id = int(rows[0].get("levelID") or rows[0]["id"])
        table, level_id = _minigame_level("Puzzle/FinishDrinkMakingPuzzleV1", {row_id}, load_master_rows)
        self.assertEqual(table, "PuzzleDrinkMakingMaster")
        self.assertGreater(level_id, 0)

    def test_memory_quest_start_and_finish(self):
        quest_id = 1001
        save = {"memory_quests": [], "inventory": {"items": []}}
        start_resp = _memory_quest_start_battle(encode_int(2, quest_id), save, "10001", b"sys", 200)
        self.assertTrue(any(f == 1 and w == 2 for f, w, _ in protobuf_fields(start_resp)))
        with patch("server_core.storage.update_save_data"):
            _memory_quest_finish(
                encode_int(1, quest_id) + encode_int(2, 1),
                save, "10001", b"c", b"sys", 201, lambda c, *_: c,
            )
        self.assertEqual(save["memory_quests"][0]["id"], quest_id)
        self.assertEqual(save["memory_quests"][0]["challenged_count"], 1)

    def test_underground_start_chapter(self):
        chap_id = int(load_master_rows("UndergroundChapterMaster")[0]["id"])
        save = {"player": {"level": 99, "create_time": 1}, "progress": {}}
        with patch("server_core.storage.update_save_data"):
            resp = _underground_start_chapter(encode_int(1, chap_id), save, "10001", b"c", b"sys", 300)
        self.assertIn(str(chap_id), save["progress"]["underground"]["started_chapters"])
        self.assertTrue(any(f == 1 and w == 2 for f, w, _ in protobuf_fields(resp)))
