-- Offline only, after cz_storage and cz_checkpoint.sql. Keep writers stopped.
-- Warehouse 0 stays in storage; 1..15 stay in cz_storage_01..cz_storage_15.
-- No inventory backfill or gate change here. Both tables are disposable together.
CREATE TABLE cz_directory (
  account_id INT UNSIGNED NOT NULL,
  storage_id TINYINT UNSIGNED NOT NULL,
  version BIGINT UNSIGNED NOT NULL,
  row_id INT UNSIGNED NOT NULL,
  nameid INT UNSIGNED NOT NULL,
  amount SMALLINT UNSIGNED NOT NULL,
  bound TINYINT UNSIGNED NOT NULL,
  instance_digest BINARY(32) NOT NULL,
  PRIMARY KEY (account_id, storage_id, row_id),
  KEY by_item (account_id, nameid, storage_id, row_id),
  KEY by_bound (account_id, bound, storage_id, row_id),
  CHECK (account_id > 0 AND storage_id < 16 AND row_id BETWEEN 1 AND 2147483647),
  CHECK (nameid > 0 AND amount BETWEEN 1 AND 30000 AND bound < 5)
) ENGINE=InnoDB;

-- Publish last, including for a verified empty warehouse. No marker means unknown.
CREATE TABLE cz_directory_state (
  account_id INT UNSIGNED NOT NULL,
  storage_id TINYINT UNSIGNED NOT NULL,
  version BIGINT UNSIGNED NOT NULL,
  row_count SMALLINT UNSIGNED NOT NULL,
  PRIMARY KEY (account_id, storage_id),
  CHECK (account_id > 0 AND storage_id < 16 AND row_count <= 600)
) ENGINE=InnoDB;
