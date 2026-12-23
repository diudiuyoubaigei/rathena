-- Character server only. Apply before enabling the market. The asset, lock and
-- idempotency tables used by the caller must also be InnoDB on the same server.
-- kind: 1 fixed lot, 2 buy request (unit price), 3 auction (lot opening price).
-- state: 0 open, 1 filled, 2 cancelled, 3 expired without a final sale.
-- Only open orders hold assets: remaining items for 1/3, held_zeny for 2/3.
-- Item columns are immutable, including after close: pending claims reference
-- this snapshot. A request only accepts exact, plain copies of its template.

CREATE TABLE IF NOT EXISTS `cz_market_orders` (
  `order_id` bigint unsigned NOT NULL auto_increment,
  `version` bigint unsigned NOT NULL default '1',
  `kind` tinyint unsigned NOT NULL,
  `state` tinyint unsigned NOT NULL default '0',
  `account_id` int unsigned NOT NULL,
  `char_id` int unsigned NOT NULL,
  `bid_account_id` int unsigned NOT NULL default '0',
  `bid_char_id` int unsigned NOT NULL default '0',
  `created_at` bigint unsigned NOT NULL,
  `expires_at` bigint unsigned NOT NULL,
  `price` int unsigned NOT NULL,
  `bid_step` int unsigned NOT NULL default '0',
  `held_zeny` int unsigned NOT NULL default '0',
  `gross_zeny` int unsigned NOT NULL default '0',
  `fee_zeny` int unsigned NOT NULL default '0',
  `quantity` smallint unsigned NOT NULL,
  `remaining` smallint unsigned NOT NULL,
  `splittable` tinyint unsigned NOT NULL,
  `nameid` int unsigned NOT NULL,
  `identify` tinyint unsigned NOT NULL,
  `refine` tinyint unsigned NOT NULL,
  `attribute` tinyint unsigned NOT NULL,
  `favorite` tinyint unsigned NOT NULL,
  `enchantgrade` tinyint unsigned NOT NULL,
  `unique_id` bigint unsigned NOT NULL,
  `card0` int unsigned NOT NULL,
  `card1` int unsigned NOT NULL,
  `card2` int unsigned NOT NULL,
  `card3` int unsigned NOT NULL,
  `option_id0` smallint NOT NULL,
  `option_val0` smallint NOT NULL,
  `option_parm0` tinyint NOT NULL,
  `option_id1` smallint NOT NULL,
  `option_val1` smallint NOT NULL,
  `option_parm1` tinyint NOT NULL,
  `option_id2` smallint NOT NULL,
  `option_val2` smallint NOT NULL,
  `option_parm2` tinyint NOT NULL,
  `option_id3` smallint NOT NULL,
  `option_val3` smallint NOT NULL,
  `option_parm3` tinyint NOT NULL,
  `option_id4` smallint NOT NULL,
  `option_val4` smallint NOT NULL,
  `option_parm4` tinyint NOT NULL,
  PRIMARY KEY (`order_id`),
  KEY `account_open` (`account_id`,`state`,`order_id`),
  KEY `owner_open` (`char_id`,`state`),
  KEY `bidder_open` (`bid_char_id`,`state`),
  KEY `due` (`state`,`expires_at`,`order_id`),
  KEY `browse` (`state`,`order_id`),
  KEY `item_open` (`nameid`,`state`,`order_id`),
  CHECK (`kind` IN (1,2,3) AND `state` IN (0,1,2,3)),
  CHECK (`quantity` BETWEEN 1 AND 30000 AND `remaining` <= `quantity`),
  CHECK (`price` BETWEEN 1 AND 2147483647 AND `held_zeny` <= 2147483647),
  CHECK (`gross_zeny` <= 2147483647 AND `fee_zeny` <= `gross_zeny`),
  CHECK (`state` = 0 OR (`remaining` = 0 AND `held_zeny` = 0)),
  CHECK (`account_id` <> `bid_account_id` AND `char_id` <> `bid_char_id`)
) ENGINE=InnoDB;

-- Claims. reason: 1 purchase, 2 proceeds, 3 zeny refund, 4 item return.
-- balance is an item count for 1/4 and Zeny for 2/3. Keep spent rows at zero
-- to preserve the delivery key and prevent claim ID reuse after a restart.
-- source_version is the locked order version before the event, not claim.version.
CREATE TABLE IF NOT EXISTS `cz_market_claims` (
  `claim_id` bigint unsigned NOT NULL auto_increment,
  `version` bigint unsigned NOT NULL default '1',
  `order_id` bigint unsigned NOT NULL,
  `source_version` bigint unsigned NOT NULL,
  `account_id` int unsigned NOT NULL,
  `char_id` int unsigned NOT NULL,
  `reason` tinyint unsigned NOT NULL,
  `balance` int unsigned NOT NULL,
  `created_at` bigint unsigned NOT NULL,
  PRIMARY KEY (`claim_id`),
  UNIQUE KEY `delivery` (`order_id`,`source_version`,`reason`),
  KEY `recipient` (`char_id`,`account_id`,`claim_id`),
  CONSTRAINT `cz_market_claim_order` FOREIGN KEY (`order_id`) REFERENCES `cz_market_orders` (`order_id`),
  CHECK (`reason` IN (1,2,3,4) AND `balance` <= 2147483647),
  CHECK (`reason` IN (2,3) OR `balance` <= 30000)
) ENGINE=InnoDB;
