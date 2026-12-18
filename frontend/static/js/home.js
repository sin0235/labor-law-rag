const searchForm = document.querySelector("#documentSearch");
const searchInput = document.querySelector("#searchInput");
const documentList = document.querySelector("#documentList");
let documentRows = [];
let documentsReady = false;
const emptyState = document.querySelector("#emptyState");
const isPopupOnlyPage = !document.querySelector("#top") && Boolean(document.querySelector("#chatPanel"));

function normalize(value) {
  return value.trim().toLocaleLowerCase("vi");
}

function filterDocuments(query) {
  if (!documentsReady) return;
  const term = normalize(query);
  let visible = 0;

  for (const row of documentRows) {
    const matches = !term || normalize(row.dataset.search).includes(term);
    row.hidden = !matches;
    visible += Number(matches);
  }

  emptyState.hidden = visible !== 0;
  emptyState.textContent = "Không tìm thấy văn bản phù hợp.";
}

async function loadDocuments() {
  emptyState.hidden = false;
  emptyState.textContent = "Đang tải danh mục văn bản…";
  try {
    const response = await fetch("/api/documents");
    if (!response.ok) throw new Error("Không tải được danh mục văn bản.");
    const result = await response.json();
    if (!Array.isArray(result.documents) || !result.documents.every((row) => (
      row && typeof row.document_number === "string" && typeof row.title === "string"
      && safeHttpUrl(row.source_url)
    ))) throw new Error("Danh mục văn bản trả về sai định dạng.");
    documentRows = result.documents.map((item) => {
      const row = document.createElement("tr");
      row.className = "document-row";
      row.dataset.search = `${item.document_number} ${item.title}`;
      const number = document.createElement("td");
      number.textContent = item.document_number;
      const title = document.createElement("td");
      title.textContent = item.title;
      const source = document.createElement("td");
      const link = document.createElement("a");
      link.href = safeHttpUrl(item.source_url);
      link.textContent = "Mở nguồn";
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      source.append(link);
      row.append(number, title, source);
      return row;
    });
    documentList.replaceChildren(...documentRows);
    documentsReady = true;
    filterDocuments(searchInput.value);
  } catch (error) {
    emptyState.hidden = false;
    emptyState.textContent = error.message;
  }
}

if (searchForm && searchInput) {
  searchForm.addEventListener("submit", (event) => {
    event.preventDefault();
    filterDocuments(searchInput.value);
    document.querySelector("#documents")?.scrollIntoView({ behavior: "smooth" });
  });
  searchInput.addEventListener("input", () => filterDocuments(searchInput.value));
}

const chatPanel = document.querySelector("#chatPanel");
const chatBody = document.querySelector("#chatBody");
const chatInput = document.querySelector("#chatInput");
const chatForm = document.querySelector("#chatForm");
const chatSettings = document.querySelector("#chatSettings");
const systemSelect = document.querySelector("#systemSelect");
const legalAsOfInput = document.querySelector("#legalAsOf");
const legalTimeMode = document.querySelector("#legalTimeMode");
const legalIntervalStart = document.querySelector("#legalIntervalStart");
const legalIntervalEnd = document.querySelector("#legalIntervalEnd");
const openChatButtons = document.querySelectorAll("[data-open-chat]");
const closeChatButton = document.querySelector("#closeChat");
const suggestions = document.querySelector("#suggestions");
const chatWelcome = document.querySelector("#chatWelcome");
const sendButton = chatForm.querySelector('button[type="submit"]');
const stopChatButton = document.querySelector("#stopChat");
const activeContextBar = document.querySelector("#activeContextBar");
const scrollToBottomButton = document.querySelector("#scrollToBottom");
const modelSwitcher = document.querySelector("#modelSwitcher");
const caseFactType = document.querySelector("#caseFactType");
const caseFactDate = document.querySelector("#caseFactDate");
const caseFactList = document.querySelector("#caseFactList");
const addCaseFact = document.querySelector("#addCaseFact");
const caseFacts = [];
let nextCaseFactId = 1;
let lastChatOpener = null;
let quickChatOpen = false;
let activeAbortController = null;
let modelProfiles = [];
let activeModelProfile = null;
const modelProfileStorageKey = "lexi.modelProfile.v1";

// Bộ icon SVG mảnh (Lucide/Claude style) dựng thuần DOM; tự lùi về span rỗng trong môi trường test không có SVG NS.
const SVG_NS = "http://www.w3.org/2000/svg";
const ICONS = {
  sparkle: [
    ["path", { d: "M12 3v3.5M12 17.5V21M3 12h3.5M17.5 12H21M5.64 5.64l2.48 2.48M15.88 15.88l2.48 2.48M18.36 5.64l-2.48 2.48M8.12 15.88l-2.48 2.48" }],
  ],
  search: [
    ["circle", { cx: "11", cy: "11", r: "6.5" }],
    ["path", { d: "m16 16 4.5 4.5" }],
  ],
  book: [
    ["path", { d: "M4.5 5.5A2.5 2.5 0 0 1 7 3h12.5v16H7a2.5 2.5 0 0 0-2.5 2.5Z" }],
    ["path", { d: "M7 3v16M9.5 8h6M9.5 11.5h4.5" }],
  ],
  pen: [
    ["path", { d: "M12 20h9" }],
    ["path", { d: "M16.5 3.5a2.12 2.12 0 1 1 3 3L7 19l-4 1 1-4Z" }],
  ],
  shield: [
    ["path", { d: "M12 3 5 6v6c0 4.5 3 7.8 7 9 4-1.2 7-4.5 7-9V6l-7-3Z" }],
    ["path", { d: "m9.2 12.2 2 2 3.8-4.2" }],
  ],
  check: [
    ["path", { d: "m5 12.5 4.5 4.5L19 7.5" }],
  ],
  doc: [
    ["path", { d: "M6 3h8l4 4v14H6Z" }],
    ["path", { d: "M14 3v4h4M9 12h6M9 16h4" }],
  ],
  chevron: [
    ["path", { d: "m6 9 6 6 6-6" }],
  ],
  copy: [
    ["rect", { x: "9", y: "9", width: "11", height: "11", rx: "2" }],
    ["path", { d: "M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" }],
  ],
  retry: [
    ["path", { d: "M21 12a9 9 0 1 1-2.64-6.36" }],
    ["path", { d: "M21 3v6h-6" }],
  ],
  bolt: [
    ["path", { d: "M13 2 4 14h7l-1 8 9-12h-7l1-8Z" }],
  ],
  star: [
    ["path", { d: "M12 3l2.4 5.6L20 11l-5.6 2.4L12 19l-2.4-5.6L4 11l5.6-2.4Z" }],
  ],
  scale: [
    ["path", { d: "M12 3v18M5 7h14M7 7 4 14h6L7 7Zm10 0-3 7h6l-3-7ZM8 21h8" }],
  ],
};

function createIcon(name, className = "ui-icon") {
  if (typeof document.createElementNS !== "function") {
    const fallback = document.createElement("span");
    fallback.className = className;
    fallback.setAttribute("aria-hidden", "true");
    return fallback;
  }
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", className);
  for (const [tag, attrs] of ICONS[name] || []) {
    const shape = document.createElementNS(SVG_NS, tag);
    for (const [key, value] of Object.entries(attrs)) {
      shape.setAttribute(key, value);
    }
    svg.append(shape);
  }
  return svg;
}

const MODE_ICONS = {
  flash: "bolt",
  balance: "scale",
  pro: "star",
};
const MODE_LABELS = {
  flash: "Flash",
  balance: "Balance",
  pro: "Pro",
  test: "Flash",
  demo: "Pro",
};

function sanitizeModeLabel(profileId, rawLabel = "") {
  if (typeof profileId === "string" && Object.hasOwn(MODE_LABELS, profileId)) {
    return MODE_LABELS[profileId];
  }
  const clean = typeof rawLabel === "string" ? rawLabel.trim() : "";
  if (clean && !/(?:^|\b)(?:test|demo|cx\/|gpt|luna|terra|sol)\b/i.test(clean)) {
    return clean;
  }
  return "";
}

const MODE_DEFAULT_DESCRIPTIONS = {
  pro: "Phân tích sâu, ưu tiên chất lượng",
  balance: "Cân bằng tốc độ và độ chi tiết",
  flash: "Phản hồi nhanh nhất cho câu hỏi gọn",
};
let modelMenuOpen = false;

function setModelMenuOpen(open) {
  modelMenuOpen = Boolean(open);
  if (!modelSwitcher) return;
  modelSwitcher.classList.toggle("is-open", modelMenuOpen);
  const trigger = modelSwitcher.children?.[0];
  const menu = modelSwitcher.children?.[1];
  if (trigger) trigger.setAttribute("aria-expanded", String(modelMenuOpen));
  if (menu) menu.hidden = !modelMenuOpen;
}

function isModelLocked(profile) {
  if (!profile || typeof profile !== "object") return false;
  return String(profile.id || "").trim().toLowerCase() === "pro" || Boolean(profile.disabled);
}

function renderModelSwitcher() {
  if (!modelSwitcher) return;
  modelSwitcher.replaceChildren();
  if (modelProfiles.length < 2) {
    modelMenuOpen = false;
    modelSwitcher.hidden = true;
    return;
  }
  modelSwitcher.hidden = false;
  // Thứ tự hiển thị menu: Pro (tạm khóa) -> Balance -> Flash.
  const orderWeight = { pro: 0, balance: 1, flash: 2 };
  const ordered = [...modelProfiles].sort(
    (a, b) => (orderWeight[a.id] ?? 9) - (orderWeight[b.id] ?? 9)
  );
  const unlocked = ordered.filter((item) => !isModelLocked(item));
  const current =
    unlocked.find((item) => item.id === activeModelProfile)
    || unlocked[0]
    || ordered[0];
  if (current && !isModelLocked(current)) {
    activeModelProfile = current.id;
  }
  const currentLabel = sanitizeModeLabel(current.id, current.label) || "Balance";

  const trigger = document.createElement("button");
  trigger.type = "button";
  trigger.className = "model-trigger";
  trigger.setAttribute("aria-haspopup", "menu");
  trigger.setAttribute("aria-expanded", String(modelMenuOpen));
  trigger.disabled = chatPending;
  const triggerLabel = document.createElement("span");
  triggerLabel.textContent = currentLabel;
  trigger.append(
    createIcon(MODE_ICONS[current.id] || "star", "model-trigger-icon"),
    triggerLabel,
    createIcon("chevron", "model-trigger-chevron")
  );
  trigger.addEventListener("click", (event) => {
    event?.stopPropagation?.();
    if (chatPending) return;
    setModelMenuOpen(!modelMenuOpen);
  });

  const menu = document.createElement("div");
  menu.className = "model-menu";
  menu.setAttribute("role", "menu");
  menu.hidden = !modelMenuOpen;

  for (const profile of ordered) {
    const locked = isModelLocked(profile);
    const option = document.createElement("button");
    option.type = "button";
    option.className = "model-option";
    option.setAttribute("role", "menuitemradio");
    const isSelected = !locked && profile.id === current.id;
    option.setAttribute("aria-checked", String(isSelected));
    option.classList.toggle("is-selected", isSelected);
    option.classList.toggle("is-disabled", locked);
    if (locked) option.setAttribute("aria-disabled", "true");
    option.disabled = chatPending || locked;

    const copy = document.createElement("span");
    copy.className = "model-option-copy";
    const title = document.createElement("span");
    title.className = "model-option-title";
    const displayLabel = sanitizeModeLabel(profile.id, profile.label) || "Chuẩn";
    title.textContent = displayLabel;
    if (locked) {
      const lockBadge = document.createElement("span");
      lockBadge.className = "model-lock-badge";
      lockBadge.textContent = profile.locked_reason || "Tạm khóa";
      title.append(lockBadge);
    }
    const desc = document.createElement("span");
    desc.className = "model-option-desc";
    desc.textContent = profile.description || MODE_DEFAULT_DESCRIPTIONS[profile.id] || "";
    copy.append(title, ...(desc.textContent ? [desc] : []));

    const mark = document.createElement("span");
    mark.className = "model-option-check";
    if (isSelected) mark.append(createIcon("check", "model-check-icon"));

    option.append(createIcon(MODE_ICONS[profile.id] || "star", "model-option-icon"), copy, mark);
    if (!locked) {
      option.addEventListener("click", (event) => {
        event?.stopPropagation?.();
        if (chatPending) return;
        activeModelProfile = profile.id;
        try {
          localStorage.setItem(modelProfileStorageKey, profile.id);
        } catch {}
        modelMenuOpen = false;
        renderModelSwitcher();
      });
    }
    menu.append(option);
  }

  modelSwitcher.classList.toggle("is-open", modelMenuOpen);
  modelSwitcher.append(trigger, menu);
}

document.addEventListener("click", (event) => {
  if (!modelMenuOpen || !modelSwitcher) return;
  if (typeof modelSwitcher.contains === "function" && modelSwitcher.contains(event?.target)) return;
  setModelMenuOpen(false);
});

function setAutoQueryPlanner(enabled) {
  const hide = Boolean(enabled);
  const toggleBtn = document.querySelector("#toggleChatSettings");
  if (toggleBtn) toggleBtn.hidden = hide;
  if (hide) {
    setChatSettingsOpen(false);
  }
}

document.addEventListener("lexi:models", (event) => {
  if (typeof event.detail?.autoQueryPlanner === "boolean") {
    setAutoQueryPlanner(event.detail.autoQueryPlanner);
  }
  const incoming = Array.isArray(event.detail?.profiles) ? event.detail.profiles : [];
  const valid = incoming.filter((item) => item && typeof item.id === "string" && item.id.trim());
  if (!valid.length) return;
  modelProfiles = valid;
  let saved = null;
  try {
    saved = localStorage.getItem(modelProfileStorageKey);
  } catch {}
  const unlocked = valid.filter((item) => !isModelLocked(item));
  const pool = unlocked.length ? unlocked : valid;
  const preferredDefault = event.detail?.defaultProfile;
  const defaultId =
    (preferredDefault && pool.some((item) => item.id === preferredDefault) ? preferredDefault : null)
    || pool.find((item) => item.id === "balance")?.id
    || pool.find((item) => item.default)?.id
    || pool[0].id;
  activeModelProfile = pool.some((item) => item.id === saved) ? saved : defaultId;
  renderModelSwitcher();
});
const requestControls = [
  ...chatSettings.querySelectorAll("select, input, button"),
  chatInput,
  sendButton,
  ...suggestions.querySelectorAll("button"),
];

const FACT_LABELS = {
  CONTRACT_SIGNED: "Ký hợp đồng",
  EMPLOYMENT_TERMINATED: "Nghỉ việc",
  APPLICATION_SUBMITTED: "Nộp hồ sơ",
  CONTRACT_ENDED: "Chấm dứt hợp đồng",
  DISPUTE_AROSE: "Phát sinh tranh chấp",
  VIOLATION_OCCURRED: "Xảy ra vi phạm",
};

let attachedContexts = [];
let activeContextPreviewIdx = -1;

function formatContextChipLabel(ctx) {
  if (!ctx || typeof ctx !== "object") return "Ngữ cảnh văn bản";
  const parts = [];
  if (ctx.document_number) parts.push(ctx.document_number);
  if (Array.isArray(ctx.articles) && ctx.articles.length) {
    parts.push(ctx.articles.length <= 2 ? ctx.articles.join(", ") : `${ctx.articles[0]}–${ctx.articles.at(-1)}`);
  } else if (Array.isArray(ctx.structure_path) && ctx.structure_path.length) {
    parts.push(ctx.structure_path.at(-1));
  }
  const base = parts.join(" · ") || ctx.document_title || "Văn bản đang xem";
  if (ctx.kind === "structure" || ctx.truncated) return `${base} (cấu trúc rút gọn)`;
  if (ctx.kind === "span" && ctx.excerpt) return `${base} · đoạn chọn`;
  return base;
}

function formatContextPreviewText(ctx) {
  if (!ctx || typeof ctx !== "object") return "";
  const lines = [];
  if (ctx.document_number || ctx.document_title) {
    lines.push(`Văn bản: ${[ctx.document_number, ctx.document_title].filter(Boolean).join(" — ")}`);
  }
  if (ctx.source_status || ctx.effective_from) {
    lines.push(`Hiệu lực: ${[ctx.source_status, ctx.effective_from ? `từ ${ctx.effective_from}` : ""].filter(Boolean).join(" · ")}`);
  }
  if (Array.isArray(ctx.structure_path) && ctx.structure_path.length) {
    lines.push(`Cấu trúc: ${ctx.structure_path.join(" > ")}`);
  }
  if (Array.isArray(ctx.articles) && ctx.articles.length) {
    lines.push(`Điều khoản: ${ctx.articles.join(", ")}`);
  }
  if (ctx.truncated) {
    lines.push("Chế độ tiết kiệm token: gửi định danh cây cấu trúc + mở đầu đoạn chọn.");
  }
  if (ctx.excerpt) {
    lines.push(`Đoạn trích: "${ctx.excerpt}"`);
  }
  return lines.join("\n");
}

function renderActiveContextBar() {
  if (!activeContextBar) return;
  activeContextBar.replaceChildren();
  const fabEl = document.querySelector(".chat-fab");
  if (fabEl) fabEl.dataset.hasContext = String(attachedContexts.length > 0);
  const chips = [];
  for (const [index, ctx] of attachedContexts.entries()) {
    const label = formatContextChipLabel(ctx);
    chips.push({
      label,
      title: formatContextPreviewText(ctx),
      isDoc: true,
      docIndex: index,
      clear: () => {
        attachedContexts.splice(index, 1);
        activeContextPreviewIdx = -1;
        renderActiveContextBar();
      },
    });
  }
  if (legalTimeMode.value === "interval") {
    if (legalIntervalStart.value || legalIntervalEnd.value) {
      chips.push({
        label: `Khoảng thời gian: ${legalIntervalStart.value || "?"} – ${legalIntervalEnd.value || "?"}`,
        clear: () => {
          legalIntervalStart.value = "";
          legalIntervalEnd.value = "";
          legalTimeMode.value = "date";
          legalTimeMode.dispatchEvent(new Event("change"));
          renderActiveContextBar();
        },
      });
    }
  } else if (legalAsOfInput.value) {
    chips.push({
      label: `Ngày áp dụng: ${legalAsOfInput.value}`,
      clear: () => {
        legalAsOfInput.value = "";
        renderActiveContextBar();
      },
    });
  }
  for (const [index, fact] of caseFacts.entries()) {
    chips.push({
      label: `${FACT_LABELS[fact.type] || "Sự kiện"}: ${fact.value}`,
      clear: () => {
        caseFacts.splice(index, 1);
        renderCaseFacts();
      },
    });
  }
  activeContextBar.hidden = chips.length === 0;
  for (const chip of chips) {
    const pill = document.createElement("span");
    pill.className = chip.isDoc ? "context-chip is-doc" : "context-chip";
    if (chip.title) pill.title = chip.title;
    const text = document.createElement("span");
    text.textContent = chip.label;
    if (chip.isDoc) {
      text.style.cursor = "pointer";
      text.addEventListener("click", () => {
        activeContextPreviewIdx = activeContextPreviewIdx === chip.docIndex ? -1 : chip.docIndex;
        renderActiveContextBar();
      });
    }
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "×";
    remove.disabled = chatPending;
    remove.setAttribute("aria-label", `Bỏ ${chip.label}`);
    remove.addEventListener("click", () => {
      if (!chatPending) chip.clear();
    });
    pill.append(text, remove);
    activeContextBar.append(pill);
  }
  if (activeContextPreviewIdx >= 0 && attachedContexts[activeContextPreviewIdx]) {
    const preview = document.createElement("div");
    preview.className = "context-preview-box";
    preview.textContent = formatContextPreviewText(attachedContexts[activeContextPreviewIdx]);
    activeContextBar.append(preview);
  }
}

