-- Offline DDL only. No startup hook, legacy imports, inventory edits or table conversions.
-- All participating character, asset, pet and effect tables must also be transactional.
-- The new farm entry is fail-closed until the legacy snapshot/import fence is ready.
-- Keep old cz_farm{1..3}[_t/_w] values untouched; the new path never writes them.
-- Before cutover reconcile cz_{fish,herb,mine}_{day,cnt} and cz_fish_{lv,exp}
-- explicitly, or block the corresponding new source. No automatic fallback/reset.

-- source_id: 1 farm, 2 pet, 3 fish, 4 herb, 5 mine, 6 cook. slot_id is one-based.
-- Retain closed rounds: the last number fences stale starts, finishes and claims.
CREATE TABLE IF NOT EXISTS `cz_life_round` (
  `char_id` int unsigned NOT NULL,
  `source_id` tinyint unsigned NOT NULL,
  `slot_id` tinyint unsigned NOT NULL,
  `round_no` bigint unsigned NOT NULL,
  `account_id` int unsigned NOT NULL,
  `choice` tinyint unsigned NOT NULL,
  `phase` tinyint unsigned NOT NULL COMMENT '1 running, 2 fixed pending, 3 claimed, 4 uprooted',
  `started_at` bigint unsigned NOT NULL,
  `ready_at` bigint unsigned NOT NULL,
  `closed_at` bigint unsigned NOT NULL DEFAULT 0,
  `watered` tinyint unsigned NOT NULL DEFAULT 0,
  `tended_at` bigint unsigned NOT NULL DEFAULT 0,
  `pet_id` int unsigned NOT NULL DEFAULT 0,
  `intimacy` smallint unsigned NOT NULL DEFAULT 0,
  `item_count` tinyint unsigned NOT NULL,
  `reward_zeny` int unsigned NOT NULL,
  `fish_xp` tinyint unsigned NOT NULL,
  `food` tinyint unsigned NOT NULL,
  `live_slot` tinyint GENERATED ALWAYS AS (CASE WHEN `phase` IN (1,2) THEN 1 END) STORED,
  `live_pet` int unsigned GENERATED ALWAYS AS
    (CASE WHEN `source_id` = 2 AND `phase` IN (1,2) THEN `pet_id` END) STORED,
  PRIMARY KEY (`char_id`,`source_id`,`slot_id`,`round_no`),
  UNIQUE KEY `cz_life_one_live_slot` (`char_id`,`source_id`,`slot_id`,`live_slot`),
  UNIQUE KEY `cz_life_one_live_pet` (`live_pet`),
  CHECK (`round_no` > 0 AND `source_id` BETWEEN 1 AND 6 AND `phase` BETWEEN 1 AND 4),
  CHECK (`slot_id` = 1 OR (`source_id` = 1 AND `slot_id` IN (2,3))),
  CHECK (`ready_at` >= `started_at` AND `watered` <= 1 AND `item_count` <= 8),
  CHECK ((`source_id` = 2 AND `pet_id` > 0 AND `intimacy` BETWEEN 250 AND 1000)
      OR (`source_id` <> 2 AND `pet_id` = 0 AND `intimacy` = 0))
) ENGINE=InnoDB;

-- One immutable draw per line; only an unwatered, growing crop may be adjusted once.
-- Keep repeated pet rolls distinct. A missed cast and a food effect have no item line.
CREATE TABLE IF NOT EXISTS `cz_life_item` (
  `char_id` int unsigned NOT NULL,
  `source_id` tinyint unsigned NOT NULL,
  `slot_id` tinyint unsigned NOT NULL,
  `round_no` bigint unsigned NOT NULL,
  `line_no` tinyint unsigned NOT NULL,
  `item_id` int unsigned NOT NULL,
  `amount` smallint unsigned NOT NULL,
  PRIMARY KEY (`char_id`,`source_id`,`slot_id`,`round_no`,`line_no`),
  CONSTRAINT `cz_life_item_round` FOREIGN KEY (`char_id`,`source_id`,`slot_id`,`round_no`)
    REFERENCES `cz_life_round` (`char_id`,`source_id`,`slot_id`,`round_no`),
  CHECK (`line_no` BETWEEN 1 AND 8 AND `item_id` > 0 AND `amount` BETWEEN 1 AND 30000)
) ENGINE=InnoDB;

