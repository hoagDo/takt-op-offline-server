# shortcut: map legacy mock IDs to verified prefab IDs, not recovered character identities/skills.
OFFLINE_CHARACTER_IDS = dict(zip(range(1001, 1010), (
    101000001, 101000004, 101000007, 101000030, 101000003,
    101000006, 101000021, 101000010, 101000015,
)))


def client_character_id(value):
    value = int(value)
    return OFFLINE_CHARACTER_IDS.get(value, value)