function updateScrollBottomButton() {
  if (!scrollToBottomButton) return;
  const distance = chatBody.scrollHeight - chatBody.scrollTop - chatBody.clientHeight;
  const hasMessages = chatPanel.dataset.empty !== "true";
  scrollToBottomButton.hidden = !(hasMessages && Number.isFinite(distance) && distance > 140);
}

chatBody.addEventListener("scroll", updateScrollBottomButton);
scrollToBottomButton?.addEventListener("click", () => {
  if (typeof chatBody.scrollTo === "function") {
    chatBody.scrollTo({ top: chatBody.scrollHeight, behavior: "smooth" });
  } else {
    chatBody.scrollTop = chatBody.scrollHeight;
  }
});

stopChatButton?.addEventListener("click", () => {
  activeAbortController?.abort();
});

legalTimeMode.addEventListener("change", () => {
  const interval = legalTimeMode.value === "interval";
  legalAsOfInput.parentElement.hidden = interval;
  legalIntervalStart.parentElement.hidden = !interval;
  legalIntervalEnd.parentElement.hidden = !interval;
  legalIntervalStart.required = interval;
  legalIntervalEnd.required = interval;
  renderActiveContextBar();
});
legalAsOfInput.addEventListener("change", renderActiveContextBar);
legalIntervalStart.addEventListener("change", () => {
  legalIntervalEnd.min = legalIntervalStart.value;
  renderActiveContextBar();
});
legalIntervalEnd.addEventListener("change", renderActiveContextBar);

const statusLabels = {
  RUN_FAILURE: "Chưa xử lý được câu hỏi",
  ANSWERED: "Đã trả lời",
  PARTIAL: "Trả lời một phần",
  INSUFFICIENT_EVIDENCE: "Chưa đủ căn cứ",
  OUT_OF_SCOPE: "Ngoài phạm vi pháp luật lao động",
  BLOCKED_UNSAFE: "Yêu cầu bị từ chối",
  NEED_TIME_CLARIFICATION: "Cần làm rõ mốc thời gian",
  NEED_CASE_FACT_CLARIFICATION: "Cần làm rõ dữ kiện tình huống",
};

function showPage() {
  if (isPopupOnlyPage) {
    quickChatOpen = false;
    setChatSettingsOpen(false);
    setHistoryOpen(false);
    chatPanel.dataset.mode = "popup";
    chatPanel.setAttribute("role", "region");
    chatPanel.hidden = true;
    const fab = document.querySelector(".chat-fab");
    if (fab) {
      fab.hidden = false;
      fab.setAttribute("aria-expanded", "false");
    }
    return;
  }
  quickChatOpen = false;
  setChatSettingsOpen(false);
  chatPanel.dataset.mode = "page";
  chatPanel.setAttribute("role", "main");
  document.querySelector("#expandChat").hidden = true;
  const popupNew = document.querySelector("#popupNewChat");
  if (popupNew) popupNew.hidden = true;
  closeChatButton.setAttribute("aria-label", "Về trang tra cứu");
  const page = location.hash === "#chat" ? "chat" : location.hash === "#about" ? "about" : "home";
  chatPanel.hidden = page !== "chat";
  document.querySelector("#top").hidden = page !== "home";
  document.querySelector("#about").hidden = page !== "about";
  document.querySelector(".chat-fab").hidden = page === "chat";
  document.body.classList.toggle("chat-page-open", page === "chat");
  for (const item of document.querySelectorAll("[data-page]")) {
    const active = item.dataset.page === page;
    item.classList.toggle("active", active);
    if (active) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
  for (const button of openChatButtons) button.setAttribute("aria-expanded", String(page === "chat"));
  document.title = page === "chat" ? "Hỏi Lexi — Pháp luật lao động" : page === "about" ? "Giới thiệu — Lexi" : "Lexi — Trợ lý pháp luật lao động";
  if (page === "chat") chatInput.focus();
  if (page === "about") document.querySelector("#aboutTitle").focus();
}

function setQuickChatOpen(open) {
  setChatSettingsOpen(false);
  setHistoryOpen(false);
  quickChatOpen = open;
  chatPanel.dataset.mode = "popup";
  chatPanel.setAttribute("role", "region");
  chatPanel.hidden = !open;
  document.querySelector("#expandChat").hidden = !open;
  const popupNew = document.querySelector("#popupNewChat");
  if (popupNew) popupNew.hidden = !open;
  closeChatButton.setAttribute("aria-label", "Đóng cửa sổ chat");
  document.querySelector(".chat-fab").setAttribute("aria-expanded", String(open));
  if (open) chatInput.focus();
  else lastChatOpener?.focus?.();
}

function setChatOpen(open) {
  if (isPopupOnlyPage) {
    if (!open) { setQuickChatOpen(false); return; }
    try {
      if (activeConversation?.id) localStorage.setItem(activeConvStorageKey, activeConversation.id);
      if (attachedContexts.length) {
        sessionStorage.setItem("lexi.pendingContext", JSON.stringify({
          attachments: attachedContexts,
          newChat: false,
        }));
      }
    } catch {}
    location.assign("/#chat");
    return;
  }
  if (!open && quickChatOpen) { setQuickChatOpen(false); return; }
  location.hash = open ? "chat" : "documents";
  showPage();
  if (!open) lastChatOpener?.focus?.();
}

// shortcut: lịch sử lưu cục bộ, bổ sung đồng bộ khi triển khai tài khoản và database.
const historyKey = "lexi.conversations.v1";
const historyList = document.querySelector("#chatHistory");
const historySearch = document.querySelector("#chatSearch");
const historyStatus = document.querySelector("#historyStatus");
const newChatButton = document.querySelector("#newChat");
let chatPending = false;
let conversations = [];
let activeConversation = null;
let dbSyncEnabled = false;
let draftSyncTimer = null;
const activeConvStorageKey = "lexi.activeConversationId.v1";
const navAuthBox = document.querySelector("#navAuth");
const sidebarAuthBox = document.querySelector("#sidebarAuth");
const authGateBanner = document.querySelector("#authGateBanner");

let authState = {
  authEnabled: false,
  googleEnabled: false,
  authRequired: false,
  authenticated: false,
  user: null,
  csrfToken: null,
};

function createGoogleLogoSvg() {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const paths = [
    ["#EA4335", "M12 5.04c1.64 0 3.12.56 4.28 1.67l3.2-3.2C17.53 1.69 14.95.6 12 .6 7.33.6 3.31 3.28 1.36 7.18l3.73 2.9C5.98 7.18 8.75 5.04 12 5.04Z"],
    ["#4285F4", "M23.49 12.27c0-.79-.07-1.55-.2-2.27H12v4.51h6.45c-.28 1.48-1.12 2.74-2.39 3.58l3.7 2.87c2.16-1.99 3.73-4.93 3.73-8.69Z"],
    ["#FBBC05", "M5.09 14.92A6.97 6.97 0 0 1 4.72 12c0-1.01.18-1.99.37-2.92l-3.73-2.9A11.4 11.4 0 0 0 .6 12c0 1.84.44 3.58 1.21 5.12l3.28-2.2Z"],
    ["#34A853", "M12 23.4c3.24 0 5.96-1.07 7.95-2.91l-3.7-2.87c-1.07.72-2.44 1.15-4.25 1.15-3.25 0-6.02-2.14-6.91-5.04l-3.73 2.9C3.31 20.72 7.33 23.4 12 23.4Z"],
  ];
  for (const [fill, d] of paths) {
    const p = document.createElementNS(SVG_NS, "path");
    p.setAttribute("fill", fill);
    p.setAttribute("d", d);
    svg.append(p);
  }
  return svg;
}

function buildLoginLink(nextHash = "/#chat", label = "Đăng nhập") {
  const link = document.createElement("a");
  link.className = "nav-login-btn";
  link.href = `/login?next=${encodeURIComponent(nextHash)}`;
  link.textContent = label;
  return link;
}

function createAvatarNode(user) {
  if (user.avatar_url && safeHttpUrl(user.avatar_url)) {
    const img = document.createElement("img");
    img.className = "auth-avatar";
    img.src = user.avatar_url;
    img.alt = user.name || user.email || "Tài khoản";
    img.referrerPolicy = "no-referrer";
    return img;
  }
  const fallback = document.createElement("span");
  fallback.className = "auth-avatar auth-avatar-fallback";
  const parts = String(user.name || user.email || "U")
    .trim()
    .split(/\s+/)
    .slice(0, 2);
  fallback.textContent = parts.map((p) => p.slice(0, 1).toUpperCase()).join("") || "U";
  return fallback;
}

async function logoutGoogleSession() {
  closeActiveUserDropdown();
  document.querySelectorAll(".user-dropdown[data-portal='nav-user']").forEach((el) => el.remove());
  try {
    document.querySelector("#accountDialog")?.close?.();
  } catch {}
  try {
    await fetch("/api/auth/logout", {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        ...(authState.csrfToken ? { "X-CSRF-Token": authState.csrfToken } : {}),
      },
      body: "{}",
    });
  } catch {}
  finally {
    authState = { ...authState, authenticated: false, user: null, csrfToken: null };
    conversations = [];
    try {
      localStorage.removeItem(activeConvStorageKey);
      localStorage.removeItem(historyKey);
    } catch {}
    try {
      selectConversation(null);
    } catch {}
    try {
      renderHistory();
    } catch {}
    // Luôn gọi renderAuthControls() SAU CÙNG để lập tức đổi Avatar -> nút Đăng nhập và khóa khung chat
    renderAuthControls();
  }
}

let activeUserDropdownPortal = null;

function closeActiveUserDropdown() {
  if (activeUserDropdownPortal) {
    activeUserDropdownPortal.menu.hidden = true;
    activeUserDropdownPortal.trigger.setAttribute("aria-expanded", "false");
    activeUserDropdownPortal = null;
  }
}

function buildNavUserMenu(user) {
  // Dọn portal cũ nếu renderAuthControls chạy lại
  document.querySelectorAll(".user-dropdown[data-portal='nav-user']").forEach((el) => el.remove());
  activeUserDropdownPortal = null;

  const wrap = document.createElement("div");
  wrap.className = "user-menu-wrap";

  const trigger = document.createElement("button");
  trigger.type = "button";
  trigger.className = "user-avatar-trigger";
  trigger.setAttribute("aria-haspopup", "menu");
  trigger.setAttribute("aria-expanded", "false");
  const nameSpan = document.createElement("span");
  nameSpan.className = "user-trigger-name";
  nameSpan.textContent = user.name || user.email || "Tài khoản";
  const chevron = document.createElementNS(SVG_NS, "svg");
  chevron.setAttribute("viewBox", "0 0 24 24");
  chevron.setAttribute("class", "user-chevron");
  chevron.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(SVG_NS, "path");
  path.setAttribute("d", "m6 9 6 6 6-6");
  chevron.append(path);
  trigger.append(createAvatarNode(user), nameSpan, chevron);

  const menu = document.createElement("div");
  menu.className = "user-dropdown";
  menu.dataset.portal = "nav-user";
  menu.setAttribute("role", "menu");
  menu.hidden = true;

  const head = document.createElement("div");
  head.className = "user-dropdown-head";
  const info = document.createElement("div");
  info.className = "user-dropdown-info";
  const strong = document.createElement("strong");
  strong.textContent = user.name || "Người dùng";
  const emailEl = document.createElement("span");
  emailEl.textContent = user.email || "";
  const rolePill = document.createElement("span");
  rolePill.className = `user-role-pill${user.role === "admin" ? " is-admin" : ""}`;
  rolePill.textContent = user.role === "admin" ? "Quản trị viên" : "Thành viên";
  info.append(strong, emailEl, rolePill);
  head.append(createAvatarNode(user), info);
  menu.append(head);

  if (user.role === "admin") {
    const adminItem = document.createElement("a");
    adminItem.className = "user-dropdown-item";
    adminItem.href = "/admin/dashboard/overview/";
    adminItem.textContent = "Bảng quản trị (Admin)";
    menu.append(adminItem);
  }

  if (document.querySelector("#accountDialog")) {
    const accountItem = document.createElement("button");
    accountItem.type = "button";
    accountItem.className = "user-dropdown-item";
    accountItem.textContent = "Hồ sơ & Phiên đăng nhập";
    accountItem.addEventListener("click", () => {
      closeActiveUserDropdown();
      openAccountDialog();
    });
    menu.append(accountItem);
  }

  const chatItem = document.createElement("a");
  chatItem.className = "user-dropdown-item";
  chatItem.href = "/#chat";
  chatItem.textContent = "Mở trợ lý Lexi";
  chatItem.addEventListener("click", () => {
    closeActiveUserDropdown();
  });
  menu.append(chatItem);

  const sep = document.createElement("div");
  sep.className = "user-dropdown-sep";
  menu.append(sep);

  const logoutItem = document.createElement("button");
  logoutItem.type = "button";
  logoutItem.className = "user-dropdown-item is-danger";
  logoutItem.textContent = "Đăng xuất";
  logoutItem.addEventListener("click", () => {
    closeActiveUserDropdown();
    logoutGoogleSession();
  });
  menu.append(logoutItem);

  document.body.append(menu);

  function positionMenu() {
    const rect = trigger.getBoundingClientRect();
    const menuWidth = 264;
    const rightGap = Math.max(12, window.innerWidth - rect.right);
    const maxRight = Math.max(12, window.innerWidth - menuWidth - 12);
    menu.style.top = `${Math.round(rect.bottom + 8)}px`;
    menu.style.right = `${Math.round(Math.min(rightGap, maxRight))}px`;
  }

  trigger.addEventListener("click", (event) => {
    event.stopPropagation();
    const opening = menu.hidden;
    closeActiveUserDropdown();
    if (opening) {
      positionMenu();
      menu.hidden = false;
      trigger.setAttribute("aria-expanded", "true");
      activeUserDropdownPortal = { menu, trigger };
    }
  });
  menu.addEventListener("click", (event) => event.stopPropagation());

  wrap.append(trigger);
  return wrap;
}

if (typeof document !== "undefined") {
  document.addEventListener("click", () => closeActiveUserDropdown());
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeActiveUserDropdown();
  });
  window.addEventListener("resize", () => closeActiveUserDropdown());
}

function buildSidebarUserCard(user) {
  const row = document.createElement("div");
  row.className = "sidebar-user-row";
  const meta = document.createElement("div");
  meta.className = "sidebar-user-meta";
  const nameEl = document.createElement("strong");
  nameEl.textContent = user.name || user.email || "Tài khoản";
  const subEl = document.createElement("span");
  subEl.textContent = user.role === "admin" ? "Quản trị viên · " + (user.email || "") : (user.email || "");
  meta.append(nameEl, subEl);

  const actions = document.createElement("div");
  actions.className = "sidebar-user-actions";
  if (user.role === "admin") {
    const adminLink = document.createElement("a");
    adminLink.className = "sidebar-icon-btn";
    adminLink.href = "/admin/dashboard/overview/";
    adminLink.title = "Bảng quản trị Admin";
    adminLink.textContent = "⚙";
    actions.append(adminLink);
  }
  const logoutBtn = document.createElement("button");
  logoutBtn.type = "button";
  logoutBtn.className = "sidebar-icon-btn";
  logoutBtn.title = "Đăng xuất";
  logoutBtn.textContent = "⎋";
  logoutBtn.addEventListener("click", () => logoutGoogleSession());
  actions.append(logoutBtn);

  row.append(createAvatarNode(user), meta, actions);
  return row;
}

function summarizeUserAgent(ua) {
  if (!ua) return "Trình duyệt web";
  if (ua.includes("Edg/")) return "Microsoft Edge";
  if (ua.includes("Chrome/")) return "Google Chrome";
  if (ua.includes("Firefox/")) return "Mozilla Firefox";
  if (ua.includes("Safari/")) return "Safari";
  return ua.slice(0, 48);
}

function formatUnixTime(ts) {
  try {
    return new Date(Number(ts) * 1000).toLocaleString("vi-VN");
  } catch {
    return "";
  }
}

async function openAccountDialog() {
  const dialog = document.querySelector("#accountDialog");
  const body = document.querySelector("#accountDialogBody");
  if (!dialog || !body || !authState.authenticated) return;
  body.replaceChildren(Object.assign(document.createElement("p"), {
    className: "quiet-state",
    textContent: "Đang tải thông tin tài khoản và phiên đăng nhập…",
  }));
  if (typeof dialog.showModal === "function") dialog.showModal();
  else dialog.setAttribute("open", "");
  try {
    const data = await apiConversationRequest("/api/auth/sessions");
    renderAccountDialogBody(body, data);
  } catch {
    body.replaceChildren(Object.assign(document.createElement("p"), {
      className: "quiet-state",
      textContent: "Không tải được thông tin phiên đăng nhập.",
    }));
  }
}

