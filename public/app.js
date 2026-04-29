const state = {
  today: null,
  jitsiLoaded: false,
  toggles: { mic: true, camera: true, sound: true },
  adminPin: "",
  audioContext: null,
};

const todayLabel = document.getElementById("todayLabel");
const liturgyLink = document.getElementById("dailyLiturgyLink");
const liturgyHint = document.getElementById("liturgyHint");
const panels = {
  home: document.getElementById("panel-home"),
  liturgy: document.getElementById("panel-liturgy"),
  connect: document.getElementById("panel-connect"),
  planner: document.getElementById("panel-planner"),
  contact: document.getElementById("panel-contact"),
  admin: document.getElementById("panel-admin"),
};

function showPanel(name) {
  Object.values(panels).forEach((panel) => panel.classList.remove("active"));
  panels[name].classList.add("active");
}

async function fetchJson(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({ error: "Request failed" }));
    throw new Error(data.error || "Request failed");
  }
  if (response.status === 204) {
    return null;
  }
  return response.json();
}

function escapeHtml(text) {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function statusLabel(value) {
  return {
    planned: "Заплановано",
    in_progress: "У процесі",
    done: "Завершено",
  }[value] || value;
}

async function loadToday() {
  const data = await fetchJson("/api/today");
  state.today = data;
  todayLabel.textContent = `Сьогодні: ${data.display}`;

  const generatedUrl = `https://prayer-service.pp.ua/${data.liturgyDate}`;
  liturgyLink.href = generatedUrl;
  liturgyHint.textContent = `Згенероване посилання на сьогодні: ${generatedUrl}`;
}

async function loadChat() {
  const messages = await fetchJson("/api/chat");
  const chatLog = document.getElementById("chatLog");
  chatLog.innerHTML = messages
    .map(
      (message) => `
        <article class="message">
          <strong>${escapeHtml(message.author)}</strong>
          <div>${escapeHtml(message.text)}</div>
          <div class="meta">${escapeHtml(message.created_at)}</div>
        </article>
      `
    )
    .join("");
  chatLog.scrollTop = chatLog.scrollHeight;
}

async function submitChat(event) {
  event.preventDefault();
  const authorInput = document.getElementById("chatAuthor");
  const textInput = document.getElementById("chatText");
  await fetchJson("/api/chat", {
    method: "POST",
    body: JSON.stringify({ author: authorInput.value.trim(), text: textInput.value.trim() }),
  });
  textInput.value = "";
  await loadChat();
}

function ensureAudioContext() {
  if (!state.audioContext) {
    state.audioContext = new window.AudioContext();
  }
  return state.audioContext;
}

async function ringBell() {
  const ctx = ensureAudioContext();
  if (ctx.state === "suspended") {
    await ctx.resume();
  }
  const oscillator = ctx.createOscillator();
  const gain = ctx.createGain();
  oscillator.type = "sine";
  oscillator.frequency.setValueAtTime(880, ctx.currentTime);
  oscillator.frequency.exponentialRampToValueAtTime(660, ctx.currentTime + 0.6);
  gain.gain.setValueAtTime(0.001, ctx.currentTime);
  gain.gain.exponentialRampToValueAtTime(0.18, ctx.currentTime + 0.04);
  gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.8);
  oscillator.connect(gain).connect(ctx.destination);
  oscillator.start();
  oscillator.stop(ctx.currentTime + 0.85);
}

function toggleControl(kind, button) {
  state.toggles[kind] = !state.toggles[kind];
  const label = state.toggles[kind] ? "увімк." : "вимк.";
  const names = { mic: "Мікрофон", camera: "Камера", sound: "Звук" };
  button.textContent = `${names[kind]}: ${label}`;
}

function openJitsi() {
  const wrap = document.getElementById("jitsiWrap");
  const frame = document.getElementById("jitsiFrame");
  if (!state.jitsiLoaded) {
    frame.src = "https://meet.jit.si/parish-dormition-chisinau-prayer-room";
    state.jitsiLoaded = true;
  }
  wrap.classList.remove("hidden");
}

async function loadEvents() {
  const status = document.getElementById("statusFilter").value;
  const events = await fetchJson(`/api/events?status=${encodeURIComponent(status)}`);
  const list = document.getElementById("eventsList");
  list.innerHTML = events
    .map(
      (item) => `
        <article class="event-item">
          <strong>${escapeHtml(item.title)}</strong>
          <div>${escapeHtml(item.details || "")}</div>
          <div class="meta">${escapeHtml(item.event_date)}</div>
          <span class="status-badge">${statusLabel(item.status)}</span>
          <div class="actions-row">
            <button class="ghost" data-edit-event="${item.id}">Редагувати</button>
            <button class="ghost" data-delete-event="${item.id}">Видалити</button>
          </div>
        </article>
      `
    )
    .join("");
}

function resetEventForm() {
  document.getElementById("eventId").value = "";
  document.getElementById("eventTitle").value = "";
  document.getElementById("eventDate").value = state.today?.date || "";
  document.getElementById("eventStatus").value = "planned";
  document.getElementById("eventDetails").value = "";
}

