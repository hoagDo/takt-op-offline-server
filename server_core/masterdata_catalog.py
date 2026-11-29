"""Unified MasterData Catalog & Registry for Takt Op. Symphony Offline Server.

This module provides indexed in-memory lookup, relational resolution, and runtime
bindings for all 241 MasterData JSON tables, ensuring complete coverage across
all game subsystems: combat, characters, story, audio, minigames, and liveops.
"""

from . import storage

_CATALOG_CACHE = {}
_INDEX_CACHE = {}


def _id_key(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return value

# Master index of exactly 241 MasterData tables categorized by functional subsystem
ALL_MASTERDATA_TABLES = {
    "ABGroupMaster": "system",
    "ActivityCheckInEntryMaster": "mission",
    "ActivityCheckInMaster": "mission",
    "ActivityMaster": "mission",
    "ActivityMissionEntryMaster": "mission",
    "ActivityMissionMaster": "mission",
    "ActivityRewardMaster": "mission",
    "ActorEmotionMaster": "story",
    "AdvBattleMaster": "story",
    "AdvBattleScenarioMaster": "story",
    "AdvCharaMaster": "story",
    "AdvMapMaster": "story",
    "AdvMaster": "story",
    "AdvRewardMaster": "story",
    "AdvSpineMaster": "story",
    "AdvTurtleGameMaster": "minigame",
    "AffcodeMaster": "system",
    "AggreationMaster": "mission",
    "AotGuideResMaster": "system",
    "AttributeMaster": "combat",
    "AudioMaster": "audio",
    "BackgroundMaster": "system",
    "BadgeMaster": "system",
    "BadgeSetMaster": "system",
    "BattleAchievementMaster": "combat",
    "BattleActivityBattleMaster": "combat",
    "BattleActivityMaster": "combat",
    "BattleActivityPiotMaster": "combat",
    "BattleCharacterBondMaster": "combat",
    "BattleCharacterGrowthMaster": "combat",
    "BattleCharacterIntroMaster": "combat",
    "BattleCharacterMaster": "combat",
    "BattleCharacterTagMaster": "combat",
    "BattleCharacterVoiceMaster": "combat",
    "BattleConfigMaster": "combat",
    "BattleEntryEffectMaster": "combat",
    "BattleEventMaster": "combat",
    "BattleFinishConditionMaster": "combat",
    "BattleHitEffectMaster": "combat",
    "BattlePassLevelMaster": "combat",
    "BattlePassSeasonMaster": "combat",
    "BattlePassSeasonStageMaster": "combat",
    "BattlePatchMaster": "combat",
    "BattleShakeMaster": "combat",
    "BattleStageMaster": "combat",
    "BattleStarConditionMaster": "combat",
    "BattleTriggerMaster": "combat",
    "BattleZoneBattleMaster": "combat",
    "BattleZoneChestMaster": "combat",
    "BattleZoneDoorMaster": "combat",
    "BattleZoneEventMaster": "combat",
    "BattleZoneMaster": "combat",
    "BattleZoneMonsterMaster": "combat",
    "BondLevelRewardMaster": "character",
    "BondsAttributeMaster": "character",
    "BondsAttributePlateMaster": "character",
    "BondsInfoMaster": "character",
    "BondsLvUpMaster": "character",
    "BuffAttachMaster": "combat",
    "BuffEffectMaster": "combat",
    "BuffMaster": "combat",
    "BuffTagMaster": "combat",
    "CampMaster": "character",
    "CatchDollMaster": "minigame",
    "ChapterIdMaster": "story",
    "ChapterMaster": "story",
    "CharacterAnimationMaster": "character",
    "CharacterClothesMaster": "character",
    "CharacterCorrelationMaster": "character",
    "CharacterFlavorDataMaster": "character",
    "CharacterGiftMaster": "character",
    "CharacterGradeUpMaster": "character",
    "CharacterLevelUpMaster": "character",
    "CharacterMaster": "character",
    "CharacterObjectNameMaster": "character",
    "CharacterPanelMaster": "character",
    "CharacterRankUpMaster": "character",
    "CharacterRankUpV2Master": "character",
    "CharacterReactionMaster": "character",
    "CharacterResourceMaster": "character",
    "CharacterRoleMaster": "character",
    "CharacterTouchAnimationMaster": "character",
    "CircuitMaster": "minigame",
    "ConcertGroupMaster": "audio",
    "ConcertMaster": "audio",
    "ConsumeGemActivityMaster": "mission",
    "ContentMaster": "economy",
    "ContentToTakashoResourceMaster": "economy",
    "ContentTypeMaster": "economy",
    "ContractVoiceMaster": "audio",
    "CreditConfigMaster": "system",
    "CrmEventMaster": "system",
    "CrmGiftMaster": "system",
    "CrmWebMissionMaster": "mission",
    "CrusadeAdvMaster": "crusade",
    "CrusadeBattleMaster": "crusade",
    "CrusadeCollectionsRewardsMaster": "crusade",
    "CrusadeEnvironmentMaster": "crusade",
    "CrusadeEventGroupMaster": "crusade",
    "CrusadeEventMaster": "crusade",
    "CrusadeEventOptionMaster": "crusade",
    "CrusadeLevelMaster": "crusade",
    "CrusadeMapMaster": "crusade",
    "CrusadeMapShowMaster": "crusade",
    "CrusadeOptionResultMaster": "crusade",
    "CrusadeTreasureGroupMaster": "crusade",
    "CrusadeTreasureMaster": "crusade",
    "CrusadeTypeMaster": "crusade",
    "DailyQuestChapterMaster": "mission",
    "DailyQuestMaster": "mission",
    "DailyQuestRecommendMaster": "mission",
    "DailyQuestTypeMaster": "mission",
    "DamageLimitationMaster": "combat",
    "DisguiseMaster": "character",
    "DisguiseOwnMaster": "character",
    "DropMaster": "economy",
    "EffectShowMaster": "system",
    "EmotionBubbleMaster": "story",
    "EquipmentExchangeMaster": "economy",
    "EquipmentGradeUpMaster": "economy",
    "EquipmentLevelUpMaster": "economy",
    "EquipmentMaster": "economy",
    "EquipmentRankUpMaster": "economy",
    "ExploreAdvMaster": "system",
    "ExploreBubbleMaster": "character",
    "ExploreEventMaster": "system",
    "ExploreFreeExploreMaster": "system",
    "ExploreHabitMaster": "character",
    "ExploreHomepageCharacterMaster": "character",
    "ExploreHomepagePointMaster": "character",
    "ExploreHomepageShowMaster": "character",
    "ExploreObjectMaster": "character",
    "ExplorePointMaster": "system",
    "ExploreSoliloquyMaster": "character",
    "ExploreTalkEachOtherMaster": "character",
    "ExploreTalkMaster": "character",
    "FishTypeMaster": "minigame",
    "FruitCutMaster": "minigame",
    "FunctionUnlockMaster": "system",
    "GachaContentMaster": "economy",
    "GachaMaster": "economy",
    "GachaOddMaster": "economy",
    "GachaVideoMaster": "economy",
    "GameShareMaster": "system",
    "GlobalConfigMaster": "system",
    "GoalMessageMaster": "story",
    "HintMaster": "system",
    "IconFrameMaster": "system",
    "InitialPlayerDataMaster": "system",
    "InterActiveObjectMaster": "character",
    "InteractiveButtonFunctionMaster": "character",
    "InteractiveButtonMaster": "character",
    "ItemMaster": "economy",
    "JobMaster": "system",
    "KeywordMaster": "economy",
    "LanguageMaster": "system",
    "LevelRewardMaster": "system",
    "LocationMaster": "system",
    "LoginActivityMaster": "mission",
    "LoginRewardMaster": "mission",
    "MailSenderMaster": "system",
    "MailTemplateMaster": "system",
    "MapDisplayChangeObjectMaster": "story",
    "MapObjectLocationMaster": "system",
    "MapSettingButtonMaster": "story",
    "MasterSectionEffectMaster": "combat",
    "MasterSectionJudgmentMaster": "combat",
    "MasterSectionMaster": "combat",
    "MemoryQuestChapterMaster": "story",
    "MemoryQuestMaster": "story",
    "MiniMissionMaster": "mission",
    "MiniMissionRewardMaster": "mission",
    "MissionMaster": "mission",
    "MissionPointRewardMaster": "mission",
    "MissionSubCategoryMaster": "mission",
    "MissionTypeMaster": "mission",
    "MonthlyCheckinRewardsMaster": "mission",
    "MonthlyPassMaster": "mission",
    "MoviesTypeMaster": "audio",
    "OutsideBuffMaster": "combat",
    "PhonemeBuffMaster": "economy",
    "PhonemeBuffRandomMaster": "economy",
    "PhonemeBuffScopeMaster": "economy",
    "PhonemeLevelUpMaster": "economy",
    "PhonemeMaster": "economy",
    "PhonemeSuitMaster": "economy",
    "PlayerLevelMaster": "system",
    "PrivateTalkCharacterMaster": "character",
    "PrivateTalkLevelMaster": "character",
    "PrivateTalkLevelUpMaster": "character",
    "PrivateTalkMaster": "character",
    "PrivateTalkResultMaster": "character",
    "PrivateTalkSummaryTalkMaster": "character",
    "ProfanityWordsMaster": "system",
    "PushUpMaster": "system",
    "PuzzleDrinkAccessoryMaster": "minigame",
    "PuzzleDrinkMakingMaster": "minigame",
    "PuzzleDrinkTypeMaster": "minigame",
    "PuzzleExploreMaster": "minigame",
    "PuzzleGachaMachineMaster": "minigame",
    "QuaMaster": "system",
    "ReasoningMaster": "minigame",
    "RechargeRewardMaster": "economy",
    "ReleaseMapMaster": "story",
    "ReloadResMaster": "system",
    "ResIgnoreMaster": "system",
    "RhythmMaster": "minigame",
    "SearchCommandMaster": "system",
    "ShopMaster": "economy",
    "ShopPopGiftMaster": "economy",
    "ShopProductMaster": "economy",
    "SkillImpactMaster": "combat",
    "SkillMaster": "combat",
    "SkillTagMaster": "combat",
    "SlidingMaster": "minigame",
    "SoundGreetMaster": "audio",
    "SoundHummingMaster": "audio",
    "SpecialEmotionMaster": "story",
    "StaminaPurchaseMaster": "economy",
    "StoryCharacterMaster": "story",
    "StrategyMaster": "system",
    "SurveyInfoMaster": "system",
    "TargetGoalMaster": "system",
    "TargetMaster": "system",
    "TracingMaster": "minigame",
    "TutorialFunctionMaster": "system",
    "TutorialGoalMaster": "system",
    "TutorialGoalRouteMaster": "system",
    "TutorialMaster": "system",
    "TutorialPageMaster": "system",
    "TutorialTriggerMaster": "system",
    "UIMaster": "system",
    "UIPageMaster": "system",
    "UndergroundChapterMaster": "underground",
    "UndergroundEventMaster": "underground",
    "UndergroundLevelMaster": "underground",
    "UndergroundSectionMaster": "underground",
    "WeaponAnimationMaster": "combat",
    "WordPuzzleMaster": "minigame",
    "WorldMapGameMaster": "story",
    "WorldMapMaster": "story",
}


def get_catalog_table(name: str):
    """Retrieve full records for any registered MasterData table with caching."""
    if name not in _CATALOG_CACHE:
        if name not in ALL_MASTERDATA_TABLES:
            raise KeyError(f"Unregistered MasterData table: {name}")
        rows = storage.load_master_rows(name)
        if not isinstance(rows, list):
            raise ValueError(f"{name} must be a JSON array")
        _CATALOG_CACHE[name] = rows
    return _CATALOG_CACHE[name]


def get_cached_table(name: str):
    """Return a preloaded table without triggering disk I/O."""
    return _CATALOG_CACHE.get(name)


def get_catalog_row_by_id(name: str, row_id: int):
    """O(1) indexed lookup for any record by primary key id."""
    if name not in _INDEX_CACHE:
        rows = get_catalog_table(name)
        _INDEX_CACHE[name] = {_id_key(row["id"]): row
                              for row in rows if isinstance(row, dict) and "id" in row}
    return _INDEX_CACHE[name].get(_id_key(row_id))


def get_tables_by_subsystem(subsystem: str):
    """Retrieve all table names belonging to a specific gameplay subsystem."""
    return [table for table, sub in ALL_MASTERDATA_TABLES.items() if sub == subsystem]


def get_total_registered_count():
    """Returns the total number of tables registered in this catalog."""
    return len(ALL_MASTERDATA_TABLES)


def preload_all_tables():
    """Validates and caches all 241 MasterData tables into memory at boot."""
    if len(ALL_MASTERDATA_TABLES) != 241:
        raise ValueError(f"Expected 241 catalog entries; found {len(ALL_MASTERDATA_TABLES)}")
    loaded = 0
    for name in ALL_MASTERDATA_TABLES:
        rows = get_catalog_table(name)
        _INDEX_CACHE[name] = {_id_key(row["id"]): row for row in rows
                              if isinstance(row, dict) and "id" in row}
        loaded += 1
    return loaded