function renderAccountDialogBody(body, data) {
  body.replaceChildren();
  const user = data?.user || authState.user || {};
  const stats = data?.stats || { conversations: conversations.length, pinned: 0, messages: 0 };
  const sessions = Array.isArray(data?.sessions) ? data.sessions : [];

  const profileCard = document.createElement("div");
  profileCard.className = "account-profile-card";
  const left = document.createElement("div");
  left.innerHTML = "";
  const strongName = document.createElement("strong");
  strongName.textContent = user.name || user.email || "Người dùng Google";
  const subEmail = document.createElement("div");
  subEmail.className = "auth-user-email";
  subEmail.style.maxWidth = "none";
  subEmail.textContent = `${user.email || ""} · Quyền: ${user.role || "user"}`;
  left.append(strongName, subEmail);
  profileCard.append(left);
  body.append(profileCard);

  const statsGrid = document.createElement("div");
  statsGrid.className = "account-stats-grid";
  for (const [val, label] of [
    [stats.conversations ?? 0, "Đoạn chat"],
    [stats.pinned ?? 0, "Đã ghim"],
    [stats.messages ?? 0, "Tin nhắn"],
  ]) {
    const box = document.createElement("div");
    box.className = "account-stat-box";
    const num = document.createElement("strong");
    num.textContent = String(val);
    const lbl = document.createElement("span");
    lbl.textContent = label;
    box.append(num, lbl);
    statsGrid.append(box);
  }
  body.append(statsGrid);

  const actionsRow = document.createElement("div");
  actionsRow.className = "account-actions-row";
  const exportBtn = document.createElement("button");
  exportBtn.type = "button";
  exportBtn.className = "account-action-btn";
  exportBtn.textContent = "Xuất lịch sử (.json)";
  exportBtn.addEventListener("click", async () => {
    try {
      const exported = await apiConversationRequest("/api/conversations/export");
      const blob = new Blob([JSON.stringify(exported, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `lexi-history-${new Date().toISOString().slice(0, 10)}.json`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {}
  });

  const clearAllBtn = document.createElement("button");
  clearAllBtn.type = "button";
  clearAllBtn.className = "account-action-btn danger";
  clearAllBtn.textContent = "Xóa toàn bộ đoạn chat của tôi";
  clearAllBtn.addEventListener("click", async () => {
    if (!window.confirm("Xóa toàn bộ lịch sử trò chuyện thuộc tài khoản của bạn? Hành động này không thể hoàn tác.")) {
      return;
    }
    try {
      await apiConversationRequest("/api/conversations", { method: "DELETE" });
      conversations = [];
      selectConversation(null);
      saveConversations();
      const refreshed = await apiConversationRequest("/api/auth/sessions");
      renderAccountDialogBody(body, refreshed);
    } catch {}
  });
  actionsRow.append(exportBtn, clearAllBtn);
  body.append(actionsRow);

  const sessionHead = document.createElement("div");
  sessionHead.className = "history-head-row";
  const sessionTitle = document.createElement("strong");
  sessionTitle.textContent = `Phiên đăng nhập đang hoạt động (${sessions.length})`;
  sessionHead.append(sessionTitle);
  if (sessions.length > 1) {
    const revokeOthersBtn = document.createElement("button");
    revokeOthersBtn.type = "button";
    revokeOthersBtn.className = "auth-logout-btn";
    revokeOthersBtn.textContent = "Đăng xuất thiết bị khác";
    revokeOthersBtn.addEventListener("click", async () => {
      try {
        await apiConversationRequest("/api/auth/sessions/revoke-others", { method: "POST", body: "{}" });
        const refreshed = await apiConversationRequest("/api/auth/sessions");
        renderAccountDialogBody(body, refreshed);
      } catch {}
    });
    sessionHead.append(revokeOthersBtn);
  }
  body.append(sessionHead);

  const list = document.createElement("div");
  list.className = "session-list";
  for (const s of sessions) {
    const item = document.createElement("div");
    item.className = "session-item";
    const metaBox = document.createElement("div");
    metaBox.className = "session-item-meta";
    const title = document.createElement("strong");
    title.textContent = summarizeUserAgent(s.user_agent);
    if (s.is_current) {
      const badge = document.createElement("span");
      badge.className = "session-current-badge";
      badge.textContent = "Hiện tại";
      title.append(badge);
    }
    const sub = document.createElement("small");
    sub.textContent = `IP: ${s.ip_address || "n/a"} · Đăng nhập: ${formatUnixTime(s.created_at)}`;
    metaBox.append(title, sub);
    const revokeBtn = document.createElement("button");
    revokeBtn.type = "button";
    revokeBtn.className = "auth-logout-btn";
    revokeBtn.textContent = s.is_current ? "Đăng xuất" : "Thu hồi";
    revokeBtn.addEventListener("click", async () => {
      if (s.is_current) {
        document.querySelector("#accountDialog")?.close?.();
        await logoutGoogleSession();
        return;
      }
      try {
        await apiConversationRequest(`/api/auth/sessions/${encodeURIComponent(s.id)}`, { method: "DELETE" });
        const refreshed = await apiConversationRequest("/api/auth/sessions");
        renderAccountDialogBody(body, refreshed);
      } catch {}
    });
    item.append(metaBox, revokeBtn);
    list.append(item);
  }
  body.append(list);
}

document.querySelector("#closeAccountDialog")?.addEventListener("click", () => {
  document.querySelector("#accountDialog")?.close?.();
});

function renderAuthControls() {
  const showControls = authState.googleEnabled || authState.authenticated || authState.authRequired;
  const nextTarget = isPopupOnlyPage ? `${location.pathname}${location.search}#chat` : "/#chat";
  if (navAuthBox) {
    navAuthBox.hidden = !showControls;
    if (!showControls) {
      navAuthBox.replaceChildren();
    } else if (authState.authenticated && authState.user) {
      navAuthBox.replaceChildren(buildNavUserMenu(authState.user));
    } else {
      navAuthBox.replaceChildren(buildLoginLink(nextTarget, "Đăng nhập"));
    }
  }
  if (sidebarAuthBox) {
    sidebarAuthBox.hidden = !showControls;
    if (!showControls) {
      sidebarAuthBox.replaceChildren();
    } else if (authState.authenticated && authState.user) {
      sidebarAuthBox.replaceChildren(buildSidebarUserCard(authState.user));
    } else {
      sidebarAuthBox.replaceChildren(buildLoginLink(nextTarget, "Đăng nhập tài khoản"));
    }
  }

  // Bắt buộc đăng nhập để sử dụng Chatbot; không đăng nhập chỉ đọc tài liệu (ẩn sạch lịch sử & tin nhắn cũ)
  const needLogin = authState.authRequired && !authState.authenticated;
  const composerStack = document.querySelector(".composer-stack");
  const welcomeEl = document.querySelector("#chatWelcome");
  const suggestionsEl = document.querySelector("#suggestions");
  const historyFiltersEl = document.querySelector("#historyFilters");
  const historySearchWrap = document.querySelector(".history-search");

  if (needLogin) {
    conversations = [];
    activeConversation = null;
    try {
      localStorage.removeItem(historyKey);
      localStorage.removeItem(activeConvStorageKey);
    } catch {}
    if (chatTitle) chatTitle.textContent = "Lexi";
    if (chatBody && authGateBanner) {
      chatBody.replaceChildren(authGateBanner);
    }
    if (historyList) {
      historyList.replaceChildren(
        Object.assign(document.createElement("p"), {
          className: "history-empty",
          textContent: "Đăng nhập để xem và lưu lịch sử trò chuyện của bạn.",
        }),
      );
    }
    if (historyHeading) historyHeading.textContent = "Lịch sử trò chuyện";
  }

  if (newChatButton) newChatButton.hidden = needLogin;
  if (historyFiltersEl) historyFiltersEl.hidden = needLogin;
  if (historySearchWrap) historySearchWrap.hidden = needLogin;

  if (authGateBanner) {
    authGateBanner.hidden = !needLogin;
    const gateBtn = authGateBanner.querySelector("#authGateLoginBtn");
    if (gateBtn) {
      gateBtn.setAttribute("href", `/login?next=${encodeURIComponent(nextTarget)}`);
    }
    const params = new URLSearchParams(location.search);
    const authErr = params.get("auth_error");
    const note = authGateBanner.querySelector("p");
    if (note && authErr === "forbidden") {
      note.textContent = "Tài khoản Google của bạn chưa nằm trong danh sách được phép truy cập.";
    } else if (note && authErr === "access_denied") {
      note.textContent = "Bạn đã hủy đăng nhập. Vui lòng thử lại để sử dụng trợ lý Lexi.";
    }
  }
  if (composerStack) composerStack.hidden = needLogin;
  if (chatInput) chatInput.disabled = needLogin;
  if (welcomeEl && needLogin) welcomeEl.hidden = true;
  if (suggestionsEl && needLogin) suggestionsEl.hidden = true;
}

async function loadAuthState() {
  try {
    const res = await fetch("/api/auth/me", {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    });
    if (!res.ok) return;
    const data = await res.json();
    authState = {
      authEnabled: Boolean(data?.auth_enabled),
      googleEnabled: Boolean(data?.google_enabled),
      authRequired: Boolean(data?.auth_required),
      authenticated: Boolean(data?.authenticated),
      user: data?.user || null,
      csrfToken: data?.csrf_token || null,
    };
    renderAuthControls();
    if (dbSyncEnabled && (!authState.authRequired || authState.authenticated)) {
      syncConversationsFromDatabase();
    }
  } catch {}
}

async function apiConversationRequest(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const headers = {
    "Content-Type": "application/json",
    Accept: "application/json",
    ...(options.headers || {}),
  };
  if (method !== "GET" && method !== "HEAD" && authState.csrfToken) {
    headers["X-CSRF-Token"] = authState.csrfToken;
  }
  const response = await fetch(path, {
    credentials: "same-origin",
    ...options,
    headers,
  });
  if (response.status === 401) {
    authState = { ...authState, authenticated: false, user: null, csrfToken: null, authRequired: true };
    renderAuthControls();
  }
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

async function syncConversationsFromDatabase() {
  if (!dbSyncEnabled) return;
  if (authState.authRequired && !authState.authenticated) return;
  try {
    let data = await apiConversationRequest("/api/conversations?limit=200");
    let rows = Array.isArray(data?.conversations) ? data.conversations : [];
    // Nếu DB mới khởi tạo còn trống mà trình duyệt có lịch sử cũ, tự di trú lên DB 1 lần.
    if (!rows.length && conversations.length) {
      const imported = await apiConversationRequest("/api/conversations/import", {
        method: "POST",
        body: JSON.stringify({ conversations }),
      });
      rows = Array.isArray(imported?.conversations) ? imported.conversations : [];
    }
    conversations = rows.map((row) => ({
      id: row.id,
      title: row.title || "Trò chuyện mới",
      title_source: row.title_source || "initial",
      draft: typeof row.draft === "string" ? row.draft : "",
      pinned: Boolean(row.pinned),
      messages: [],
      _loaded: false,
    }));
    let savedId = null;
    try {
      savedId = localStorage.getItem(activeConvStorageKey);
    } catch {}
    const initial = conversations.find((c) => c.id === savedId) || conversations[0] || null;
    if (initial) {
      await openConversationFromDb(initial);
    } else {
      selectConversation(null);
    }
  } catch {
    dbSyncEnabled = false;
  }
}

async function openConversationFromDb(chat) {
  if (!chat) {
    selectConversation(null);
    return;
  }
  if (dbSyncEnabled && !chat._loaded) {
    try {
      const data = await apiConversationRequest(`/api/conversations/${encodeURIComponent(chat.id)}`);
      const full = data?.conversation;
      if (full && Array.isArray(full.messages)) {
        chat.title = full.title || chat.title;
        chat.title_source = full.title_source || chat.title_source;
        chat.draft = typeof full.draft === "string" ? full.draft : "";
        chat.messages = full.messages;
        chat._loaded = true;
      }
    } catch {}
  }
  selectConversation(chat);
}

document.addEventListener("lexi:db-ready", () => {
  if (dbSyncEnabled) return;
  dbSyncEnabled = true;
  syncConversationsFromDatabase();
});
try {
  const stored = JSON.parse(localStorage.getItem(historyKey) || "[]");
  if (!Array.isArray(stored) || !stored.every((chat) => (
    chat && typeof chat.id === "string" && typeof chat.title === "string"
    && Array.isArray(chat.messages) && chat.messages.every((message) => (
      message && ["user", "assistant"].includes(message.role)
      && (message.result !== undefined
        ? message.role === "assistant" && isAskResponse(message.result)
        : typeof message.text === "string")
    ))
  ))) throw new Error("Lịch sử không hợp lệ");
  conversations = stored;
} catch {
  historyStatus.textContent = "Không đọc được lịch sử đã lưu. Bạn vẫn có thể bắt đầu cuộc trò chuyện mới.";
}

function saveConversations() {
  try {
    localStorage.setItem(historyKey, JSON.stringify(conversations));
  } catch {
    historyStatus.textContent = "Không lưu được lịch sử. Nội dung trò chuyện có thể bị mất khi bạn đóng hoặc tải lại trang.";
  }
  renderChatHistory();
}

let historyFilterMode = "all";
const historyCountEl = document.querySelector("#historyCount");
document.querySelectorAll("[data-history-filter]").forEach((btn) => {
  btn.addEventListener("click", () => {
    historyFilterMode = btn.dataset.historyFilter === "pinned" ? "pinned" : "all";
    document.querySelectorAll("[data-history-filter]").forEach((b) => {
      b.classList.toggle("is-active", b === btn);
    });
    renderChatHistory();
  });
});

function renderChatHistory() {
  historyList.replaceChildren();
  newChatButton.disabled = chatPending;
  if (historyCountEl) {
    historyCountEl.textContent = conversations.length ? `(${conversations.length})` : "";
  }
  const ordered = [...conversations].sort((a, b) => Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)));
  const matches = ordered.filter((chat) => {
    if (historyFilterMode === "pinned" && !chat.pinned) return false;
    return normalize(chat.title).includes(normalize(historySearch.value));
  });
  if (!matches.length) {
    const empty = document.createElement("p");
    empty.className = "history-empty";
    empty.textContent = conversations.length
      ? (historyFilterMode === "pinned" ? "Chưa có cuộc trò chuyện nào được ghim." : "Không tìm thấy cuộc trò chuyện.")
      : "Chưa có cuộc trò chuyện nào.";
    historyList.append(empty);
  }
  for (const chat of matches) {
    const row = document.createElement("div");
    row.className = "history-row";
    const open = document.createElement("button");
    open.type = "button";
    open.textContent = chat.title;
    open.title = chat.title;
    open.disabled = chatPending;
    if (chat === activeConversation) open.setAttribute("aria-current", "true");
    open.addEventListener("click", () => {
      if (dbSyncEnabled) openConversationFromDb(chat);
      else selectConversation(chat);
    });
    const pin = document.createElement("button");
    pin.type = "button";
    pin.className = "history-pin-btn";
    pin.classList.toggle("is-pinned", Boolean(chat.pinned));
    pin.textContent = chat.pinned ? "★" : "☆";
    pin.setAttribute("aria-label", chat.pinned ? `Bỏ ghim ${chat.title}` : `Ghim ${chat.title}`);
    pin.title = chat.pinned ? "Bỏ ghim" : "Ghim lên đầu";
    pin.disabled = chatPending;
    pin.addEventListener("click", () => {
      chat.pinned = !chat.pinned;
      saveConversations();
      if (dbSyncEnabled) {
        apiConversationRequest(`/api/conversations/${encodeURIComponent(chat.id)}`, {
          method: "PATCH",
          body: JSON.stringify({ pinned: chat.pinned }),
        }).catch(() => {});
      }
    });
    const rename = document.createElement("button");
    rename.type = "button";
    rename.textContent = "✎";
    rename.setAttribute("aria-label", `Đổi tên ${chat.title}`);
    rename.disabled = chatPending;
    rename.addEventListener("click", () => {
      const title = window.prompt("Tên cuộc trò chuyện", chat.title);
      if (title?.trim()) {
        chat.title = title.trim().slice(0, 100);
        chat.title_source = "user";
        saveConversations();
        if (dbSyncEnabled) {
          apiConversationRequest(`/api/conversations/${encodeURIComponent(chat.id)}`, {
            method: "PATCH",
            body: JSON.stringify({ title: chat.title }),
          }).catch(() => {});
        }
      }
    });
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "×";
    remove.setAttribute("aria-label", `Xóa ${chat.title}`);
    remove.disabled = chatPending;
    remove.addEventListener("click", () => {
      if (!window.confirm(`Xóa cuộc trò chuyện “${chat.title}”?`)) return;
      conversations = conversations.filter((item) => item !== chat);
      if (dbSyncEnabled) {
        apiConversationRequest(`/api/conversations/${encodeURIComponent(chat.id)}`, {
          method: "DELETE",
        }).catch(() => {});
      }
      if (activeConversation === chat) {
        const next = conversations[0] || null;
        if (dbSyncEnabled) openConversationFromDb(next);
        else selectConversation(next);
      }
      saveConversations();
    });
    row.append(open, pin, rename, remove);
    historyList.append(row);
  }
  document.querySelector("#chatTitle").textContent = activeConversation?.title || "Lexi";
}

function ensureConversation() {
  if (activeConversation) return;
  activeConversation = {
    id: crypto.randomUUID(),
    title: "Trò chuyện mới",
    title_source: "initial",
    messages: [],
    draft: "",
    _loaded: true,
  };
  conversations.unshift(activeConversation);
  if (dbSyncEnabled) {
    apiConversationRequest("/api/conversations", {
      method: "POST",
      body: JSON.stringify({ id: activeConversation.id, title: activeConversation.title }),
    }).catch(() => {});
  }
}

function selectConversation(chat) {
  if (chatPending) return;
  activeConversation = chat;
  try {
    if (chat?.id) localStorage.setItem(activeConvStorageKey, chat.id);
    else localStorage.removeItem(activeConvStorageKey);
  } catch {}
  chatBody.replaceChildren();
  if (authGateBanner) chatBody.append(authGateBanner);
  chatPanel.dataset.empty = String(!chat?.messages.length);
  setHistoryOpen(false);
  if (!chat?.messages.length) {
    chatBody.append(chatWelcome, suggestions);
    suggestions.hidden = false;
  } else {
    for (const message of chat.messages) {
      if (message.result) {
        const reasoningCard = message.thinking ? createReasoningCardFromSnapshot(message.thinking) : null;
        appendAskResponse(message.result, { reasoningCard });
      } else appendMessage(message.role, message.text, "", message.payload?.context_attachments);
    }
    suggestions.hidden = true;
  }
  const lastQuestion = chat?.messages.filter((message) => message.role === "user").at(-1);
  const payload = lastQuestion?.payload;
  systemSelect.value = payload?.system === "b0" ? "b0" : "c1";
  legalTimeMode.value = payload?.legal_interval ? "interval" : "date";
  legalAsOfInput.value = typeof payload?.legal_as_of === "string" ? payload.legal_as_of : "";
  legalIntervalStart.value = typeof payload?.legal_interval?.start === "string" ? payload.legal_interval.start : "";
  legalIntervalEnd.value = typeof payload?.legal_interval?.end === "string" ? payload.legal_interval.end : "";
  legalTimeMode.dispatchEvent(new Event("change"));
  legalIntervalStart.dispatchEvent(new Event("change"));
  caseFacts.splice(0);
  for (const fact of Array.isArray(payload?.case_facts) ? payload.case_facts : []) {
    if (fact && typeof fact.type === "string" && typeof fact.value === "string") {
      caseFacts.push({ ...fact, case_fact_id: `event-${nextCaseFactId++}` });
    }
  }
  renderCaseFacts();
  chatInput.value = typeof chat?.draft === "string" ? chat.draft : "";
  resizeChatInput();
  renderChatHistory();
  chatInput.focus();
}

function startFreshConversation() {
  if (chatPending) return;
  if (activeConversation && !activeConversation.messages.length && !activeConversation.draft && !attachedContexts.length) return;
  attachedContexts = [];
  renderActiveContextBar();
  selectConversation(null);
  ensureConversation();
  saveConversations();
}
newChatButton.addEventListener("click", startFreshConversation);
const popupNewChatBtn = document.querySelector("#popupNewChat");
if (popupNewChatBtn) popupNewChatBtn.addEventListener("click", startFreshConversation);
historySearch.addEventListener("input", renderChatHistory);
function setChatSettingsOpen(open) {
  chatSettings.hidden = !open;
  document.querySelector("#toggleChatSettings").setAttribute("aria-expanded", String(open));
}
document.querySelector("#toggleChatSettings").addEventListener("click", () => {
  setChatSettingsOpen(chatSettings.hidden);
});
function setHistoryOpen(open) {
  chatPanel.dataset.historyOpen = String(open);
  document.querySelector("#toggleHistory").setAttribute("aria-expanded", String(open));
  if (open) historySearch.focus();
}
document.querySelector("#toggleHistory").addEventListener("click", () => setHistoryOpen(chatPanel.dataset.historyOpen !== "true"));
for (const id of ["#hideHistory", "#historyBackdrop"]) {
  document.querySelector(id).addEventListener("click", () => {
    setHistoryOpen(false);
    document.querySelector("#toggleHistory").focus();
  });
}
selectConversation(conversations[0] || null);
window.addEventListener("hashchange", showPage);
showPage();

for (const button of openChatButtons) {
  button.addEventListener("click", () => {
    lastChatOpener = button;
    if (button.dataset.quickChat !== undefined) setQuickChatOpen(!quickChatOpen);
    else setChatOpen(true);
  });
}

document.addEventListener("lexi:ask", (event) => {
  if (typeof event.detail?.question !== "string") return;
  chatInput.value = event.detail.question;
  chatInput.dispatchEvent(new Event("input", { bubbles: true }));
  lastChatOpener = document.querySelector(".chat-fab");
  setChatOpen(true);
});

closeChatButton.addEventListener("click", () => setChatOpen(false));
document.querySelector("#expandChat").addEventListener("click", () => setChatOpen(true));

function renderCaseFacts() {
  caseFactList.replaceChildren();
  for (const [index, fact] of caseFacts.entries()) {
    const item = document.createElement("li");
    item.textContent = `${FACT_LABELS[fact.type] || "Mốc sự kiện"}: ${fact.value}`;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Xóa";
    remove.setAttribute("aria-label", `Xóa mốc ${fact.value}`);
    remove.addEventListener("click", () => {
      caseFacts.splice(index, 1);
      renderCaseFacts();
    });
    item.append(remove);
    caseFactList.append(item);
  }
  renderActiveContextBar();
}

addCaseFact.addEventListener("click", () => {
  if (!caseFactDate.value) return;
  caseFacts.push({
    case_fact_id: `event-${nextCaseFactId++}`,
    type: caseFactType.value,
    value: caseFactDate.value,
  });
  caseFactDate.value = "";
  renderCaseFacts();
});

function appendMessage(role, text, className = "", contextAttachments = null) {
  chatPanel.dataset.empty = "false";
  chatWelcome.remove();
  suggestions.hidden = true;
  const message = document.createElement("div");
  message.className = `message ${role === "user" ? "user-message" : "assistant-message"} ${className}`.trim();
  if (className === "service-message") message.setAttribute("role", "alert");
  if (className === "pending-message") message.setAttribute("role", "status");

  const author = document.createElement("span");
  author.className = "message-author";
  if (role === "assistant") {
    const avatarWrap = document.createElement("span");
    avatarWrap.className = "author-avatar-wrap";
    const avatar = document.createElement("img");
    avatar.className = "author-avatar";
    avatar.src = "/static/img/logo-without-text.svg";
    avatar.alt = "";
    avatarWrap.append(avatar);
    const name = document.createElement("span");
    name.textContent = "Lexi";
    author.append(avatarWrap, name);
    if (className === "pending-message") {
      const liveDots = document.createElement("span");
      liveDots.className = "author-live-indicator";
      liveDots.setAttribute("aria-hidden", "true");
      liveDots.append(document.createElement("i"), document.createElement("i"), document.createElement("i"));
      author.append(liveDots);
    }
  } else {
    author.textContent = "Bạn";
  }

  message.append(author);
  if (role === "user" && Array.isArray(contextAttachments) && contextAttachments.length) {
    const ctxRow = document.createElement("div");
    ctxRow.className = "msg-context-list";
    for (const ctx of contextAttachments) {
      const tag = document.createElement("span");
      tag.className = "msg-context-tag";
      tag.textContent = formatContextChipLabel(ctx);
      if (ctx.document_title) tag.title = ctx.document_title;
      ctxRow.append(tag);
    }
    message.append(ctxRow);
  }

  const body = document.createElement("p");
  body.textContent = text;
  message.append(body);

  chatBody.append(message);
  chatBody.scrollTop = chatBody.scrollHeight;
  return message;
}

function setPending(pending) {
  chatPending = pending;
  for (const control of requestControls) control.disabled = pending;
  if (stopChatButton) {
    stopChatButton.hidden = !pending;
    sendButton.hidden = pending;
  }
  renderActiveContextBar();
  renderModelSwitcher();
  renderChatHistory();
  chatPanel.setAttribute("aria-busy", String(pending));
  chatBody.setAttribute("aria-busy", String(pending));
}

// Lời nhắn phụ khi một giai đoạn kéo dài: [giây chờ trong giai đoạn, câu hiển thị]. Chỉ giai đoạn (`stage`)
// và bước con (`substage`) do server gửi mới đổi trạng thái chính; lời nhắn phụ chỉ báo hệ thống vẫn đang chạy.
const THINKING_HINTS = {
  START: [
    [3, "Đang kết nối tới hệ thống hỏi đáp…"],
    [10, "Kết nối hơi lâu, vui lòng chờ thêm chút nữa…"],
  ],
  RETRIEVAL: [
    [3, "Đang rà các văn bản và phiên bản quy định liên quan…"],
    [9, "Đang đối chiếu hiệu lực và điều khoản giữa các văn bản…"],
    [20, "Câu hỏi cần đối chiếu nhiều văn bản, sắp xong…"],
  ],
  CONTEXT: [
    [3, "Đang sắp xếp các đoạn trích làm căn cứ…"],
  ],
  GENERATION: [
    [3, "Đang tổng hợp căn cứ pháp lý và cấu trúc câu trả lời…"],
    [8, "Đang chọn những đoạn quy định trả lời sát câu hỏi nhất…"],
    [16, "Đang hoàn thiện từng ý cho rõ ràng, dễ hiểu…"],
    [28, "Câu trả lời cần ghép nhiều căn cứ, thêm chút nữa…"],
    [48, "Vẫn đang soạn, câu hỏi này cần đối chiếu kỹ hơn…"],
  ],
  VERIFICATION: [
    [3, "Đang kiểm tra từng câu trả lời với đúng đoạn trích nguồn…"],
    [11, "Đang xác nhận độ chính xác của trích dẫn…"],
  ],
  REPAIR: [
    [3, "Đang tinh chỉnh lại phần chưa sát hoàn toàn với căn cứ…"],
    [14, "Sắp hoàn tất bản đã kiểm chứng…"],
  ],
};

const THINKING_STEPS = [
  ["RETRIEVAL", "Tra cứu", "Phân tích câu hỏi & tìm văn bản", "search"],
  ["CONTEXT", "Chuẩn bị căn cứ", "Chọn lọc điều khoản áp dụng", "book"],
  ["GENERATION", "Soạn trả lời", "Tổng hợp nội dung theo căn cứ", "pen"],
  ["VERIFICATION", "Đối chiếu", "Kiểm chứng với văn bản nguồn", "shield"],
];

const SUBSTAGE_LABELS = {
  CACHE_HIT: "Kiểm tra thông tin câu hỏi",
  QUERY_ANALYSIS: "Phân tích yêu cầu & mốc thời gian",
  QUERY_PLAN: "Phân tích các ý cần tra cứu",
  TEMPORAL_FILTER: "Kiểm tra hiệu lực văn bản",
  SEARCH: "Tìm kiếm các điều khoản pháp luật liên quan",
  MULTI_CHANNEL_SEARCH: "Tìm kiếm các điều khoản pháp luật liên quan",
  GRAPH_EXPANSION: "Đối chiếu điều khoản sửa đổi, bổ sung & dẫn chiếu",
  RERANKING: "Chọn lọc các điều khoản sát câu hỏi nhất",
  EVIDENCE_SELECTED: "Đã chọn tập căn cứ pháp lý",
  SELECTING_SEGMENTS: "Chọn lọc đoạn quy định trọng tâm",
  THINKING: "Tổng hợp từ các căn cứ đã chọn",
  MODEL_FALLBACK: "Đang tiếp tục xử lý câu trả lời",
  VERIFYING_CLAIMS: "Đối chiếu từng nhận định với nguồn",
};

function sanitizePublicStepText(raw, fallback = "") {
  if (typeof raw !== "string") return fallback;
  let text = raw.trim();
  if (!text) return fallback;
  if (/bóc tách|tách các ý hỏi.*luna|\bluna\b/i.test(text)) {
    return "Đang phân tích các ý cần tra cứu…";
  }
  if (/truy xuất đa kênh|bm25|dense|\bp1\b|bước\s*360|exact\s*\+|\brrf\b/i.test(text)) {
    return "Đang tìm kiếm các điều khoản pháp luật liên quan…";
  }
  if (/đồ thị|\br9\b|graph/i.test(text)) {
    return "Đang đối chiếu các điều khoản sửa đổi, bổ sung và hướng dẫn liên quan…";
  }
  if (/xếp hạng lại|ứng viên|issue-\d+|yuanbao|rerank/i.test(text)) {
    return "Đang chọn lọc các quy định sát với tình huống nhất…";
  }
  if (/bộ nhớ đệm|nhất quán|kết quả đã lưu/i.test(text)) {
    return "Đã đối chiếu văn bản pháp luật liên quan";
  }
  if (/mô hình dự phòng|mô hình chính đang bận/i.test(text)) {
    return "Đang tiếp tục xử lý câu trả lời…";
  }
  if (/gpu|worker|9router|kaggle|mdeberta|qwen|terra|sol/i.test(text)) {
    return fallback || "Đang xử lý thông tin pháp lý…";
  }
  text = text
    .replace(/^Suy luận ban đầu(…|\.\.\.)?$/i, "Phân tích câu hỏi")
    .replace(/^Tiếp tục suy luận & đối chiếu( nguồn)?(…|\.\.\.)?$/i, "Tổng hợp & đối chiếu nguồn")
    .replace(/^Đang tiếp tục suy luận(…|\.\.\.)?$/i, "Đang tổng hợp & đối chiếu nguồn…");
  return text;
}

const STAGE_PROGRESS = {
  START: 8,
  RETRIEVAL: 28,
  CONTEXT: 52,
  GENERATION: 76,
  REPAIR: 82,
  VERIFICATION: 92,
};

const SUBSTAGE_PROGRESS = {
  CACHE_HIT: 44,
  QUERY_ANALYSIS: 16,
  TEMPORAL_FILTER: 24,
  SEARCH: 32,
  GRAPH_EXPANSION: 40,
  RERANKING: 48,
  EVIDENCE_SELECTED: 58,
  SELECTING_SEGMENTS: 66,
  THINKING: 72,
  VERIFYING_CLAIMS: 94,
  POLISHING: 97,
};

function createThinkingIndicator(message, label) {
  const card = document.createElement("div");
  card.className = "reasoning-card is-running";
  card.dataset.stage = "START";

  const progressTrack = document.createElement("div");
  progressTrack.className = "reasoning-progress-track";
  progressTrack.setAttribute("aria-hidden", "true");
  const progressBar = document.createElement("div");
  progressBar.className = "reasoning-progress-bar";
  progressBar.style.width = "8%";
  progressTrack.append(progressBar);

  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "reasoning-toggle";
  toggle.setAttribute("aria-expanded", "true");

  const orb = document.createElement("span");
  orb.className = "reasoning-orb";
  orb.setAttribute("aria-hidden", "true");
  const orbActive = createIcon("sparkle", "orb-sparkle");
  const orbDone = createIcon("check", "orb-check");
  orb.append(orbActive, orbDone);

  const clock = document.createElement("span");
  clock.className = "thinking-time";
  clock.setAttribute("aria-hidden", "true");

  const chevron = document.createElement("span");
  chevron.className = "reasoning-chevron";
  chevron.setAttribute("aria-hidden", "true");
  chevron.append(createIcon("chevron", "chevron-svg"));

  label.remove();
  toggle.append(orb, label, clock, chevron);

  const body = document.createElement("div");
  body.className = "reasoning-body";
  const bodyInner = document.createElement("div");
  bodyInner.className = "reasoning-body-inner";

  // Lời nhắn phụ và timeline bước không đọc qua trình đọc màn hình: dòng chính đã có role="status".
  const hint = document.createElement("p");
  hint.className = "thinking-hint";
  hint.setAttribute("aria-hidden", "true");
  hint.hidden = true;

  const steps = document.createElement("ol");
  steps.className = "thinking-steps";
  steps.setAttribute("aria-hidden", "true");

  const stepEntries = THINKING_STEPS.map(([stageKey, titleText, defaultSub, iconName]) => {
    const item = document.createElement("li");
    item.dataset.stage = stageKey;
    const badge = document.createElement("span");
    badge.className = "step-icon-badge";
    badge.append(
      createIcon(iconName, "step-svg step-svg-main"),
      createIcon("check", "step-svg step-svg-done")
    );
    const content = document.createElement("div");
    content.className = "step-content";
    const head = document.createElement("div");
    head.className = "step-head";
    const title = document.createElement("span");
    title.className = "step-title";
    title.textContent = titleText;
    const dur = document.createElement("span");
    dur.className = "step-dur";
    head.append(title, dur);
    const sub = document.createElement("span");
    sub.className = "step-sub";
    sub.textContent = defaultSub;
    const subFeed = document.createElement("ul");
    subFeed.className = "step-subfeed";
    subFeed.hidden = true;
    content.append(head, sub, subFeed);
    item.append(badge, content);
    steps.append(item);
    return {
      stageKey,
      titleText,
      iconName,
      item,
      sub,
      subFeed,
      subItems: new Map(),
      dur,
      defaultSub,
      startedAt: null,
      completed: false,
    };
  });

  const docsWrap = document.createElement("div");
  docsWrap.className = "reasoning-docs";
  docsWrap.setAttribute("aria-hidden", "true");
  docsWrap.hidden = true;

  bodyInner.append(hint, steps, docsWrap);
  body.append(bodyInner);
  card.append(progressTrack, toggle, body);
  message.append(card);

  let collapsed = false;
  function setCollapsed(next) {
    collapsed = Boolean(next);
    card.classList.toggle("is-collapsed", collapsed);
    toggle.setAttribute("aria-expanded", String(!collapsed));
  }
  toggle.addEventListener("click", () => setCollapsed(!collapsed));

  const startedAt = Date.now();
  let stage = "START";
  let stageStartedAt = startedAt;
  let shownHint = "";
  let seenDocs = [];
  let maxProgress = 8;

  function setProgress(pct) {
    if (pct > maxProgress) {
      maxProgress = pct;
      progressBar.style.width = `${Math.min(100, pct)}%`;
    }
  }

  function formatDuration(ms) {
    const sec = Math.max(0.1, ms / 1000);
    return sec < 10 ? `${sec.toFixed(1).replace(".", ",")}s` : `${Math.round(sec)}s`;
  }

  function recordSubstep(entry, key, text) {
    for (const prev of entry.subItems.values()) {
      prev.classList.remove("is-live");
      prev.classList.add("is-done");
    }
    let li = entry.subItems.get(key);
    if (!li) {
      li = document.createElement("li");
      li.className = "substep-item is-live";
      const bullet = document.createElement("span");
      bullet.className = "substep-mark";
      bullet.append(createIcon("check", "substep-check"));
      const txt = document.createElement("span");
      txt.textContent = text;
      li.append(bullet, txt);
      entry.subItems.set(key, li);
      entry.subFeed.append(li);
      entry.subFeed.hidden = false;
      entry.sub.hidden = true;
    } else {
      li.classList.remove("is-done");
      li.classList.add("is-live");
      const txt = li.children[1];
      if (txt) txt.textContent = text;
    }
  }

  function finishSubsteps(entry) {
    for (const li of entry.subItems.values()) {
      li.classList.remove("is-live");
      li.classList.add("is-done");
    }
  }

  function renderDocuments(documents) {
    if (!Array.isArray(documents) || !documents.length) return;
    const cleaned = documents.filter((value) => typeof value === "string" && value.trim());
    if (!cleaned.length) return;
    seenDocs = cleaned;
    docsWrap.replaceChildren();
    const caption = document.createElement("span");
    caption.className = "reasoning-docs-label";
    caption.textContent = "Đang đọc căn cứ:";
    docsWrap.append(caption);
    for (const docLabel of cleaned.slice(0, 4)) {
      const chip = document.createElement("span");
      chip.className = "reasoning-doc-chip";
      const txt = document.createElement("span");
      txt.textContent = docLabel;
      chip.append(createIcon("doc", "doc-chip-icon"), txt);
      docsWrap.append(chip);
    }
    docsWrap.hidden = false;
  }

  function tick() {
    const now = Date.now();
    const total = Math.floor((now - startedAt) / 1000);
    clock.textContent = total >= 1 ? `${total} giây` : "";
    const inStage = (now - stageStartedAt) / 1000;
    let text = "";
    for (const [after, value] of THINKING_HINTS[stage] || []) {
      if (inStage >= after) text = value;
    }
    if (text !== shownHint) {
      shownHint = text;
      hint.hidden = !text;
      hint.textContent = text;
      hint.classList.remove("thinking-hint-in");
      void hint.offsetWidth;
      if (text) hint.classList.add("thinking-hint-in");
    }
  }

  const timer = window.setInterval(tick, 1000);
  tick();

  let completedNarrations = [];
  return {
    setStage(next, event = null) {
      const now = Date.now();
      const stageChanged = next && next !== stage;
      if (stageChanged) {
        const previousKey = stage === "REPAIR" ? "GENERATION" : stage;
        const previousEntry = stepEntries.find((entry) => entry.stageKey === previousKey);
        if (previousEntry && previousEntry.startedAt !== null && !previousEntry.completed) {
          previousEntry.dur.textContent = formatDuration(now - previousEntry.startedAt);
          previousEntry.completed = true;
          finishSubsteps(previousEntry);
        }
        stage = next;
        card.dataset.stage = next;
        stageStartedAt = now;
        if (Object.hasOwn(STAGE_PROGRESS, next)) setProgress(STAGE_PROGRESS[next]);
        const activeKey = next === "REPAIR" ? "GENERATION" : next;
        const activeIndex = stepEntries.findIndex((entry) => entry.stageKey === activeKey);
        stepEntries.forEach((entry, index) => {
          const isDone = activeIndex >= 0 && index < activeIndex;
          const isActive = index === activeIndex;
          entry.item.classList.toggle("is-done", isDone);
          entry.item.classList.toggle("is-active", isActive);
          if (isActive && entry.startedAt === null) entry.startedAt = now;
          if (isDone && !entry.completed) {
            entry.completed = true;
            finishSubsteps(entry);
            if (entry.startedAt !== null && !entry.dur.textContent) {
              entry.dur.textContent = formatDuration(now - entry.startedAt);
            }
          }
        });
      }
      if (event && typeof event === "object") {
        const activeKey = (next || stage) === "REPAIR" ? "GENERATION" : (next || stage);
        const activeEntry = stepEntries.find((entry) => entry.stageKey === activeKey);
        if (event.substage && Object.hasOwn(SUBSTAGE_PROGRESS, event.substage)) {
          setProgress(SUBSTAGE_PROGRESS[event.substage]);
        }
        if (activeEntry) {
          if (event.substage && Object.hasOwn(SUBSTAGE_LABELS, event.substage)) {
            const subText = event.detail || SUBSTAGE_LABELS[event.substage];
            activeEntry.sub.textContent = subText;
            recordSubstep(activeEntry, event.substage, subText);
          } else if (typeof event.detail === "string" && event.detail.trim()) {
            activeEntry.sub.textContent = event.detail.trim();
          } else if (next === "REPAIR") {
            const repairText = "Đang điều chỉnh theo kết quả kiểm chứng";
            activeEntry.sub.textContent = repairText;
            recordSubstep(activeEntry, "REPAIR", repairText);
          }
        }
        if (event.meta && Array.isArray(event.meta.documents)) {
          renderDocuments(event.meta.documents);
        }
      }
      tick();
    },
    setDraftStarted() {
      setProgress(86);
      const genEntry = stepEntries.find((entry) => entry.stageKey === "GENERATION");
      if (genEntry) {
        genEntry.sub.textContent = "Đang xuất câu trả lời trực tiếp…";
        recordSubstep(genEntry, "STREAMING", "Đang xuất câu trả lời trực tiếp…");
      }
    },
    complete(summaryText, narrationEntries = []) {
      window.clearInterval(timer);
      const now = Date.now();
      const totalSeconds = Math.max(1, Math.round((now - startedAt) / 1000));
      setProgress(100);
      for (const entry of stepEntries) {
        if (entry.startedAt !== null) {
          entry.item.classList.remove("is-active");
          entry.item.classList.add("is-done");
          finishSubsteps(entry);
          if (!entry.dur.textContent) entry.dur.textContent = formatDuration(now - entry.startedAt);
        }
      }
      completedNarrations = Array.isArray(narrationEntries)
        ? narrationEntries.filter((note) => typeof note === "string" && note.trim()).map((note) => note.trim())
        : [];
      if (completedNarrations.length) {
        const logWrap = document.createElement("div");
        logWrap.className = "reasoning-narration-log";
        logWrap.setAttribute("aria-hidden", "true");
        for (const note of completedNarrations) {
          const p = document.createElement("p");
          p.textContent = note;
          logWrap.append(p);
        }
        if (logWrap.children.length) bodyInner.append(logWrap);
      }
      hint.hidden = true;
      card.classList.remove("is-running");
      card.classList.add("is-complete");
      card.dataset.stage = "COMPLETE";
      label.removeAttribute("role");
      label.textContent = summaryText || (
        seenDocs.length
          ? `Đã tra cứu ${seenDocs.length} văn bản trong ${totalSeconds} giây`
          : `Đã xử lý trong ${totalSeconds} giây`
      );
      clock.textContent = "";
      setCollapsed(true);
      return card;
    },
    snapshot() {
      return {
        summary: label.textContent || "",
        docs: seenDocs.slice(0, 4),
        narrations: completedNarrations.slice(0, 4),
        steps: stepEntries
          .filter((entry) => entry.startedAt !== null)
          .map((entry) => ({
            stageKey: entry.stageKey,
            title: entry.titleText,
            icon: entry.iconName,
            duration: entry.dur.textContent || "",
            sub: entry.sub.textContent || "",
            substeps: Array.from(entry.subItems.values())
              .map((li) => li.children?.[1]?.textContent || "")
              .filter(Boolean),
          })),
      };
    },
    stop() {
      window.clearInterval(timer);
    },
  };
}

function resizeChatInput() {
  if (!chatInput) return;
  const maxHeight = chatPanel?.dataset?.mode === "popup" ? 148 : 240;
  chatInput.style.height = "auto";
  if (!chatInput.value) {
    chatInput.style.height = "";
    chatInput.style.overflowY = "hidden";
    return;
  }
  const scrollH = Number(chatInput.scrollHeight) || 0;
  if (scrollH > 0) {
    const nextH = Math.min(scrollH, maxHeight);
    chatInput.style.height = `${nextH}px`;
    chatInput.style.overflowY = scrollH > maxHeight ? "auto" : "hidden";
  } else {
    chatInput.style.overflowY = "hidden";
  }
}

function buildIrrrsSectionCard({
  kind = "think",
  titleText = "Suy luận",
  iconName = "sparkle",
  steps = [],
  docs = [],
  running = false,
  collapsed = false,
  durationText = "",
  labelNode = null,
}) {
  const card = document.createElement("div");
  const variant = kind === "tool" ? "irrrs-card--tool" : "irrrs-card--think";
  card.className = `reasoning-card ${variant} ${running ? "is-running" : "is-complete"}${collapsed ? " is-collapsed" : ""}`;

  let progressTrack = null;
  let progressBar = null;
  if (running) {
    progressTrack = document.createElement("div");
    progressTrack.className = "reasoning-progress-track";
    progressTrack.setAttribute("aria-hidden", "true");
    progressBar = document.createElement("div");
    progressBar.className = "reasoning-progress-bar";
    progressBar.style.width = "18%";
    progressTrack.append(progressBar);
  }

  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "reasoning-toggle";
  toggle.setAttribute("aria-expanded", collapsed ? "false" : "true");

  const orb = document.createElement("span");
  orb.className = "reasoning-orb";
  orb.setAttribute("aria-hidden", "true");
  orb.append(createIcon(iconName, "orb-sparkle"), createIcon("check", "orb-check"));

  const label = labelNode || document.createElement("p");
  if (!labelNode) {
    label.className = "response-meta thinking-label";
    label.textContent = titleText;
  }

  const clock = document.createElement("span");
  clock.className = "thinking-time";
  clock.setAttribute("aria-hidden", "true");
  clock.textContent = durationText;

  const chevron = document.createElement("span");
  chevron.className = "reasoning-chevron";
  chevron.setAttribute("aria-hidden", "true");
  chevron.append(createIcon("chevron", "chevron-svg"));

  toggle.append(orb, label, clock, chevron);

  const body = document.createElement("div");
  body.className = "reasoning-body";
  const bodyInner = document.createElement("div");
  bodyInner.className = "reasoning-body-inner";

  const stepList = document.createElement("ul");
  stepList.className = "irrrs-step-list";
  stepList.setAttribute("aria-hidden", "true");
  const stepNodes = new Map();

  function addStep(key, text, live = false) {
    const clean = typeof text === "string" ? text.trim() : "";
    if (!clean) return;
    if (live) {
      for (const node of stepNodes.values()) {
        node.classList.remove("is-live");
        node.classList.add("is-done");
      }
    }
    const existing = stepNodes.get(key);
    if (existing) {
      const span = existing.children?.[1];
      if (span) span.textContent = clean;
      existing.classList.toggle("is-live", live);
      existing.classList.toggle("is-done", !live);
      return;
    }
    const li = document.createElement("li");
    li.className = `substep-item ${live ? "is-live" : "is-done"}`;
    const mark = document.createElement("span");
    mark.className = "substep-mark";
    mark.append(createIcon("check", "substep-check"));
    const span = document.createElement("span");
    span.textContent = clean;
    li.append(mark, span);
    stepList.append(li);
    stepNodes.set(key, li);
  }

  for (let i = 0; i < steps.length; i += 1) {
    addStep(`s-${i}`, steps[i], false);
  }
  bodyInner.append(stepList);

  const docsWrap = document.createElement("div");
  docsWrap.className = "reasoning-docs";
  docsWrap.setAttribute("aria-hidden", "true");
  docsWrap.hidden = true;
  bodyInner.append(docsWrap);

  const thoughtWrap = document.createElement("div");
  thoughtWrap.className = "irrrs-thought-stream";
  thoughtWrap.hidden = true;
  const thoughtEl = document.createElement("p");
  thoughtEl.className = "irrrs-thought-text";
  thoughtWrap.append(thoughtEl);
  bodyInner.append(thoughtWrap);

  let latestThought = "";
  function setThoughtState(text, typing = false) {
    const clean = typeof text === "string" ? text.trim() : "";
    if (!clean) return;
    latestThought = clean;
    thoughtWrap.hidden = false;
    thoughtWrap.classList.toggle("is-typing", Boolean(typing));
  }

  let renderedDocs = [];
  function setDocs(list) {
    const cleaned = Array.isArray(list)
      ? list.filter((d) => typeof d === "string" && d.trim()).slice(0, 4)
      : [];
    if (!cleaned.length) return;
    renderedDocs = cleaned;
    docsWrap.hidden = false;
    docsWrap.replaceChildren();
    const caption = document.createElement("span");
    caption.className = "reasoning-docs-label";
    caption.textContent = "Đã đọc căn cứ:";
    docsWrap.append(caption);
    for (let idx = 0; idx < cleaned.length; idx += 1) {
      const docLabel = cleaned[idx];
      const chip = document.createElement("span");
      chip.className = "reasoning-doc-chip";
      if (typeof chip.style?.setProperty === "function") {
        chip.style.setProperty("--chip-i", String(idx));
      }
      const txt = document.createElement("span");
      txt.textContent = docLabel;
      chip.append(createIcon("doc", "doc-chip-icon"), txt);
      docsWrap.append(chip);
    }
  }
  if (docs.length) setDocs(docs);

  body.append(bodyInner);
  if (progressTrack) card.append(progressTrack);
  card.append(toggle, body);

  let isCollapsed = Boolean(collapsed);
  function setCollapsed(next) {
    isCollapsed = Boolean(next);
    card.classList.toggle("is-collapsed", isCollapsed);
    toggle.setAttribute("aria-expanded", isCollapsed ? "false" : "true");
  }
  toggle.addEventListener("click", () => setCollapsed(!isCollapsed));

  function setLabel(nextText) {
    const clean = typeof nextText === "string" ? nextText.trim() : "";
    if (!clean || label.textContent === clean) return;
    label.textContent = clean;
    label.classList.remove("is-label-swap");
    if (typeof label.offsetWidth === "number") {
      void label.offsetWidth;
    }
    label.classList.add("is-label-swap");
  }

  return {
    card,
    label,
    clock,
    progressBar,
    thoughtEl,
    addStep,
    setDocs,
    setLabel,
    setCollapsed,
    setThoughtState,
    getThought: () => latestThought,
    getSteps: () => Array.from(stepNodes.values()).map((li) => li.children?.[1]?.textContent || "").filter(Boolean),
    getDocs: () => renderedDocs.slice(),
    finishSteps() {
      for (const node of stepNodes.values()) {
        node.classList.remove("is-live");
        node.classList.add("is-done");
      }
      thoughtWrap.classList.remove("is-typing");
    },
    complete(finalTitle, finalDur = "") {
      this.finishSteps();
      if (progressBar) progressBar.style.width = "100%";
      card.classList.remove("is-running");
      card.classList.add("is-complete");
      if (finalTitle) label.textContent = finalTitle;
      clock.textContent = finalDur;
      setCollapsed(true);
    },
  };
}

function createInterleavedFlow(message, progressLabel) {
  const timeline = document.createElement("div");
  timeline.className = "irrrs-timeline";

  const startedAt = Date.now();
  let initStartedAt = startedAt;
  let toolStartedAt = null;
  let deepStartedAt = null;
  let initDone = false;
  let toolDone = false;
  let deepDone = false;
  let toolVisible = false;
  let deepVisible = false;
  let seenDocs = [];
  let introText = "";
  let transitionText = "";
  let currentStage = "START";

  const formatDur = (ms) => {
    const s = Math.max(0.1, ms / 1000);
    return s < 10 ? `${s.toFixed(1).replace(".", ",")}s` : `${Math.round(s)}s`;
  };

  progressLabel.remove();
  progressLabel.textContent = "Đang phân tích câu hỏi…";
  const initCard = buildIrrrsSectionCard({
    kind: "think",
    titleText: "Phân tích câu hỏi",
    iconName: "sparkle",
    running: true,
    collapsed: false,
    labelNode: progressLabel,
  });
  initCard.addStep("QUERY_ANALYSIS", "Phân tích yêu cầu & mốc thời gian", true);

  const introWrap = document.createElement("div");
  introWrap.className = "narration-block narration-intro";
  introWrap.hidden = true;
  const introEl = document.createElement("p");
  introEl.className = "narration-text";
  introWrap.append(introEl);

  const toolCard = buildIrrrsSectionCard({
    kind: "tool",
    titleText: "Đang tra cứu căn cứ pháp luật…",
    iconName: "search",
    running: true,
    collapsed: false,
  });
  toolCard.addStep("STAGE_RETRIEVAL", "Tra cứu", false);
  toolCard.addStep("STAGE_CONTEXT", "Chuẩn bị căn cứ", false);
  toolCard.card.hidden = true;

  const deepCard = buildIrrrsSectionCard({
    kind: "think",
    titleText: "Tổng hợp & đối chiếu nguồn…",
    iconName: "sparkle",
    running: true,
    collapsed: false,
  });
  deepCard.addStep("STAGE_GENERATION", "Soạn trả lời", false);
  deepCard.addStep("STAGE_VERIFICATION", "Đối chiếu", false);
  deepCard.card.hidden = true;

  const transitionWrap = document.createElement("div");
  transitionWrap.className = "narration-block narration-transition";
  transitionWrap.hidden = true;
  const transitionEl = document.createElement("p");
  transitionEl.className = "narration-text";
  transitionWrap.append(transitionEl);

  // Ba thanh shimmer siêu mảnh kiểu Claude hiển thị trong lúc chờ câu chữ đầu tiên.
  const skeletonWrap = document.createElement("div");
  skeletonWrap.className = "thinking-skeleton";
  skeletonWrap.setAttribute("aria-hidden", "true");
  for (let i = 0; i < 3; i += 1) {
    const line = document.createElement("span");
    line.className = `thinking-skeleton-line thinking-skeleton-line--${i + 1}`;
    skeletonWrap.append(line);
  }

  timeline.append(initCard.card, introWrap, toolCard.card, transitionWrap, deepCard.card, skeletonWrap);
  message.append(timeline);

  function hideSkeleton() {
    skeletonWrap.hidden = true;
  }

  function finishInit() {
    if (initDone) return;
    initDone = true;
    initCard.complete("Phân tích câu hỏi", formatDur(Date.now() - initStartedAt));
  }

  function ensureTool() {
    finishInit();
    if (!toolVisible) {
      toolVisible = true;
      toolStartedAt = Date.now();
      toolCard.card.hidden = false;
      toolCard.card.classList.add("is-entering");
    }
  }

  function finishTool(overrideTitle = null) {
    if (!toolVisible || toolDone) return;
    toolDone = true;
    const title = overrideTitle || (
      seenDocs.length
        ? `Tìm kiếm & tra cứu ${seenDocs.length} văn bản liên quan`
        : "Đã hoàn tất tra cứu văn bản pháp luật"
    );
    toolCard.complete(title, formatDur(Date.now() - (toolStartedAt || startedAt)));
  }

  function ensureDeep() {
    finishInit();
    finishTool();
    if (!deepVisible) {
      deepVisible = true;
      deepStartedAt = Date.now();
      deepCard.card.hidden = false;
      deepCard.card.classList.add("is-entering");
    }
  }

  const timer = window.setInterval(() => {
    const now = Date.now();
    if (!initDone) {
      initCard.clock.textContent = `${Math.max(1, Math.floor((now - initStartedAt) / 1000))}s`;
    } else if (toolVisible && !toolDone) {
      toolCard.clock.textContent = `${Math.max(1, Math.floor((now - (toolStartedAt || now)) / 1000))}s`;
    } else if (deepVisible && !deepDone) {
      deepCard.clock.textContent = `${Math.max(1, Math.floor((now - (deepStartedAt || now)) / 1000))}s`;
    }
  }, 1000);

  return {
    timeline,
    introWrap,
    introEl,
    transitionWrap,
    transitionEl,
    initThoughtEl: initCard.thoughtEl,
    deepThoughtEl: deepCard.thoughtEl,
    hideSkeleton,
    onThinking(phase, text, done) {
      const clean = (text || "").trim();
      if (!clean) return;
      hideSkeleton();
      const normPhase = String(phase || "GENERATION").toUpperCase();
      if (normPhase === "PLAN") {
        initCard.setThoughtState(clean, !done);
        if (!initDone) {
          initCard.setLabel("Đang suy luận & phân tích các ý cần tra cứu…");
        }
      } else {
        ensureDeep();
        deepCard.card.dataset.stage = normPhase === "REPAIR" ? "REPAIR" : "GENERATION";
        deepCard.setThoughtState(clean, !done);
        if (!deepDone) {
          deepCard.setLabel("Đang suy luận & tổng hợp căn cứ pháp lý…");
        }
      }
    },
    onNarration(phase, text, done) {
      const clean = (text || "").trim();
      if (!clean) return;
      hideSkeleton();
      if (phase === "INTRO") {
        introText = clean;
        finishInit();
        introWrap.hidden = false;
        introWrap.classList.toggle("is-typing", !done);
      } else {
        transitionText = clean;
        finishInit();
        finishTool();
        transitionWrap.hidden = false;
        transitionWrap.classList.toggle("is-typing", !done);
      }
    },
    setStage(stage, event = null) {
      currentStage = stage || currentStage;
      const sub = event && typeof event === "object" ? event.substage : null;
      const rawDetail = event && typeof event === "object" && typeof event.detail === "string"
        ? event.detail.trim()
        : "";
      const fallbackSub = sub && Object.hasOwn(SUBSTAGE_LABELS, sub) ? SUBSTAGE_LABELS[sub] : "";
      const stepLabel = sanitizePublicStepText(rawDetail, fallbackSub) || fallbackSub;

      if (event?.meta && Array.isArray(event.meta.documents)) {
        const cleaned = event.meta.documents.filter((d) => typeof d === "string" && d.trim()).slice(0, 4);
        if (cleaned.length) {
          seenDocs = cleaned;
          ensureTool();
          toolCard.setDocs(cleaned);
        }
      }

      if (
        stage === "RETRIEVAL"
        && (sub === "QUERY_ANALYSIS" || sub === "QUERY_PLAN" || sub === "QUERY_PLAN_READY" || sub === "SCOPE_SPLIT")
      ) {
        if (!initDone) {
          initCard.setLabel(stepLabel || "Đang phân tích câu hỏi…");
          initCard.addStep(sub, stepLabel || "Phân tích yêu cầu & mốc thời gian", sub !== "QUERY_PLAN_READY");
          if (sub === "QUERY_PLAN_READY" && Array.isArray(event?.meta?.issues)) {
            event.meta.issues.slice(0, 4).forEach((issueTxt, idx) => {
              if (typeof issueTxt === "string" && issueTxt.trim()) {
                initCard.addStep(`PLAN_ISSUE_${idx}`, `Ý ${idx + 1}: ${issueTxt.trim()}`, false);
              }
            });
          }
          if (initCard.progressBar) {
            initCard.progressBar.style.width = sub === "QUERY_PLAN_READY" ? "92%" : "60%";
          }
        }
        return;
      }

      if (
        stage === "RETRIEVAL"
        || sub === "EVIDENCE_SELECTED"
        || sub === "CACHE_HIT"
        || sub === "TEMPORAL_FILTER"
        || sub === "SEARCH"
        || sub === "MULTI_CHANNEL_SEARCH"
        || sub === "GRAPH_EXPANSION"
        || sub === "RERANKING"
      ) {
        ensureTool();
        toolCard.setLabel(stepLabel || "Đang tra cứu căn cứ pháp luật…");
        if (stepLabel) {
          toolCard.addStep(sub || `r-${toolCard.getSteps().length}`, stepLabel, true);
        }
        if (toolCard.progressBar && sub && Object.hasOwn(SUBSTAGE_PROGRESS, sub)) {
          toolCard.progressBar.style.width = `${Math.min(96, Math.max(24, SUBSTAGE_PROGRESS[sub] + 20))}%`;
        }
        return;
      }

      if (stage === "CONTEXT" || stage === "GENERATION" || stage === "REPAIR" || stage === "VERIFICATION") {
        ensureDeep();
        deepCard.card.dataset.stage = stage;
        const defaultByStage = {
          CONTEXT: "Đang chuẩn bị căn cứ cho câu trả lời…",
          GENERATION: "Đang soạn câu trả lời…",
          REPAIR: "Đang điều chỉnh câu trả lời theo kết quả kiểm chứng…",
          VERIFICATION: "Đang đối chiếu câu trả lời với nguồn…",
        };
        const labelText = stepLabel || defaultByStage[stage] || "Đang tổng hợp & đối chiếu nguồn…";
        deepCard.setLabel(labelText);
        deepCard.addStep(sub || stage, labelText, true);
        if (deepCard.progressBar) {
          const pct = stage === "VERIFICATION" ? 90 : stage === "GENERATION" ? 68 : 42;
          deepCard.progressBar.style.width = `${pct}%`;
        }
      }
    },
    setDraftStarted() {
      hideSkeleton();
      if (deepVisible && !deepDone) {
        deepCard.card.dataset.stage = "GENERATION";
        deepCard.addStep("STREAMING", "Đang hoàn thiện và trình bày câu trả lời", true);
        if (deepCard.progressBar) deepCard.progressBar.style.width = "82%";
      }
    },
    setAnswerStreamStarted() {
      hideSkeleton();
      finishInit();
      finishTool();
      if (deepVisible && !deepDone) {
        deepDone = true;
        deepCard.complete(
          "Tổng hợp & đối chiếu nguồn",
          formatDur(Date.now() - (deepStartedAt || startedAt))
        );
      }
    },
    complete(summaryText, narrationEntries = [], isCached = false) {
      window.clearInterval(timer);
      hideSkeleton();
      const now = Date.now();
      const totalSeconds = Math.max(1, Math.round((now - startedAt) / 1000));
      finishInit();
      const cachedDoneTitle = seenDocs.length
        ? `Tra cứu ${seenDocs.length} văn bản liên quan`
        : "Đã đối chiếu văn bản pháp luật";
      if (toolVisible) {
        if (isCached) {
          toolCard.label.textContent = cachedDoneTitle;
        }
        finishTool(
          isCached
            ? cachedDoneTitle
            : (seenDocs.length ? `Tra cứu ${seenDocs.length} văn bản liên quan` : null)
        );
      } else if (isCached) {
        initCard.complete("Phân tích câu hỏi", formatDur(now - initStartedAt));
      }
      if (deepVisible && !deepDone) {
        deepDone = true;
        deepCard.complete(
          "Tổng hợp & đối chiếu nguồn",
          formatDur(now - (deepStartedAt || startedAt))
        );
      }
      introWrap.classList.remove("is-typing");
      transitionWrap.classList.remove("is-typing");
      progressLabel.removeAttribute("role");

      const irrrsBlocks = [];
      const initThought = initCard.getThought();
      if (initCard.getSteps().length || initThought) {
        irrrsBlocks.push({
          type: "think",
          phase: "initial",
          title: sanitizePublicStepText(initCard.label.textContent, "Phân tích câu hỏi"),
          duration: initCard.clock.textContent || "",
          steps: initCard.getSteps(),
          ...(initThought ? { thought: initThought } : {}),
        });
      }
      if (introText) {
        irrrsBlocks.push({ type: "narration", phase: "INTRO", text: introText });
      }
      if (toolVisible) {
        irrrsBlocks.push({
          type: "tool",
          phase: "retrieval",
          title: sanitizePublicStepText(toolCard.label.textContent, "Tra cứu văn bản pháp luật"),
          duration: toolCard.clock.textContent || "",
          steps: toolCard.getSteps(),
          docs: toolCard.getDocs(),
        });
      }
      if (transitionText) {
        irrrsBlocks.push({ type: "narration", phase: "POST_RETRIEVAL", text: transitionText });
      }
      const deepThought = deepCard.getThought();
      if (deepVisible || deepThought) {
        irrrsBlocks.push({
          type: "think",
          phase: "continue",
          title: sanitizePublicStepText(deepCard.label.textContent, "Tổng hợp & đối chiếu nguồn"),
          duration: deepCard.clock.textContent || "",
          steps: deepCard.getSteps(),
          ...(deepThought ? { thought: deepThought } : {}),
        });
      }

      const finalSummary = sanitizePublicStepText(
        summaryText,
        seenDocs.length
          ? `Đã tra cứu ${seenDocs.length} văn bản trong ${totalSeconds} giây`
          : `Đã xử lý trong ${totalSeconds} giây`
      );
      const snapshot = {
        summary: finalSummary,
        docs: seenDocs.slice(0, 4),
        narrations: Array.isArray(narrationEntries) ? narrationEntries.filter(Boolean).slice(0, 4) : [],
        steps: [
          ...(initCard.getSteps().length ? [{ stageKey: "RETRIEVAL", title: "Tra cứu", icon: "search", duration: toolCard.clock.textContent || "", substeps: [...initCard.getSteps(), ...toolCard.getSteps()] }] : []),
          ...(deepCard.getSteps().length ? [{ stageKey: "VERIFICATION", title: "Đối chiếu", icon: "shield", duration: deepCard.clock.textContent || "", substeps: deepCard.getSteps() }] : []),
        ],
        irrrs: irrrsBlocks,
      };
      const digestNode = buildIrrrsDigestNode(snapshot);
      return { node: digestNode || timeline, snapshot };
    },
    stop() {
      window.clearInterval(timer);
    },
  };
}

function buildIrrrsDigestNode(snapshot) {
  if (!snapshot || typeof snapshot !== "object") return null;
  const blocks = Array.isArray(snapshot.irrrs) ? snapshot.irrrs.filter((b) => b && typeof b === "object") : [];
  if (!blocks.length) return null;

  const details = document.createElement("details");
  details.className = "irrrs-digest";

  const summary = document.createElement("summary");
  summary.className = "irrrs-digest-summary";

  const docsCount = Array.isArray(snapshot.docs) ? snapshot.docs.length : 0;
  const phaseCount = blocks.filter((b) => b.type === "think" || b.type === "tool").length;
  const defaultSummary = docsCount
    ? `Đã tra cứu ${docsCount} văn bản & đối chiếu nguồn`
    : "Đã phân tích & đối chiếu nguồn";
  let labelText = typeof snapshot.summary === "string" && snapshot.summary.trim()
    ? sanitizePublicStepText(snapshot.summary, defaultSummary)
    : defaultSummary;
  if (phaseCount > 1 && !labelText.includes("bước")) {
    labelText = `${labelText} · ${phaseCount} bước`;
  }

  const labelSpan = document.createElement("span");
  labelSpan.textContent = labelText;
  summary.append(
    createIcon("check", "irrrs-digest-check"),
    labelSpan,
    createIcon("chevron", "irrrs-digest-chevron"),
  );

  const body = document.createElement("div");
  body.className = "irrrs-digest-body";
  for (const block of blocks) {
    if (block.type === "narration" && typeof block.text === "string" && block.text.trim()) {
      const p = document.createElement("p");
      p.className = "irrrs-digest-narration";
      p.textContent = block.text.trim();
      body.append(p);
    } else if (block.type === "think" || block.type === "tool") {
      const stepWrap = document.createElement("div");
      stepWrap.className = "irrrs-digest-step";
      const head = document.createElement("div");
      head.className = "irrrs-digest-step-head";
      const title = document.createElement("span");
      const defaultBlockTitle = block.type === "tool" ? "Tra cứu văn bản pháp luật" : "Phân tích & tổng hợp";
      title.textContent = sanitizePublicStepText(block.title, defaultBlockTitle) || defaultBlockTitle;
      head.append(title);
      if (typeof block.duration === "string" && block.duration.trim()) {
        const dur = document.createElement("span");
        dur.className = "irrrs-digest-step-dur";
        dur.textContent = block.duration.trim();
        head.append(dur);
      }
      stepWrap.append(head);
      if (Array.isArray(block.steps) && block.steps.length) {
        const ul = document.createElement("ul");
        ul.className = "irrrs-digest-sublist";
        const seenSteps = new Set();
        for (const item of block.steps.slice(0, 6)) {
          const cleanItem = sanitizePublicStepText(item, "");
          if (!cleanItem || seenSteps.has(cleanItem)) continue;
          seenSteps.add(cleanItem);
          const li = document.createElement("li");
          li.textContent = cleanItem;
          ul.append(li);
        }
        if (ul.children.length) stepWrap.append(ul);
      }
      if (Array.isArray(block.docs) && block.docs.length) {
        const docWrap = document.createElement("div");
        docWrap.className = "irrrs-digest-docs";
        for (const docLabel of block.docs.slice(0, 6)) {
          if (typeof docLabel !== "string" || !docLabel.trim()) continue;
          const chip = document.createElement("span");
          chip.className = "irrrs-digest-doc";
          chip.textContent = docLabel.trim();
          docWrap.append(chip);
        }
        if (docWrap.children.length) stepWrap.append(docWrap);
      }
      if (typeof block.thought === "string" && block.thought.trim()) {
        const thoughtP = document.createElement("p");
        thoughtP.className = "irrrs-digest-thought";
        thoughtP.textContent = block.thought.trim();
        stepWrap.append(thoughtP);
      }
      body.append(stepWrap);
    }
  }
  details.append(summary, body);
  return details;
}

function createReasoningCardFromSnapshot(snapshot) {
  if (!snapshot || typeof snapshot !== "object") {
    return null;
  }
  if (Array.isArray(snapshot.irrrs) && snapshot.irrrs.length) {
    const digest = buildIrrrsDigestNode(snapshot);
    if (digest) return digest;
  }
  if (typeof snapshot.summary !== "string" || !snapshot.summary.trim()) {
    return null;
  }
  const card = document.createElement("div");
  card.className = "reasoning-card is-complete is-collapsed";
  card.dataset.stage = "COMPLETE";

  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "reasoning-toggle";
  toggle.setAttribute("aria-expanded", "false");

  const orb = document.createElement("span");
  orb.className = "reasoning-orb";
  orb.setAttribute("aria-hidden", "true");
  orb.append(createIcon("sparkle", "orb-sparkle"), createIcon("check", "orb-check"));

  const label = document.createElement("p");
  label.className = "response-meta thinking-label";
  label.textContent = snapshot.summary.trim();

  const chevron = document.createElement("span");
  chevron.className = "reasoning-chevron";
  chevron.setAttribute("aria-hidden", "true");
  chevron.append(createIcon("chevron", "chevron-svg"));

  toggle.append(orb, label, chevron);

  const body = document.createElement("div");
  body.className = "reasoning-body";
  const bodyInner = document.createElement("div");
  bodyInner.className = "reasoning-body-inner";

  const stepMetaByKey = new Map([
    ["RETRIEVAL", { title: "Tra cứu", icon: "search" }],
    ["CONTEXT", { title: "Chuẩn bị căn cứ", icon: "book" }],
    ["GENERATION", { title: "Soạn trả lời", icon: "pen" }],
    ["VERIFICATION", { title: "Đối chiếu", icon: "shield" }],
  ]);
  if (Array.isArray(snapshot.steps) && snapshot.steps.length) {
    const stepsList = document.createElement("ol");
    stepsList.className = "thinking-steps";
    stepsList.setAttribute("aria-hidden", "true");
    for (const step of snapshot.steps) {
      if (!step || typeof step !== "object") continue;
      const meta = stepMetaByKey.get(step.stageKey) || { title: step.title || "Xử lý", icon: "sparkle" };
      const item = document.createElement("li");
      item.className = "is-done";
      const badge = document.createElement("span");
      badge.className = "step-icon-badge";
      badge.append(
        createIcon(step.icon || meta.icon, "step-svg step-svg-main"),
        createIcon("check", "step-svg step-svg-done")
      );
      const content = document.createElement("div");
      content.className = "step-content";
      const head = document.createElement("div");
      head.className = "step-head";
      const title = document.createElement("span");
      title.className = "step-title";
      title.textContent = typeof step.title === "string" && step.title ? step.title : meta.title;
      const dur = document.createElement("span");
      dur.className = "step-dur";
      dur.textContent = typeof step.duration === "string" ? step.duration : "";
      head.append(title, dur);
      content.append(head);
      if (Array.isArray(step.substeps) && step.substeps.length) {
        const feed = document.createElement("ul");
        feed.className = "step-subfeed";
        for (const text of step.substeps) {
          if (typeof text !== "string" || !text.trim()) continue;
          const li = document.createElement("li");
          li.className = "substep-item is-done";
          const bullet = document.createElement("span");
          bullet.className = "substep-mark";
          bullet.append(createIcon("check", "substep-check"));
          const txt = document.createElement("span");
          txt.textContent = text;
          li.append(bullet, txt);
          feed.append(li);
        }
        if (feed.children.length) content.append(feed);
      } else if (typeof step.sub === "string" && step.sub.trim()) {
        const sub = document.createElement("span");
        sub.className = "step-sub";
        sub.textContent = step.sub;
        content.append(sub);
      }
      item.append(badge, content);
      stepsList.append(item);
    }
    if (stepsList.children.length) bodyInner.append(stepsList);
  }

  if (Array.isArray(snapshot.docs) && snapshot.docs.length) {
    const docsWrap = document.createElement("div");
    docsWrap.className = "reasoning-docs";
    docsWrap.setAttribute("aria-hidden", "true");
    const caption = document.createElement("span");
    caption.className = "reasoning-docs-label";
    caption.textContent = "Đã đọc căn cứ:";
    docsWrap.append(caption);
    for (const docLabel of snapshot.docs.slice(0, 4)) {
      if (typeof docLabel !== "string" || !docLabel.trim()) continue;
      const chip = document.createElement("span");
      chip.className = "reasoning-doc-chip";
      const txt = document.createElement("span");
      txt.textContent = docLabel;
      chip.append(createIcon("doc", "doc-chip-icon"), txt);
      docsWrap.append(chip);
    }
    bodyInner.append(docsWrap);
  }

  if (Array.isArray(snapshot.narrations) && snapshot.narrations.length) {
    const logWrap = document.createElement("div");
    logWrap.className = "reasoning-narration-log";
    logWrap.setAttribute("aria-hidden", "true");
    for (const note of snapshot.narrations) {
      if (typeof note !== "string" || !note.trim()) continue;
      const p = document.createElement("p");
      p.textContent = note.trim();
      logWrap.append(p);
    }
    if (logWrap.children.length) bodyInner.append(logWrap);
  }

  body.append(bodyInner);
  card.append(toggle, body);

  let collapsed = true;
  toggle.addEventListener("click", () => {
    collapsed = !collapsed;
    card.classList.toggle("is-collapsed", collapsed);
    toggle.setAttribute("aria-expanded", String(!collapsed));
  });
  return card;
}

function createSmoothStreamer(container, onFrame, options = {}) {
  let target = "";
  let shown = 0;
  let frameId = null;
  let lastFrameAt = 0;
  let caretVisible = options.caret !== false;
  let settledNode = null;
  let caretNode = null;
  const liveChunks = [];
  const MAX_LIVE_CHUNKS = 14;
  const hasRaf = typeof requestAnimationFrame === "function";
  const hasRichDom = typeof document.createTextNode === "function";
  const cancelRaf = typeof cancelAnimationFrame === "function" ? cancelAnimationFrame : () => {};
  const isReducedMotion = () => Boolean(
    typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches
  );

  function useRichStream() {
    return hasRaf && hasRichDom && !isReducedMotion();
  }

  function renderPlain(value) {
    settledNode = null;
    caretNode = null;
    liveChunks.length = 0;
    container.textContent = value;
  }

  function ensureRichNodes() {
    if (settledNode && caretNode) return;
    container.textContent = "";
    settledNode = document.createTextNode("");
    caretNode = document.createElement("span");
    caretNode.className = "stream-caret";
    caretNode.setAttribute("aria-hidden", "true");
    caretNode.hidden = !caretVisible;
    liveChunks.length = 0;
    container.append(settledNode, caretNode);
  }

  function appendRichChunk(slice) {
    if (!slice) return;
    ensureRichNodes();
    const span = document.createElement("span");
    span.className = "stream-chunk";
    span.textContent = slice;
    container.insertBefore(span, caretNode);
    liveChunks.push(span);
    // Gộp các cụm chữ đã fade xong vào TextNode duy nhất để DOM luôn nhẹ 60fps.
    while (liveChunks.length > MAX_LIVE_CHUNKS) {
      const oldest = liveChunks.shift();
      settledNode.data += oldest.textContent || "";
      oldest.remove();
    }
  }

  function nextChunkEnd(text, from) {
    const remaining = text.length - from;
    const idealStep = remaining > 120
      ? Math.min(26, Math.ceil(remaining / 5))
      : remaining > 40
        ? Math.min(14, Math.ceil(remaining / 6))
        : Math.max(4, Math.min(10, Math.ceil(remaining / 4)));
    let end = Math.min(text.length, from + idealStep);
    if (end < text.length) {
      // Ưu tiên kết thúc trọn từ tiếng Việt để từng từ fade-in mềm kiểu Claude.
      const lookAheadLimit = Math.min(text.length, end + 8);
      for (let i = end; i < lookAheadLimit; i += 1) {
        if (/\s/.test(text[i])) {
          end = i + 1;
          break;
        }
      }
    }
    return end;
  }

  function step(now) {
    frameId = null;
    if (shown >= target.length) return;
    // Giữ nhịp xuất cụm từ ~28ms/lần để mắt cảm nhận được độ mờ-hiện mượt kiểu Claude.
    if (lastFrameAt && typeof now === "number" && (now - lastFrameAt) < 24 && (target.length - shown) < 90) {
      frameId = requestAnimationFrame(step);
      return;
    }
    lastFrameAt = typeof now === "number" ? now : Date.now();
    const nextEnd = nextChunkEnd(target, shown);
    const slice = target.slice(shown, nextEnd);
    shown = nextEnd;
    if (useRichStream()) {
      appendRichChunk(slice);
    } else {
      renderPlain(target.slice(0, shown));
    }
    onFrame?.();
    if (shown < target.length) {
      frameId = requestAnimationFrame(step);
    }
  }

  return {
    push(nextText) {
      if (!nextText) {
        this.reset();
        return;
      }
      if (!useRichStream()) {
        this.stop();
        target = nextText;
        shown = nextText.length;
        renderPlain(target);
        onFrame?.();
        return;
      }
      if (!nextText.startsWith(target.slice(0, shown))) {
        shown = 0;
        lastFrameAt = 0;
        settledNode = null;
        caretNode = null;
        liveChunks.length = 0;
        container.textContent = "";
      }
      target = nextText;
      if (caretNode) caretNode.hidden = !caretVisible;
      if (frameId === null && shown < target.length) {
        frameId = requestAnimationFrame(step);
      }
    },
    setCaretVisible(visible) {
      caretVisible = Boolean(visible);
      if (caretNode) caretNode.hidden = !caretVisible;
    },
    reset() {
      this.stop();
      target = "";
      shown = 0;
      lastFrameAt = 0;
      renderPlain("");
    },
    stop() {
      if (frameId !== null) {
        cancelRaf(frameId);
        frameId = null;
      }
      if (caretNode) caretNode.hidden = true;
    },
  };
}

function isAskResponse(value) {
  return Boolean(
    value
    && typeof value === "object"
    && !Array.isArray(value)
    && typeof value.answer === "string"
    && typeof value.status === "string"
    && ["B0", "C1"].includes(value.system)
    && (value.legal_as_of === null || typeof value.legal_as_of === "string" || Array.isArray(value.legal_as_of))
    && Array.isArray(value.evidence)
    && value.evidence.every((row) => row && typeof row.evidence_id === "string" && typeof row.text === "string")
    && Array.isArray(value.citations)
    && Array.isArray(value.evidence_path)
  );
}

function formatLegalAsOf(value) {
  if (typeof value === "string") return value;
  if (!Array.isArray(value)) return "";
  const formatted = value.map((item) => {
    if (!item || typeof item !== "object" || Array.isArray(item)) return String(item);
    if (typeof item.legal_as_of === "string" && item.legal_as_of.trim()) return item.legal_as_of.trim();
    const interval = item.legal_interval;
    if (interval && typeof interval === "object") {
      const start = typeof interval.start === "string" ? interval.start : "?";
      const end = typeof interval.end === "string" ? interval.end : "?";
      return `${start} – ${end}`;
    }
    return "Chưa xác định";
  });
  return [...new Set(formatted.filter(Boolean))].join("; ");
}

async function askApi(payload, onEvent = () => {}, signal = undefined) {
  let response;
  try {
    const headers = {
      "Content-Type": "application/json",
      Accept: "application/x-ndjson",
      ...(authState.csrfToken ? { "X-CSRF-Token": authState.csrfToken } : {}),
    };
    const options = {
      method: "POST",
      credentials: "same-origin",
      headers,
      body: JSON.stringify(payload),
    };
    if (signal) options.signal = signal;
    response = await fetch("/api/ask", options);
    if (response.status === 401) {
      authState = { ...authState, authenticated: false, user: null, csrfToken: null, authRequired: true };
      renderAuthControls();
      throw new Error("Phiên đăng nhập đã hết hạn hoặc bạn chưa đăng nhập. Vui lòng bấm Đăng nhập tài khoản để tiếp tục.");
    }
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    throw new Error("Không kết nối được dịch vụ hỏi đáp. Vui lòng thử lại.");
  }

  let result;
  if (response.ok && response.headers.get("Content-Type")?.includes("application/x-ndjson")) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    try {
      while (true) {
        const { value, done } = await reader.read();
        buffer += decoder.decode(value, { stream: !done });
        let newline;
        while ((newline = buffer.indexOf("\n")) >= 0) {
          const line = buffer.slice(0, newline);
          buffer = buffer.slice(newline + 1);
          if (!line.trim()) continue;
          const event = JSON.parse(line);
          if (event.error) throw new Error(event.error.detail || "Không thể xử lý yêu cầu.");
          if (event.result) {
            if (!isAskResponse(event.result)) throw new Error("Dịch vụ hỏi đáp trả về sai định dạng.");
            return event.result;
          }
          onEvent(event);
        }
        if (done) throw new Error("Kết nối đã đóng trước khi có kết quả. Vui lòng thử lại.");
      }
    } finally {
      await reader.cancel();
    }
  }
  try {
    result = await response.json();
  } catch {
    throw new Error("Dịch vụ hỏi đáp trả về dữ liệu không hợp lệ.");
  }
  if (!response.ok) {
    const detail = result && typeof result.detail === "string" ? result.detail : null;
    throw new Error(detail || `Dịch vụ hỏi đáp trả lỗi HTTP ${response.status}.`);
  }
  if (!isAskResponse(result)) throw new Error("Dịch vụ hỏi đáp trả về sai định dạng.");
  return result;
}

function safeHttpUrl(value) {
  if (typeof value !== "string") return null;
  try {
    const url = new URL(value);
    return ["http:", "https:"].includes(url.protocol) ? url.href : null;
  } catch {
    return null;
  }
}

function safeDocumentUrl(value) {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  if (!/^\/documents\/[^/?#]+(?:\?[^#]*)?$/.test(trimmed)) return null;
  return trimmed;
}

function buildCitationDocumentUrl(citation, evidenceRow, index) {
  const basePath = safeDocumentUrl(citation?.document_url);
  if (!basePath) return null;
  const [pathname, rawQuery = ""] = basePath.split("?");
  const params = new URLSearchParams(rawQuery);
  const rawEvidence = typeof evidenceRow?.text === "string" ? evidenceRow.text.replace(/\s+/g, " ").trim() : "";
  if (rawEvidence) {
    params.set("quote", rawEvidence.slice(0, 260));
  }
  const label = typeof citation?.label === "string" && citation.label.trim() ? citation.label.trim() : "";
  if (index) {
    params.set("cite", label ? `Căn cứ ${index} · ${label.slice(0, 90)}` : `Căn cứ ${index}`);
  }
  const query = params.toString();
  return query ? `${pathname}?${query}` : pathname;
}

if (!isPopupOnlyPage && documentList && emptyState) {
  loadDocuments();
}
if (isPopupOnlyPage) {
  // Nạp cấu hình model & đồng bộ lịch sử SQLite ngay trên trang xem văn bản từ /api/health
  fetch("/api/health", { headers: { Accept: "application/json" } })
    .then((r) => (r.ok ? r.json() : null))
    .then((data) => {
      const autoQueryPlanner = Boolean(
        data?.auto_query_planner || data?.models?.c1_retrieval?.query_planner === "luna"
      );
      if ((Array.isArray(data?.model_profiles) && data.model_profiles.length) || autoQueryPlanner) {
        document.dispatchEvent(new CustomEvent("lexi:models", {
          detail: {
            profiles: Array.isArray(data?.model_profiles) ? data.model_profiles : [],
            defaultProfile: data?.default_model_profile || null,
            autoQueryPlanner,
          },
        }));
      }
      if (data?.db_enabled) {
        document.dispatchEvent(new CustomEvent("lexi:db-ready"));
      }
    })
    .catch(() => {});

  document.addEventListener("lexi:doc-context", (event) => {
    const ctx = event.detail?.context;
    if (!ctx || typeof ctx !== "object") return;
    if (ctx.kind === "span" || ctx.kind === "structure") {
      attachedContexts = attachedContexts.filter((item) => item.kind !== "span" && item.kind !== "structure");
      attachedContexts.push(ctx);
    } else if (ctx.kind === "document") {
      if (!attachedContexts.some((item) => item.kind === "document" && item.document_id === ctx.document_id)) {
        attachedContexts.unshift(ctx);
      }
    } else {
      attachedContexts.push(ctx);
    }
    activeContextPreviewIdx = -1;
    renderActiveContextBar();
  });

  document.addEventListener("lexi:doc-open", (event) => {
    const opts = event.detail || {};
    if (opts.newChat && !chatPending) {
      attachedContexts = [];
      activeContextPreviewIdx = -1;
      selectConversation(null);
      ensureConversation();
      saveConversations();
    }
    if (Array.isArray(opts.attachments)) {
      for (const ctx of opts.attachments) {
        if (!ctx) continue;
        if (ctx.kind === "span" || ctx.kind === "structure") {
          attachedContexts = attachedContexts.filter((item) => item.kind !== "span" && item.kind !== "structure");
          attachedContexts.push(ctx);
        } else if (ctx.kind === "document") {
          if (!attachedContexts.some((item) => item.kind === "document" && item.document_id === ctx.document_id)) {
            attachedContexts.unshift(ctx);
          }
        } else {
          attachedContexts.push(ctx);
        }
      }
    }
    renderActiveContextBar();
    setQuickChatOpen(true);
    if (typeof opts.prefill === "string" && opts.prefill.trim()) {
      chatInput.value = opts.prefill;
      resizeChatInput();
    }
    if (typeof opts.autoAsk === "string" && opts.autoAsk.trim() && !chatPending) {
      submitChat(opts.autoAsk);
    }
  });
}

function createTextPiece(text) {
  if (typeof document.createTextNode === "function") return document.createTextNode(text);
  const span = document.createElement("span");
  span.textContent = text;
  return span;
}

function appendInlineText(parent, line, result, citationsByEvidence, onCitationClick) {
  const tokenPattern = /(\*\*[^*]+\*\*|\[\d+\])/g;
  let lastIndex = 0;
  let match;
  while ((match = tokenPattern.exec(line)) !== null) {
    if (match.index > lastIndex) {
      parent.append(createTextPiece(line.slice(lastIndex, match.index)));
    }
    const token = match[0];
    if (token.startsWith("**") && token.endsWith("**") && token.length > 4) {
      const strong = document.createElement("strong");
      strong.textContent = token.slice(2, -2);
      parent.append(strong);
    } else if (token.startsWith("[") && token.endsWith("]")) {
      const index = Number(token.slice(1, -1));
      const evidenceRow = Array.isArray(result?.evidence) ? result.evidence[index - 1] : null;
      if (evidenceRow && Number.isInteger(index) && index >= 1) {
        // Tránh rớt nút [1] đơn độc sang dòng mới bằng khoảng trắng không ngắt.
        if (parent.children?.length || match.index > lastIndex) {
          parent.append(createTextPiece("\u00A0"));
        }
        const pill = document.createElement("button");
        pill.type = "button";
        pill.className = "cite-pill";
        pill.dataset.evidenceIndex = String(index);
        pill.textContent = String(index);
        const cites = citationsByEvidence.get(evidenceRow.evidence_id) || [];
        const docUrl = cites.length ? buildCitationDocumentUrl(cites[0], evidenceRow, index) : null;
        const tooltip = docUrl
          ? (cites[0]?.label ? `Mở văn bản nguồn · ${cites[0].label}` : `Mở văn bản nguồn (căn cứ ${index})`)
          : (cites[0]?.label ? `Căn cứ ${index}: ${cites[0].label}` : `Xem căn cứ ${index}`);
        pill.title = tooltip;
        pill.setAttribute("aria-label", tooltip);
        pill.addEventListener("click", () => {
          onCitationClick?.(index, docUrl);
        });
        parent.append(pill);
      } else {
        parent.append(createTextPiece(token));
      }
    }
    lastIndex = tokenPattern.lastIndex;
  }
  if (lastIndex < line.length) {
    parent.append(createTextPiece(line.slice(lastIndex)));
  }
}

function renderFormattedAnswer(container, answerText, result, citationsByEvidence, onCitationClick) {
  container.replaceChildren();
  const blocks = answerText.split(/\n{2,}/).filter((part) => part.trim());
  const isGrounded = result?.answer_kind === "GROUNDED_ANSWER";
  let renderedLead = false;
  blocks.forEach((block) => {
    const lines = block.split("\n").map((line) => line.trim()).filter(Boolean);
    if (!lines.length) return;
    if (result?.answer_kind === "SOURCE_EXCERPTS" && lines.length >= 2 && lines[0].startsWith("Trích ")) {
      if (!container.querySelector(".answer-excerpt-lead")) {
        const lead = document.createElement("p");
        lead.className = "answer-excerpt-lead";
        lead.textContent = "Dưới đây là các quy định pháp luật liên quan trực tiếp đến câu hỏi của bạn:";
        container.append(lead);
      }
      const quote = document.createElement("blockquote");
      quote.className = "answer-excerpt";
      const citeHeader = document.createElement("strong");
      citeHeader.className = "answer-excerpt-source";
      // Tránh lặp số hiệu dạng "Bộ luật lao động số 45/2019/QH14 – 45/2019/QH14 – Điều 42:"
      citeHeader.textContent = lines[0].replace(/(\b\d+\/\d{4}\/[A-ZĐ0-9-]+)\s*[–—-]\s*\1\b/gi, "$1");
      const quoteBody = document.createElement("p");
      quoteBody.textContent = lines.slice(1).join("\n");
      quote.append(citeHeader, quoteBody);
      container.append(quote);
      return;
    }

    let currentList = null;
    let currentParagraphLines = [];
    const flushList = () => {
      if (currentList) {
        container.append(currentList);
        currentList = null;
      }
    };
    const flushParagraph = () => {
      if (!currentParagraphLines.length) return;
      const paragraph = document.createElement("p");
      if (isGrounded && !renderedLead && blocks.length > 1) {
        paragraph.className = "answer-lead";
        renderedLead = true;
      }
      currentParagraphLines.forEach((line, lineIndex) => {
        if (lineIndex > 0) paragraph.append(document.createElement("br"));
        appendInlineText(paragraph, line, result, citationsByEvidence, onCitationClick);
      });
      container.append(paragraph);
      currentParagraphLines = [];
    };

    for (const line of lines) {
      if (/^[-•]\s+/.test(line)) {
        flushParagraph();
        if (!currentList) {
          currentList = document.createElement("ul");
          currentList.className = "answer-list";
        }
        const item = document.createElement("li");
        appendInlineText(item, line.replace(/^[-•]\s+/, ""), result, citationsByEvidence, onCitationClick);
        currentList.append(item);
        continue;
      }
      const headingMatch = line.match(/^#{1,4}\s+(.+)$/) || (
        line.startsWith("**") && line.endsWith("**") && line.length > 4 && !line.slice(2, -2).includes("**")
          ? [line, line.slice(2, -2)]
          : null
      );
      if (headingMatch && headingMatch[1].trim().length <= 120) {
        flushParagraph();
        flushList();
        const heading = document.createElement("h4");
        heading.className = "answer-heading";
        appendInlineText(heading, headingMatch[1].trim(), result, citationsByEvidence, onCitationClick);
        container.append(heading);
        renderedLead = true;
        continue;
      }
      flushList();
      currentParagraphLines.push(line);
    }
    flushParagraph();
    flushList();
  });
}

function statusBadgeTone(result) {
  if (result.answer_kind === "SOURCE_EXCERPTS" || result.status === "PARTIAL") return "partial";
  if (result.status === "ANSWERED") return "answered";
  if (result.status === "RUN_FAILURE") return "error";
  return "neutral";
}

function cleanDisplayText(raw) {
  if (typeof raw !== "string") return "";
  return raw
    .replace(/\[Ngữ cảnh hội thoại:[^\]]*\]\s*/g, "")
    .replace(/\b(?:SOURCE_EXCERPTS|GROUNDED_ANSWER|GUARDRAIL_REPLY|ANSWER_NOT_VERIFIED_EXCERPTS_ONLY|BLOCKED_UNSAFE|OUT_OF_SCOPE|INSUFFICIENT_EVIDENCE|RUN_FAILURE|LOCAL_GATEWAY_WITH_REMOTE_GPU)\b/g, "")
    .replace(/^\s*(?:QUOTE|TRÍCH)\s*:\s*/gim, "")
    .replace(/\s*\[E\d+\]/g, "")
    .trim();
}

function appendAskResponse(result, options = {}) {
  const message = appendMessage("assistant", "", options.animateReveal ? "is-fresh-reveal" : "");
  const placeholder = message.querySelector("p");
  placeholder.remove();

  if (options.reasoningCard) {
    message.append(options.reasoningCard);
  }

  const showTopStatus = result.status === "RUN_FAILURE" || result.status === "BLOCKED_UNSAFE" || result.status === "OUT_OF_SCOPE";
  if (showTopStatus) {
    const topMeta = document.createElement("div");
    topMeta.className = "response-meta response-header";
    const primaryLabel = statusLabels[result.status] || "Thông báo";
    const statusBadge = document.createElement("span");
    statusBadge.className = `status-pill status-${statusBadgeTone(result)}`;
    statusBadge.textContent = primaryLabel;
    topMeta.append(statusBadge);
    message.append(topMeta);
  }

  const footerMetaParts = [];
  const legalAsOf = result.legal_interval
    ? `${result.legal_interval.start} – ${result.legal_interval.end}`
    : formatLegalAsOf(result.issue_times || result.legal_as_of);
  if (legalAsOf) footerMetaParts.push(`Mốc tra cứu: ${legalAsOf}`);
  if (typeof result.model_profile === "string" && result.model_profile) {
    const matched = modelProfiles.find((item) => item.id === result.model_profile);
    const label = sanitizeModeLabel(result.model_profile, matched?.label);
    if (label) {
      footerMetaParts.push(label);
    }
  }

  const citationsByEvidence = new Map();
  for (const citation of result.citations) {
    if (!citation || typeof citation.evidence_id !== "string") continue;
    const citations = citationsByEvidence.get(citation.evidence_id) || [];
    citations.push(citation);
    citationsByEvidence.set(citation.evidence_id, citations);
  }

  let evidenceDetails = null;
  const evidenceCards = new Map();
  function focusEvidence(index, docUrl = null) {
    if (evidenceDetails) {
      evidenceDetails.open = true;
      const entry = evidenceCards.get(index);
      if (entry) {
        entry.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
        entry.classList.remove("is-highlighted");
        void entry.offsetWidth;
        entry.classList.add("is-highlighted");
        if (typeof setTimeout === "function") {
          setTimeout(() => entry.classList.remove("is-highlighted"), 1800);
        }
      }
    }
    if (docUrl && typeof window !== "undefined" && typeof window.open === "function") {
      window.open(docUrl, "_blank", "noopener,noreferrer");
    }
  }

  const cleanedAnswer = cleanDisplayText(result.answer);
  if (cleanedAnswer) {
    const answerWrap = document.createElement("div");
    answerWrap.className = "answer-content";
    renderFormattedAnswer(answerWrap, cleanedAnswer, result, citationsByEvidence, focusEvidence);
    if (options.animateReveal) {
      let revealIndex = 0;
      const topChildren = answerWrap.children ? Array.from(answerWrap.children) : [];
      for (const child of topChildren) {
        const subItems = String(child.tagName || "").toUpperCase() === "UL" && child.children
          ? Array.from(child.children)
          : [];
        if (subItems.length) {
          for (const li of subItems) {
            if (typeof li.style?.setProperty === "function") {
              li.style.setProperty("--reveal-i", String(Math.min(revealIndex, 7)));
            }
            li.classList.add("answer-reveal-item");
            revealIndex += 1;
          }
        } else {
          if (typeof child.style?.setProperty === "function") {
            child.style.setProperty("--reveal-i", String(Math.min(revealIndex, 7)));
          }
          child.classList.add("answer-reveal-item");
          revealIndex += 1;
        }
      }
    }
    message.append(answerWrap);
  } else {
    const fallbackWrap = document.createElement("div");
    fallbackWrap.className = "answer-content";
    const fallbackP = document.createElement("p");
    fallbackP.textContent =
      "Mình chưa tìm thấy đủ căn cứ pháp luật lao động trực tiếp cho tình huống này. Bạn có thể bổ sung thêm thông tin hoặc tham khảo các văn bản liên quan bên dưới nhé.";
    fallbackWrap.append(fallbackP);
    message.append(fallbackWrap);
  }

  if (result.evidence.length) {
    const details = document.createElement("details");
    details.className = "response-details evidence-drawer";
    evidenceDetails = details;
    const summary = document.createElement("summary");
    const summaryLeft = document.createElement("span");
    summaryLeft.className = "drawer-summary-left";
    const summaryTitle = document.createElement("span");
    summaryTitle.textContent = `Căn cứ (${result.evidence.length})`;
    summaryLeft.append(createIcon("book", "drawer-icon"), summaryTitle);
    const summaryChevron = createIcon("chevron", "drawer-chevron");
    summary.append(summaryLeft, summaryChevron);
    details.append(summary);

    result.evidence.forEach((evidence, idx) => {
      const number = idx + 1;
      const entry = document.createElement("article");
      entry.className = "evidence-entry";
      entry.dataset.evidenceIndex = String(number);
      evidenceCards.set(number, entry);
      const id = document.createElement("small");
      id.className = "evidence-badge";
      id.textContent = `Căn cứ ${number}`;
      const window = evidence.source_window;
      if (window && Number.isInteger(window.word_start) && Number.isInteger(window.word_end)
          && Number.isInteger(window.total_words)
          && (window.word_start > 0 || window.word_end < window.total_words)) {
        id.textContent += " · một đoạn của Điều";
      }
      const text = document.createElement("p");
      // Căn cứ chỉ có qua evidence_path không được câu nào trỏ tới: server gửi text rỗng kèm
      // display CITATION_ONLY, nên hiện ghi chú thay cho một đoạn trống.
      if (evidence.display === "CITATION_ONLY" || !evidence.text) {
        text.className = "evidence-note";
        text.textContent = "Căn cứ liên quan, không trích nguyên văn.";
      } else {
        text.textContent = evidence.text;
      }
      entry.append(id, text);

      const citations = citationsByEvidence.get(evidence.evidence_id) || [];
      if (citations.length) {
        const list = document.createElement("ul");
        list.className = "citation-links";
        for (const citation of citations) {
          const item = document.createElement("li");
          const label = typeof citation.label === "string" && citation.label
            ? citation.label
            : "Văn bản nguồn";
          const docUrl = buildCitationDocumentUrl(citation, evidence, number);
          const url = safeHttpUrl(citation.source_url);
          if (docUrl) {
            const docLink = document.createElement("a");
            docLink.className = "citation-doc-link";
            docLink.href = docUrl;
            docLink.target = "_blank";
            docLink.rel = "noopener noreferrer";
            const textSpan = document.createElement("span");
            textSpan.textContent = label;
            const badge = document.createElement("span");
            badge.className = "citation-highlight-tag";
            badge.textContent = "Mở văn bản nguồn ↗";
            docLink.append(textSpan, badge);
            item.append(docLink);
            if (url) {
              const ext = document.createElement("a");
              ext.className = "citation-ext-link";
              ext.href = url;
              ext.target = "_blank";
              ext.rel = "noopener noreferrer";
              ext.textContent = "VBPL ↗";
              item.append(createTextPiece(" · "), ext);
            }
          } else if (url) {
            const link = document.createElement("a");
            link.href = url;
            link.target = "_blank";
            link.rel = "noopener noreferrer";
            link.textContent = label;
            item.append(link);
          } else {
            item.textContent = label;
          }
          list.append(item);
        }
        entry.append(list);
      }
      details.append(entry);
    });
    message.append(details);
  }

  if (result.evidence_path.length) {
    const details = document.createElement("details");
    details.className = "response-details";
    const summary = document.createElement("summary");
    summary.textContent = "Mối liên hệ giữa các căn cứ";
    details.append(summary);
    for (const path of result.evidence_path) {
      const entry = document.createElement("div");
      entry.className = "evidence-path-entry";
      const ids = Array.isArray(path?.evidence_ids) ? path.evidence_ids.filter((value) => typeof value === "string" && value) : [];
      const relationNames = { REFERENCES: "dẫn chiếu", AMENDS: "sửa đổi", REPEALS: "bãi bỏ", REPLACES: "thay thế", GUIDES: "hướng dẫn" };
      const relations = Array.isArray(path?.relation_types) ? path.relation_types.filter((value) => typeof value === "string" && value).map((value) => relationNames[value] || "liên quan theo nguồn") : [];
      const names = ids.map((id) => {
        const index = result.evidence.findIndex((row) => row.evidence_id === id);
        return index >= 0 ? `Căn cứ ${index + 1}` : "Căn cứ liên quan";
      });
      const label = document.createElement("p");
      if (relations.length && ids.length === relations.length + 1) {
        label.textContent = relations.reduce((parts, relation, index) => (
          `${parts} —[${relation}]→ ${names[index + 1]}`
        ), names[0]);
      } else if (ids.length) {
        label.textContent = names.join(" · ");
        if (relations.length) label.textContent += ` · Quan hệ: ${relations.join(", ")}`;
      } else if (relations.length) {
        label.textContent = `Quan hệ: ${relations.join(", ")}`;
      } else {
        label.textContent = "Chưa có mô tả đường liên kết.";
      }
      entry.append(label);
      details.append(entry);
    }
    message.append(details);
  }

  if (result.answer || options.retryQuestion || footerMetaParts.length || result.cached === true) {
    const footer = document.createElement("div");
    footer.className = "message-footer";
    const actions = document.createElement("div");
    actions.className = "message-actions";
    if (result.answer && typeof navigator !== "undefined" && navigator?.clipboard?.writeText) {
      const copyButton = document.createElement("button");
      copyButton.type = "button";
      copyButton.className = "msg-action-btn";
      const copyText = document.createElement("span");
      copyText.textContent = "Sao chép";
      copyButton.append(createIcon("copy", "action-icon"), copyText);
      copyButton.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(result.answer);
          copyButton.replaceChildren(createIcon("check", "action-icon is-ok"), copyText);
          copyText.textContent = "Đã sao chép";
          if (typeof setTimeout === "function") {
            setTimeout(() => {
              copyButton.replaceChildren(createIcon("copy", "action-icon"), copyText);
              copyText.textContent = "Sao chép";
            }, 1800);
          }
        } catch {
          copyText.textContent = "Không sao chép được";
        }
      });
      actions.append(copyButton);
    }
    if (result.status === "RUN_FAILURE" && options.retryQuestion) {
      const retryButton = document.createElement("button");
      retryButton.type = "button";
      retryButton.className = "msg-action-btn";
      const retryText = document.createElement("span");
      retryText.textContent = "Thử lại";
      retryButton.append(createIcon("retry", "action-icon"), retryText);
      retryButton.addEventListener("click", () => {
        if (!chatPending) submitChat(options.retryQuestion);
      });
      actions.append(retryButton);
    }
    if (actions.children.length) footer.append(actions);
    if (footerMetaParts.length) {
      const footnote = document.createElement("div");
      footnote.className = "message-footnote";
      const info = document.createElement("span");
      info.className = "response-meta-notes";
      info.textContent = footerMetaParts.join(" · ");
      footnote.append(info);
      footer.append(footnote);
    }
    if (footer.children.length) message.append(footer);
  }

  chatBody.scrollTop = chatBody.scrollHeight;
  updateScrollBottomButton();
  return message;
}

