// app.js — финальная исправленная версия (логин работает + дома не ломаются)

let autoReloadPaused = false;

if (typeof mapgl === "undefined") {
  alert("MapGL не загрузился. Проверь подключение https://mapgl.2gis.com/api/js/v1 и ключ DG_KEY в index.html");
  throw new Error("mapgl is undefined");
}

const map = new mapgl.Map("map", {
  key: window.DG_KEY,
  center: [37.6176, 55.7558],
  zoom: 11,
});

const CLUSTER_COLORS = {
  0: "#2ecc71",
  1: "#f1c40f",
  2: "#e74c3c",
  null: "#95a5a6",
};

const radiusSelect = document.getElementById("radius");
const reloadBtn = document.getElementById("reload");
const info = document.getElementById("info");

// ======================
// Search
// ======================
const searchBox = document.getElementById("searchBox");
const searchResults = document.getElementById("searchResults");

function hideSearch() {
  if (!searchResults) return;
  searchResults.style.display = "none";
  searchResults.innerHTML = "";
}

let searchTimer = null;

async function doSearch(q) {
  const url = `${window.API_BASE}/api/search?q=${encodeURIComponent(q)}&limit=10`;

  try {
    const res = await fetch(url);
    if (!res.ok) {
      hideSearch();
      return;
    }
    const data = await res.json();
    const items = data.items || [];

    if (!items.length) {
      hideSearch();
      return;
    }

    searchResults.innerHTML = items
      .map(
        (x) => `
      <div class="searchbox__item" data-unom="${x.unom}" data-lon="${x.lon}" data-lat="${x.lat}">
        <div><b>${x.address ?? "(без адреса)"}</b></div>
        <div class="searchbox__small">UNOM: ${x.unom}</div>
      </div>
    `
      )
      .join("");

    searchResults.style.display = "block";
  } catch (e) {
    hideSearch();
    console.error(e);
  }
}

if (searchBox && searchResults) {
  searchBox.addEventListener("input", () => {
    const q = searchBox.value.trim();
    clearTimeout(searchTimer);

    if (q.length < 3) {
      hideSearch();
      return;
    }

    searchTimer = setTimeout(() => doSearch(q), 250);
  });

  searchResults.addEventListener("click", (e) => {
    const item = e.target.closest(".searchbox__item");
    if (!item) return;

    const unom = Number(item.dataset.unom);
    const lon = Number(item.dataset.lon);
    const lat = Number(item.dataset.lat);

    hideSearch();
    searchBox.blur();

    resetSelection();
    map.setCenter([lon, lat]);
    map.setZoom(Math.max(map.getZoom(), 14));
    setTimeout(() => selectHouse(unom, [lon, lat]), 200);
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest(".searchbox")) hideSearch();
  });
}

// ======================
// State
// ======================
let houseMarkers = [];
let poiMarkers = [];
let houseHighlight = null;
let suppressNextMapClick = false;

let selected = { circle: null, unom: null, coords: null, cluster_id: null };

// ======================
// Utils
// ======================
function clearHouses() {
  for (const m of houseMarkers) m.destroy();
  houseMarkers = [];
}

function clearPOI() {
  for (const m of poiMarkers) m.destroy();
  poiMarkers = [];
}

function clearHighlight() {
  if (houseHighlight) {
    houseHighlight.destroy();
    houseHighlight = null;
  }
}

function clearSelection() {
  if (selected.circle) selected.circle.destroy();
  selected.circle = null;
  selected.unom = null;
  selected.coords = null;
  selected.cluster_id = null;
}

function resetSelection() {
  clearSelection();
  clearPOI();
  clearHighlight();
  autoReloadPaused = false;
  if (info) info.innerHTML = `Выбор сброшен. Кликни по дому.`;
}

