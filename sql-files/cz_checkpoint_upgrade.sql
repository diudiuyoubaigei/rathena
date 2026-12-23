-- Offline one-time upgrade for an existing cz_checkpoint_gate created before allow_life.
-- Stop all writers, verify the table is InnoDB, then run this file manually.
-- The column and gate remain disabled; enabling life is a separate reviewed change.
ALTER TABLE cz_checkpoint_gate
  ADD COLUMN allow_life TINYINT UNSIGNED NOT NULL DEFAULT 0 AFTER allow_market;

UPDATE cz_checkpoint_gate
   SET allow_life = 0
 WHERE allow_life <> 0;
