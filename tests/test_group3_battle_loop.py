import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from protocol.protobuf_utils import encode_int, protobuf_fields
from server_core.rpc_mission import (
    _claim_single_mission,
    _daily_quest_finish,
    _daily_quest_start,
    _daily_quest_start_sweep,
    _daily_quest_sweep_finish,
    _daily_quest_sweep_status,
    _receive_all_battle_pass_rewards,
    _receive_level_reward,
    _record_mission_progress,
)
from server_core.storage import load_master_rows


class Group3BattleLoopTests(unittest.TestCase):
    def test_daily_quest_finish_and_sweep(self):
        quest_id = int(load_master_rows("DailyQuestMaster")[0]["id"])
        save = {"player": {"coins": 0}, "progress": {}, "inventory": {"items": []}}
        start_resp = _daily_quest_start(encode_int(2, quest_id), save, b"sys", 600)
        self.assertTrue(any(f == 1 and w == 2 for f, w, _ in protobuf_fields(start_resp)))
        with patch("server_core.storage.update_save_data"):
            _daily_quest_finish(
                encode_int(1, quest_id) + encode_int(3, 1),
                save, "10001", b"c", b"sys", 601, lambda c, *_: c,
            )
            rec = save["progress"]["daily_quest_records"]["records"][str(quest_id)]
            self.assertEqual(rec["normal_count"], 1)
            self.assertTrue(rec["already_three_star"])

            _daily_quest_start_sweep(encode_int(1, quest_id) + encode_int(2, 2), save, "10001", b"c", b"sys", 602)
            status_resp = _daily_quest_sweep_status(save, b"sys", 603)
            self.assertIn((2, 0, 2), list(protobuf_fields(status_resp)))
            _daily_quest_sweep_finish(save, "10001", b"c", b"sys", 604, lambda c, *_: c)
            self.assertEqual(rec["skip_count"], 2)

    def test_mission_progress_and_claim(self):
        mission = next(r for r in load_master_rows("MissionMaster") if int(r.get("missionCategory", 0)) == 1)
        mid = str(int(mission["id"]))
        save = {"progress": {"daily_quests": {"date": "2026-11-23", "quests": {mid: {"progress": 0, "status": 0}}}}, "inventory": {"items": []}}
        with patch("server_core.storage.update_save_data"):
            _record_mission_progress(save, 700, count=999)
            self.assertEqual(save["progress"]["daily_quests"]["quests"][mid]["status"], 1)
            claimed, _ = _claim_single_mission(save, "10001", mission, 701)
            self.assertIsNotNone(claimed)
            self.assertEqual(save["progress"]["daily_quests"]["quests"][mid]["status"], 2)

    def test_receive_level_reward_and_battle_pass(self):
        lvl_master = load_master_rows("LevelRewardMaster")[0]
        lvl_id = int(lvl_master["id"])
        req_lv = int(lvl_master.get("requirePlayerLevel", 1))
        save = {"player": {"level": max(req_lv, 50)}, "progress": {"battle_pass": {"level": 5}}, "inventory": {"items": []}}
        with patch("server_core.storage.update_save_data"):
            _receive_level_reward(encode_int(1, lvl_id), save, "10001", b"c", b"sys", 800, lambda c, *_: c)
            self.assertIn(lvl_id, save["progress"]["claimed_level_rewards"])
            resp = _receive_all_battle_pass_rewards(save, "10001", b"c", b"sys", 801, lambda c, *_: c)
            self.assertTrue(save["progress"]["battle_pass"]["claimed_level_rewards"])
            self.assertTrue(any(f == 1 and w == 0 for f, w, _ in protobuf_fields(resp)))
