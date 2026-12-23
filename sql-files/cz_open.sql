-- Opens the cz features. Run once, right after the cz_* tables are created (start.sh does it).
-- Close one feature by setting its column back to 0; its data stays.
UPDATE cz_checkpoint_gate SET allow_sessions=1, allow_bank=1, allow_directory=1, allow_transfer=1, allow_market=1, allow_life=1 WHERE schema_rev=1;
UPDATE cz_loadout_gate SET allow_loadout=1 WHERE schema_rev=1;
UPDATE cz_home_policy SET allow_home=1, starter=1000000, bed=200000, bookshelf=200000, fireplace=300000,
  chest=300000, achievement=500000, boss=500000 WHERE schema_rev=1;
