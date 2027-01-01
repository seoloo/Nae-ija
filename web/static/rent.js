// 이자는 서버가 Decimal로 계산한다. 여기서는 월세를 움직일 때 두 이자와 크기만 비교한다.
const data = JSON.parse(document.querySelector("#visual-data").textContent);
const $ = selector => document.querySelector(selector);
const NAMES = {jeonse: "전세", wolse: "월세", same: "차이 없음"};
const coins = data.coins;
const story = $("#story"), term = $("#term"), ruler = $("#ruler"), range = $("#rent-range"), feedback = $("#feedback"), shareButton = $("#share");
const won = n => n.toLocaleString("ko-KR") + "원";
const rateText = n => Number(n).toLocaleString("ko-KR", {minimumFractionDigits: 2, maximumFractionDigits: 6}) + "%";
const kwon = n => n < 10000 || n % 10000 ? won(n) : koreanUnits(n / 10000);
function koreanUnits(man) {
  const eok = Math.floor(man / 10000), rest = man % 10000;
  return [eok && eok.toLocaleString("ko-KR") + "억", rest && rest.toLocaleString("ko-KR") + "만"].filter(Boolean).join(" ") + " 원";
}
const pick = interest => interest === data.rent ? "same" : interest < data.rent ? "jeonse" : "wolse";
// 매달 이자가 월세와 같아지는 금리. 서버의 반올림(소수 둘째 자리)과 같다.
const evenRate = () => (Math.round(data.rent * 120000 / data.loan) / 100).toFixed(2);
const still = matchMedia("(prefers-reduced-motion: reduce)");

// 도장의 자리는 먼저 갱신하고, 현재 보이는 위치에서 새 종이로 들어 올린다.
// 슬라이더를 빠르게 왕복해도 이전 애니메이션을 기다리지 않는다.
function placeSeal(row, next) {
  if (row.dataset.pick === next) return;
  const seal = row.querySelector(".seal");
  const previous = row.dataset.pick;
  const before = seal.getBoundingClientRect();
  seal.getAnimations().forEach(animation => animation.cancel());
  row.dataset.pick = next;
  if (next === "same" || still.matches || !seal.animate) return;
  const after = seal.getBoundingClientRect();
  const dx = previous === "same" ? 0 : (before.left + before.right - after.left - after.right) / 2;
  const dy = previous === "same" ? -18 : (before.top + before.bottom - after.top - after.bottom) / 2;
  const direction = Math.sign(dx) || 1;
  const lift = Math.max(18, Math.min(30, after.height * .48));
  seal.animate([
    {transform: `translate(${dx}px,${dy}px) rotate(-8deg) scale(1)`, opacity: previous === "same" ? .25 : 1, boxShadow: "0 0 0 #2f281f00", offset: 0},
    {transform: `translate(${dx * .78}px,${dy * .7 - lift}px) rotate(${-8 + direction * 13}deg) scale(1.13)`, opacity: 1, boxShadow: "1px 12px 10px #2f281f30", offset: .27},
    {transform: `translate(${dx * .06}px,${-lift}px) rotate(-14deg) scale(1.10)`, boxShadow: "2px 10px 10px #2f281f28", offset: .61},
    {transform: "translate(0,1px) rotate(-7deg) scale(.94)", boxShadow: "0 1px 0 #2f281f18", offset: .84},
    {transform: "translate(0,0) rotate(-8deg) scale(1)", boxShadow: "0 0 0 #2f281f00", offset: 1}
  ], {duration: 420, easing: "cubic-bezier(.2,.65,.25,1)"});
}
still.addEventListener("change", () => {
  if (still.matches) document.querySelectorAll(".seal").forEach(seal => seal.getAnimations().forEach(animation => animation.cancel()));
});

function draw() {
  const ai = pick(data.ai), fss = data.fss === null ? null : pick(data.fss);
  if (fss !== null) placeSeal($('[data-row="fss"]'), fss);
  if (coins.length) resetGame();
  else {
    const split = fss !== null && ai !== fss && ai !== "same" && fss !== "same";
    if (fss !== null) {
      story.dataset.state = split ? "flipped" : "agreed";
      $("#answer-title").textContent = split ? "답이 뒤집힙니다" : ai === fss ? "두 금리의 답이 같습니다" : "한쪽은 전세와 월세가 같습니다";
      $('[data-pick-of="fss"]').textContent = NAMES[fss];
    }
    $('[data-pick-of="ai"]').textContent = NAMES[ai];
    placeSeal($('[data-row="ai"]'), ai);
  }
  document.querySelectorAll("[data-rent]").forEach(node => { node.textContent = won(data.rent); });
  document.querySelectorAll("[data-rent-kwon]").forEach(node => { node.textContent = kwon(data.rent); });
  if (!editing) rentField.value = data.rent.toLocaleString("ko-KR");
  $("#rent-now").textContent = "월세 " + kwon(data.rent);
  $("#even-rate").textContent = rateText(evenRate());
  $("#my-rate").placeholder = evenRate();
  drawMine();
  drawAsked();
  drawFacts();
  const position = (data.rent - range.min) / (range.max - range.min) * 100;
  ruler.style.setProperty("--rent", Math.max(0, Math.min(100, position)) + "%");
  range.setAttribute("aria-valuetext", "월세 " + kwon(data.rent));
}

