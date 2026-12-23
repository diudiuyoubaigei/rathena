// Renewal: public training coefficients. Rebuild map-server after changing this table.
inline constexpr char version[] = "M2.3";
// {B, {solo B, solo J}, {shared B, shared J}}, percent on top of the server rates (base/job 15x).
// Up to B99 the 15x rates are nearly enough. From third job on the curve grows about 40x faster than
// the monsters' EXP, so the bands climb with it: roughly 1h to 145, 1.5h to 175, 2h to 200 of fighting
// (about 20 kills a minute), 6-9h from a new character to fourth job including travel and shopping.
// Fourth jobs have no row: they keep the slow 200-275 curve.
constexpr Band rate(level until, std::uint16_t base, std::uint16_t job) {
	return {until, {base, job}, {base, job}};
}
inline constexpr Rule rules[] = {
	{Stage::regular_novice, 99, 10, {rate(45, 100, 100), rate(100, 100, 100)}},
	{Stage::regular_first, 99, 50, {rate(100, 100, 200)}},
	{Stage::regular_second, 99, 50, {rate(100, 150, 150)}},
	{Stage::high_novice, 99, 10, {rate(100, 150, 100)}},
	{Stage::high_first, 99, 50, {rate(100, 150, 200)}},
	{Stage::high_second, 99, 70, {rate(100, 200, 350)}},
	{Stage::high_third, 200, 70, {rate(145, 500, 500), rate(175, 1300, 1300), rate(200, 2800, 2000), rate(201, 100, 2800)}},
	{Stage::taekwon, 99, 50, {rate(100, 100, 200)}},
	{Stage::star_gladiator, 99, 50, {rate(100, 150, 250)}},
	{Stage::soul_linker, 99, 50, {rate(100, 150, 150)}},
	{Stage::star_emperor, 200, 70, {rate(145, 500, 500), rate(175, 1300, 1300), rate(200, 2800, 2000), rate(201, 100, 2800)}},
	{Stage::soul_reaper, 200, 70, {rate(145, 500, 500), rate(175, 1300, 1300), rate(200, 2800, 2000), rate(201, 100, 2800)}},
	{Stage::gunslinger, 99, 70, {rate(100, 150, 150)}},
	{Stage::rebellion, 200, 70, {rate(145, 500, 500), rate(175, 1300, 1300), rate(200, 2800, 2000), rate(201, 100, 2800)}},
	{Stage::ninja, 99, 70, {rate(100, 150, 150)}},
	{Stage::kagerou, 200, 70, {rate(145, 500, 500), rate(175, 1300, 1300), rate(200, 2800, 2000), rate(201, 100, 2800)}},
	{Stage::oboro, 200, 70, {rate(145, 500, 500), rate(175, 1300, 1300), rate(200, 2800, 2000), rate(201, 100, 2800)}},
	{Stage::super_novice, 99, 99, {rate(100, 150, 700)}},
	{Stage::super_novice_e, 200, 70, {rate(145, 500, 500), rate(175, 1300, 1300), rate(200, 2800, 2000), rate(201, 100, 2800)}},
	{Stage::summoner, 200, 60, {rate(99, 200, 200), rate(145, 500, 500), rate(175, 1300, 1300), rate(200, 2800, 2000), rate(201, 100, 2800)}},
};