async function submitChat(question, submitOptions = {}) {
  const value = question.trim();
  if (!value || chatPending) return;
  const isRetry = Boolean(submitOptions?.isRetry);
  const replaceErrorNode = submitOptions?.replaceErrorNode || null;
  if (legalTimeMode.value === "interval"
    && (!legalIntervalStart.value || !legalIntervalEnd.value
      || legalIntervalStart.value > legalIntervalEnd.value)) {
    appendMessage("assistant", "Bạn cần chọn cả ngày bắt đầu và ngày kết thúc. Ngày kết thúc phải bằng hoặc sau ngày bắt đầu.", "service-message");
    return;
  }

  const currentAttachments = attachedContexts.map((ctx) => ({ ...ctx }));
  const payload = {
    question: value,
    system: systemSelect.value,
    legal_as_of: legalTimeMode.value === "interval" ? null : legalAsOfInput.value || null,
    legal_interval: legalTimeMode.value === "interval"
      ? { start: legalIntervalStart.value, end: legalIntervalEnd.value }
      : null,
    case_facts: caseFacts.map((fact) => ({ ...fact })),
    ...(currentAttachments.length ? { context_attachments: currentAttachments } : {}),
  };
  if (activeModelProfile && modelProfiles.length >= 2) {
    payload.model_profile = activeModelProfile;
  }
  ensureConversation();
  if (dbSyncEnabled && activeConversation?.id) {
    payload.conversation_id = activeConversation.id;
  }
  // Khi bấm "Thử lại" sau lỗi, gỡ bong bóng lỗi cũ và tránh nhân đôi bong bóng câu hỏi của người dùng.
  let reuseExistingUserMessage = false;
  if (isRetry) {
    if (replaceErrorNode && replaceErrorNode.parentNode) {
      replaceErrorNode.remove();
    }
    const msgs = activeConversation.messages;
    if (msgs.length && msgs[msgs.length - 1]?.role === "assistant" && !msgs[msgs.length - 1]?.result) {
      msgs.pop();
    }
    if (msgs.length && msgs[msgs.length - 1]?.role === "user" && (msgs[msgs.length - 1]?.text || "").trim() === value) {
      reuseExistingUserMessage = true;
    }
  }
  if (!reuseExistingUserMessage) {
    activeConversation.messages.push({ role: "user", text: value, payload });
  }
  activeConversation.draft = "";
  if (activeConversation.messages.length === 1) activeConversation.title = value.slice(0, 70);
  // Đưa cuộc trò chuyện vừa hỏi lên đầu danh sách sidebar.
  const convIndex = conversations.indexOf(activeConversation);
  if (convIndex > 0) {
    conversations.splice(convIndex, 1);
    conversations.unshift(activeConversation);
  }
  saveConversations();
  if (!reuseExistingUserMessage) {
    appendMessage("user", value, "", currentAttachments);
  }
  // Dọn các span bôi đen đã dùng cho lượt hỏi này, giữ lại chip văn bản nếu người dùng chưa gỡ
  attachedContexts = attachedContexts.filter((ctx) => ctx.kind === "document");
  renderActiveContextBar();
  chatInput.value = "";
  resizeChatInput();
  suggestions.hidden = true;
  const pendingMessage = appendMessage("assistant", "Đang tiếp nhận câu hỏi…", "pending-message");
  pendingMessage.removeAttribute("role");
  const progress = pendingMessage.querySelector("p");
  progress.className = "response-meta thinking-label";
  progress.setAttribute("role", "status");

  // Luồng IRRRS xen kẽ: Suy luận ban đầu -> Trả lời phần 1 -> Tìm kiếm thông tin -> Tiếp tục suy luận -> Trả lời phần 2 -> Hoàn thiện câu trả lời.
  const thinking = createInterleavedFlow(pendingMessage, progress);

  const draftWrap = document.createElement("div");
  draftWrap.className = "streaming-wrap";
  draftWrap.hidden = true;
  const draftLabel = document.createElement("small");
  draftLabel.className = "streaming-badge";
  const draftLabelText = document.createElement("span");
  draftLabelText.textContent = "Bản nháp đang sinh · chưa kiểm chứng";
  draftLabel.append(createIcon("pen", "streaming-badge-icon"), draftLabelText);
  draftLabel.hidden = true;
  const draft = document.createElement("p");
  draft.className = "streaming-answer";
  draft.setAttribute("aria-live", "off");
  draft.hidden = true;
  const verifyBanner = document.createElement("div");
  verifyBanner.className = "verify-scan-banner";
  verifyBanner.setAttribute("aria-hidden", "true");
  const verifyText = document.createElement("span");
  verifyText.textContent = "Đang đối chiếu từng câu với văn bản nguồn…";
  verifyBanner.append(createIcon("shield", "verify-scan-icon"), verifyText);
  verifyBanner.hidden = true;
  draftWrap.append(draftLabel, draft, verifyBanner);
  pendingMessage.append(draftWrap);

  const followScroll = () => {
    const distance = chatBody.scrollHeight - chatBody.scrollTop - chatBody.clientHeight;
    if (!Number.isFinite(distance) || distance < 96) {
      chatBody.scrollTop = chatBody.scrollHeight;
    }
    updateScrollBottomButton();
  };
  const introStreamer = createSmoothStreamer(thinking.introEl, followScroll, { caret: true });
  const transitionStreamer = createSmoothStreamer(thinking.transitionEl, followScroll, { caret: true });
  const initThoughtStreamer = createSmoothStreamer(thinking.initThoughtEl, followScroll, { caret: true });
  const deepThoughtStreamer = createSmoothStreamer(thinking.deepThoughtEl, followScroll, { caret: true });
  const streamer = createSmoothStreamer(draft, followScroll, { caret: true });
  const narrationHistory = new Map();
  activeAbortController = typeof AbortController === "function" ? new AbortController() : null;
  setPending(true);

  try {
    const stageLabels = {
      RETRIEVAL: "Đang tra cứu căn cứ pháp luật…",
      CONTEXT: "Đang chuẩn bị căn cứ cho câu trả lời…",
      GENERATION: "Đang soạn câu trả lời…",
      VERIFICATION: "Đang đối chiếu câu trả lời với nguồn…",
      REPAIR: "Đang điều chỉnh câu trả lời theo kết quả kiểm chứng…",
    };
    const result = await askApi(payload, (event) => {
      if (
        event.conversation_title
        && typeof event.conversation_title === "object"
        && typeof event.conversation_title.title === "string"
        && event.conversation_title.title.trim()
      ) {
        const targetId = event.conversation_title.conversation_id;
        const nextTitle = event.conversation_title.title.trim().slice(0, 120);
        const targetConv = conversations.find((c) => c.id === targetId) || activeConversation;
        if (targetConv && targetConv.title_source !== "user") {
          targetConv.title = nextTitle;
          targetConv.title_source = "llm";
          saveConversations();
        }
      }
      if (event.thinking && typeof event.thinking === "object" && typeof event.thinking.text === "string") {
        const tText = event.thinking.text.trim();
        const tPhase = String(event.thinking.phase || "GENERATION").toUpperCase();
        const tDone = Boolean(event.thinking.done);
        if (tText) {
          thinking.onThinking(tPhase, tText, tDone);
          if (tPhase === "PLAN") {
            initThoughtStreamer.setCaretVisible(!tDone);
            initThoughtStreamer.push(tText);
          } else {
            deepThoughtStreamer.setCaretVisible(!tDone);
            deepThoughtStreamer.push(tText);
          }
        }
      }
      if (event.narration && typeof event.narration === "object" && typeof event.narration.text === "string") {
        const text = event.narration.text.trim();
        const phase = event.narration.phase || "INTRO";
        const key = event.narration.id || phase;
        const done = Boolean(event.narration.done);
        if (text) {
          narrationHistory.set(key, text);
          thinking.onNarration(phase, text, done);
          if (phase === "INTRO") {
            introStreamer.setCaretVisible(!done);
            introStreamer.push(text);
          } else {
            transitionStreamer.setCaretVisible(!done);
            transitionStreamer.push(text);
          }
        }
      }
      if (Object.hasOwn(stageLabels, event.stage)) {
        thinking.setStage(event.stage, event);
        if (["GENERATION", "REPAIR"].includes(event.stage) && !event.substage) {
          streamer.reset();
          streamer.setCaretVisible(true);
          draft.hidden = true;
          draftLabel.hidden = true;
          verifyBanner.hidden = true;
          draftWrap.hidden = true;
          draftWrap.classList.remove("is-verifying");
        }
        if (event.stage === "VERIFICATION") {
          if (event.substage === "POLISHING") {
            verifyText.textContent = "Đang hoàn thiện và trình bày câu trả lời…";
          } else {
            verifyText.textContent = "Đang đối chiếu từng câu với văn bản nguồn…";
          }
          if (!draft.hidden) {
            streamer.setCaretVisible(false);
            verifyBanner.hidden = false;
            draftWrap.classList.add("is-verifying");
          }
        }
      }
      if (typeof event.answer_stream === "string" && event.answer_stream) {
        thinking.setAnswerStreamStarted();
        draftLabelText.textContent = "Đang trình bày câu trả lời đã kiểm chứng";
        draftWrap.hidden = false;
        draft.hidden = false;
        draftLabel.hidden = false;
        verifyBanner.hidden = true;
        draftWrap.classList.remove("is-verifying");
        streamer.setCaretVisible(true);
        streamer.push(event.answer_stream);
      }
      if (typeof event.draft === "string") {
        if (event.draft) {
          thinking.setDraftStarted();
          draftLabelText.textContent = "Bản nháp đang sinh · chưa kiểm chứng";
          draftWrap.hidden = false;
          draft.hidden = false;
          draftLabel.hidden = false;
          verifyBanner.hidden = true;
          draftWrap.classList.remove("is-verifying");
          streamer.setCaretVisible(true);
          streamer.push(event.draft);
        } else {
          streamer.reset();
          draftWrap.hidden = true;
          draft.hidden = true;
          draftLabel.hidden = true;
          verifyBanner.hidden = true;
          draftWrap.classList.remove("is-verifying");
        }
      }
      followScroll();
    }, activeAbortController?.signal);
    introStreamer.stop();
    transitionStreamer.stop();
    initThoughtStreamer.stop();
    deepThoughtStreamer.stop();
    streamer.stop();
    const completeLabel = result.cached === true
      ? "Đã tra cứu và đối chiếu căn cứ pháp lý"
      : undefined;
    const completed = result.status !== "RUN_FAILURE" && result.answer_kind !== "GUARDRAIL_REPLY"
      ? thinking.complete(completeLabel, Array.from(narrationHistory.values()), result.cached === true)
      : null;
    const reasoningCard = completed ? completed.node : null;
    const thinkingSnapshot = completed ? completed.snapshot : null;
    pendingMessage.remove();
    appendAskResponse(result, {
      reasoningCard,
      retryQuestion: value,
      animateReveal: true,
    });
    activeConversation.messages.push({
      role: "assistant",
      result,
      ...(thinkingSnapshot ? { thinking: thinkingSnapshot } : {}),
    });
  } catch (error) {
    introStreamer.stop();
    transitionStreamer.stop();
    initThoughtStreamer.stop();
    deepThoughtStreamer.stop();
    streamer.stop();
    pendingMessage.remove();
    if (error?.name === "AbortError") {
      appendMessage("assistant", "Đã dừng trả lời theo yêu cầu của bạn.", "service-message");
      chatInput.value = value;
    } else {
      const errorMsg = appendMessage("assistant", error.message, "service-message");
      const retryWrap = document.createElement("div");
      retryWrap.className = "message-actions";
      const retryButton = document.createElement("button");
      retryButton.type = "button";
      retryButton.className = "msg-action-btn";
      const retryText = document.createElement("span");
      retryText.textContent = "Thử lại";
      retryButton.append(createIcon("retry", "action-icon"), retryText);
      retryButton.addEventListener("click", () => {
        if (!chatPending) submitChat(value, { isRetry: true, replaceErrorNode: errorMsg });
      });
      retryWrap.append(retryButton);
      errorMsg.append(retryWrap);
      activeConversation.messages.push({ role: "assistant", text: error.message });
    }
  } finally {
    activeAbortController = null;
    thinking.stop();
    saveConversations();
    setPending(false);
    updateScrollBottomButton();
  }
}

