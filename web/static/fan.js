// The server calculates every amount with Decimal. This code only illustrates it.
const data = JSON.parse(document.querySelector("#visual-data").textContent);
const sc = document.querySelector("#sc");
const feedback = document.querySelector("#feedback");
const won = n => n.toLocaleString("ko-KR") + "원";
const rateText = n => Number(n).toLocaleString("ko-KR", {minimumFractionDigits:2,maximumFractionDigits:10}) + "%";
const isLoan = data.kind === "loan";
const largest = Math.max(data.ai, data.low, data.high);
// At large amounts one illustration represents a labeled bundle of banknotes.
// Up to 500,000 won every banknote is drawn; only larger amounts are bundled.
const groupSize = largest <= 500000 ? 1 : Math.ceil(largest / 350000);
const U = 50000 * groupSize, N = Math.ceil(largest / U), PAD = 60;
let scenario = "low";
const rnd = i => Math.abs(Math.sin((i + 3) * 91.7) * 1e4) % 1;
const cl = v => Math.max(0, Math.min(1, v));
const ease = p => 1 - (1 - p) ** 3;
const part = (k, i) => cl(k - i);
const cv = document.createElement("canvas");
cv.id = "cv";
cv.setAttribute("aria-hidden", "true");
sc.append(cv);
const still = matchMedia("(prefers-reduced-motion: reduce)");
const view = cv.getContext("2d"), lay = document.createElement("canvas"), air = lay.getContext("2d");
const img = new Image();
let cx = view, G, k0 = 0, k1 = 0, tc = -9, seen = true, raf = 0;
function size() {
  const s = getComputedStyle(sc), v = n => parseFloat(s.getPropertyValue(n));
  const d = Math.min(2, devicePixelRatio || 1), nw = v("--nw"), nh = nw * 247 / 560;
  // Shrink the whole pile when its widest form would not fit the scene.
  const spread = v("--spread"), gap = v("--bill-gap");
  const widest = nw * 2 + gap + Math.max(0, N - 2) * spread;
  const fit = Math.min(1, (sc.clientWidth - 8) / widest);
  G = {nw: nw * fit, nh: nh * fit, spread: spread * fit, gap: gap * fit, d,
    width: sc.clientWidth, height: sc.clientHeight,
    W: sc.clientWidth + PAD * 2, H: sc.clientHeight + PAD * 2};
  cv.width = lay.width = Math.ceil(G.W * d);
  cv.height = lay.height = Math.ceil(G.H * d);
  cv.style.width = G.W + "px";
  cv.style.height = G.H + "px";
}
// Each complete banknote is layered behind the next like a small cash fan.
// The fractional banknote is always drawn separately, at its true width.
function positionFor(i, k) {
  const {nw, nh, spread, gap, width, height} = G;
  const full = Math.floor(k), fraction = k - full;
  const pile = full ? nw + (full - 1) * spread : 0;
  const space = full && fraction > 0 ? gap : 0;
  const span = pile + space + fraction * nw;
  const x0 = (width - span) / 2, y0 = (height - nh) / 2 + nh * .10;
  if (i < full) {
    const depth = full - 1 - i;
    const tilt = Math.min(1.5, 7 / Math.max(1, full - 1));
    return {x: x0 + i * spread, y: y0 - depth * nh * .046, angle: -depth * tilt * Math.PI / 180};
  }
  return {x: x0 + pile + space, y: y0 + nh * .035, angle: .027};
}
function mixPosition(a, b, p) {
  return {x: a.x + (b.x - a.x) * p, y: a.y + (b.y - a.y) * p, angle: a.angle + (b.angle - a.angle) * p};
}
function note(i, t, f, gust, fly, pos) {
  const {nw, nh, d} = G;
  const ph = rnd(i) * Math.PI * 2;
  const A = still.matches ? 0 : nh * (.045 + .075 * gust + .1 * fly);
  const n = Math.max(16, Math.round(nw / 5)), w = nw / n;
  const X = PAD + pos.x + fly * nw * (.35 + .3 * rnd(i));
  const Y = PAD + pos.y - fly * nh * (.7 + .5 * rnd(i + 5));
  const rot = pos.angle + fly * (rnd(i + 2) - .3) * .7, c = Math.cos(rot), s = Math.sin(rot);
  const wave = u => {
    const e = .25 + .75 * u, q = u * 7.2 - t * Math.PI + ph;
    return [A * e * Math.sin(q), A * e * 7.2 / nw * Math.cos(q)];
  };
  const end = f * nw;
  const M = (x, y, k) => cx.setTransform(d * (c - s * k), d * (s + c * k), -d * s, d * c,
    d * (X + c * x - s * y), d * (Y + s * x + c * y));
  if (fly) {
    cx = air; cx.setTransform(1, 0, 0, 1, 0, 0); cx.clearRect(0, 0, lay.width, lay.height);
  }
  const shape = () => {
    cx.beginPath();
    for (let j = 0; j <= n; j++) { const x = j / n * end; cx.lineTo(x, wave(x / nw)[0]); }
    for (let j = n; j >= 0; j--) { const x = j / n * end; cx.lineTo(x, wave(x / nw)[0] + nh); }
    cx.closePath();
  };
  cx.save(); cx.setTransform(d * c, d * s, -d * s, d * c, d * X, d * Y);
  cx.shadowColor = "rgba(15,20,16,.32)"; cx.shadowBlur = nh * .075 * d; cx.shadowOffsetY = nh * .045 * d;
  cx.fillStyle = "#d9b65a"; shape(); cx.fill(); cx.restore();
  // Draw the image in narrow strips to retain the original bill and its wave.
  for (let j = 0; j < n; j++) {
    const x = j * w, ww = Math.min(w, end - x);
    if (ww <= 0) break;
    const [y, k] = wave(j / n), overlap = x + ww < end - .1 ? .6 : 0;
    M(x, y, k);
    cx.drawImage(img, x / nw * img.width, 0, Math.min(ww + overlap, nw - x) / nw * img.width,
      img.height, 0, 0, ww + overlap, nh);
  }
  // Subtle physical lighting only while waving; never recolor the source file.
  if (!still.matches) {
    cx.setTransform(d * c, d * s, -d * s, d * c, d * X, d * Y);
    const g = cx.createLinearGradient(0, 0, nw, 0);
    for (let j = 0; j <= 24; j++) {
      const l = wave(j / 24)[1];
      g.addColorStop(j / 24, l > 0 ? "rgba(255,248,215," + Math.min(.20, l) + ")" : "rgba(60,35,0," + Math.min(.18, -l) + ")");
    }
    cx.fillStyle = g; shape(); cx.fill();
  }
  if (fly) {
    cx = view; cx.setTransform(1, 0, 0, 1, 0, 0);
    cx.globalAlpha = 1 - fly; cx.drawImage(lay, 0, 0); cx.globalAlpha = 1;
  }
}
const now = () => performance.now() / 1000;
function frame(t) {
  if (!G || !img.complete || !img.naturalWidth) return;
  cx = view; cx.setTransform(1, 0, 0, 1, 0, 0); cx.clearRect(0, 0, cv.width, cv.height);
  const calm = still.matches, a = t - tc;
  const gust = calm ? 0 : cl(a / .15) * Math.exp(-Math.max(0, a - .3) * 1.5);
  for (let i = 0; i < N; i++) {
    const f0 = part(k0, i), f1 = part(k1, i);
    const p = calm ? 1 : ease(cl((a - rnd(i) * .15) / .85));
    if (f1 === 0) { if (f0 && p < 1) note(i, t, f0, gust, p, positionFor(i, k0)); }
    else if (f0 === 0) { if (p > 0) note(i, t, f1, gust, 1 - p, positionFor(i, k1)); }
    else {
      const pos = mixPosition(positionFor(i, k0), positionFor(i, k1), p);
      note(i, t, f0 + (f1 - f0) * p, gust, 0, pos);
    }
  }
}
function loop() {
  raf = 0;
  frame(now());
  if (!still.matches && seen && !document.hidden) raf = requestAnimationFrame(loop);
}
const go = () => { if (!raf && img.complete && img.naturalWidth) raf = requestAnimationFrame(loop); };
function setNotes(k, first) {
  k0 = first ? k : k1; k1 = k; tc = now(); go();
}
img.onload = () => { size(); go(); };
img.src = "/static/note-50000.jpg";
new ResizeObserver(() => { size(); go(); }).observe(sc);
document.addEventListener("visibilitychange", go);
still.addEventListener("change", go);
new IntersectionObserver(e => { seen = e[0].isIntersecting; if (seen) go(); }).observe(sc);