// 월세를 고치면 다시 비교한다. 잘못 적었으면 이전 결과를 그대로 둔다.
let mine = null, editing = false;
const rentField = $("#rent"), rentHelp = $("#rent-help"), HELP = rentHelp.textContent;
const day = iso => `${Number(iso.slice(5, 7))}월 ${Number(iso.slice(8))}일`;
function typedRent() {
  const value = rentField.value.replace(/[,\s원]/g, "");
  return /^\d{1,9}$/.test(value) && Number(value) >= 1 && Number(value) <= data.rentMax ? Number(value) : null;
}
function finishEditing() {
  if (!editing) return true;
  const value = typedRent();
  rentField.setAttribute("aria-invalid", String(value === null));
  rentHelp.textContent = value === null ? data.rentError : HELP;
  rentHelp.classList.toggle("is-error", value === null);
  if (value === null) return false;
  editing = false;
  if (value === data.rent) { rentField.value = value.toLocaleString("ko-KR"); return true; }
  data.rent = value;
  draw();
  resetYears();
  rentSettled();
  return true;
}
function rentSettled() {
  const path = data.base + data.rent;
  shareButton.dataset.path = path;
  try { localStorage.setItem(LAST, path); } catch { /* 저장 공간을 쓸 수 없다 */ }
  document.dispatchEvent(new CustomEvent("rentchange", {detail: data.rent}));
}
rentField.addEventListener("input", () => { editing = true; });
rentField.addEventListener("blur", finishEditing);
rentField.addEventListener("keydown", event => {
  if (event.key !== "Enter" || event.isComposing) return;
  event.preventDefault();
  if (coins.length) throwOne(false); else finishEditing();
});

// 동전은 전세와 월세 중 하나를 무작위로 고른다. 한 번 던질 때마다 GenRank에 있는 AI 답변을 최근 것부터 하나씩 공개하고,
// 공시 평균금리로 계산한 결과와 같은지 따로 센다. 결과는 던진 뒤에만 보인다.
let rounds = [], turn = 0, flying = false, queue = 0;
const coin = $("#coin"), coinRow = $("#coin-row"), saidRow = $("#said-row"), toss = $("#toss"), tossOne = $("#toss-one"), verdict = $("#verdict");
const official = () => pick(data.fss);
const wait = ms => new Promise(done => setTimeout(done, still.matches ? 0 : ms));

