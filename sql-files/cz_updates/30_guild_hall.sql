-- Guild hall (npc/custom/cz/cz_guild_hall.txt). The char-server deletes a guild's rows when the guild breaks.
-- Money left to spend = SUM(gift) of cz_guild_member - spent of cz_guild.
CREATE TABLE IF NOT EXISTS `cz_guild` (
  `guild_id` INT UNSIGNED NOT NULL,
  `level` TINYINT UNSIGNED NOT NULL DEFAULT 0,
  `spent` BIGINT UNSIGNED NOT NULL DEFAULT 0,
  PRIMARY KEY (`guild_id`)
) ENGINE=InnoDB;

-- What each character gave to and did for each guild; it stays when the character leaves.
CREATE TABLE IF NOT EXISTS `cz_guild_member` (
  `guild_id` INT UNSIGNED NOT NULL,
  `char_id` INT UNSIGNED NOT NULL,
  `gift` BIGINT UNSIGNED NOT NULL DEFAULT 0,
  `bosses` INT UNSIGNED NOT NULL DEFAULT 0,
  PRIMARY KEY (`guild_id`,`char_id`)
) ENGINE=InnoDB;

-- The record wall. kind 1: MVP monster, ref = monster id. kind 2: instance, ref = id in instance_db.
CREATE TABLE IF NOT EXISTS `cz_guild_mark` (
  `guild_id` INT UNSIGNED NOT NULL,
  `kind` TINYINT UNSIGNED NOT NULL,
  `ref` INT UNSIGNED NOT NULL,
  `name` VARCHAR(100) NOT NULL DEFAULT '',
  `times` INT UNSIGNED NOT NULL DEFAULT 1,
  `char_id` INT UNSIGNED NOT NULL COMMENT 'who led the first time',
  `first_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`guild_id`,`kind`,`ref`)
) ENGINE=InnoDB;