function draw(first = false) {
  const total = data[scenario];
  const rate = data[scenario + "Rate"];
  const value = document.querySelector("#amt");
  const unit = document.createElement("span");
  unit.className = "unit"; unit.textContent = "원";
  value.replaceChildren(total.toLocaleString("ko-KR"), unit);
  if (!first && !still.matches) {
    value.getAnimations().forEach(animation => animation.cancel());
    value.animate(
      [{opacity: .76, transform: "translateY(3px)"}, {opacity: 1, transform: "translateY(0)"}],
      {duration: 260, easing: "ease-out"}
    );
  }
  const rateLine = document.querySelector("#l1");
  const strong = document.createElement("strong");
  strong.textContent = rateText(rate);
  rateLine.replaceChildren(
    (data.checked ? (isLoan ? "공시 평균금리 " : scenario === "low" ? "공시 기본금리 " : "공시 최고금리 ") : "AI가 말한 금리 "),
    strong
  );
  if (data.checked) {
    const gap = isLoan ? total - data.ai : data.ai - total;
    document.querySelector("#gap-label").textContent = gap > 0 ? (isLoan ? "더 내는 이자" : "못 받는 이자") : gap < 0 ? (isLoan ? "덜 내는 이자" : "더 받는 이자") : "이자 차이";
    document.querySelector("#gap-value").textContent = won(Math.abs(gap));
    document.querySelector("#tag").classList.toggle("neutral", gap <= 0);
  }
  const countLabel = document.querySelector("#note-count");
  const count = document.createElement("strong");
  if (total < 50000) {
    count.textContent = won(total);
    countLabel.replaceChildren("오만 원권 한 장보다 적은 ", count);
  } else {
    count.textContent = Math.floor(total / 50000).toLocaleString("ko-KR") + "장";
    countLabel.replaceChildren("오만 원권 ", count);
    if (total % 50000) {
      const remainder = document.createElement("strong");
      remainder.textContent = won(total % 50000);
      countLabel.append(" + ", remainder);
    }
  }
  if (groupSize > 1) countLabel.append(" · 그림 1개는 " + groupSize.toLocaleString("ko-KR") + "장 묶음");
  document.querySelectorAll("[data-scenario]").forEach(b => {
    const on = b.dataset.scenario === scenario;
    b.setAttribute("aria-checked", String(on));
    b.tabIndex = on ? 0 : -1;
  });
  setNotes(total / U, first);
}
const options = [...document.querySelectorAll("[data-scenario]")];
function choose(b) {
  if (!data.checked || scenario === b.dataset.scenario) return;
  scenario = b.dataset.scenario;
  draw();
}
options.forEach((b, i) => {
  b.addEventListener("click", () => choose(b));
  b.addEventListener("keydown", e => {
    const step = {ArrowRight:1, ArrowDown:1, ArrowLeft:-1, ArrowUp:-1}[e.key];
    if (!step) return;
    e.preventDefault();
    const next = options[(i + step + options.length) % options.length];
    next.focus();
    choose(next);
  });
});
const form = document.querySelector(".input-form");
const submit = form.querySelector('[type="submit"]');
const submitText = submit.textContent;
form.addEventListener("submit", e => {
  if (submit.disabled) { e.preventDefault(); return; }
  submit.disabled = true;
  submit.textContent = "공시 확인 중";
});
// Restore the button when the page comes back from the back/forward cache.
addEventListener("pageshow", () => { submit.disabled = false; submit.textContent = submitText; });
const product = document.querySelector("#product");
const principal = document.querySelector("#principal");
const defaultAmounts = {deposit:10000000,savings:300000,loan:200000000};
const labels = {deposit:"맡길 금액",savings:"매달 넣을 금액",loan:"빌릴 금액"};
let lastKind = data.kind;
product.addEventListener("change", () => {
  const kind = product.value.split("/")[0];
  if (kind !== lastKind) {
    document.querySelector("#amount-label").textContent = labels[kind];
    principal.value = defaultAmounts[kind].toLocaleString("ko-KR");
    lastKind = kind;
  }
});
// 종류를 먼저 고르면 그 종류의 상품만 목록에 둔다. 스크립트가 없으면 종류별로 묶인 전체 목록을 쓴다.
const kindPick = document.querySelector("#kind-pick");
const byKind = Object.fromEntries([...product.querySelectorAll("optgroup")]
  .map(group => [group.dataset.kind, [...group.children]]));