function bboxFromMap() {
  const b = map.getBounds();

  // [[west,south],[east,north]]
  if (Array.isArray(b) && Array.isArray(b[0]) && Array.isArray(b[1])) {
    const west = b[0][0],
      south = b[0][1],
      east = b[1][0],
      north = b[1][1];
    return `${west},${south},${east},${north}`;
  }

  // object style
  const sw = b?.southWest || b?.sw || b?._sw;
  const ne = b?.northEast || b?.ne || b?._ne;

  if (sw && ne) {
    const west = sw.lng ?? sw.lon ?? sw[0];
    const south = sw.lat ?? sw[1];
    const east = ne.lng ?? ne.lon ?? ne[0];
    const north = ne.lat ?? ne[1];
    return `${west},${south},${east},${north}`;
  }

  // fallback
  const c = map.getCenter();
  const lon = c[0],
    lat = c[1];
  return `${lon - 0.05},${lat - 0.03},${lon + 0.05},${lat + 0.03}`;
}

function svgDataUrl(svg) {
  return "data:image/svg+xml;charset=UTF-8," + encodeURIComponent(svg);
}

function houseIcon(clusterId) {
  const cid = clusterId === null || clusterId === undefined ? null : Number(clusterId);
  const color = cid === 0 || cid === 1 || cid === 2 ? CLUSTER_COLORS[cid] : CLUSTER_COLORS[null];

  const svg = `
    <svg xmlns="http://www.w3.org/2000/svg" width="14" height="14">
      <circle cx="7" cy="7" r="5.2" fill="${color}" stroke="rgba(0,0,0,0.75)" stroke-width="1.2"/>
    </svg>
  `;
  return svgDataUrl(svg);
}

function selectedHouseIcon(clusterId) {
  const cid = clusterId === null || clusterId === undefined ? null : Number(clusterId);
  const color = cid === 0 || cid === 1 || cid === 2 ? CLUSTER_COLORS[cid] : "#000";

  const svg = `
    <svg xmlns="http://www.w3.org/2000/svg" width="22" height="22">
      <circle cx="11" cy="11" r="8.2" fill="white" stroke="${color}" stroke-width="3.2"/>
      <circle cx="11" cy="11" r="3.2" fill="${color}" opacity="0.9"/>
    </svg>
  `;
  return svgDataUrl(svg);
}

function poiIcon(kind) {
  const color = kind === "metro" ? "#3D619B" : "#EF4B4C";
  const svg = `
    <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16">
      <rect x="2" y="2" width="12" height="12" rx="4" ry="4"
            fill="${color}" stroke="rgba(0,0,0,0.65)" stroke-width="1.2"/>
    </svg>
  `;
  return svgDataUrl(svg);
}

function highlightHouse(coords, clusterId) {
  if (houseHighlight) houseHighlight.destroy();
  houseHighlight = new mapgl.Marker(map, {
    coordinates: coords,
    icon: selectedHouseIcon(clusterId),
  });
}

function makeCirclePolygon(center, radiusMeters) {
  const points = 64;
  const earth = 6371000;
  const toRad = (x) => (x * Math.PI) / 180;
  const toDeg = (x) => (x * 180) / Math.PI;

  const lat0 = toRad(center[1]);
  const lon0 = toRad(center[0]);

  const ring = [];
  for (let i = 0; i <= points; i++) {
    const brng = 2 * Math.PI * (i / points);
    const angDist = radiusMeters / earth;

    const lat = Math.asin(
      Math.sin(lat0) * Math.cos(angDist) +
        Math.cos(lat0) * Math.sin(angDist) * Math.cos(brng)
    );
    const lon =
      lon0 +
      Math.atan2(
        Math.sin(brng) * Math.sin(angDist) * Math.cos(lat0),
        Math.cos(angDist) - Math.sin(lat0) * Math.sin(lat)
      );

    ring.push([toDeg(lon), toDeg(lat)]);
  }
  return [ring];
}

function fmt(x) {
  if (x === null || x === undefined) return "—";
  if (typeof x === "number") return Math.round(x);
  return x;
}

// ======================
// Zoom logic
// ======================
function limitByZoom(z) {
  if (z < 10.5) return 300;
  if (z < 11.5) return 800;
  if (z < 12.5) return 1600;
  if (z < 13.5) return 2500;
  if (z < 14.5) return 3000;
  if (z < 15.5) return 3500;
  if (z < 16.5) return 4000;
  if (z < 17.5) return 5000;
  return 20000;
}