-- Quotas are per character and source, charged on start using local YYYYMMDD.
-- Fishing level is zero-based like cz_fish_lv. XP is credited once on claim.
CREATE TABLE IF NOT EXISTS `cz_life_progress` (
  `char_id` int unsigned NOT NULL,
  `source_id` tinyint unsigned NOT NULL,
  `account_id` int unsigned NOT NULL,
  `day_key` int unsigned NOT NULL,
  `used` smallint unsigned NOT NULL,
  `fish_level` tinyint unsigned NOT NULL DEFAULT 0,
  `fish_exp` bigint unsigned NOT NULL DEFAULT 0,
  PRIMARY KEY (`char_id`,`source_id`),
  CHECK ((`source_id` = 3 AND `used` <= 300 AND `fish_level` <= 49)
      OR (`source_id` IN (4,5) AND `used` <= 150 AND `fish_level` = 0 AND `fish_exp` = 0))
) ENGINE=InnoDB;

-- Durable cutover fence for the legacy farm variables. The legacy values are copied
-- once, never cleared here; migration_state 0=unprocessed, 1=imported, 2=blocked.
CREATE TABLE IF NOT EXISTS `cz_life_farm_legacy` (
  `char_id` int unsigned NOT NULL,
  `account_id` int unsigned NOT NULL,
  `crop_1` bigint NOT NULL DEFAULT 0,
  `started_1` bigint NOT NULL DEFAULT 0,
  `watered_1` bigint NOT NULL DEFAULT 0,
  `crop_2` bigint NOT NULL DEFAULT 0,
  `started_2` bigint NOT NULL DEFAULT 0,
  `watered_2` bigint NOT NULL DEFAULT 0,
  `crop_3` bigint NOT NULL DEFAULT 0,
  `started_3` bigint NOT NULL DEFAULT 0,
  `watered_3` bigint NOT NULL DEFAULT 0,
  `migration_state` tinyint unsigned NOT NULL DEFAULT 0 COMMENT '0 snapshot, 1 imported, 2 blocked',
  `snapshot_at` bigint unsigned NOT NULL,
  PRIMARY KEY (`char_id`),
  UNIQUE KEY `cz_life_farm_legacy_account` (`account_id`,`char_id`),
  CHECK (`migration_state` BETWEEN 0 AND 2)
) ENGINE=InnoDB;

-- One durable result per authenticated life operation. response is an opaque,
-- bounded server-owned reply; no browser or NPC text is stored in this table.
CREATE TABLE IF NOT EXISTS `cz_life_receipt` (
  `account_id` int unsigned NOT NULL,
  `epoch` bigint unsigned NOT NULL,
  `operation_id` bigint unsigned NOT NULL,
  `char_id` int unsigned NOT NULL,
  `request_digest` binary(32) NOT NULL,
  `revision` bigint unsigned NOT NULL,
  `pack_revision` bigint unsigned NOT NULL,
  `wallet` int unsigned NOT NULL,
  `result` tinyint NOT NULL COMMENT 'signed protocol result; negative values are refusals',
  `response` varbinary(512) NOT NULL,
  `committed_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`account_id`,`epoch`,`operation_id`),
  KEY `cz_life_receipt_char` (`char_id`,`committed_at`),
  CHECK (`result` IN (-4,-3,-2,-1,1,2) AND OCTET_LENGTH(`response`) BETWEEN 1 AND 512)
) ENGINE=InnoDB;