function resetGame() {
  turn++;
  rounds = []; flying = false; queue = 0;
  [coin, coin.querySelector(".coin-body"), $(".coin-shadow")].forEach(node => node.getAnimations().forEach(animation => animation.cancel()));
  story.dataset.step = "ready";
  coinRow.dataset.pick = saidRow.dataset.pick = "none";
  const even = official() === "same";
  tossOne.disabled = even;
  verdict.textContent = even ? "공시 계산으로는 전세와 월세의 매달 비용이 같아 이 월세 금액은 비교하지 않습니다."
    : "동전을 던지면 AI 답변이 공개됩니다.";
  verdict.dataset.hit = "";
  drawScore();
}
function hits() {
  return {
    coin: rounds.filter(side => side === official()).length,
    ai: coins.slice(0, rounds.length).filter(item => pick(item.interest) === official()).length,
  };
}
function drawScore() {
  const hit = hits(), all = rounds.length === coins.length;
  $("#score-coin").textContent = hit.coin;
  $("#score-ai").textContent = hit.ai;
  $("#score-turn").textContent = `${coins.length}번 중 ${rounds.length}번 진행`;
  tossOne.textContent = all ? "처음부터 다시" : "동전 던지기";
  $("#toss-all").hidden = all || tossOne.disabled || !rounds.length;
  $("#after").hidden = !all;
}
function showSaid(item) {
  saidRow.dataset.pick = pick(item.interest);
  $("#said-by").textContent = `${item.model}, ${day(item.week)} 주`;
  $("#said-rate").textContent = `${item.label} ${rateText(item.rate)}`;
  $("#said-pay").textContent = `매달 ${won(item.interest)}`;
}
function judge(side, item) {
  const coinHit = side === official(), aiHit = pick(item.interest) === official();
  verdict.dataset.hit = coinHit && aiHit ? "both" : coinHit ? "coin" : aiHit ? "ai" : "none";
  if (rounds.length === coins.length) {
    const hit = hits();
    return `${coins.length}번 중 공시 계산과 같은 횟수는 내 동전 ${hit.coin}번, AI ${hit.ai}번입니다.`;
  }
  return coinHit && aiHit ? "내 동전과 AI 답변 모두 공시 계산과 같습니다."
    : coinHit ? "내 동전만 공시 계산과 같습니다."
    : aiHit ? "AI 답변만 공시 계산과 같습니다." : "내 동전과 AI 답변 모두 공시 계산과 다릅니다.";
}
// 손에서 튕겨 올라 여러 번 돈 뒤 나온 쪽 계약서에 떨어진다.
function fly(quick, side) {
  const before = coin.getBoundingClientRect(), shown = coinRow.dataset.pick === "wolse" ? 180 : 0;
  coinRow.dataset.pick = side;
  if (still.matches || !coin.animate) return Promise.resolve();
  const after = coin.getBoundingClientRect(), body = coin.querySelector(".coin-body"), shadow = $(".coin-shadow");
  const dx = (before.left + before.right - after.left - after.right) / 2;
  const height = quick ? 90 : Math.min(230, innerHeight * .3), duration = quick ? 420 : 1050;
  const face = side === "wolse" ? 180 : 0, turns = quick ? 2 : 5;
  const options = {duration, easing: "linear"};
  [coin, body, shadow].forEach(node => node.getAnimations().forEach(animation => animation.cancel()));
  const at = (x, y, scale, offset, easing) => ({transform: `translate(${dx * x}px,${-height * y}px) scale(${scale})`, offset, easing});
  shadow.animate([{opacity: .5, transform: "scale(.9)"}, {opacity: .12, transform: "scale(.45)", offset: .4}, {opacity: .5, transform: "scale(1)", offset: .8}, {opacity: .5, transform: "none"}], options);
  body.animate([
    {transform: `rotateX(${face - 360 * turns + (shown === face ? 0 : 180)}deg)`, easing: "cubic-bezier(.3,.5,.6,.9)"},
    {transform: `rotateX(${face}deg)`, offset: .8, easing: "ease-out"},
    {transform: `rotateX(${face + 16}deg) rotateY(9deg)`, offset: .87, easing: "ease-in-out"},
    {transform: `rotateX(${face - 7}deg) rotateY(-4deg)`, offset: .94, easing: "ease-in-out"},
    {transform: `rotateX(${face}deg)`}
  ], options);
  return coin.animate([
    at(1, 0, 1, 0, "cubic-bezier(.15,.6,.45,1)"),
    at(.55, 1, 1.75, .4, "cubic-bezier(.55,0,.85,.4)"),
    at(0, 0, 1, .8, "ease-out"),
    at(0, .05, 1.02, .87, "ease-in"),
    at(0, 0, 1, 1)
  ], options).finished.catch(() => {});
}
async function throwOne(quick) {
  if (!finishEditing()) { rentField.focus(); return; }
  if (official() === "same") return;
  if (flying) { queue = Math.min(queue + 1, coins.length); return; }
  if (rounds.length === coins.length) resetGame();
  const now = ++turn, side = Math.random() < .5 ? "jeonse" : "wolse", item = coins[rounds.length];
  flying = true;
  coinNote("");
  story.dataset.step = "air";
  await fly(quick, side);
  if (now !== turn) return; // 던지는 동안 월세를 바꿨다.
  if (!still.matches) navigator.vibrate?.(18);
  showSaid(item);
  story.dataset.step = "said";
  await wait(quick ? 80 : 420);
  if (now !== turn) return;
  story.dataset.step = "done";
  rounds.push(side);
  verdict.textContent = judge(side, item);
  drawScore();
  remember();
  await wait(quick ? 260 : 300);
  if (now !== turn) return;
  flying = false;
  if (queue && rounds.length < coins.length) { queue--; throwOne(quick || queue > 0); } else queue = 0;
}

// 휴대폰을 위로 튕기면 한 번 던진다. iPhone은 단추를 눌러야 움직임을 읽을 수 있다.
let shaking = false, lastShake = 0;
function onMotion(event) {
  const a = event.acceleration?.x == null ? event.accelerationIncludingGravity : event.acceleration;
  if (!a || a.x == null) return;
  if (!shaking) { shaking = true; coinNote("휴대폰을 위로 튕기면 동전을 던집니다."); }
  const force = Math.hypot(a.x, a.y, a.z) - (a === event.acceleration ? 0 : 9.8);
  if (force > 11 && event.timeStamp - lastShake > 1300 && !flying && !document.hidden) {
    lastShake = event.timeStamp;
    throwOne(false);
  }
}
function coinNote(text) { const note = $("#coin-note"); note.textContent = text; note.hidden = !text; }
async function useMotion() {
  const failed = "이 기기에서는 움직임을 읽을 수 없습니다. 동전 던지기 버튼을 눌러 주세요.";
  try {
    if (DeviceMotionEvent.requestPermission && await DeviceMotionEvent.requestPermission() !== "granted") {
      coinNote("움직임 사용을 허용하지 않아 버튼으로만 던질 수 있습니다.");
      return;
    }
  } catch { coinNote(failed); return; }
  addEventListener("devicemotion", onMotion);
  setTimeout(() => { if (!shaking) { removeEventListener("devicemotion", onMotion); coinNote(failed); } else $("#toss-shake").hidden = true; }, 1500);
}