function filterByZoom(houses, z) {
  if (z < 12) return houses.filter((h) => h.cluster_id === 2);
  if (z < 13) return houses.filter((h) => (h.cluster_id ?? 999) >= 1);
  return houses;
}

function renderHouses(houses) {
  clearHouses();

  const z = map.getZoom();
  const filtered = filterByZoom(houses, z);
  const shown = filtered.slice(0, limitByZoom(z));

  for (const h of shown) {
    if (h.lon == null || h.lat == null) continue;

    const m = new mapgl.Marker(map, {
      coordinates: [Number(h.lon), Number(h.lat)],
      icon: houseIcon(h.cluster_id),
    });

    m.on("click", () => {
      suppressNextMapClick = true;
      selectHouse(Number(h.unom), [Number(h.lon), Number(h.lat)]);
      setTimeout(() => (suppressNextMapClick = false), 0);
    });

    houseMarkers.push(m);
  }

  if (info) {
    info.innerHTML = `
      Дома загружены: <span class="badge">${houses.length}</span><br>
      Показано на карте: <span class="badge">${shown.length}</span> (zoom ${z.toFixed(1)})<br>
      Кликни по точке, чтобы открыть карточку.
    `;
  }
}

// ======================
// Pages + sidebars
// ======================
function setSidebar(page) {
  const sHome = document.getElementById("sidebar-home");
  const sProp = document.getElementById("sidebar-propose");
  const sCab = document.getElementById("sidebar-cabinet");
  if (!sHome || !sProp || !sCab) return;

  sHome.classList.remove("sidebar--active");
  sProp.classList.remove("sidebar--active");
  sCab.classList.remove("sidebar--active");

  if (page === "home") sHome.classList.add("sidebar--active");
  if (page === "propose") sProp.classList.add("sidebar--active");
  if (page === "cabinet") sCab.classList.add("sidebar--active");

  if (page === "propose") refreshMyProposals();
  if (page === "cabinet") refreshProfile();
}

function showPage(page) {
  document.querySelectorAll(".page").forEach((p) => p.classList.remove("page--active"));
  document.getElementById("page-" + page)?.classList.add("page--active");

  document.querySelectorAll(".nav__btn").forEach((b) => b.classList.remove("nav__btn--active"));
  document.querySelector(`.nav__btn[data-page="${page}"]`)?.classList.add("nav__btn--active");

  setSidebar(page);

  if (page === "cabinet") refreshCabinet();
  if (page === "propose") {
    refreshProposeGate();
    refreshMyProposals();
  }
}

document.querySelectorAll(".nav__btn").forEach((btn) => {
  btn.addEventListener("click", () => showPage(btn.dataset.page));
});

// ======================
// API helpers
// ======================
function withTimeout(ms = 10000) {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), ms);
  return { signal: ctrl.signal, done: () => clearTimeout(t) };
}

async function safeJson(res) {
  const ct = (res.headers.get("content-type") || "").toLowerCase();
  const txt = await res.text();
  if (ct.includes("application/json")) {
    try {
      return JSON.parse(txt);
    } catch {
      return { error: txt || "Invalid JSON" };
    }
  }
  return { error: txt || `HTTP ${res.status}` };
}

async function apiGet(path) {
  const { signal, done } = withTimeout(10000);
  try {
    const res = await fetch(window.API_BASE + path, { credentials: "include", signal });
    const data = await safeJson(res);
    return { ok: res.ok, status: res.status, data };
  } catch (e) {
    return { ok: false, status: 0, data: { error: e.name === "AbortError" ? "Timeout" : String(e) } };
  } finally {
    done();
  }
}

async function apiPost(path, body) {
  const { signal, done } = withTimeout(10000);
  try {
    const res = await fetch(window.API_BASE + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      body: JSON.stringify(body),
      signal,
    });
    const data = await safeJson(res);
    return { ok: res.ok, status: res.status, data };
  } catch (e) {
    return { ok: false, status: 0, data: { error: e.name === "AbortError" ? "Timeout" : String(e) } };
  } finally {
    done();
  }
}

