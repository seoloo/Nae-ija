// 이자는 서버가 Decimal로 계산한다. 여기서는 월세를 움직일 때 두 이자와 크기만 견준다.
const data = JSON.parse(document.querySelector("#visual-data").textContent);
const $ = selector => document.querySelector(selector);
const NAMES = {jeonse: "전세", wolse: "월세", same: "차이 없음"};
const story = $("#story"), ruler = $("#ruler"), range = $("#rent-range"), feedback = $("#feedback"), shareButton = $("#share");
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

function draw() {
  const ai = pick(data.ai), fss = data.fss === null ? null : pick(data.fss);
  const flipped = fss !== null && ai !== fss && ai !== "same" && fss !== "same";
  if (fss !== null) {
    story.dataset.state = flipped ? "flipped" : "agreed";
    $("#answer-title").textContent = flipped ? "답이 뒤집힙니다" : ai === fss ? "두 금리의 답이 같아요" : "뒤집히기 직전이에요";
    $('[data-pick-of="fss"]').textContent = NAMES[fss];
    $('[data-row="fss"]').dataset.pick = fss;
  }
  $('[data-pick-of="ai"]').textContent = NAMES[ai];
  $('[data-row="ai"]').dataset.pick = ai;
  document.querySelectorAll("[data-rent]").forEach(node => { node.textContent = won(data.rent); });
  $("#rent-now").textContent = "월세 " + kwon(data.rent);
  $("#even-rate").textContent = rateText(evenRate());
  const position = (data.rent - range.min) / (range.max - range.min) * 100;
  ruler.style.setProperty("--rent", Math.max(0, Math.min(100, position)) + "%");
  range.setAttribute("aria-valuetext", "월세 " + kwon(data.rent) + (fss === null ? "" : flipped ? ", 답이 뒤집힘" : ", 답이 같음"));
}

range.hidden = $("#rent-range-label").hidden = false;
range.addEventListener("input", () => { data.rent = Number(range.value); draw(); });
range.addEventListener("change", () => {
  shareButton.dataset.path = data.base + data.rent;
  $("#rent").value = data.rent.toLocaleString("ko-KR");
  document.dispatchEvent(new CustomEvent("rentchange", {detail: data.rent}));
});

const form = $(".input-form"), submit = form.querySelector('[type="submit"]'), submitText = submit.textContent;
form.addEventListener("submit", e => {
  if (submit.disabled) { e.preventDefault(); return; }
  submit.disabled = true;
  submit.textContent = "공시 확인 중";
});
addEventListener("pageshow", () => { submit.disabled = false; submit.textContent = submitText; });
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
  + `월세 ${kwon(data.rent)}과 비교 중이라 제 금리가 ${rateText(evenRate())}보다 낮은지가 중요합니다. `
  + "제 소득과 신용으로 적용되는 금리와 매달 이자, 보증료, 우대조건, 대출이 나오지 않는 경우를 알려 주세요.",
  "은행에 물어볼 질문을 복사했습니다."));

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
  copy(url, "주소를 복사했습니다. 원하는 곳에 붙여 넣어 주세요.");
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
    "SUMMARY:집 계약일", "DESCRIPTION:도장 찍기 전에 내 전세대출 금리와 월세를 다시 견줘 보세요.",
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