// 마지막으로 확인한 주를 이 기기에만 남겨, 다음에 열 때 새로 나온 답을 알린다. 공시 금리는 남기지 않는다.
const SEEN = "nae-ija:coins:v1", LAST = "nae-ija:last:v1";
function seen() {
  try {
    const value = JSON.parse(localStorage.getItem(SEEN));
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  } catch { return {}; }
}
function remember() {
  try { localStorage.setItem(SEEN, JSON.stringify({...seen(), [data.slug]: coins[0].week})); } catch { /* 저장 공간을 쓸 수 없다 */ }
}
function welcomeBack() {
  const last = seen()[data.slug];
  if (typeof last !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(last)) return;
  const fresh = coins.filter(item => item.week > last);
  if (!fresh.length) return;
  $("#visit-note").classList.add("is-new");
  $("#visit-text").textContent = `지난 방문 뒤 새 AI 답변 ${fresh.length}개가 추가됐습니다.`;
}
// 첫 화면에서만 지난번에 넣은 조건으로 돌아가는 링크를 보인다.
function lastTerms() {
  let last = null;
  try { last = localStorage.getItem(LAST); } catch { return; }
  const found = /^\/jeonse\/[a-z0-9-]{1,40}\/\d{1,11}\/(\d{1,9})$/.exec(last ?? "");
  if (location.pathname !== "/" || !found || last === data.base + data.rent || !$("#visit-note")) return;
  $("#visit-note").append(Object.assign(document.createElement("a"), {href: last, textContent: `지난번 월세 ${kwon(Number(found[1]))}`}));
}

// 은행에서 들은 금리를 넣으면 답이 하나로 정해진다. 서버의 loan_interest()와 같은 반올림(원 단위, 5부터 올림)을 정수로 한다.
function monthly(loan, rate) {
  const [whole, part = ""] = rate.split(".");
  const top = BigInt(loan) * BigInt(whole + part), bottom = 1200n * 10n ** BigInt(part.length);
  return Number((top * 2n + bottom) / (bottom * 2n));
}
function drawMine() {
  const row = $("#my-row");
  row.hidden = !mine;
  if (!mine) return;
  const side = pick(mine.interest), gap = won(Math.abs(mine.interest - data.rent));
  $("#my-rate-text").textContent = rateText(mine.rate);
  $("#my-pay").textContent = won(mine.interest);
  placeSeal(row, side);
  $("#my-result").textContent = side === "same" ? `내 금리 ${rateText(mine.rate)}로는 전세와 월세가 매달 같은 금액입니다.`
    : `내 금리 ${rateText(mine.rate)}로는 ${NAMES[side]}가 매달 ${gap} 덜 듭니다.`;
}
$("#my-form").addEventListener("submit", event => {
  event.preventDefault();
  const field = $("#my-rate"), value = field.value.replace(/[%\s]/g, "").replace(",", ".");
  const ok = /^\d{1,2}(\.\d{1,3})?$/.test(value) && Number(value) > 0 && Number(value) <= 30;
  field.setAttribute("aria-invalid", String(!ok));
  if (!ok) {
    mine = null; drawMine();
    $("#my-result").textContent = "금리는 0보다 크고 30 이하인 숫자로 적어 주세요. 예: 4.15";
    return;
  }
  mine = {rate: value, interest: monthly(data.loan, value)};
  drawMine();
});

// AI 답마다 넣은 월세와 다시 비교한다.
function drawAsked() {
  const count = {jeonse: 0, wolse: 0, same: 0};
  document.querySelectorAll(".asked-list li").forEach(item => {
    const side = pick(Number(item.dataset.interest));
    count[side]++;
    item.dataset.pick = side;
    item.querySelector(".asked-pick").textContent = NAMES[side];
  });
  const jeonse = $("#asked-jeonse"), wolse = $("#asked-wolse");
  if (jeonse) { jeonse.textContent = count.jeonse; wolse.textContent = count.wolse; $("#coin-reason").textContent = reason(); }
}
// history.py의 reason()과 같은 문장이다.
function reason() {
  const labels = {jeonse: new Set(), wolse: new Set(), same: new Set()};
  data.answers.forEach(([interest, label]) => labels[pick(interest)].add(label));
  const [first] = labels.jeonse, [second] = labels.wolse;
  return !labels.same.size && labels.jeonse.size === 1 && labels.wolse.size === 1 && first !== second
    ? `전세가 나온 답변은 모두 ${first}, 월세가 나온 답변은 모두 ${second}를 말했습니다.` : data.spread;
}
// 은행 전체의 AI 금리를 넣은 월세로 다시 센다. history.py의 hits()와 같은 규칙이다.
function drawFacts() {
  document.querySelectorAll(".facts-list [data-label]").forEach((item, i) => {
    const rows = data.checked.filter(row => row[2] === item.dataset.label);
    const same = rows.filter(([ai, fss]) => pick(fss) !== "same" && pick(ai) === pick(fss)).length;
    item.style.setProperty("--share", same / rows.length * 100 + "%");
    item.querySelector("b").textContent = same;
    if (!i) $("#facts-same").textContent = same;
  });
}