// ======================
// Houses API calls
// ======================
async function loadHouses({ keepSelection = true } = {}) {
  if (info) info.innerHTML = `Загружаю дома…`;

  const bbox = bboxFromMap();
  const url = `${window.API_BASE}/api/houses?bbox=${encodeURIComponent(bbox)}&limit=20000`;

  try {
    const res = await fetch(url);
    if (!res.ok) {
      const t = await res.text();
      if (info) info.innerHTML = `Ошибка API /api/houses: ${res.status}<pre>${t}</pre>`;
      return;
    }

    const data = await res.json();
    window.__lastHouses = data.features || [];
    renderHouses(window.__lastHouses);

    if (keepSelection && selected.unom && selected.coords) {
      redrawSelection();
      highlightHouse(selected.coords, selected.cluster_id);
    }
  } catch (e) {
    if (info) info.innerHTML = `Ошибка сети: <pre>${String(e)}</pre>`;
  }
}

function redrawSelection() {
  if (!selected.unom || !selected.coords) return;
  const radius = Number(radiusSelect?.value || 500);

  if (selected.circle) selected.circle.destroy();
  selected.circle = new mapgl.Polygon(map, {
    coordinates: makeCirclePolygon(selected.coords, radius),
  });
}

async function selectHouse(unom, coords) {
  autoReloadPaused = true;

  clearPOI();
  clearSelection();
  clearHighlight();

  selected.unom = unom;
  selected.coords = coords;

  const radius = Number(radiusSelect?.value || 500);

  selected.circle = new mapgl.Polygon(map, {
    coordinates: makeCirclePolygon(coords, radius),
  });

  const url = `${window.API_BASE}/api/house/${unom}?radius=${radius}`;

  try {
    const res = await fetch(url);
    if (!res.ok) {
      const t = await res.text();
      if (info) info.innerHTML = `Ошибка API: ${res.status}<pre>${t}</pre>`;
      return;
    }

    const data = await res.json();
    if (data.error) {
      if (info) info.innerHTML = `Ошибка: ${data.error}`;
      return;
    }

    const h = data.house || {};
    const feat = data.features || {};
    const stops = data.stops || [];
    const metro = data.metro || [];

    selected.cluster_id = feat.cluster_id ?? null;
    highlightHouse(coords, selected.cluster_id);

    for (const s of stops.slice(0, 50)) {
      if (s.lon == null || s.lat == null) continue;
      poiMarkers.push(new mapgl.Marker(map, { coordinates: [s.lon, s.lat], icon: poiIcon("stop") }));
    }

    for (const st of metro.slice(0, 30)) {
      if (st.lon == null || st.lat == null) continue;
      poiMarkers.push(new mapgl.Marker(map, { coordinates: [st.lon, st.lat], icon: poiIcon("metro") }));
    }

    if (info) {
      info.innerHTML = `
        <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
          <span class="badge">UNOM</span> ${h.unom ?? unom}
          <span class="badge">Кластер</span> ${feat.cluster_id ?? "—"}
        </div>

        <div style="margin-top:6px; color:#475569;">
          ${h.address ?? ""}
        </div>

        <div style="margin-top:10px; display:grid; grid-template-columns:1fr 1fr; gap:10px;">
          <div style="background:rgba(61,97,155,.10); padding:10px; border-radius:12px;">
            <div style="font-weight:800; margin-bottom:6px;">Наземный транспорт</div>
            <div>До ближайшей остановки: <b>${fmt(feat.dist_stop_m)}</b> м</div>
            <div>Остановок 500 м: <b>${fmt(feat.stops_500)}</b></div>
            <div>Остановок 1000 м: <b>${fmt(feat.stops_1000)}</b></div>
          </div>

          <div style="background:rgba(61,97,155,.10); padding:10px; border-radius:12px;">
            <div style="font-weight:800; margin-bottom:6px;">Метро</div>
            <div>До ближайшего метро: <b>${fmt(feat.dist_metro_m)}</b> м</div>
            <div>Станций в радиусе: <b>${metro.length}</b></div>
          </div>
        </div>

        <div style="margin-top:12px;">
          <div style="font-weight:800; margin-bottom:6px;">
            Остановки наземного транспорта
          </div>
          <div style="max-height:220px; overflow:auto; background:#fff; border-radius:12px; padding:8px;">
            ${
              stops.length
                ? stops.slice(0, 20).map(s => `
                  <div style="display:flex; justify-content:space-between; padding:6px 4px; border-bottom:1px solid rgba(0,0,0,.06);">
                    <div>${s.name ?? "(без названия)"}</div>
                    <div style="color:#475569;">${Math.round(s.dist_m)} м</div>
                  </div>
                `).join("")
                : `<div class="muted">Нет остановок в радиусе</div>`
            }
          </div>
        </div>

        <div style="margin-top:12px;">
          <div style="font-weight:800; margin-bottom:6px;">Метро</div>
          <div style="max-height:200px; overflow:auto; background:#fff; border-radius:12px; padding:8px;">
            ${
              metro.length
                ? metro.slice(0, 10).map(m => `
                  <div style="display:flex; justify-content:space-between; padding:6px 4px; border-bottom:1px solid rgba(0,0,0,.06);">
                    <div>
                      ${m.name ?? "(без названия)"}
                      ${m.line ? `<span class="muted">(${m.line})</span>` : ""}
                    </div>
                    <div class="muted">${Math.round(m.dist_m)} м</div>
                  </div>
                `).join("")
                : `<div class="muted">Нет метро в радиусе</div>`
            }
          </div>
        </div>
      `;
    }
  } catch (e) {
    if (info) info.innerHTML = `Ошибка сети при загрузке карточки.<pre>${String(e)}</pre>`;
  }
}

