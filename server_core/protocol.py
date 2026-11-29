import base64
import os

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from protocol.codec import pack, unpack, parse_server_token
from protocol.protobuf_utils import (decode_varint, encode_int, encode_int64_map, encode_string,
                                     encode_varint, protobuf_fields, repeated_ints)
from offline_roster import client_character_id
from .config import BOOTSTRAP_COMMON_KEY_TOKEN
from .storage import load_master_rows

BOOTSTRAP_COMMON_KEY = parse_server_token(BOOTSTRAP_COMMON_KEY_TOKEN)

def make_encrypted_password(pwd_str: str) -> str:
    raw = pwd_str.encode("utf-8")
    pad_len = 16 - (len(raw) % 16)
    padded = raw + bytes([pad_len] * pad_len)
    iv = os.urandom(16)
    cipher = Cipher(algorithms.AES(BOOTSTRAP_COMMON_KEY), modes.CBC(iv))
    enc = cipher.encryptor()
    ct = enc.update(padded) + enc.finalize()
    return base64.b64encode(iv + ct).decode("ascii")
def encode_player_target(uid, target_id, target, now_ts):
    return (encode_string(1, str(uid)) + encode_int(2, int(target_id)) +
            encode_int(3, int(target.get("status", 1))) +
            encode_int(11, int(target.get("receive_rewards_at", 0))) +
            encode_int(12, int(target.get("progress", 0))) +
            encode_int(91, int(target.get("created_at", now_ts))) +
            encode_int(92, int(target.get("updated_at", now_ts))))


def battle_characters_response(characters, uid, now_ts):
    masters = {int(row["id"]): row for row in load_master_rows("BattleCharacterMaster")}
    level_exp = {}
    total_exp = 0
    for row in sorted(load_master_rows("CharacterLevelUpMaster"), key=lambda row: int(row["lv"])):
        total_exp += int(row["exp"])
        level_exp[int(row["lv"])] = total_exp
    response = bytearray()
    for character in characters:
        character_id = client_character_id(character.get("id", 1001))
        master = masters.get(int(character_id), {})
        rank = min(5, max(1, int(character.get("rank", master.get("initialRank", 1)))))
        level = min(60, max(1, int(character.get("level", master.get("initialLv", 1)))))
        exp = int(character.get("exp", level_exp.get(level, 0)))
        rarity = int(character.get("rarity", master.get("rarity", 1)))
        grade = min(5, max(1, int(character.get("grade", master.get("initialGrade", 1)))))
        entry = (
            encode_string(1, str(uid)) + encode_int(3, int(character_id)) +
            encode_int(12, rarity) + encode_int(13, exp) +
            encode_int(14, rank) + encode_int(17, grade) +
            b"".join(encode_int(15, int(value)) for value in character.get("activated_sub_rank_ids", [])) +
            b"".join(encode_int(16, int(value)) for value in character.get("activated_character_panel_master_ids", [])) +
            encode_int(18, int(bool(character.get("engaged", False)))) +
            (encode_int(19, int(character["engaged_at"])) if character.get("engaged_at") else b"") +
            b"".join(encode_int(21, int(value)) for value in character.get("skill_ids", [])) +
            b"".join(encode_int(70, int(value)) for value in character.get("suits", []) if int(value)) +
            b"".join(encode_int(71, int(value)) for value in character.get("suit_buff_ids", [])) +
            encode_int(91, int(character.get("created_at", 1688140800))) + encode_int(92, now_ts)
        )
        response.extend(encode_string(3, entry))
    return bytes(response)
def battle_deck_attrs_response(request):
    try:
        master = {int(row["id"]): row for row in load_master_rows("BattleCharacterMaster")}
    except (OSError, KeyError, TypeError, ValueError):
        master = {}

    response = bytearray()
    attr_fields = ("initialHp", "initialAtk", "initialDef", "initialInt", "initialRes",
                   "initialDex", "initialCrt", "initialCrd", "initialAcrt", "initialCrdr", "initialAp")
    fallback_values = (1000, 100, 50, 50, 50, 50, 100, 3000, 100, 0, 20)
    for deck_field, wire_type, entry in protobuf_fields(request):
        if deck_field not in (1, 2) or wire_type != 2:
            continue
        entry_values = {field: value for field, wt, value in protobuf_fields(entry) if wt == 0}
        unit_id, character_id = entry_values.get(1), entry_values.get(2)
        if unit_id is None or character_id is None:
            continue
        row = master.get(character_id, {})
        attrs = b"".join(
            encode_int(field, int(row.get(name, fallback)))
            for field, (name, fallback) in enumerate(zip(attr_fields, fallback_values), 1)
        )
        profile = encode_int(1, character_id) + encode_string(2, attrs)
        profile += b"".join(
            encode_int(3, int(row[name]))
            for name in ("skill1Id", "skill2Id", "skill3Id", "skill4Id")
            if int(row.get(name, 0))
        )
        response.extend(encode_string(deck_field, encode_int(1, unit_id) + encode_string(2, profile)))
    return bytes(response)