// 버튼을 누르는 동안 계약 2년이 지나간다. 금액은 서버가 달마다 계산해 둔 합계만 쓴다.
const TERM = 24, MONTH_MS = 200, TAP_MS = 250;
const years = $("#years"), sign = $("#sign");
let side = null, month = 0, running = false, auto = false, pressedAt = 0, startedByPress = false, yearFrame = 0, lastTick = 0;
let setNotes = () => {};
const monthMarks = years ? [...years.querySelectorAll(".year-months i")] : [];
const signButtons = sign ? [...sign.querySelectorAll(".sign")] : [];
const YEAR_HINT = "도장을 누르면 2년 중 한 달씩 넘어갑니다.";
const RENT_NOTE = "월세는 대출 금리와 관계없이 같습니다";

function drawYears() {
  const now = Math.floor(month), end = now >= TERM, wolse = side === "wolse";
  // 아직 누르지 않았으면 앞으로 낼 돈이다.
  const paid = years.classList.contains("is-live") ? "냈습니다" : "냅니다";
  const jeonsePaid = data.fssMonths[now], rentPaid = data.rent * now, gap = jeonsePaid - data.aiMonths[now];
  const amount = $("#year-amount");
  $("#year-label").textContent = (wolse ? "월세 " : "전세 ") + (end ? "2년" : now + "개월째") + (wolse ? "" : ", AI 금리로 계산한 이자보다");
  amount.textContent = won(wolse ? rentPaid : Math.abs(gap));
  amount.classList.toggle("loss", !wolse && gap > 0);
  $("#year-unit").textContent = wolse ? paid : gap ? (gap > 0 ? "더 " : "덜 ") + paid : "차이";
  const other = $("#year-other");
  if (end) {
    const difference = wolse ? jeonsePaid - rentPaid : rentPaid - jeonsePaid;
    other.replaceChildren();
    if (difference) {
      const value = document.createElement("b");
      value.textContent = won(Math.abs(difference));
      other.append((wolse ? "전세" : "월세") + (paid === "냅니다" ? "라면 " : "였다면 "), value, (difference > 0 ? " 더 " : " 덜 ") + paid);
    } else other.textContent = "전세와 월세가 같은 금액입니다";
  } else other.textContent = wolse ? RENT_NOTE : `매달 이자 ${won(data.fss)}`;
  const live = years.classList.contains("is-live");
  monthMarks.forEach((mark, i) => mark.classList.toggle("is-past", live && i < now));
  years.querySelectorAll(".year-mark").forEach((mark, i) => mark.classList.toggle("is-past", live && now >= (i + 1) * 12));
  // 도장을 떼면 지나간 기간이 인주 자국으로 남는다.
  signButtons.filter(button => button.dataset.side === side).forEach(button => {
    button.querySelector(".sign-ink b").textContent = end ? "2년" : now;
    button.querySelector(".sign-ink small").textContent = end ? "" : "개월";
  });
  years.dataset.end = end;
  $("#year-back").disabled = now <= 0;
  $("#year-next").disabled = end;
  setNotes(wolse ? 0 : now / TERM);
}
function say() {
  $("#year-status").textContent = [$("#year-label"), $("#year-amount"), $("#year-unit"), $("#year-other")].map(node => node.textContent).join(" ");
}
function hint(text) { $("#year-hint").textContent = text; }
function stopYears(text) {
  running = auto = false;
  cancelAnimationFrame(yearFrame);
  signButtons.forEach(button => button.classList.remove("is-pressed"));
  hint(text);
  say();
}
function tickYears(now) {
  const before = Math.floor(month);
  month = Math.min(TERM, month + Math.min(100, now - lastTick) / MONTH_MS);
  lastTick = now;
  if (Math.floor(month) !== before) {
    drawYears();
    if (!still.matches) navigator.vibrate?.(Math.floor(month) === TERM ? 60 : 12);
  }
  if (month >= TERM) { stopYears("2년이 지났습니다. 다시 누르면 처음부터 시작합니다."); return; }
  yearFrame = requestAnimationFrame(tickYears);
}
function startYears(button) {
  if (side !== button.dataset.side || month >= TERM) { side = button.dataset.side; month = 0; }
  term.dataset.signed = side;
  years.classList.add("is-live");
  sign.classList.remove("is-inviting");
  signButtons.forEach(other => other.classList.toggle("is-pressed", other === button));
  drawYears();
  running = true;
  lastTick = performance.now();
  cancelAnimationFrame(yearFrame);
  yearFrame = requestAnimationFrame(tickYears);
  hint(auto ? "다시 누르면 멈춥니다." : "떼면 멈춥니다.");
}
const PAUSED = "멈췄습니다. 다시 누르면 이어집니다.";
function toggleYears(button) {
  if (running && side === button.dataset.side) { stopYears(PAUSED); return; }
  auto = true;
  startYears(button);
}
// 월세를 바꾸면 처음 화면(2년 뒤)으로 되돌린다.
function resetYears() {
  if (!years) return;
  cancelAnimationFrame(yearFrame);
  running = auto = false;
  side = "jeonse"; month = TERM;
  years.classList.remove("is-live");
  drawYears();
  delete term.dataset.signed;
  signButtons.forEach(button => button.classList.remove("is-pressed"));
  hint(YEAR_HINT);
}
// 원하는 달로 옮긴다. 지폐와 금액, 도장 안의 숫자도 그 달로 돌아간다.
function goMonth(next) {
  if (running) { running = auto = false; cancelAnimationFrame(yearFrame); signButtons.forEach(button => button.classList.remove("is-pressed")); }
  month = Math.max(0, Math.min(TERM, next));
  term.dataset.signed = side;
  years.classList.add("is-live");
  sign.classList.remove("is-inviting");
  drawYears();
  hint(month < TERM ? "도장을 누르면 이달부터 다시 한 달씩 넘어갑니다." : YEAR_HINT);
}
function setupSteps() {
  let timer = 0;
  const stop = () => { clearTimeout(timer); timer = 0; };
  [["#year-back", -1], ["#year-next", 1]].forEach(([id, by]) => {
    const button = $(id);
    const step = () => { goMonth(Math.floor(month) + by); if (button.disabled) stop(); };
    // 누르고 있으면 계속 넘어간다.
    button.addEventListener("pointerdown", e => {
      if (e.button) return;
      step();
      const repeat = () => { step(); if (!button.disabled) timer = setTimeout(repeat, 90); };
      stop();
      if (!button.disabled) timer = setTimeout(repeat, 400);
    });
    ["pointerup", "pointerleave", "pointercancel"].forEach(type => button.addEventListener(type, () => { if (timer) { stop(); say(); } }));
    button.addEventListener("contextmenu", e => e.preventDefault());
    button.addEventListener("click", e => { if (e.detail === 0) { step(); say(); } });
  });
  // 동그라미를 누르거나 끌면 그 달로 간다.
  const track = $("#year-track");
  const at = e => goMonth(monthMarks.filter(mark => mark.getBoundingClientRect().left <= e.clientX).length);
  track.addEventListener("pointerdown", e => { if (e.button) return; try { track.setPointerCapture(e.pointerId); } catch { /* 합성 이벤트 */ } at(e); });
  track.addEventListener("pointermove", e => { if (e.buttons) at(e); });
  track.addEventListener("pointerup", say);
}
signButtons.forEach(button => {
  button.addEventListener("pointerdown", e => {
    if (e.button) return;
    startedByPress = !(running && side === button.dataset.side);
    pressedAt = performance.now();
    if (!startedByPress) return;
    auto = false;
    try { button.setPointerCapture(e.pointerId); } catch { /* 합성 이벤트 */ }
    startYears(button);
  });
  button.addEventListener("pointerup", () => {
    if (!startedByPress) { stopYears(PAUSED); return; }
    if (!running) return;
    // 짧게 누르면 끝까지 저절로 지나간다.
    if (performance.now() - pressedAt < TAP_MS) { auto = true; hint("다시 누르면 멈춥니다."); }
    else stopYears(PAUSED);
  });
  button.addEventListener("pointercancel", () => { if (running && !auto) stopYears(PAUSED); });
  button.addEventListener("contextmenu", e => e.preventDefault());
  // 키보드와 화면 낭독기는 누르고 있을 수 없으므로 한 번 누르면 시작하고 다시 누르면 멈춘다.
  button.addEventListener("click", e => { if (e.detail === 0) toggleYears(button); });
});
document.addEventListener("visibilitychange", () => { if (document.hidden && running) stopYears(PAUSED); });

