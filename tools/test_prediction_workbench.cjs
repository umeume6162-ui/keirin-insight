const assert = require("node:assert/strict");
const { order, score, predictionComparison, keirinFinish } = require("../prediction-workbench.js");
const index = require("../verified-results-feed-v1.json");
const riders = require("../verified-rider-results-feed-v1.json");

assert.deepEqual(order("1、3 2", 18), [1, 3, 2]);
assert.throws(() => order("1,1,2", 9));
assert.throws(() => order("1,2,10", 9));
assert.throws(() => score("1,8,8,8\n2,9,9,9", "jra", 3));
assert.throws(() => score("1,8,8,8\n2,9,9,9\n2,7,7,7", "jra", 3));
assert.throws(() => score("1,8,8,8\n2,9,9,9\n3,11,7,7", "jra", 3));
assert.deepEqual(score("2,8,8,8\n3,7,6,5\n1,9,9,9", "jra", 3).map(r => r.number), [1, 2, 3]);
assert.deepEqual(predictionComparison([1, 2, 3], [2, 1, 4]), { winner: false, sameOrder: false, podium: 2 });
const race = { day: "2026-11-30", venue: "奈良競輪場", race: 7 };
const finish = keirinFinish(index, riders, race);
assert.deepEqual(finish, { order: [2, 4, 3], key: "2026-11-30|53|7" });
assert.equal(keirinFinish(index, riders, { ...race, venue: "大宮" }), null);
const indexRow = index.races.find(r => r.key === finish.key);
const columns = riders.columns;
const matching = riders.rows.find(row => row[columns.indexOf("date")] === race.day &&
  row[columns.indexOf("trackCode")] === indexRow.track_code &&
  row[columns.indexOf("race")] === race.race &&
  row[columns.indexOf("finishRaw")] === "1");
assert.ok(matching);
assert.equal(keirinFinish(index, { ...riders, rows: [...riders.rows, matching] }, race), null);
console.log("Prediction worksheet and official result comparison passed");