// ======================
// Map events
// ======================
reloadBtn?.addEventListener("click", () => loadHouses({ keepSelection: true }));

radiusSelect?.addEventListener("change", () => {
  if (selected.unom && selected.coords) selectHouse(selected.unom, selected.coords);
});

// moveend: грузим, но НЕ когда выбран дом
let moveTimer = null;
map.on("moveend", () => {
  if (autoReloadPaused) return;
  clearTimeout(moveTimer);
  moveTimer = setTimeout(() => loadHouses({ keepSelection: true }), 250);
});

// zoomend: перерисуем из кеша
map.on("zoomend", () => {
  if (!window.__lastHouses) return;
  renderHouses(window.__lastHouses);
});

// клик по пустой карте = сброс выбора
map.on("click", () => {
  if (suppressNextMapClick) return;
  if (selected.unom) resetSelection();
});

// ======================
// Auth + cabinet + propose
// ======================
async function refreshCabinet() {
  const cabBody = document.getElementById("cabBody");
  const cabSubtitle = document.getElementById("cabSubtitle");
  if (!cabBody) return;

  const me = await apiGet("/api/me");
  const user = me.ok ? me.data.user : null;

  if (!user) {
    if (cabSubtitle) cabSubtitle.textContent = "Войдите или зарегистрируйтесь, чтобы отправлять заявки и видеть историю.";
    cabBody.innerHTML = `
      <div class="grid2">
        <label class="formfield">
          <div class="formfield__label">Email</div>
          <input id="authEmail" class="input" placeholder="you@mail.com">
        </label>
        <label class="formfield">
          <div class="formfield__label">Пароль</div>
          <input id="authPass" class="input" type="password" placeholder="минимум 6 символов">
        </label>
      </div>

      <div style="margin-top:12px; display:flex; gap:10px; align-items:center;">
        <button id="btnLogin" class="btn btn--primary">Войти</button>
        <button id="btnReg" class="btn">Регистрация</button>
        <div id="authStatus" class="muted"></div>
      </div>
    `;

    const status = document.getElementById("authStatus");

    document.getElementById("btnLogin").onclick = async () => {
      status.textContent = "Вход…";
      const email = document.getElementById("authEmail").value.trim();
      const password = document.getElementById("authPass").value;

      const r = await apiPost("/api/auth/login", { email, password });
      if (!r.ok) {
        status.textContent = r.data.error || "Ошибка входа";
        return;
      }

      // остаёмся на странице "cabinet"
      status.textContent = "Готово ✅";

      // ВАЖНО: даём браузеру шанс записать cookie, потом проверяем /api/me
      await new Promise((resolve) => setTimeout(resolve, 80));

      await refreshCabinet();
      await refreshProfile();
      await refreshProposeGate();
      await refreshMyProposals();
    };

    document.getElementById("btnReg").onclick = async () => {
      status.textContent = "Регистрация…";
      const email = document.getElementById("authEmail").value.trim();
      const password = document.getElementById("authPass").value;
      const r = await apiPost("/api/auth/register", { email, password });
      status.textContent = r.ok
        ? "Пользователь создан ✅ Теперь нажмите «Войти»."
        : (r.data.error || "Ошибка регистрации");
    };

    await refreshProposeGate();
    return;
  }

  if (cabSubtitle) cabSubtitle.textContent = `Вы вошли как ${user.email}`;

  cabBody.innerHTML = `
    <div class="cabinet-card">

      <div class="cabinet-head">
        <div>
          <div class="cabinet-title">Аккаунт</div>
          <div class="cabinet-sub">Вы вошли как</div>
        </div>

        <button id="btnLogout" class="btn btn--ghost">Выйти</button>
      </div>

      <div class="cabinet-info">
        <div class="cabinet-row">
          <div class="cabinet-label">Email</div>
          <div class="cabinet-value">${user.email}</div>
        </div>

        <div class="cabinet-row">
          <div class="cabinet-label">ID пользователя</div>
          <div class="cabinet-value">${user.id}</div>
        </div>
      </div>

      <div class="cabinet-actions">
        <div class="cabinet-actions__title">Возможности</div>

        <ul class="cabinet-actions__list">
          <li>📍 Просмотр жилых домов и транспортной доступности</li>
          <li>🚌 Просмотр остановок и станций метро в радиусе</li>
          <li>✉️ Отправка заявок на добавление остановок</li>
          <li>📄 Просмотр и управление своими заявками</li>
        </ul>
      </div>

    </div>
  `;


  document.getElementById("btnLogout").onclick = async () => {
    await apiPost("/api/logout", {});
    await refreshCabinet();
    await refreshProposeGate();
    await refreshProfile();
    showPage("home");
  };

  await refreshProposeGate();
}