// 서버가 정한 2년 차이와 묶음/나머지 지폐는 그대로 두고, /deposit과 같은
// 물결의 좁은 이미지 조각으로 종이 표면만 움직인다. 2년을 지나는 동안에는 더 낸 만큼 끝 장부터 카드 오른쪽 밖으로 빠져나간다.
function setupTermNotes() {
  const scene = $(".term-notes");
  if (!scene) return;
  const slots = [...scene.querySelectorAll(".note-slot")];
  const gone = slots.map(() => 0), shown = slots.map(() => 0);
  const total = Math.abs(data.fssMonths[TERM] - data.aiMonths[TERM]);
  setNotes = done => {
    const units = slots.map(slot => Number(slot.style.getPropertyValue("--capacity")));
    const sum = units.reduce((a, b) => a + b, 0);
    let before = 0;
    // 오른쪽 끝 장부터 빼야 남은 지폐 위를 지나지 않는다.
    units.map((unit, i) => [unit, i]).reverse().forEach(([unit, i]) => {
      const start = before / sum;
      before += unit;
      gone[i] = !total || !years.classList.contains("is-live") ? 0 : Math.max(0, Math.min(1, (done - start) * sum / unit));
      slots[i].style.setProperty("--gone", gone[i]);
    });
  };
  const paper = slots[0]?.querySelector("img");
  if (!paper) return;
  const canvas = document.createElement("canvas");
  canvas.className = "note-motion";
  canvas.setAttribute("aria-hidden", "true");
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  scene.append(canvas);
  let geometry = [], density = 1, visible = false, raf = 0, edge = 0;
  function stop() {
    if (raf) cancelAnimationFrame(raf);
    raf = 0;
    scene.classList.remove("is-animated");
  }
  function measure() {
    const bounds = scene.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;
    density = Math.min(2, devicePixelRatio || 1);
    // 지폐가 카드 끝에서 잘려 나가도록 캔버스를 카드 오른쪽 끝까지 넓힌다.
    edge = term.getBoundingClientRect().right - bounds.left;
    canvas.style.width = edge + "px";
    canvas.width = Math.ceil(edge * density);
    canvas.height = Math.ceil(bounds.height * density);
    geometry = slots.map(slot => {
      const rect = slot.getBoundingClientRect();
      return {x: rect.left - bounds.left, y: rect.top - bounds.top, w: rect.width, h: rect.height,
        fullWidth: rect.width / Number(slot.style.getPropertyValue("--capacity"))};
    });
  }
  function frame(now) {
    raf = 0;
    if (still.matches || document.hidden || !visible || !paper.naturalWidth) { stop(); return; }
    if (!geometry.length) measure();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalAlpha = 1;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    geometry.forEach(({x,y,w,h,fullWidth}, index) => {
      if (!w || !h) return;
      shown[index] += (gone[index] - shown[index]) * .16;
      const away = shown[index] > .985 ? 1 : shown[index];
      if (away === 1) return;
      // 처음에는 천천히 빠지다가 끝에서 빨라진다. 빠지는 동안 종이가 더 크게 흔들린다.
      const slide = away ** 1.7 * (edge - x), pull = Math.min(1, Math.abs(gone[index] - shown[index]) * 4);
      const phase = Math.abs(Math.sin((index + 3) * 91.7) * 1e4) % 1 * Math.PI * 2;
      const amplitude = h * (.045 + .05 * pull), strips = Math.max(2, Math.ceil(w / 4)), slice = w / strips;
      for (let j = 0; j < strips; j++) {
        const localX = j * slice, u = localX / fullWidth, q = u * 7.2 - now / 1000 * Math.PI + phase;
        const envelope = .35 + .65 * u, offset = amplitude * envelope * Math.sin(q);
        const slope = amplitude * (.65 * Math.sin(q) + envelope * 7.2 * Math.cos(q)) / fullWidth;
        const width = Math.min(w - localX, slice + .45);
        ctx.setTransform(density, slope * density, 0, density, (x + slide + localX) * density, (y + offset) * density);
        ctx.drawImage(paper, u * paper.naturalWidth, 0, width / fullWidth * paper.naturalWidth, paper.naturalHeight, 0, 0, width, h);
      }
    });
    scene.classList.add("is-animated");
    raf = requestAnimationFrame(frame);
  }
  function resume() {
    if (!raf && !still.matches && visible && !document.hidden && paper.naturalWidth) raf = requestAnimationFrame(frame);
  }
  const ready = () => { measure(); resume(); };
  if (paper.complete && paper.naturalWidth) ready();
  else paper.addEventListener("load", ready, {once: true});
  new ResizeObserver(ready).observe(scene);
  new IntersectionObserver(entries => { visible = entries[0].isIntersecting; if (visible) resume(); else stop(); }).observe(scene);
  document.addEventListener("visibilitychange", () => { if (document.hidden) stop(); else resume(); });
  still.addEventListener("change", () => { if (still.matches) stop(); else ready(); });
}
setupTermNotes();
if (sign) {
  sign.hidden = $("#year-steps").hidden = $("#year-track").hidden = false;
  setupSteps();
  resetYears();
  // 처음 한 번만 도장을 자리에 갖다 대 누르는 곳을 알린다.
  sign.classList.add("is-inviting");
  sign.addEventListener("animationend", () => sign.classList.remove("is-inviting"));
}

