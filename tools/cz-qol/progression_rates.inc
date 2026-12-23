// Renewal: public training coefficients. Rebuild map-server after changing this table.
inline constexpr char version[] = "M2.2";
// Each unity(B) can independently be calibrated as {B, {solo B, solo J}, {shared B, shared J}}.
// B45 is an option, not a Novice cap. Only rebirth restarts Base. No inferred J gates at B145/175.
inline constexpr Rule rules[] = {
	{Stage::regular_novice, 99, 10, {unity(45), unity(100)}},
	{Stage::regular_first, 99, 50, {unity(100)}},
	{Stage::regular_second, 99, 50, {unity(100)}},
	{Stage::high_novice, 99, 10, {unity(100)}},
	{Stage::high_first, 99, 50, {unity(100)}},
	{Stage::high_second, 99, 70, {unity(100)}},
	{Stage::high_third, 200, 70, {unity(145), unity(175), unity(200), unity(201)}},
	{Stage::taekwon, 99, 50, {unity(100)}},
	{Stage::star_gladiator, 99, 50, {unity(100)}},
	{Stage::soul_linker, 99, 50, {unity(100)}},
	{Stage::star_emperor, 200, 70, {unity(145), unity(175), unity(200), unity(201)}},
	{Stage::soul_reaper, 200, 70, {unity(145), unity(175), unity(200), unity(201)}},
	{Stage::gunslinger, 99, 70, {unity(100)}},
	{Stage::rebellion, 200, 70, {unity(145), unity(175), unity(200), unity(201)}},
	{Stage::ninja, 99, 70, {unity(100)}},
	{Stage::kagerou, 200, 70, {unity(145), unity(175), unity(200), unity(201)}},
	{Stage::oboro, 200, 70, {unity(145), unity(175), unity(200), unity(201)}},
	{Stage::super_novice, 99, 99, {unity(100)}},
	{Stage::super_novice_e, 200, 70, {unity(145), unity(175), unity(200), unity(201)}},
	{Stage::summoner, 200, 60, {unity(99), unity(145), unity(175), unity(200), unity(201)}},
};
