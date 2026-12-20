(() => {
  const CATS = ["飲料店", "餐廳", "超商", "網購", "信用卡支付", "量販百貨", "生活旅遊"];
  const REGIONS = ["全台灣", "北部", "中部", "南部", "東部", "離島"];
  const WEEK = "日一二三四五六";
  // ⚠️ 下面這些規則星歷 App 也有一份（~/專案/個人總覽/Overview/Models/Deals.swift 的 DealsMath），改一邊要改兩邊
  const SOON_DAYS = 2; // 今天、明天、後天截止算「快截止」
  const $ = (id) => document.getElementById(id);
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
  };

  const state = {
    region: store.get("region", "全台灣"),
    cat: "全部",
    q: "",
    favs: new Set(store.get("favs", [])),
    deals: [],
    updated: "",
  };
  if (!REGIONS.includes(state.region)) state.region = "全台灣";

  // 一律用台灣時間算今天，人在國外打開也不會錯一天
  function taipeiToday() {
    const p = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Taipei", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
    return p; // YYYY-MM-DD
  }
  const dayNum = (s) => Math.round(Date.parse(s + "T00:00:00Z") / 86400000);
  const md = (s) => `${+s.slice(5, 7)}/${+s.slice(8, 10)}`;

  function isLocal(d) { return state.region !== "全台灣" && d.regions.includes(state.region); }
  function inRegion(d) {
    if (state.region === "全台灣") return true;
    return d.regions.includes("全台") || d.regions.includes(state.region);
  }
  function matchQ(d) {
    if (!state.q) return true;
    const q = state.q.toLowerCase().replace(/\s+/g, "");
    return (d.merchant + d.deal + d.tag + (d.place || "")).toLowerCase().replace(/\s+/g, "").includes(q);
  }

  function classify() {
    const today = dayNum(taipeiToday());
    const live = [], upcoming = [];
    for (const d of state.deals) {
      const end = dayNum(d.end);
      if (end < today) continue; // 過期自動藏
      const left = end - today;
      const item = Object.assign({}, d, { left, notYet: d.start && dayNum(d.start) > today });
      (item.notYet ? upcoming : live).push(item);
    }
    return { live, upcoming };
  }

  function sortDeals(arr) {
    return arr.sort((a, b) =>
      (isLocal(b) - isLocal(a)) || (a.left - b.left) || (CATS.indexOf(a.category) - CATS.indexOf(b.category)) || a.merchant.localeCompare(b.merchant, "zh-Hant"));
  }

  function render() {
    const { live, upcoming } = classify();
    const regional = live.filter(inRegion);
    const soonCount = regional.filter((d) => d.left <= SOON_DAYS).length;
    $("summary").innerHTML = state.deals.length
      ? `今日共 <b>${regional.length}</b> 個優惠，<b class="hot">${soonCount}</b> 個快截止`
      : "今天還沒有資料";

    renderChips(regional, upcoming.filter(inRegion));

    const pick = (d) => inRegion(d) && matchQ(d) &&
      (state.cat === "全部" || (state.cat === "收藏" ? state.favs.has(d.id) : d.category === state.cat));
    const shown = sortDeals(live.filter(pick));
    const soon = shown.filter((d) => d.left <= SOON_DAYS);
    const rest = shown.filter((d) => d.left > SOON_DAYS);
    const later = upcoming.filter(pick).sort((a, b) => a.start.localeCompare(b.start));

    const list = $("list");
    list.textContent = "";
    if (soon.length) section(list, "快截止", soon, true);
    if (rest.length) section(list, soon.length ? "其他優惠" : "今日優惠", rest);
    if (later.length) section(list, "還沒開始", later);
    if (!soon.length && !rest.length && !later.length) {
      const e = document.createElement("p");
      e.className = "empty";
      e.textContent = state.cat === "收藏" ? "還沒有收藏，點愛心就會出現在這裡" : state.q ? `找不到「${state.q}」的優惠` : "這裡今天沒有優惠";
      list.append(e);
    }
  }

  function section(list, title, arr, hot) {
    const h = document.createElement("h2");
    h.className = "sec" + (hot ? " hot" : "");
    h.innerHTML = `<span></span><span class="n">${arr.length}</span>`;
    h.firstChild.textContent = title;
    list.append(h);
    for (const d of arr) list.append(card(d));
  }

  function card(d) {
    const el = $("cardTpl").content.firstElementChild.cloneNode(true);
    el.dataset.cat = d.category;
    if (isLocal(d)) el.classList.add("local");
    const tag = el.querySelector(".tag");
    tag.textContent = d.tag;
    if (d.tag.length > 6) tag.classList.add("xs"); else if (d.tag.length > 4) tag.classList.add("s");
    el.querySelector(".merchant").textContent = d.merchant;
    el.querySelector(".deal").textContent = d.deal;

    const end = el.querySelector(".end");
    if (d.notYet) { end.textContent = `${md(d.start)} 開始・${md(d.end)} 截止`; end.className = "end later"; }
    else if (d.left === 0) { end.textContent = "今天截止"; end.className = "end today"; }
    else if (d.left === 1) { end.textContent = "明天截止"; end.className = "end soon"; }
    else if (d.left <= SOON_DAYS) { end.textContent = `${md(d.end)}（週${WEEK[new Date(d.end + "T04:00:00Z").getUTCDay()]}）截止`; end.className = "end soon"; }
    else end.textContent = `${md(d.end)} 截止`;

    const area = el.querySelector(".area");
    if (d.regions.includes("全台")) area.textContent = "全台";
    else { area.textContent = (d.place ? d.place + "・" : "") + d.regions.join("、"); if (isLocal(d)) area.classList.add("local"); }
    el.querySelector(".cat").textContent = d.category;

    if (d.code) {
      const b = el.querySelector(".code");
      b.hidden = false;
      b.textContent = d.code;
      b.addEventListener("click", () => copy(d.code, b));
    }
    const src = el.querySelector(".src");
    src.href = d.source;
    src.textContent = "看原文（" + (d.source_name || "來源") + "）";
    if (d.link) { const o = el.querySelector(".official"); o.hidden = false; o.href = d.link; }

    const fav = el.querySelector(".fav");
    fav.setAttribute("aria-pressed", state.favs.has(d.id));
    fav.addEventListener("click", () => {
      state.favs.has(d.id) ? state.favs.delete(d.id) : state.favs.add(d.id);
      store.set("favs", [...state.favs]);
      if (state.cat === "收藏") render();
      else { fav.setAttribute("aria-pressed", state.favs.has(d.id)); renderChips(); }
    });
    return el;
  }

  let lastChipArgs = null;
  function renderChips(regional, up) {
    if (regional) lastChipArgs = [regional, up]; else [regional, up] = lastChipArgs || [[], []];
    const all = regional.concat(up);
    const count = (c) => all.filter((d) => d.category === c).length;
    const favN = all.filter((d) => state.favs.has(d.id)).length;
    const items = [["全部", regional.length], ["收藏", favN]].concat(CATS.map((c) => [c, count(c)]));
    const nav = $("chips");
    nav.textContent = "";
    for (const [name, n] of items) {
      const b = document.createElement("button");
      b.setAttribute("aria-pressed", state.cat === name);
      b.innerHTML = `<span></span><span class="n">${n}</span>`;
      b.firstChild.textContent = name;
      b.addEventListener("click", () => { state.cat = name; render(); window.scrollTo({ top: 0 }); });
      nav.append(b);
    }
  }

  function renderRegionMenu() {
    const m = $("regionMenu");
    m.textContent = "";
    for (const r of REGIONS) {
      const b = document.createElement("button");
      b.textContent = r;
      b.setAttribute("aria-pressed", r === state.region);
      b.addEventListener("click", () => {
        state.region = r;
        store.set("region", r);
        $("regionName").textContent = r;
        toggleMenu(false);
        render();
      });
      m.append(b);
    }
  }
  function toggleMenu(open) {
    const m = $("regionMenu");
    m.hidden = !open;
    $("regionBtn").setAttribute("aria-expanded", open);
    if (open) renderRegionMenu();
  }

  async function copy(text, btn) {
    try { await navigator.clipboard.writeText(text); }
    catch {
      const t = document.createElement("textarea");
      t.value = text; document.body.append(t); t.select(); document.execCommand("copy"); t.remove();
    }
    btn.classList.add("done");
    toast(`已複製 ${text}`);
    setTimeout(() => btn.classList.remove("done"), 1800);
  }
  let toastTimer;
  function toast(msg) {
    const t = $("toast");
    t.textContent = msg; t.classList.add("show");
    clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove("show"), 1600);
  }

  function setHeader() {
    const t = taipeiToday();
    const d = new Date(t + "T12:00:00+08:00");
    $("today").textContent = `${+t.slice(5, 7)} 月 ${+t.slice(8, 10)} 日　星期${WEEK[d.getUTCDay()]}`;
    $("regionName").textContent = state.region;
    if (state.updated) {
      const u = new Date(state.updated);
      const f = new Intl.DateTimeFormat("zh-TW", { timeZone: "Asia/Taipei", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false }).format(u);
      $("updated").textContent = `最後更新 ${f}，每天早上 8:30 更新`;
    }
  }

  async function load() {
    try {
      const r = await fetch("data/deals.json?t=" + Date.now(), { cache: "no-store" });
      const j = await r.json();
      state.deals = j.deals || [];
      state.updated = j.updated;
    } catch {
      $("summary").textContent = "讀不到資料，請稍後再開";
    }
    setHeader();
    render();
  }

  // 加入主畫面
  function setupInstall() {
    if (store.get("installDismissed", false)) return;
    const standalone = matchMedia("(display-mode: standalone)").matches || navigator.standalone;
    if (standalone) return;
    const box = $("install"), txt = $("installText"), go = $("installGo");
    const ios = /iphone|ipad|ipod/i.test(navigator.userAgent);
    let deferred;
    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault(); deferred = e;
      txt.textContent = "把每日優惠放到桌面，像 App 一樣打開";
      go.hidden = false; box.hidden = false;
    });
    go.addEventListener("click", async () => { if (!deferred) return; deferred.prompt(); await deferred.userChoice; box.hidden = true; });
    if (ios) { txt.textContent = "按下方「分享」→「加入主畫面」，就能像 App 一樣從桌面打開"; box.hidden = false; }
    $("installClose").addEventListener("click", () => { box.hidden = true; store.set("installDismissed", true); });
  }

  $("regionBtn").addEventListener("click", () => toggleMenu($("regionMenu").hidden));
  let qTimer;
  $("q").addEventListener("input", (e) => { clearTimeout(qTimer); qTimer = setTimeout(() => { state.q = e.target.value.trim(); render(); }, 120); });
  // 從背景切回來（例如隔天早上）重新讀資料、重算今天
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") load(); });

  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
  setupInstall();
  setHeader();
  load();
})();