function showKind(kind) {
  product.replaceChildren(...byKind[kind]);
  kindPick.querySelector(`[value="${kind}"]`).checked = true;
}
const initial = product.value;
showKind(data.kind);
product.value = initial;
kindPick.hidden = false;
kindPick.addEventListener("change", e => {
  showKind(e.target.value);
  product.selectedIndex = 0;
  product.dispatchEvent(new Event("change"));
});
principal.addEventListener("blur", () => {
  const value = principal.value.replaceAll(",", "").trim();
  if (/^\d{1,11}$/.test(value)) principal.value = Number(value).toLocaleString("ko-KR");
});
document.querySelector("#copy").addEventListener("click", async () => {
  const amount = (data.kind === "savings" ? "매월 " : "") + won(data.amount);
  const checked = data.checked ? "공시에서 " + rateText(data[scenario+"Rate"]) + "를 확인했습니다. " : "";
  const question = data.title + "에 대해 문의합니다. " + amount + " 기준 12개월로 계산하고 싶습니다. "
    + "AI 답변에서 " + rateText(data.aiRate) + "를 봤는데 " + checked
    + (isLoan ? "제 조건에 적용되는 금리, 보증료 및 상환 조건은 어떻게 되나요?" :
      "제게 적용되는 기본·우대금리와 각각의 충족 조건, 만기 세후 이자를 알려 주세요.");
  try {
    await navigator.clipboard.writeText(question);
    feedback.textContent = "은행에 물어볼 질문을 복사했습니다.";
  } catch {
    const field = document.createElement("textarea");
    field.value = question;
    field.setAttribute("aria-label", "은행에 물어볼 질문");
    field.style.cssText = "position:fixed;top:0;left:0;width:1px;height:1px;opacity:0";
    document.body.append(field); field.select();
    const copied = document.execCommand("copy"); field.remove();
    feedback.textContent = copied ? "은행에 물어볼 질문을 복사했습니다." : question;
    document.querySelector("#copy").focus();
  }
});
const dialog = document.querySelector("#maturity-dialog");
const dateField = document.querySelector("#maturity-date");
if (dialog) {
  document.querySelector("#maturity").addEventListener("click", () => {
    if (!dateField.value) {
      const d = new Date();
      const month = d.getMonth();
      d.setFullYear(d.getFullYear() + 1);
      if (d.getMonth() !== month) d.setDate(0);
      dateField.value = [d.getFullYear(), String(d.getMonth()+1).padStart(2,"0"), String(d.getDate()).padStart(2,"0")].join("-");
    }
    dialog.showModal();
  });
  document.querySelector("#close-dialog").addEventListener("click", () => dialog.close());
  document.querySelector("#calendar-form").addEventListener("submit", e => {
    e.preventDefault();
    if (!dateField.value) return;
    const date = dateField.value.replaceAll("-", "");
    const stamp = new Date().toISOString().replaceAll("-", "").replaceAll(":", "").replace(/\.\d{3}/, "");
    const content = ["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Nae-ija//Maturity Reminder//KO","BEGIN:VEVENT",
      "UID:"+Date.now()+"@nae-ija.local","DTSTAMP:"+stamp,"DTSTART;VALUE=DATE:"+date,
      "SUMMARY:예적금 만기일 확인","END:VEVENT","END:VCALENDAR",""].join("\r\n");
    const url = URL.createObjectURL(new Blob([content], {type:"text/calendar;charset=utf-8"}));
    const a = document.createElement("a"); a.href=url; a.download="nae-ija-maturity.ics";
    document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url),1000);
    dialog.close(); feedback.textContent = "일정 파일을 내려받았습니다. 캘린더에서 열어 등록해 주세요.";
  });
}
draw(true);

// 첫 화면의 이번 주 한 줄. 공시 조회를 기다리지 않도록 화면을 연 뒤에 채운다.
const weekSentence = document.querySelector("#week-sentence");
if (weekSentence) {
  fetch("/week/summary", {cache: "no-store"})
    .then(r => r.ok ? r.json() : null)
    .then(body => { if (body && body.sentence) weekSentence.textContent = body.sentence; })
    .catch(() => {}); // 실패하면 링크만 남긴다.
}

// 링크 공유. 공유 창이 없으면 주소를 복사한다.
const shareButton = document.querySelector("#share");
shareButton.addEventListener("click", async () => {
  const url = new URL(shareButton.dataset.path, location.origin).href;
  if (navigator.share) {
    try {
      await navigator.share({title: shareButton.dataset.title, url});
      return;
    } catch (e) {
      if (e.name === "AbortError") return; // 사용자가 공유를 취소했다.
    }
  }
  try {
    await navigator.clipboard.writeText(url);
    feedback.textContent = "주소를 복사했습니다. 원하는 곳에 붙여 넣어 주세요.";
  } catch {
    feedback.textContent = "주소를 복사하지 못했습니다. " + url;
  }
});