chatForm.addEventListener("submit", (event) => {
  event.preventDefault();
  if (authState.authRequired && !authState.authenticated) {
    const nextTarget = isPopupOnlyPage ? `${location.pathname}${location.search}#chat` : "/#chat";
    location.href = `/login?next=${encodeURIComponent(nextTarget)}`;
    return;
  }
  return submitChat(chatInput.value);
});

suggestions.addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  chatInput.value = button.dataset.question || button.textContent;
  chatInput.dispatchEvent(new Event("input"));
  chatInput.focus();
});

chatInput.addEventListener("input", () => {
  if (activeConversation) {
    activeConversation.draft = chatInput.value;
    saveConversations();
    if (dbSyncEnabled && activeConversation.id && typeof setTimeout === "function") {
      if (draftSyncTimer) clearTimeout(draftSyncTimer);
      const convId = activeConversation.id;
      const nextDraft = chatInput.value;
      draftSyncTimer = setTimeout(() => {
        apiConversationRequest(`/api/conversations/${encodeURIComponent(convId)}`, {
          method: "PATCH",
          body: JSON.stringify({ draft: nextDraft }),
        }).catch(() => {});
      }, 600);
    }
  }
  resizeChatInput();
});

chatInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    chatForm.requestSubmit();
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !chatPanel.hidden) {
    if (modelMenuOpen) {
      setModelMenuOpen(false);
      return;
    }
    if (!chatSettings.hidden) {
      setChatSettingsOpen(false);
      document.querySelector("#toggleChatSettings").focus();
      return;
    }
    if (chatPanel.dataset.historyOpen === "true") { setHistoryOpen(false); return; }
    setChatOpen(false);
  }
});

