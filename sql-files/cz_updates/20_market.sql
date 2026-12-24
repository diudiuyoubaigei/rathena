-- Market shelf of the traded item: 1 gear, 2 card, 3 consumable, 4 material (the only kind there was before).
ALTER TABLE `cz_market_orders` ADD COLUMN IF NOT EXISTS `category` tinyint unsigned NOT NULL default '4' AFTER `kind`;
-- What a delivery was worth at first; `balance` runs down to 0 as it is collected.
ALTER TABLE `cz_market_claims` ADD COLUMN IF NOT EXISTS `amount` int unsigned NOT NULL default '0' AFTER `reason`;
UPDATE `cz_market_claims` SET `amount`=`balance` WHERE `amount`=0 AND `balance`>0;
