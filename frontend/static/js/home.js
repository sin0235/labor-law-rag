const searchForm = document.querySelector("#documentSearch");
const searchInput = document.querySelector("#searchInput");
const documentList = document.querySelector("#documentList");
let documentRows = [];
let documentsReady = false;
const emptyState = document.querySelector("#emptyState");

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

searchForm.addEventListener("submit", (event) => {
  event.preventDefault();
  filterDocuments(searchInput.value);
  document.querySelector("#documents").scrollIntoView({ behavior: "smooth" });
});

searchInput.addEventListener("input", () => filterDocuments(searchInput.value));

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
const caseFactType = document.querySelector("#caseFactType");
const caseFactDate = document.querySelector("#caseFactDate");
const caseFactList = document.querySelector("#caseFactList");
const addCaseFact = document.querySelector("#addCaseFact");
const caseFacts = [];
let nextCaseFactId = 1;
let lastChatOpener = null;
let quickChatOpen = false;
const requestControls = [
  ...chatSettings.querySelectorAll("select, input, button"),
  chatInput,
  sendButton,
  ...suggestions.querySelectorAll("button"),
];

legalTimeMode.addEventListener("change", () => {
  const interval = legalTimeMode.value === "interval";
  legalAsOfInput.parentElement.hidden = interval;
  legalIntervalStart.parentElement.hidden = !interval;
  legalIntervalEnd.parentElement.hidden = !interval;
  legalIntervalStart.required = interval;
  legalIntervalEnd.required = interval;
});
legalIntervalStart.addEventListener("change", () => {
  legalIntervalEnd.min = legalIntervalStart.value;
});

const statusLabels = {
  RUN_FAILURE: "Chưa xử lý được câu hỏi",
  ANSWERED: "Đã trả lời",
  PARTIAL: "Trả lời một phần",
  INSUFFICIENT_EVIDENCE: "Chưa đủ căn cứ",
  NEED_TIME_CLARIFICATION: "Cần làm rõ mốc thời gian",
  NEED_CASE_FACT_CLARIFICATION: "Cần làm rõ dữ kiện tình huống",
};

// Nhãn trạng thái hiện thành huy hiệu có chữ; màu chỉ để nhận nhanh, không thay cho chữ.
const statusTones = {
  ANSWERED: "ok",
  PARTIAL: "part",
  INSUFFICIENT_EVIDENCE: "stop",
  NEED_TIME_CLARIFICATION: "info",
  NEED_CASE_FACT_CLARIFICATION: "info",
  RUN_FAILURE: "stop",
};

// Vị trí trong citation lấy nguyên từ corpus (ví dụ "CHAPTER:III > SECTION:1 > ARTICLE:25"); chỉ đổi
// cách hiển thị sang tiếng Việt, không đổi nội dung nhãn.
const locatorNames = {
  PART: "Phần", CHAPTER: "Chương", SECTION: "Mục", SUBSECTION: "Tiểu mục",
  ARTICLE: "Điều", CLAUSE: "Khoản", POINT: "Điểm",
};

function showPage() {
  quickChatOpen = false;
  setChatSettingsOpen(false);
  chatPanel.dataset.mode = "page";
  chatPanel.setAttribute("role", "main");
  document.querySelector("#expandChat").hidden = true;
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
  quickChatOpen = open;
  chatPanel.dataset.mode = "popup";
  chatPanel.setAttribute("role", "region");
  chatPanel.hidden = !open;
  document.querySelector("#expandChat").hidden = !open;
  closeChatButton.setAttribute("aria-label", "Đóng cửa sổ chat");
  document.querySelector(".chat-fab").setAttribute("aria-expanded", String(open));
  if (open) chatInput.focus();
  else lastChatOpener?.focus?.();
}

