// 관심 상품을 이 기기에만 저장한다.
// 공시 금리와 공시로 계산한 이자는 약관상 저장할 수 없으므로 FIELDS에 있는 값만 남긴다.
(() => {
  const KEY = "nae-ija:saved:v1";
  const MAX = 10;
  const FIELDS = ["kind", "slug", "name", "amount", "rate", "label", "week", "interest"];
  const KINDS = ["deposit", "savings", "loan"];

  let store;
  try {
    store = window.localStorage;
    store.getItem(KEY);
  } catch {
    return; // 저장 공간을 쓸 수 없으면 저장 기능을 보여 주지 않는다.
  }

  const isInt = (n, min, max) => Number.isInteger(n) && n >= min && n <= max;
  const valid = item => Boolean(item)
    && KINDS.includes(item.kind)
    && typeof item.slug === "string" && /^[a-z0-9-]{1,60}$/.test(item.slug)
    && typeof item.name === "string" && item.name.length <= 100
    && isInt(item.amount, 1, 1e10)
    && typeof item.rate === "string" && /^\d{1,3}(\.\d{1,6})?$/.test(item.rate)
    && typeof item.label === "string" && item.label.length <= 10
    && typeof item.week === "string" && /^\d{4}-\d{2}-\d{2}$/.test(item.week)
    && isInt(item.interest, 0, 1e11)
    // rent는 전세·월세 화면에서 저장한 상품에만 있다.
    && (item.rent === undefined || (item.kind === "loan" && isInt(item.rent, 1, 1e8)));
  const pick = item => Object.fromEntries([...FIELDS, ...(item.rent === undefined ? [] : ["rent"])].map(field => [field, item[field]]));
  const same = (a, b) => a.kind === b.kind && a.slug === b.slug && a.rent === b.rent;

  function read() {
    try {
      const list = JSON.parse(store.getItem(KEY));
      return Array.isArray(list) ? list.filter(valid).slice(0, MAX).map(pick) : [];
    } catch {
      return [];
    }
  }

  function write(list) {
    try {
      store.setItem(KEY, JSON.stringify(list.map(pick)));
      return true;
    } catch {
      return false;
    }
  }

  const remove = item => write(read().filter(other => !same(other, item)));

  const won = n => n.toLocaleString("ko-KR") + "원";
  function koreanWon(n) {
    if (n < 10000 || n % 10000) return won(n);
    const man = n / 10000, eok = Math.floor(man / 10000), rest = man % 10000;
    const parts = [];
    if (eok) parts.push(eok.toLocaleString("ko-KR") + "억");
    if (rest) parts.push(rest.toLocaleString("ko-KR") + "만");
    return parts.join(" ") + " 원";
  }
  const rateText = r => Number(r).toLocaleString("ko-KR", {minimumFractionDigits: 2, maximumFractionDigits: 6}) + "%";
  const weekText = w => Number(w.slice(5, 7)) + "월 " + Number(w.slice(8, 10)) + "일 주";

  // 저장한 값과 지금 값을 견준 한 줄. now가 없으면 조회에 실패한 것이다.
  function compareText(item, now) {
    const kinds = now && now.rate_label !== item.label;
    const then = "저장할 때 " + (kinds ? item.label + " " : "") + rateText(item.rate) + " (" + weekText(item.week) + ")";
    if (!now) return then + " · 지금 금리를 불러오지 못했습니다";
    if (now.origin === "manual") return then + " · 이번 주 답변에서는 확인되지 않음";
    if (now.week <= item.week) return then + " · 아직 새 측정이 없습니다";
    const current = then + " → 지금 " + (kinds ? now.rate_label + " " : "") + rateText(now.rate)
      + " (" + weekText(now.week) + (now.stale ? ", 갱신 전" : "") + ")";
    if (kinds) return current + ", 금리 종류가 달라 이자 변화는 계산하지 않음";
    const change = now.interest - item.interest;
    if (Number(now.rate) === Number(item.rate)) return current + ", 금리 변화 없음";
    if (change === 0) return current + ", AI 금리 기준 1년 이자 변화 없음";
    return current + ", AI 금리 기준 1년 이자 " + won(Math.abs(change)) + (change > 0 ? " 증가" : " 감소");
  }

  // 월세와 견준 답이 새 AI 금리에서 바뀌었는지. 1년 이자와 1년 월세를 견준다.
  function choiceText(item, now) {
    const answer = interest => interest === item.rent * 12 ? "같음" : interest < item.rent * 12 ? "전세" : "월세";
    const before = answer(item.interest), after = now && now.origin !== "manual" ? answer(now.interest) : before;
    return " · AI 금리로 덜 드는 쪽 " + (before === after ? before : before + " → " + after);
  }

  async function current(item) {
    try {
      const response = await fetch(`/ai-interest/${item.kind}/${item.slug}/${item.amount}`, {cache: "no-store"});
      if (!response.ok) return null;
      const now = await response.json();
      return valid({...item, rate: now.rate, label: now.rate_label, week: now.week, interest: now.interest}) ? now : null;
    } catch {
      return null;
    }
  }

  // 비교 화면의 저장 버튼
  const data = document.querySelector("#saved-data");
  const button = document.querySelector("#save");
  let syncButton = () => {};
  if (data && button) {
    let item = pick(JSON.parse(data.textContent));
    // 전세·월세 화면에서 월세를 움직이면 저장할 값도 바꾼다.
    document.addEventListener("rentchange", e => { item = {...item, rent: e.detail}; syncButton(); });
    const note = document.querySelector("#save-note");
    const saved = () => read().some(other => same(other, item));
    syncButton = () => { button.textContent = saved() ? "저장한 상품 삭제" : "내 기기에 저장"; };
    button.hidden = note.hidden = false;
    button.addEventListener("click", () => {
      let message = "저장했습니다. 새 측정이 나온 뒤 다시 오면 바뀐 금리를 첫 화면에서 보여 줍니다.";
      if (saved()) {
        message = remove(item) ? "삭제했습니다." : "삭제하지 못했습니다.";
      } else if (read().length >= MAX) {
        message = `${MAX}개까지 저장할 수 있습니다. 첫 화면에서 지운 뒤 저장해 주세요.`;
      } else if (!write([...read(), item])) {
        message = "저장하지 못했습니다.";
      }
      note.textContent = message;
      syncButton();
      showList();
    });
  }

  // 첫 화면의 저장한 상품
  const section = document.querySelector("#saved");
  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function showList() {
    if (!section) return;
    const items = read();
    const list = section.querySelector("ul");
    section.hidden = !items.length;
    list.replaceChildren(...items.map(item => {
      const row = element("li");
      const amount = (item.kind === "savings" ? "매달 " : "") + koreanWon(item.amount)
        + (item.rent === undefined ? "" : " 대출 · 월세 " + koreanWon(item.rent) + "과 비교");
      const status = element("p", "저장할 때 " + rateText(item.rate) + " (" + weekText(item.week) + ")", "saved-status");
      status.setAttribute("aria-live", "polite");
      const link = element("a", "상품 보기");
      link.href = item.rent === undefined ? `/${item.kind}/${item.slug}/${item.amount}` : `/jeonse/${item.slug}/${item.amount}/${item.rent}`;
      const drop = element("button", "삭제", "secondary");
      drop.type = "button";
      drop.setAttribute("aria-label", item.name + " 삭제");
      drop.addEventListener("click", () => { remove(item); showList(); syncButton(); });
      const actions = element("div", "", "saved-actions");
      actions.append(link, drop);
      row.append(element("h3", item.name), element("p", amount, "small"), status, actions);
      current(item).then(now => { status.textContent = compareText(item, now) + (item.rent === undefined ? "" : choiceText(item, now)); });
      return row;
    }));
  }

  syncButton();
  showList();
  // 뒤로 가기로 돌아오거나 다른 탭에서 바뀌면 다시 그린다.
  addEventListener("pageshow", e => { if (e.persisted) { syncButton(); showList(); } });
  addEventListener("storage", e => { if (e.key === KEY) { syncButton(); showList(); } });
})();