async function submitEvent(event) {
  event.preventDefault();
  const payload = {
    title: document.getElementById("eventTitle").value.trim(),
    event_date: document.getElementById("eventDate").value,
    status: document.getElementById("eventStatus").value,
    details: document.getElementById("eventDetails").value.trim(),
  };
  const eventId = document.getElementById("eventId").value;
  if (eventId) {
    await fetchJson(`/api/events/${eventId}`, { method: "PUT", body: JSON.stringify(payload) });
  } else {
    await fetchJson("/api/events", { method: "POST", body: JSON.stringify(payload) });
  }
  resetEventForm();
  await loadEvents();
}

async function handleEventsListClick(event) {
  const editId = event.target.getAttribute("data-edit-event");
  const deleteId = event.target.getAttribute("data-delete-event");
  if (editId) {
    const status = document.getElementById("statusFilter").value;
    const items = await fetchJson(`/api/events?status=${encodeURIComponent(status)}`);
    const item = items.find((entry) => String(entry.id) === editId);
    if (!item) return;
    document.getElementById("eventId").value = item.id;
    document.getElementById("eventTitle").value = item.title;
    document.getElementById("eventDate").value = item.event_date;
    document.getElementById("eventStatus").value = item.status;
    document.getElementById("eventDetails").value = item.details;
    return;
  }
  if (deleteId && window.confirm("Видалити подію?")) {
    await fetchJson(`/api/events/${deleteId}`, { method: "DELETE" });
    await loadEvents();
  }
}

async function submitSimpleForm(event, url, fields, successMessage) {
  event.preventDefault();
  const payload = Object.fromEntries(fields.map(([key, id]) => [key, document.getElementById(id).value.trim()]));
  await fetchJson(url, { method: "POST", body: JSON.stringify(payload) });
  fields.forEach(([, id]) => {
    document.getElementById(id).value = "";
  });
  window.alert(successMessage);
}

async function adminLogin() {
  const pin = document.getElementById("adminPin").value.trim();
  state.adminPin = pin;
  const data = await fetchJson("/api/admin/requests", {
    headers: { "X-Admin-Pin": pin },
  });
  renderAdminLists(data);
  document.getElementById("adminArea").classList.remove("hidden");
}

function renderAdminLists(data) {
  document.getElementById("intentionsList").innerHTML = data.intentions
    .map(
      (item) => `
        <article class="request-card">
          <strong>${escapeHtml(item.name)}</strong>
          <div>${escapeHtml(item.contact)}</div>
          <div>${escapeHtml(item.intention)}</div>
        </article>
      `
    )
    .join("");
  document.getElementById("visitsList").innerHTML = data.visits
    .map(
      (item) => `
        <article class="request-card">
          <strong>${escapeHtml(item.name)}</strong>
          <div>${escapeHtml(item.contact)}</div>
          <div>${escapeHtml(item.preferred_date)}</div>
          <div>${escapeHtml(item.notes || "")}</div>
        </article>
      `
    )
    .join("");
}

async function adminAction(url, successLabel) {
  const data = await fetchJson(url, {
    method: "POST",
    headers: { "X-Admin-Pin": state.adminPin },
  });
  window.alert(`${successLabel}: ${data.path}`);
}

function bindUi() {
  document.querySelectorAll(".tile").forEach((button) => {
    button.addEventListener("click", () => showPanel(button.dataset.panel));
  });
  document.querySelectorAll("[data-close]").forEach((button) => {
    button.addEventListener("click", () => showPanel("home"));
  });
  document.getElementById("chatForm").addEventListener("submit", submitChat);
  document.getElementById("joinRoomButton").addEventListener("click", openJitsi);
  document.getElementById("bellButton").addEventListener("click", ringBell);
  document.querySelectorAll(".toggle-button").forEach((button) => {
    button.addEventListener("click", () => toggleControl(button.dataset.toggle, button));
  });
  document.getElementById("statusFilter").addEventListener("change", loadEvents);
  document.getElementById("eventForm").addEventListener("submit", submitEvent);
  document.getElementById("resetEventButton").addEventListener("click", resetEventForm);
  document.getElementById("eventsList").addEventListener("click", handleEventsListClick);
  document.getElementById("intentionForm").addEventListener("submit", (event) =>
    submitSimpleForm(
      event,
      "/api/contact/intention",
      [
        ["name", "intentionName"],
        ["contact", "intentionContact"],
        ["intention", "intentionText"],
      ],
      "Намірення збережено"
    )
  );
  document.getElementById("visitForm").addEventListener("submit", (event) =>
    submitSimpleForm(
      event,
      "/api/contact/visit",
      [
        ["name", "visitName"],
        ["contact", "visitContact"],
        ["preferred_date", "visitDate"],
        ["notes", "visitNotes"],
      ],
      "Прохання про відвідини збережено"
    )
  );
  document.getElementById("adminLoginButton").addEventListener("click", adminLogin);
  document.getElementById("backupButton").addEventListener("click", () => adminAction("/api/admin/backup", "Бекап створено"));
  document.getElementById("exportButton").addEventListener("click", () => adminAction("/api/admin/export-json", "Експорт створено"));
  todayLabel.addEventListener("dblclick", () => showPanel("admin"));
}

async function init() {
  bindUi();
  await loadToday();
  resetEventForm();
  await Promise.all([loadChat(), loadEvents()]);
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/service-worker.js").catch(() => {});
  }
}

init().catch((error) => {
  console.error(error);
  window.alert(error.message);
});