function setChatOpen(open) {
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

function renderChatHistory() {
  historyList.replaceChildren();
  newChatButton.disabled = chatPending;
  const matches = conversations.filter((chat) => normalize(chat.title).includes(normalize(historySearch.value)));
  if (!matches.length) {
    const empty = document.createElement("p");
    empty.className = "history-empty";
    empty.textContent = conversations.length ? "Không tìm thấy cuộc trò chuyện." : "Chưa có cuộc trò chuyện nào.";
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
    open.addEventListener("click", () => selectConversation(chat));
    const rename = document.createElement("button");
    rename.type = "button";
    rename.textContent = "✎";
    rename.setAttribute("aria-label", `Đổi tên ${chat.title}`);
    rename.disabled = chatPending;
    rename.addEventListener("click", () => {
      const title = window.prompt("Tên cuộc trò chuyện", chat.title);
      if (title?.trim()) { chat.title = title.trim().slice(0, 100); saveConversations(); }
    });
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "×";
    remove.setAttribute("aria-label", `Xóa ${chat.title}`);
    remove.disabled = chatPending;
    remove.addEventListener("click", () => {
      if (!window.confirm(`Xóa cuộc trò chuyện “${chat.title}”?`)) return;
      conversations = conversations.filter((item) => item !== chat);
      if (activeConversation === chat) selectConversation(conversations[0] || null);
      saveConversations();
    });
    row.append(open, rename, remove);
    historyList.append(row);
  }
  document.querySelector("#chatTitle").textContent = activeConversation?.title || "Lexi";
}

function ensureConversation() {
  if (activeConversation) return;
  activeConversation = { id: crypto.randomUUID(), title: "Trò chuyện mới", messages: [], draft: "" };
  conversations.unshift(activeConversation);
}

function selectConversation(chat) {
  if (chatPending) return;
  activeConversation = chat;
  chatBody.replaceChildren();
  chatPanel.dataset.empty = String(!chat?.messages.length);
  setHistoryOpen(false);
  if (!chat?.messages.length) {
    chatBody.append(chatWelcome, suggestions);
    suggestions.hidden = false;
  } else {
    for (const message of chat.messages) {
      if (message.result) appendAskResponse(message.result);
      else appendMessage(message.role, message.text);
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
  chatInput.style.height = "";
  renderChatHistory();
  chatInput.focus();
}

newChatButton.addEventListener("click", () => {
  if (chatPending) return;
  if (activeConversation && !activeConversation.messages.length && !activeConversation.draft) return;
  selectConversation(null);
  ensureConversation();
  saveConversations();
});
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
  // Câu hỏi mới từ trang chủ hoặc trang văn bản không chen vào giữa cuộc trò chuyện đang dở.
  if (!chatPending && activeConversation?.messages.length) {
    selectConversation(null);
    ensureConversation();
  }
  chatInput.value = event.detail.question;
  chatInput.dispatchEvent(new Event("input", { bubbles: true }));
  lastChatOpener = document.querySelector(".chat-fab");
  setChatOpen(true);
  // Ô "Hỏi Lexi" ở trang chủ gửi luôn; thẻ chủ đề và liên kết từ văn bản chỉ điền sẵn câu hỏi.
  if (event.detail.submit === true) submitChat(chatInput.value);
});

closeChatButton.addEventListener("click", () => setChatOpen(false));
document.querySelector("#expandChat").addEventListener("click", () => setChatOpen(true));

function renderCaseFacts() {
  caseFactList.replaceChildren();
  for (const [index, fact] of caseFacts.entries()) {
    const item = document.createElement("li");
    const factLabels = { CONTRACT_SIGNED: "Ký hợp đồng", CONTRACT_ENDED: "Chấm dứt hợp đồng", DISPUTE_AROSE: "Phát sinh tranh chấp", VIOLATION_OCCURRED: "Xảy ra vi phạm" };
    item.textContent = `${factLabels[fact.type] || "Mốc sự kiện"}: ${fact.value}`;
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

function appendMessage(role, text, className = "") {
  chatPanel.dataset.empty = "false";
  chatWelcome.remove();
  suggestions.hidden = true;
  const message = document.createElement("div");
  message.className = `message ${role === "user" ? "user-message" : "assistant-message"} ${className}`.trim();
  if (className === "service-message") message.setAttribute("role", "alert");
  if (className === "pending-message") message.setAttribute("role", "status");

  const author = document.createElement("span");
  author.className = "message-author";
  author.textContent = role === "user" ? "Bạn" : "Lexi";

  const body = document.createElement("p");
  body.textContent = text;
  message.append(author, body);

  chatBody.append(message);
  chatBody.scrollTop = chatBody.scrollHeight;
  return message;
}

function setPending(pending) {
  chatPending = pending;
  for (const control of requestControls) control.disabled = pending;
  renderChatHistory();
  chatPanel.setAttribute("aria-busy", String(pending));
  chatBody.setAttribute("aria-busy", String(pending));
}

// Lời nhắn phụ khi một giai đoạn kéo dài: [giây chờ trong giai đoạn, câu hiển thị]. Mốc giây và câu
// chữ là lựa chọn của nhóm, không dựa trên đo thời gian thực tế. Chỉ giai đoạn (`stage`) do server gửi
// mới đổi dòng chính; lời nhắn phụ chỉ báo là hệ thống vẫn đang chạy, không nói thêm điều gì về kết quả.
const THINKING_HINTS = {
  START: [
    [4, "Đang kết nối tới hệ thống hỏi đáp…"],
    [12, "Kết nối hơi lâu, thêm chút nữa…"],
  ],
  RETRIEVAL: [
    [4, "Đang rà các văn bản và phiên bản quy định liên quan…"],
    [10, "Vẫn đang tra cứu, thêm chút nữa…"],
    [22, "Câu hỏi cần đối chiếu nhiều văn bản, sắp xong…"],
  ],
  CONTEXT: [
    [4, "Đang sắp xếp các đoạn trích làm căn cứ…"],
  ],
  GENERATION: [
    [3, "Đang suy nghĩ…"],
    [8, "Đang chọn những đoạn luật trả lời đúng câu hỏi…"],
    [16, "Thêm chút nữa…"],
    [28, "Câu trả lời cần ghép nhiều căn cứ, vui lòng chờ thêm…"],
    [50, "Vẫn đang soạn, lần này mất nhiều thời gian hơn…"],
  ],
  VERIFICATION: [
    [4, "Đang đối chiếu với các đoạn trích được dẫn…"],
    [12, "Thêm chút nữa…"],
  ],
  REPAIR: [
    [4, "Đang viết lại phần chưa qua kiểm chứng…"],
    [16, "Thêm chút nữa…"],
  ],
};
const THINKING_STEPS = [
  ["RETRIEVAL", "Tra cứu"],
  ["CONTEXT", "Chuẩn bị căn cứ"],
  ["GENERATION", "Soạn trả lời"],
  ["VERIFICATION", "Đối chiếu"],
];

function createThinkingIndicator(message, label) {
  const row = document.createElement("div");
  row.className = "thinking-row";
  const dots = document.createElement("span");
  dots.className = "thinking-dots";
  dots.setAttribute("aria-hidden", "true");
  dots.append(document.createElement("i"), document.createElement("i"), document.createElement("i"));
  const clock = document.createElement("span");
  clock.className = "thinking-time";
  clock.setAttribute("aria-hidden", "true");
  message.insertBefore(row, label);
  label.remove();
  row.append(dots, label, clock);

  // Lời nhắn phụ và thanh bước không đọc qua trình đọc màn hình: dòng chính đã có role="status".
  const hint = document.createElement("p");
  hint.className = "thinking-hint";
  hint.setAttribute("aria-hidden", "true");
  hint.hidden = true;
  const steps = document.createElement("ol");
  steps.className = "thinking-steps";
  steps.setAttribute("aria-hidden", "true");
  const stepItems = THINKING_STEPS.map(([stage, text]) => {
    const item = document.createElement("li");
    item.dataset.stage = stage;
    item.textContent = text;
    steps.append(item);
    return item;
  });
  message.append(hint, steps);

  const startedAt = Date.now();
  let stage = "START";
  let stageStartedAt = startedAt;
  let shownHint = "";

  function tick() {
    const now = Date.now();
    const total = Math.floor((now - startedAt) / 1000);
    clock.textContent = total >= 2 ? `${total} giây` : "";
    const inStage = (now - stageStartedAt) / 1000;
    let text = "";
    for (const [after, value] of THINKING_HINTS[stage] || []) {
      if (inStage >= after) text = value;
    }
    if (text !== shownHint) {
      shownHint = text;
      hint.hidden = !text;
      hint.textContent = text;
      // Chạy lại hiệu ứng hiện dần mỗi lần đổi câu.
      hint.classList.remove("thinking-hint-in");
      void hint.offsetWidth;
      if (text) hint.classList.add("thinking-hint-in");
    }
  }

  const timer = window.setInterval(tick, 1000);
  tick();
  return {
    setStage(next) {
      if (next === stage) return;
      stage = next;
      stageStartedAt = Date.now();
      const active = next === "REPAIR" ? "GENERATION" : next;
      const activeIndex = THINKING_STEPS.findIndex(([value]) => value === active);
      stepItems.forEach((item, index) => {
        item.classList.toggle("is-done", activeIndex >= 0 && index < activeIndex);
        item.classList.toggle("is-active", index === activeIndex);
      });
      tick();
    },
    stop() {
      window.clearInterval(timer);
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
  return value.map((item) => {
    if (!item || typeof item !== "object" || Array.isArray(item)) return String(item);
    const issue = "";
    if (typeof item.legal_as_of === "string") return `${issue}${item.legal_as_of}`;
    const interval = item.legal_interval;
    if (interval && typeof interval === "object") {
      const start = typeof interval.start === "string" ? interval.start : "?";
      const end = typeof interval.end === "string" ? interval.end : "?";
      return `${issue}${start} – ${end}`;
    }
    return "Chưa xác định";
  }).join("; ");
}

async function askApi(payload, onEvent = () => {}) {
  let response;
  try {
    response = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/x-ndjson" },
      body: JSON.stringify(payload),
    });
  } catch {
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

loadDocuments();

function humanizeCitationLabel(label) {
  return label
    .replace(/\b(PART|CHAPTER|SECTION|SUBSECTION|ARTICLE|CLAUSE|POINT):([^\s>·]+)/g,
      (_match, kind, value) => `${locatorNames[kind]} ${value}`)
    .replace(/\s*>\s*/g, " › ");
}

// Chuỗi vị trí liền nhau như "CHAPTER:III > SECTION:3 > ARTICLE:35" trong câu trả lời.
// Biểu thức đặt trong hàm vì hàm có thể chạy (khôi phục lịch sử) trước khi tới dòng khai báo hằng.
function humanizeLocators(text) {
  const locatorChain = /\b(?:PART|CHAPTER|SECTION|SUBSECTION|ARTICLE|CLAUSE|POINT):[^\s>·,;:]+(?:\s*>\s*(?:PART|CHAPTER|SECTION|SUBSECTION|ARTICLE|CLAUSE|POINT):[^\s>·,;:]+)*/g;
  return text.replace(locatorChain, (chain) => humanizeCitationLabel(chain));
}

// Chỉ thêm xuống dòng để dễ đọc, không đổi chữ: trước khoản "1. Người…" (không tách sau "Điều 35.",
// "khoản 4") và trước điểm "a) …" khi đứng sau dấu ":" hoặc ";".
function breakLegalClauses(text) {
  return text
    .replace(/(?<!(?:Điều|điều|Khoản|khoản|Mục|mục|Chương|chương|Phần|phần|số))\s+(?=\d{1,2}\.\s+\p{Lu})/gu, "\n")
    .replace(/(?<=[:;])\s+(?=[a-zđ]\)\s)/gu, "\n");
}

// Câu trả lời dạng trích nguồn do server ghép: "Trích <nhãn>:\n“<đoạn nguyên văn>”".
function matchExcerpt(block) {
  return /^Trích ([\s\S]+?):\n“([\s\S]*)”\s*$/.exec(block);
}
function renderExcerpt(match) {
  const wrap = document.createElement("div");
  wrap.className = "answer-excerpt";
  const source = document.createElement("p");
  source.className = "excerpt-source";
  source.textContent = `Trích ${humanizeLocators(match[1])}`;
  const quote = document.createElement("blockquote");
  quote.className = "excerpt-quote";
  quote.textContent = breakLegalClauses(match[2]);
  wrap.append(source, quote);
  return wrap;
}

function makeBadge(text, tone) {
  const badge = document.createElement("span");
  badge.className = `badge badge-${tone}`;
  badge.textContent = text;
  return badge;
}

function makeMetaNote(text) {
  const note = document.createElement("span");
  note.className = "meta-note";
  note.textContent = text;
  return note;
}

// Câu trả lời chia đoạn theo dòng trống; số [n] khớp thứ tự "Căn cứ n" thành nút nhảy tới căn cứ đó.
function renderAnswerProse(text, evidenceCount, citeButtons) {
  const prose = document.createElement("div");
  prose.className = "answer-prose";
  for (const block of text.split(/\n{2,}/)) {
    if (!block.trim()) continue;
    const excerpt = matchExcerpt(block);
    if (excerpt) {
      prose.append(renderExcerpt(excerpt));
      continue;
    }
    const paragraph = document.createElement("p");
    for (const part of block.split(/(\[\d{1,3}\])/)) {
      if (!part) continue;
      const number = /^\[(\d{1,3})\]$/.exec(part);
      const index = number ? Number(number[1]) : 0;
      if (index >= 1 && index <= evidenceCount) {
        const cite = document.createElement("button");
        cite.type = "button";
        cite.className = "cite";
        cite.textContent = String(index);
        cite.setAttribute("aria-label", `Xem căn cứ ${index}`);
        citeButtons.push([cite, index]);
        paragraph.append(cite);
      } else {
        const span = document.createElement("span");
        span.textContent = humanizeLocators(part);
        paragraph.append(span);
      }
    }
    prose.append(paragraph);
  }
  return prose;
}

function appendAskResponse(result) {
  const message = appendMessage("assistant", "");
  message.classList.add("answer-message");
  message.querySelector("p").remove();
  const citeButtons = [];
  const answer = renderAnswerProse(result.answer, result.evidence.length, citeButtons);
  if (!result.answer) answer.hidden = true;

  const meta = document.createElement("div");
  meta.className = "response-meta";
  const sourceExcerpt = result.answer_kind === "SOURCE_EXCERPTS";
  if (sourceExcerpt) {
    const partial = result.coverage === "PARTIAL";
    meta.append(makeBadge(partial ? "Trích nguồn một phần" : "Trích nguồn theo câu hỏi", partial ? "part" : "info"));
  } else {
    meta.append(makeBadge(statusLabels[result.status] || "Đang xử lý", statusTones[result.status] || "info"));
  }
  const legalAsOf = result.legal_interval
    ? `${result.legal_interval.start} – ${result.legal_interval.end}`
    : formatLegalAsOf(result.issue_times || result.legal_as_of);
  if (legalAsOf) {
    const chip = document.createElement("span");
    chip.className = "meta-chip";
    chip.textContent = `Thời điểm tra cứu: ${legalAsOf}`;
    meta.append(chip);
  }
  if (sourceExcerpt) {
    meta.append(makeMetaNote("Trích nguyên văn nguồn, chưa kết luận áp dụng cho vụ việc"));
    meta.append(makeMetaNote("Phạm vi nguồn do mô hình tự đánh giá"));
  }
  if (result.system === "B0") meta.append(makeMetaNote("Chưa xác minh hiệu lực tại thời điểm tra cứu"));
  message.append(meta, answer);
  // Đưa đầu câu trả lời vào khung nhìn thay vì cuộn xuống cuối danh sách căn cứ.
  if (typeof message.offsetTop === "number") chatBody.scrollTop = Math.max(0, message.offsetTop - 16);

  const citationsByEvidence = new Map();
  for (const citation of result.citations) {
    if (!citation || typeof citation.evidence_id !== "string") continue;
    const citations = citationsByEvidence.get(citation.evidence_id) || [];
    citations.push(citation);
    citationsByEvidence.set(citation.evidence_id, citations);
  }

  if (result.evidence.length) {
    const details = document.createElement("details");
    details.className = "response-details evidence-list";
    // Câu trả lời có dẫn [n] thì mở sẵn căn cứ; bản trích nguyên văn đã hiện nguồn trong câu trả lời.
    details.open = result.answer_kind === "GROUNDED_ANSWER";
    const summary = document.createElement("summary");
    summary.textContent = `Căn cứ (${result.evidence.length})`;
    details.append(summary);
    const entries = [];

    for (const evidence of result.evidence) {
      const entry = document.createElement("article");
      entry.className = "evidence-entry";
      const number = document.createElement("span");
      number.className = "evidence-number";
      number.setAttribute("aria-hidden", "true");
      number.textContent = String(result.evidence.indexOf(evidence) + 1);
      const id = document.createElement("small");
      id.textContent = `Căn cứ ${result.evidence.indexOf(evidence) + 1}`;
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
      const head = document.createElement("div");
      head.className = "evidence-head";
      head.append(number, id);
      text.classList.add("evidence-text");
      entry.append(head, text);
      entries.push(entry);

      const citations = citationsByEvidence.get(evidence.evidence_id) || [];
      if (citations.length) {
        const list = document.createElement("ul");
        list.className = "citation-links";
        for (const citation of citations) {
          const item = document.createElement("li");
          const label = typeof citation.label === "string" && citation.label
            ? humanizeCitationLabel(citation.label)
            : "Văn bản nguồn";
          const url = safeHttpUrl(citation.source_url);
          if (url) {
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
    }
    message.append(details);
    for (const [cite, index] of citeButtons) {
      cite.addEventListener("click", () => {
        const entry = entries[index - 1];
        details.open = true;
        entry.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
        entry.classList.remove("is-flash");
        void entry.offsetWidth;
        entry.classList.add("is-flash");
        window.setTimeout(() => entry.classList.remove("is-flash"), 1600);
      });
    }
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
}

async function submitChat(question) {
  const value = question.trim();
  if (!value || chatPending) return;
  if (legalTimeMode.value === "interval"
    && (!legalIntervalStart.value || !legalIntervalEnd.value
      || legalIntervalStart.value > legalIntervalEnd.value)) {
    appendMessage("assistant", "Bạn cần chọn cả ngày bắt đầu và ngày kết thúc. Ngày kết thúc phải bằng hoặc sau ngày bắt đầu.", "service-message");
    return;
  }

  const payload = {
    question: value,
    system: systemSelect.value,
    legal_as_of: legalTimeMode.value === "interval" ? null : legalAsOfInput.value || null,
    legal_interval: legalTimeMode.value === "interval"
      ? { start: legalIntervalStart.value, end: legalIntervalEnd.value }
      : null,
    case_facts: caseFacts.map((fact) => ({ ...fact })),
  };
  ensureConversation();
  activeConversation.messages.push({ role: "user", text: value, payload });
  activeConversation.draft = "";
  if (activeConversation.messages.length === 1) activeConversation.title = value.slice(0, 70);
  saveConversations();
  appendMessage("user", value);
  chatInput.value = "";
  chatInput.style.height = "";
  suggestions.hidden = true;
  const pendingMessage = appendMessage("assistant", "Đang gửi câu hỏi…", "pending-message");
  pendingMessage.removeAttribute("role");
  const progress = pendingMessage.querySelector("p");
  progress.className = "response-meta thinking-label";
  progress.setAttribute("role", "status");
  const thinking = createThinkingIndicator(pendingMessage, progress);
  const draftLabel = document.createElement("small");
  draftLabel.className = "response-meta";
  draftLabel.textContent = "Bản nháp đang sinh · chưa kiểm chứng";
  draftLabel.hidden = true;
  const draft = document.createElement("p");
  draft.className = "streaming-answer";
  draft.setAttribute("aria-live", "off");
  draft.hidden = true;
  pendingMessage.append(draftLabel, draft);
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
      const follow = chatBody.scrollHeight - chatBody.scrollTop - chatBody.clientHeight < 80;
      if (Object.hasOwn(stageLabels, event.stage)) {
        progress.textContent = stageLabels[event.stage];
        thinking.setStage(event.stage);
        if (["GENERATION", "REPAIR"].includes(event.stage)) {
          draft.textContent = "";
          draft.hidden = true;
          draftLabel.hidden = true;
        }
      }
      if (typeof event.draft === "string") {
        draft.textContent = event.draft;
        draft.hidden = !event.draft;
        draftLabel.hidden = !event.draft;
      }
      if (follow) chatBody.scrollTop = chatBody.scrollHeight;
    });
    pendingMessage.remove();
    appendAskResponse(result);
    activeConversation.messages.push({ role: "assistant", result });
  } catch (error) {
    pendingMessage.remove();
    appendMessage("assistant", error.message, "service-message");
    activeConversation.messages.push({ role: "assistant", text: error.message });
  } finally {
    thinking.stop();
    saveConversations();
    setPending(false);
  }
}

chatForm.addEventListener("submit", (event) => {
  event.preventDefault();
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
  }
  chatInput.style.height = "auto";
  chatInput.style.height = `${Math.min(chatInput.scrollHeight, 120)}px`;
});

chatInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    chatForm.requestSubmit();
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !chatPanel.hidden) {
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
  const params = new URLSearchParams(location.search);
  const question = params.get("ask");
  if (question && question.length <= 1000) {
    chatInput.value = question;
    lastChatOpener = document.querySelector(".chat-fab");
    setChatOpen(true);
    params.delete("ask");
    const query = params.toString();
    history.replaceState(null, "", `${location.pathname}${query ? `?${query}` : ""}${location.hash}`);
  }
}
