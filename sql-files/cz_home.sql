-- Offline DDL only. No changes to live gates, grants or map instances.
-- Keep the four owner tables when closing the entry point. No seed assets.
-- One operator-controlled price book. No row / disabled / zero price means no sale.
-- Price changes invalidate existing quotes. Turning the shop off by setting prices
-- to zero need not stop owners from accessing or arranging their existing homes.
CREATE TABLE IF NOT EXISTS cz_home_policy (
  schema_rev SMALLINT UNSIGNED NOT NULL PRIMARY KEY,
  allow_home TINYINT UNSIGNED NOT NULL DEFAULT 0,
  starter INT UNSIGNED NOT NULL DEFAULT 0,
  bed INT UNSIGNED NOT NULL DEFAULT 0,
  bookshelf INT UNSIGNED NOT NULL DEFAULT 0,
  fireplace INT UNSIGNED NOT NULL DEFAULT 0,
  chest INT UNSIGNED NOT NULL DEFAULT 0,
  achievement INT UNSIGNED NOT NULL DEFAULT 0,
  boss INT UNSIGNED NOT NULL DEFAULT 0,
  CHECK (allow_home IN (0, 1))
) ENGINE=InnoDB;
INSERT INTO cz_home_policy (schema_rev) VALUES (1) ON DUPLICATE KEY UPDATE schema_rev=schema_rev;

CREATE TABLE IF NOT EXISTS cz_home (
  account_id INT UNSIGNED NOT NULL,
  room_type INT UNSIGNED NOT NULL,
  layout_version BIGINT UNSIGNED NOT NULL DEFAULT 1,
  PRIMARY KEY (account_id),
  CHECK (account_id > 0 AND room_type > 0 AND layout_version > 0)
) ENGINE=InnoDB;

-- 0 revoked, 1 pending, 2 accepted. Retain revoked rows so a delayed acceptance
-- cannot match a later invitation. Expiry is exclusive, in DB Unix seconds.
-- A generation belongs to exactly one character pair. Keep the account pair as
-- the key across reissues. CREATE IF NOT EXISTS does not upgrade legacy ACLs;
-- never infer a legacy invitation's characters from current friendships.
CREATE TABLE IF NOT EXISTS cz_home_acl (
  account_id INT UNSIGNED NOT NULL,
  guest_id INT UNSIGNED NOT NULL,
  owner_char_id INT UNSIGNED NOT NULL,
  guest_char_id INT UNSIGNED NOT NULL,
  generation BIGINT UNSIGNED NOT NULL,
  state TINYINT UNSIGNED NOT NULL,
  expires_at BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (account_id, guest_id),
  CONSTRAINT cz_home_acl_owner FOREIGN KEY (account_id) REFERENCES cz_home (account_id),
  CHECK (guest_id > 0 AND guest_id <> account_id AND generation > 0),
  CHECK (owner_char_id > 0 AND guest_char_id > 0 AND owner_char_id <> guest_char_id),
  CHECK (state IN (0, 1, 2) AND expires_at > 0)
) ENGINE=InnoDB;

-- A catalogue copy is not an item. Placement and recall never transfer or delete it.
-- kind: 1 bed, 2 bookshelf, 3 fireplace, 4 storage, 5 achievement, 6 boss.
CREATE TABLE IF NOT EXISTS cz_home_catalog (
  piece_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  account_id INT UNSIGNED NOT NULL,
  design_id INT UNSIGNED NOT NULL,
  kind TINYINT UNSIGNED NOT NULL,
  PRIMARY KEY (piece_id),
  UNIQUE KEY cz_home_copy (account_id, piece_id),
  CONSTRAINT cz_home_catalog_owner FOREIGN KEY (account_id) REFERENCES cz_home (account_id),
  CHECK (design_id > 0 AND kind BETWEEN 1 AND 6)
) ENGINE=InnoDB;

-- One current snapshot. Only display records are referenced; no physical assets.
CREATE TABLE IF NOT EXISTS cz_home_layout (
  account_id INT UNSIGNED NOT NULL,
  slot_no TINYINT UNSIGNED NOT NULL,
  piece_id BIGINT UNSIGNED NOT NULL,
  x SMALLINT UNSIGNED NOT NULL,
  y SMALLINT UNSIGNED NOT NULL,
  direction TINYINT UNSIGNED NOT NULL,
  record_id BIGINT UNSIGNED NOT NULL DEFAULT 0,
  PRIMARY KEY (account_id, slot_no),
  UNIQUE KEY cz_home_placed_copy (account_id, piece_id),
  UNIQUE KEY cz_home_anchor (account_id, x, y),
  CONSTRAINT cz_home_layout_copy FOREIGN KEY (account_id, piece_id)
    REFERENCES cz_home_catalog (account_id, piece_id),
  CHECK (slot_no BETWEEN 1 AND 40 AND piece_id > 0),
  CHECK (x <= 32767 AND y <= 32767 AND direction < 8)
) ENGINE=InnoDB;
