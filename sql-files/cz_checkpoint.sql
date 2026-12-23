-- Standalone offline migration, after cz_storage verification. Never auto-run at startup.
-- All writers stay stopped during DDL. No account, character or item rows are copied.
CREATE TABLE cz_checkpoint_gate (
  schema_rev SMALLINT UNSIGNED NOT NULL PRIMARY KEY,
  allow_sessions TINYINT UNSIGNED NOT NULL DEFAULT 0,
  allow_bank TINYINT UNSIGNED NOT NULL DEFAULT 0,
  allow_directory TINYINT UNSIGNED NOT NULL DEFAULT 0,
  allow_transfer TINYINT UNSIGNED NOT NULL DEFAULT 0,
  allow_market TINYINT UNSIGNED NOT NULL DEFAULT 0,
  allow_life TINYINT UNSIGNED NOT NULL DEFAULT 0
) ENGINE=InnoDB;
INSERT INTO cz_checkpoint_gate (schema_rev) VALUES (1);

-- A session fence and a serialisation point shared by ALL characters of the account.
-- The epoch is never reset, including after closing a session or changing characters.
CREATE TABLE cz_checkpoint_account (
  account_id INT UNSIGNED NOT NULL PRIMARY KEY,
  epoch BIGINT UNSIGNED NOT NULL DEFAULT 0,
  active_char INT UNSIGNED NOT NULL DEFAULT 0,
  map_ip INT UNSIGNED NOT NULL DEFAULT 0,
  map_port SMALLINT UNSIGNED NOT NULL DEFAULT 0,
  revision BIGINT UNSIGNED NOT NULL DEFAULT 0,
  last_operation BIGINT UNSIGNED NOT NULL DEFAULT 0,
  held TINYINT UNSIGNED NOT NULL DEFAULT 0,
  KEY by_map (map_ip, map_port, account_id, active_char)
) ENGINE=InnoDB;

-- One revision per physical container. Owner is a char for pack/cart, account for storage.
CREATE TABLE cz_checkpoint_container (
  account_id INT UNSIGNED NOT NULL,
  owner_id INT UNSIGNED NOT NULL,
  kind TINYINT UNSIGNED NOT NULL,
  storage_id TINYINT UNSIGNED NOT NULL,
  revision BIGINT UNSIGNED NOT NULL DEFAULT 0,
  PRIMARY KEY (account_id, owner_id, kind, storage_id)
) ENGINE=InnoDB;

-- Inserted with the mutations, never in advance. No item data, variable text or names here.
-- Retain the primary key and digest even if result details are archived.
CREATE TABLE cz_checkpoint_receipt (
  account_id INT UNSIGNED NOT NULL,
  epoch BIGINT UNSIGNED NOT NULL,
  operation_id BIGINT UNSIGNED NOT NULL,
  char_id INT UNSIGNED NOT NULL,
  request_digest BINARY(32) NOT NULL,
  revision BIGINT UNSIGNED NOT NULL,
  flags TINYINT UNSIGNED NOT NULL,
  wallet INT UNSIGNED NOT NULL,
  bank_balance INT UNSIGNED NOT NULL,
  bank_delta INT NOT NULL DEFAULT 0,
  touched SMALLINT UNSIGNED NOT NULL DEFAULT 0,
  committed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (account_id, epoch, operation_id),
  KEY by_character (char_id, committed_at)
) ENGINE=InnoDB;
