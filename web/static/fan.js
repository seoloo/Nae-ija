// The server calculates every amount with Decimal. This code only illustrates it.
const data = JSON.parse(document.querySelector("#visual-data").textContent);
const sc = document.querySelector("#sc");
const feedback = document.querySelector("#feedback");
const won = n => n.toLocaleString("ko-KR") + "원";
const rateText = n => Number(n).toLocaleString("ko-KR", {minimumFractionDigits:2,maximumFractionDigits:10}) + "%";
const isLoan = data.kind === "loan";
// The slots and their initial fill are in the server HTML. Only repaint the
// fill fraction when the user switches between server-calculated scenarios.
let scenario = "low";
const still = matchMedia("(prefers-reduced-motion: reduce)");
const slots = [...sc.querySelectorAll(".note-slot")];
let sceneRevision = 0;
const clamp = value => Math.max(0, Math.min(1, value));
function paintNotes(total) {
  slots.forEach(slot => {
    const capacity = Number(slot.dataset.capacity);
    const filled = clamp((total - Number(slot.dataset.start)) / capacity);
    slot.style.setProperty("--filled", String(filled));
    slot.dataset.empty = String(filled === 0);
  });
}
function setNotes(total, first = false) {
  const revision = ++sceneRevision;
  if (first && data.checked && total !== data.ai && !still.matches) {
    // First show the AI amount, then reveal the empty part at its fixed place.
    sc.classList.add("is-preparing");
    paintNotes(data.ai);
    requestAnimationFrame(() => requestAnimationFrame(() => {
      if (revision !== sceneRevision) return;
      sc.classList.remove("is-preparing");
      paintNotes(total);
    }));
  } else {
    sc.classList.remove("is-preparing");
    paintNotes(total);
  }
}
still.addEventListener("change", () => setNotes(data[scenario]));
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

  document.querySelectorAll("[data-scenario]").forEach(b => {
    const on = b.dataset.scenario === scenario;
    b.setAttribute("aria-checked", String(on));
    b.tabIndex = on ? 0 : -1;
  });
  const caption = document.querySelector("#scene-caption");
  caption.textContent = !data.checked ? "AI 금리로 계산한 지폐"
    : total < data.ai ? (isLoan ? "빈 자리 · 덜 내는 이자" : "빈 자리 · 못 받는 이자")
    : total > data.ai ? (isLoan ? "추가 지폐 · 더 내는 이자" : "추가 지폐 · 더 받는 이자")
    : "차이 없이 모두 채웠어요";
  setNotes(total, first);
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
    const page = new URL(document.querySelector("#share").dataset.path, location.origin).href;
    const content = ["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Nae-ija//Maturity Reminder//KO","BEGIN:VEVENT",
      "UID:"+Date.now()+"@nae-ija.local","DTSTAMP:"+stamp,"DTSTART;VALUE=DATE:"+date,
      "SUMMARY:예적금 만기일 확인","DESCRIPTION:AI에게 금리를 물었다면 가입 전에 공시와 견줘 보세요.","URL:"+page,
      // 종일 일정은 0시에 시작하므로 4시간 전은 만기 전날 저녁 8시다.
      "BEGIN:VALARM","ACTION:DISPLAY","DESCRIPTION:내일 예적금이 만기입니다","TRIGGER:-PT4H","END:VALARM","END:VEVENT","END:VCALENDAR",""].join("\r\n");
    const url = URL.createObjectURL(new Blob([content], {type:"text/calendar;charset=utf-8"}));
    const a = document.createElement("a"); a.href=url; a.download="nae-ija-maturity.ics";
    document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url),1000);
    dialog.close(); feedback.textContent = "일정 파일을 내려받았습니다. 캘린더에서 열어 등록해 주세요.";
  });
}
draw(true);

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