if (toss) {
  toss.hidden = false;
  tossOne.hidden = false;
  tossOne.addEventListener("click", () => throwOne(false));
  coin.addEventListener("click", () => throwOne(false));
  $("#after a").addEventListener("click", () => setTimeout(() => $("#my-rate").focus({preventScroll: true}), 0));
  $("#toss-all").addEventListener("click", () => { queue = coins.length - rounds.length - 1; throwOne(true); });
  if (matchMedia("(pointer: coarse)").matches && "DeviceMotionEvent" in window && isSecureContext) {
    $("#toss-shake").hidden = false;
    $("#toss-shake").addEventListener("click", useMotion);
  }
}
$("#my-form").hidden = false;
range.hidden = $("#rent-range-label").hidden = false;
range.addEventListener("input", () => { data.rent = Number(range.value); draw(); resetYears(); });
range.addEventListener("change", rentSettled);

const form = $(".input-form"), submit = form.querySelector('[type="submit"]'), submitText = submit.textContent;
const slowNote = $("#slow-note"), slowExample = !slowNote.hidden;
let slowTimer = 0;
form.addEventListener("submit", e => {
  if (submit.disabled) { e.preventDefault(); return; }
  submit.disabled = true;
  submit.textContent = "공시 확인 중";
  // 공시 응답이 늦으면 왜 기다리는지 알린다.
  slowTimer = setTimeout(() => { slowNote.hidden = false; }, 2000);
});
addEventListener("pageshow", () => {
  clearTimeout(slowTimer);
  submit.disabled = false; submit.textContent = submitText; slowNote.hidden = !slowExample;
});
form.querySelectorAll("input").forEach(field => field.addEventListener("blur", () => {
  const value = field.value.replaceAll(",", "").trim();
  if (/^\d{1,11}$/.test(value)) field.value = Number(value).toLocaleString("ko-KR");
}));