async function refreshProposeGate() {
  const gate = document.getElementById("propGate");
  const wrap = document.getElementById("propFormWrap");
  const goCab = document.getElementById("goCabinet");
  if (!gate || !wrap) return;

  const me = await apiGet("/api/me");
  const user = me.ok ? me.data.user : null;
  const authed = !!user;

  gate.style.display = authed ? "none" : "block";
  wrap.style.display = authed ? "block" : "none";

  if (goCab) goCab.onclick = () => showPage("cabinet");
}

const propSend = document.getElementById("propSend");
if (propSend) {
  propSend.addEventListener("click", async () => {
    const status = document.getElementById("propStatus");
    if (status) status.textContent = "Отправка…";

    const me = await apiGet("/api/me");
    const user = me.ok ? me.data.user : null;

    if (!user) {
      if (status) status.textContent = "Нужно войти в личный кабинет.";
      await refreshProposeGate();
      showPage("cabinet");
      return;
    }

    const name = document.getElementById("propName").value.trim();
    const kind = document.getElementById("propType").value;
    const lon = document.getElementById("propLon").value;
    const lat = document.getElementById("propLat").value;
    const comment = document.getElementById("propComment").value.trim();

    const r = await apiPost("/api/proposals", { name, kind, lon, lat, comment });
    if (status) status.textContent = r.ok ? "Заявка отправлена ✅" : (r.data.error || "Ошибка");

    if (r.ok) {
      document.getElementById("propName").value = "";
      document.getElementById("propComment").value = "";
      refreshMyProposals();
    }
  });
}

