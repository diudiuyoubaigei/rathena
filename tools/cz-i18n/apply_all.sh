#!/bin/sh
# Turns a build tree into the Chinese server: NPC scripts, messages, item, monster and NPC names,
# all in GBK (the Chinese client does no conversion). Run from the rAthena root, after `make`
# (make creates db/import, which this overwrites in part).
set -e
T=tools/cz-i18n
python3 $T/i18n.py apply $T/data/npc_tm.jsonl.gz .cz-i18n-out
rm -rf npc
mv .cz-i18n-out/npc npc
rm -rf .cz-i18n-out
python3 $T/msgs.py write .
python3 $T/dbnames.py write .
python3 $T/npcnames.py write .
python3 $T/instances.py write .
python3 $T/zeny.py .