async function copy(text, done) {
  try {
    await navigator.clipboard.writeText(text);
    feedback.textContent = done;
  } catch {
    const field = document.createElement("textarea");
    field.value = text;
    field.style.cssText = "position:fixed;top:0;left:0;width:1px;height:1px;opacity:0";
    document.body.append(field); field.select();
    const copied = document.execCommand("copy"); field.remove();
    feedback.textContent = copied ? done : text;
  }
}
$("#copy").addEventListener("click", () => copy(
  `${data.title} ${kwon(data.loan)}을 알아보고 있습니다. AI 답변에서 ${data.aiLabel} ${rateText(data.aiRate)}를 봤고`
  + (data.fssRate ? `, 공시 평균금리는 ${rateText(data.fssRate)}였습니다. ` : " 공시에서는 확인하지 못했습니다. ")
  + `월세 ${kwon(data.rent)}과 비교하고 있어 제 금리가 ${rateText(evenRate())}보다 낮은지 확인하려고 합니다. `
  + "제 소득과 신용으로 적용되는 금리와 매달 이자, 보증료, 우대조건, 대출이 거절될 수 있는 조건을 알려 주세요.",
  "은행에 물어볼 질문을 복사했습니다."));

async function send(title, text) {
  const url = new URL(shareButton.dataset.path, location.origin).href;
  if (navigator.share) {
    try {
      await navigator.share(text ? {title, text, url} : {title, url});
      return;
    } catch (e) {
      if (e.name === "AbortError") return; // 사용자가 공유를 취소했다.
    }
  }
  return text ? text + "\n" + url : url;
}
shareButton.addEventListener("click", async () => {
  const text = await send(shareButton.dataset.title);
  if (text) copy(text, "주소를 복사했습니다. 원하는 곳에 붙여 넣어 주세요.");
});
$("#send")?.addEventListener("click", async () => {
  const hit = hits();
  const text = await send(shareButton.dataset.title, `월세 ${kwon(data.rent)}과 전세대출 이자 중 매달 덜 드는 쪽을 동전과 AI 답변으로 정했습니다. `
    + `${coins.length}번 중 공시 계산과 같은 횟수는 동전 ${hit.coin}번, AI ${hit.ai}번입니다.`);
  if (text) { await copy(text, ""); coinNote("결과와 주소를 복사했습니다. 원하는 곳에 붙여 넣어 주세요."); }
});

const dialog = $("#contract-dialog"), dateField = $("#contract-date");
const isoDay = d => [d.getFullYear(), String(d.getMonth() + 1).padStart(2, "0"), String(d.getDate()).padStart(2, "0")].join("-");
$("#contract").addEventListener("click", () => {
  const next = new Date();
  dateField.min = isoDay(next);
  next.setDate(next.getDate() + 7);
  dateField.value ||= isoDay(next);
  dialog.showModal();
});
$("#close-dialog").addEventListener("click", () => dialog.close());
$("#calendar-form").addEventListener("submit", e => {
  e.preventDefault();
  if (!dateField.value) return;
  const stamp = new Date().toISOString().replace(/[-:]|\.\d{3}/g, "");
  const content = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Nae-ija//Contract Reminder//KO", "BEGIN:VEVENT",
    "UID:" + Date.now() + "@nae-ija.local", "DTSTAMP:" + stamp, "DTSTART;VALUE=DATE:" + dateField.value.replaceAll("-", ""),
    "SUMMARY:집 계약일", "DESCRIPTION:계약 전에 내 전세대출 금리와 월세를 다시 비교하세요.",
    "URL:" + new URL(shareButton.dataset.path, location.origin).href,
    // 종일 일정은 0시에 시작하므로 4시간 전은 계약 전날 저녁 8시다.
    "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:내일 집을 계약합니다", "TRIGGER:-PT4H", "END:VALARM",
    "END:VEVENT", "END:VCALENDAR", ""].join("\r\n");
  const url = URL.createObjectURL(new Blob([content], {type: "text/calendar;charset=utf-8"}));
  const a = document.createElement("a");
  a.href = url; a.download = "nae-ija-contract.ics";
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  dialog.close();
  feedback.textContent = "일정 파일을 내려받았습니다. 캘린더에서 열어 등록해 주세요.";
});
// 뒤로 가기로 돌아왔을 때 브라우저가 남긴 값과 화면을 맞춘다.
draw();
if (location.pathname.startsWith("/jeonse/")) rentSettled();
if (toss) {
  welcomeBack();
  lastTerms();
}