if (typeof location !== "undefined") {
  let pendingCtx = null;
  try {
    const raw = sessionStorage.getItem("lexi.pendingContext");
    if (raw) {
      pendingCtx = JSON.parse(raw);
      sessionStorage.removeItem("lexi.pendingContext");
    }
  } catch {}
  const params = new URLSearchParams(location.search);
  const question = params.get("ask");
  const wantsNew = params.get("new") === "1";
  if (pendingCtx && Array.isArray(pendingCtx.attachments) && pendingCtx.attachments.length) {
    if (wantsNew || pendingCtx.newChat) {
      selectConversation(null);
      ensureConversation();
      saveConversations();
    }
    attachedContexts = pendingCtx.attachments.slice(0, 4);
    renderActiveContextBar();
  }
  if (question && question.length <= 1000) {
    if (wantsNew && !pendingCtx) {
      selectConversation(null);
      ensureConversation();
      saveConversations();
    }
    chatInput.value = question;
    resizeChatInput();
    lastChatOpener = document.querySelector(".chat-fab");
    setChatOpen(true);
    params.delete("ask");
    params.delete("new");
    const query = params.toString();
    history.replaceState(null, "", `${location.pathname}${query ? `?${query}` : ""}${location.hash}`);
  } else if (pendingCtx && Array.isArray(pendingCtx.attachments) && pendingCtx.attachments.length) {
    setChatOpen(true);
  }
}

loadAuthState();
