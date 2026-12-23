-- CZ loadouts. Install separately from gameplay transactions. Existing actor,
-- inventory, skill and ledger tables written by the caller MUST also be transactional.
-- Keep legacy cz_reroll offline before enabling this service. The gate is for
-- NEW saves/copies/switches/draws, not paid choices, reads, or UID guards.
-- Offline installation only: verify all four tables and UID guard integration
-- before explicitly opening. Never install or reset this gate at startup.
CREATE TABLE cz_loadout_gate (
  schema_rev SMALLINT UNSIGNED NOT NULL PRIMARY KEY,
  allow_loadout TINYINT UNSIGNED NOT NULL DEFAULT 0,
  CHECK (schema_rev = 1 AND allow_loadout IN (0, 1))
) ENGINE=InnoDB;
INSERT INTO cz_loadout_gate (schema_rev) VALUES (1);

-- kind 1 = build, 2 = wardrobe. payload: versioned snapshots (char/cz_loadout.hpp).
CREATE TABLE IF NOT EXISTS cz_loadout_slot (
  char_id INT UNSIGNED NOT NULL,
  job_id SMALLINT UNSIGNED NOT NULL,
  kind TINYINT UNSIGNED NOT NULL,
  slot_no TINYINT UNSIGNED NOT NULL,
  revision BIGINT UNSIGNED NOT NULL,
  label VARBINARY(48) NOT NULL,
  payload BLOB NOT NULL,
  PRIMARY KEY (char_id, job_id, kind, slot_no),
  KEY cz_loadout_wardrobes (char_id, kind, job_id, slot_no),
  CHECK (char_id > 0 AND kind IN (1, 2) AND slot_no BETWEEN 1 AND 5 AND revision > 0),
  CHECK (OCTET_LENGTH(label) > 0 AND OCTET_LENGTH(payload) > 0)
) ENGINE=InnoDB;

-- A job change, reconnect or switch from build to wardrobe cannot bypass the timer.
CREATE TABLE IF NOT EXISTS cz_loadout_cooldown (
  char_id INT UNSIGNED NOT NULL,
  ready_ms BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (char_id),
  CHECK (char_id > 0 AND ready_ms > 0)
) ENGINE=InnoDB;

-- One reservation per physical UID across all owners. Retain generation on release
-- to reject delayed decisions even if keeping the old group left item_version intact.
CREATE TABLE IF NOT EXISTS cz_loadout_roll (
  uid BIGINT UNSIGNED NOT NULL,
  generation BIGINT UNSIGNED NOT NULL,
  char_id INT UNSIGNED NOT NULL,
  item_version BIGINT UNSIGNED NOT NULL,
  payload VARBINARY(256) NOT NULL,
  PRIMARY KEY (uid),
  KEY cz_loadout_pending_owner (char_id, uid),
  CHECK (uid > 0 AND generation > 0),
  CHECK ((char_id = 0 AND item_version = 0 AND OCTET_LENGTH(payload) = 0) OR
         (char_id > 0 AND item_version > 0 AND OCTET_LENGTH(payload) > 0))
) ENGINE=InnoDB;
