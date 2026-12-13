(function (root) {
  "use strict";

  function order(text, limit) {
    const values = text.trim().split(/[\s,、]+/).map(token => /^\d{1,2}$/.test(token) ? Number(token) : NaN);
    if (values.length !== 3 || new Set(values).size !== 3 || values.some(n => !Number.isInteger(n) || n < 1 || n > limit)) {
      throw Error("異なる番号を1着から3着の順に、3つ入力してください。");
    }
    return values;
  }

  function score(text, sport, fieldSize) {
    const limit = sport === "ki" ? 9 : 18;
    if (!Number.isInteger(fieldSize) || fieldSize < 3 || fieldSize > limit ||
        (sport === "ki" && ![7, 9].includes(fieldSize))) {
      throw Error("出走表に記載された出走予定数を入力してください。競輪は7車または9車です。");
    }
    const rows = text.trim().split(/\r?\n/).filter(line => line.trim()).map(line => {
      const [id, ...scores] = line.trim().split(/[\s,、]+/);
      if (!/^\d{1,2}$/.test(id) || Number(id) < 1 || Number(id) > limit ||
          scores.length !== 3 || scores.some(s => !/^(?:[0-9]|10)$/.test(s))) {
        throw Error("各行に車番または馬番と、0〜10の整数3つを入力してください。");
      }
      return { number: Number(id), total: scores.reduce((sum, value) => sum + Number(value), 0) };
    });
    if (rows.length !== fieldSize || new Set(rows.map(r => r.number)).size !== rows.length) {
      throw Error("予想対象の全車・全頭を重複なく入力してください。");
    }
    return rows.sort((a, b) => b.total - a.total || a.number - b.number);
  }

  function predictionComparison(picks, finish) {
    return {
      winner: picks[0] === finish[0],
      sameOrder: finish.every((number, i) => number === picks[i]),
      podium: finish.filter(number => picks.includes(number)).length
    };
  }

  function keirinFinish(index, riderFeed, { day, venue, race }) {
    const clean = name => String(name ?? "").replace(/\s/g, "").replace(/競輪場$/, "");
    const matches = index.races.filter(r => r.date === day && clean(r.track) === clean(venue) && Number(r.race) === race);
    if (matches.length !== 1) return null;
    const official = matches[0];
    const fields = ["date", "trackCode", "race", "number", "finishRaw"];
    const [di, ti, ri, ni, fi] = fields.map(field => riderFeed.columns.indexOf(field));
    if ([di, ti, ri, ni, fi].includes(-1)) return null;
    const rows = riderFeed.rows.filter(r => r[di] === day && String(r[ti]) === String(official.track_code) && Number(r[ri]) === race);
    const finish = [1, 2, 3].map(rank => rows.filter(row => String(row[fi]).trim() === String(rank)));
    if (finish.some(group => group.length !== 1)) return null;
    const order = finish.map(group => Number(group[0][ni]));
    if (new Set(order).size !== 3 || order.some(n => !Number.isInteger(n) || n < 1 || n > 9)) return null;
    return { order, key: official.key };
  }

  const api = { order, score, predictionComparison, keirinFinish };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.RaceInsightPrediction = api;
})(globalThis);
