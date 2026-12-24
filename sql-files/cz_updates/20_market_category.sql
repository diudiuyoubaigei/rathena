-- Market shelf of the traded item: 1 gear, 2 card, 3 consumable, 4 material (the only kind there was before).
ALTER TABLE `cz_market_orders` ADD COLUMN IF NOT EXISTS `category` tinyint unsigned NOT NULL default '4' AFTER `kind`;
