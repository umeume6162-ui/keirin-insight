(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const workbench = window.RaceInsightPrediction;
  const key = "race-insight-prediction-log-v1";
  let rows = [];
  let available = true;
  let proposed = null;
  let bundle;
  const labels = {
    ki: "競輪は「競走力、展開・ライン、場・条件への適性」の順に採点します。",
    jra: "競馬は「近走・能力、コース・血統適性、展開・当日の状態」の順に採点します。"
  };
  const jpTime = timestamp => new Date(timestamp).toLocaleString("ja-JP", {timeZone: "Asia/Tokyo"}) + " JST";
  const node = (tag, text = "") => {
    const el = document.createElement(tag);
    el.textContent = text;
    return el;
  };
  const button = (label, action) => {
    const el = node("button", label);
    el.type = "button";
    el.addEventListener("click", action);
    return el;
  };

  try {
    const saved = JSON.parse(localStorage.getItem(key) || "[]");
    if (!Array.isArray(saved) || !saved.every(r => r && typeof r.id === "string" &&
      ["ki", "jra"].includes(r.sport) && ["day", "venue", "analysis", "savedAt"].every(k => typeof r[k] === "string") &&
      Number.isInteger(r.race))) throw Error("Invalid records");
    rows = saved;
  } catch {
    available = false;
    $("status").textContent = "保存領域を読み込めません。上書きを防ぐため保存を停止しました。";
  }

  const q = new URLSearchParams(location.search);
  $("sport").value = q.get("sport") === "jra" ? "jra" : "ki";
  $("day").value = /^\d{4}-\d{2}-\d{2}$/.test(q.get("day") || "") ? q.get("day") :
    new Date().toLocaleDateString("sv-SE", {timeZone: "Asia/Tokyo"});
  $("venue").value = (q.get("venue") || "").slice(0, 40);
  $("race").value = q.get("race") || "";
  // Only a complete explicitly selected race scopes the existing personal records.
  const requestedDay = q.get("day") || "";
  const requestedVenue = (q.get("venue") || "").trim();
  const requestedRace = q.get("race") || "";
  const scoped = ["ki","jra"].includes(q.get("sport")) &&
    /^\d{4}-\d{2}-\d{2}$/.test(requestedDay) &&
    Number.isFinite(Date.parse(requestedDay)) &&
    new Date(requestedDay).toISOString().slice(0,10) === requestedDay &&
    requestedVenue.length > 0 && requestedVenue.length <= 40 &&
    /^(?:[1-9]|1[0-2])$/.test(requestedRace);
  if (scoped) {
    $("filter").value = q.get("sport");
    $("filter-day").value = requestedDay;
    $("filter-venue").value = requestedVenue;
    $("filter-race").value = requestedRace;
  }

  function resetScoring() {
    proposed = null;
    $("score-guide").textContent = labels[$("sport").value];
    $("score-status").textContent = "";
    $("score-result").replaceChildren();
    $("use-picks").hidden = true;
  }

  $("calculate").addEventListener("click", () => {
    resetScoring();
    try {
      const list = workbench.score($("score-input").value, $("sport").value, Number($("field-size").value));
      let rank = 1;
      $("score-result").append(...list.map((entry, i) => {
        if (i && entry.total !== list[i - 1].total) rank = i + 1;
        return node("li", `${rank}位　${entry.number}番　${entry.total}点 / 30点`);
      }));
      if (list.slice(0, 3).some((entry, i) => entry.total === list[i + 1]?.total)) {
        $("score-status").textContent = "上位に同点があります。根拠を確認し、予想順位を手動で入力してください。";
        return;
      }
      proposed = list.slice(0, 3).map(entry => entry.number);
      $("use-picks").hidden = false;
    } catch (err) {
      $("score-status").textContent = err.message;
    }
  });

  $("use-picks").addEventListener("click", () => {
    if (proposed) {
      $("picks").value = proposed.join(", ");
      $("picks").focus();
    }
  });
  $("score-input").addEventListener("input", resetScoring);
  $("field-size").addEventListener("input", resetScoring);
  $("sport").addEventListener("change", () => {
    resetScoring();
    $("picks").value = "";
    $("score-input").value = "";
    $("field-size").value = "";
    // A sport change must not carry the previous sport's venue or race.
    $("venue").value = "";
    $("race").value = "";
    $("filter").value = $("sport").value;
    $("filter-day").value = "";
    $("filter-venue").value = "";
    $("filter-race").value = "";
    const url = new URL(location.href);
    url.searchParams.set("sport", $("sport").value);
    for (const field of ["day","venue","race"]) url.searchParams.delete(field);
    history.replaceState(history.state, "", url);
    render();
  });
  resetScoring();

  function persist(next) {
    if (!available) return false;
    try {
      localStorage.setItem(key, JSON.stringify(next));
      rows = next;
      return true;
    } catch {
      $("status").textContent = "保存に失敗しました。容量やブラウザ設定を確認してください。";
      return false;
    }
  }

  function message(picks, finish) {
    const result = workbench.predictionComparison(picks, finish);
    return `確定順 ${finish.join(" → ")} ／ 1着：${result.winner ? "一致" : "不一致"} ／ 上位3車・3頭：${result.podium}/3 ／ 着順まで：${result.sameOrder ? "一致" : "不一致"}`;
  }

  function addVerification(review, r, picks) {
    const status = node("p");
    status.setAttribute("role", "status");
    if (r.sport === "ki") {
      const compare = button("公開済みの公式着順と照合", async () => {
        compare.disabled = true;
        status.textContent = "公開データを確認しています…";
        try {
          bundle ||= window.KIVerified.bundle().catch(error => { bundle = undefined; throw error; });
          const [index, riders] = await bundle;
          const result = workbench.keirinFinish(index, riders, r);
          if (!result) {
            status.textContent = "この開催・レースの上位3着を公開データで確定できません。開催場名、同着、欠損を確認してください。";
            return;
          }
          status.textContent = message(picks, result.order);
          const link = node("a", "公式確認済みのレース詳細");
          link.href = "./race-result-detail.html?" + new URLSearchParams({key: result.key});
          status.append(" ", link);
        } catch {
          status.textContent = "公開データを確認できませんでした。";
        } finally {
          compare.disabled = false;
        }
      });
      review.append(compare, status);
      return;
    }

    const instructions = node("p", "JRA公式の結果を確認し、上位3頭を入力すると一致数を計算できます。同着の場合は事後メモに記録してください。");
    const official = node("a", "JRA公式のレース結果を探す");
    official.href = "https://www.jra.go.jp/keiba/";
    const finish = node("input");
    finish.className = "form-input";
    finish.setAttribute("aria-label", "確定結果の1着・2着・3着（自己入力）");
    finish.placeholder = "例：1, 2, 3";
    finish.maxLength = 30;
    if (Array.isArray(r.review?.finish)) finish.value = r.review.finish.join(", ");
    const compare = button("入力した着順と照合・保存", () => {
      try {
        const result = workbench.order(finish.value, 18);
        if (persist(rows.map(x => x.id === r.id
          ? {...x, review: {...x.review, finish: result, finishSavedAt: new Date().toISOString()}}
          : x))) status.textContent = "自己入力の着順で照合しました。 " + message(picks, result);
      } catch (err) {
        status.textContent = err.message;
      }
    });
    if (finish.value) {
      try { status.textContent = "自己入力の着順。 " + message(picks, workbench.order(finish.value, 18)); }
      catch { status.textContent = "保存済みの着順を確認できません。"; }
    }
    review.append(instructions, official, finish, compare, status);
  }

  function render() {
    $("records").replaceChildren();
    const shown = rows.filter(r => (!$("filter").value || r.sport === $("filter").value) &&
      (!$("filter-day").value || r.day === $("filter-day").value) &&
      (!$("filter-venue").value.trim() || r.venue.trim() === $("filter-venue").value.trim()) &&
      (!$("filter-race").value || r.race === Number($("filter-race").value)));
    $("filter-count").textContent = `${shown.length}件 / 全${rows.length}件（このブラウザ）`;
    if (!shown.length) {
      $("records").textContent = "保存された分析はありません。";
      return;
    }
    for (const r of shown) {
      const article = node("article");
      article.className = "surface";
      const heading = node("h3", (r.sport === "ki" ? "競輪" : "競馬") + ` ${r.day} ${r.venue} ${r.race}R`);
      const review = node("details");
      review.append(node("summary", "確定結果・振り返り"));
      let picks;
      if (Array.isArray(r.picks)) {
        try { picks = workbench.order(r.picks.join(","), r.sport === "ki" ? 9 : 18); } catch { /* legacy or corrupt optional field */ }
      }
      if (picks) addVerification(review, r, picks);
      else review.append(node("p", "この記録の予想順位は未入力です。事後メモを保存できます。"));
      const input = node("textarea");
      input.maxLength = 30000;
      input.setAttribute("aria-label", "確定結果・一致点・読み違い・改善仮説");
      input.placeholder = "確定結果・一致点・読み違い・改善仮説";
      input.value = typeof r.review?.text === "string" ? r.review.text : "";
      const stamp = node("p", r.review?.savedAt ? "事後メモ保存：" + jpTime(r.review.savedAt) : "事後メモなし");
      const save = button("事後メモを保存", () => {
        const text = input.value.trim();
        if (!text) return;
        const savedAt = new Date().toISOString();
        if (persist(rows.map(x => x.id === r.id ? {...x, review: {...x.review, text, savedAt}} : x))) {
          stamp.textContent = "事後メモ保存：" + jpTime(savedAt);
        }
      });
      review.append(input, save, stamp);
      article.append(heading, node("p", "保存：" + jpTime(r.savedAt) + "（発走前の証明なし）"),
        node("p", "予想時点（自己申告）：" + (r.observed ? r.observed.replace("T", " ") + " JST" : "未記録")));
      if (picks) article.append(node("p", "予想順位 " + picks.join(" → ")));
      article.append(node("pre", r.analysis), review, button("削除", () => {
        if (confirm("この記録を削除しますか？") && persist(rows.filter(x => x.id !== r.id))) render();
      }));
      $("records").append(article);
    }
  }

  $("form").addEventListener("submit", event => {
    event.preventDefault();
    const venue = $("venue").value.trim();
    const analysis = $("analysis").value.trim();
    const sport = $("sport").value;
    if (!venue || !analysis) return;
    let picks = null;
    try {
      if ($("picks").value.trim()) picks = workbench.order($("picks").value, sport === "ki" ? 9 : 18);
    } catch (err) {
      $("status").textContent = err.message;
      $("picks").focus();
      return;
    }
    const r = {id: crypto.randomUUID(), sport, day: $("day").value, venue, race: Number($("race").value),
      analysis, picks, observed: $("observed").value || null, savedAt: new Date().toISOString()};
    if (persist([r, ...rows])) {
      $("status").textContent = "このブラウザに保存しました。";
      $("analysis").value = "";
      $("picks").value = "";
      $("score-input").value = "";
      resetScoring();
      render();
    }
  });
  $("filter").addEventListener("change", render);
  $("filter-day").addEventListener("change", render);
  $("filter-venue").addEventListener("input", render);
  $("filter-race").addEventListener("input", render);
  $("clear-filter").addEventListener("click", () => {
    $("filter-venue").value = "";
    $("filter-race").value = "";
    $("filter").value = "";
    $("filter-day").value = "";
    render();
  });
  render();
})();