async function refreshMyProposals() {
  const box = document.getElementById("propList");
  const sub = document.getElementById("propListSubtitle");
  if (!box) return;

  const me = await apiGet("/api/me");
  const user = me.ok ? me.data.user : null;

  if (!user) {
    if (sub) sub.textContent = "Войдите, чтобы видеть свои заявки.";
    box.innerHTML = `<div class="warnbox">Нужно войти в личный кабинет.</div>`;
    return;
  }

  const props = await apiGet("/api/proposals");
  if (!props.ok) {
    if (sub) sub.textContent = "Ошибка загрузки заявок";
    box.innerHTML = `<div class="warnbox">${props.data.error || "Ошибка"}</div>`;
    return;
  }

  const items = props.data.items || [];
  if (sub) sub.textContent = `Заявок: ${items.length}`;

  box.innerHTML = `
    <div style="background:#fff; border-radius:12px; overflow:hidden;">
      ${
        items.length ? items.map(p => `
          <div style="padding:10px 12px; border-bottom:1px solid rgba(0,0,0,.06);">
            <div style="display:flex; justify-content:space-between; gap:10px;">
              <div><b>${p.name}</b> <span class="muted">(${p.kind})</span></div>
              <div class="muted">${p.status}</div>
            </div>
            <div class="muted">${Number(p.lon).toFixed(5)}, ${Number(p.lat).toFixed(5)}</div>
            ${p.comment ? `<div style="margin-top:6px;">${p.comment}</div>` : ``}
            <div style="margin-top:10px; display:flex; gap:8px;">
              <button class="btn btnDelProp" data-id="${p.id}">Удалить</button>
            </div>
          </div>
        `).join("") : `<div style="padding:12px;">Пока нет заявок.</div>`
      }
    </div>
  `;

  box.querySelectorAll(".btnDelProp").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.id);
      if (!confirm("Удалить заявку?")) return;
      const r = await apiPost(`/api/proposals/${id}/delete`, {});
      if (!r.ok) alert(r.data.error || "Ошибка удаления");
      refreshMyProposals();
    });
  });
}

document.getElementById("btnRefreshProps")?.addEventListener("click", refreshMyProposals);

// ======================
// Profile
// ======================
function firstLetter(s) {
  const t = (s || "?").trim();
  return (t[0] || "?").toUpperCase();
}

async function refreshProfile() {
  const card = document.getElementById("profileCard");
  if (!card) return;

  const me = await apiGet("/api/me");
  const user = me.ok ? me.data.user : null;

  if (!user) {
    card.innerHTML = `<div class="warnbox">Войдите, чтобы видеть профиль.</div>`;
    return;
  }

  // имя профиля: nickname или часть email до @
  const baseName = user.nickname || user.email.split("@")[0];
  const letter = baseName[0]?.toUpperCase() || "?";

  card.innerHTML = `
    <div class="profile">
      <div class="profile-head">
        <div class="profile-avatar">${letter}</div>

        <div class="profile-main">
          <div class="profile-nick">${baseName}</div>
          <div class="profile-email">${user.email}</div>
        </div>
      </div>

      <div class="profile-edit">
        <div class="formfield__label">Имя профиля</div>
        <input id="nickInput" class="input" value="${baseName}">

        <button id="btnSaveNick" class="btn btn--primary">Сохранить</button>
        <div id="nickStatus" class="muted"></div>
      </div>
    </div>
  `;

  document.getElementById("btnSaveNick").onclick = async () => {
    const nick = document.getElementById("nickInput").value.trim();
    const st = document.getElementById("nickStatus");

    st.textContent = "Сохраняю…";
    const r = await apiPost("/api/profile", { nickname: nick });
    st.textContent = r.ok ? "Сохранено ✅" : (r.data.error || "Ошибка");

    if (r.ok) refreshProfile();
  };
}


// ======================
// Init
// ======================
showPage("home");
refreshProposeGate();
refreshCabinet();
refreshProfile();
loadHouses({ keepSelection: true });
