(() => {
  const $ = (selector) => document.querySelector(selector);
  const page = $("#documentPage");
  if (!page) return;

  const labels = {
    VERIFIED: "Đã xác minh", CANDIDATE: "Đang chờ xác minh", UNKNOWN: "Chưa xác định",
    CONFLICT: "Có xung đột", NOT_CERTIFIED: "Chưa được chứng nhận", PARTIAL: "Chưa đầy đủ",
    REJECTED: "Không được chấp nhận", SOURCE_CONTENT_VERIFIED: "Nội dung khớp nguồn",
    VERIFIED_LEGISLATIVE_TRANSITION: "Chuyển đổi đã xác minh",
    CANDIDATE_TRANSITION_UNRESOLVED: "Chưa xác minh chuyển đổi",
    CANDIDATE_SOURCE_STRUCTURE: "Cấu trúc nguồn, chờ xác minh",
    SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED: "Đã khớp đoạn nguồn, chưa đủ thời gian",
    VERIFIED_BOUNDED: "Khoảng thời gian đã xác minh",
    VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY: "Khoảng thời gian đã xác minh",
    PARTIAL_START_VERIFIED_END_UNKNOWN: "Chưa xác định biên kết thúc",
    OPEN_ENDED_VERIFIED: "Biên mở đã xác minh",
    UNIQUE_NUMBER: "Nhận diện theo số hiệu",
  };
  const state = { document: null, provisions: [], provisionId: "", tab: "tabContent", versions: [], versionTotal: 0,
    provisionRequest: 0, documentRequest: 0, graphRequest: 0, compareRequest: 0, graphPage: 1, graphTotal: 0 };
  const documentId = decodeURIComponent(location.pathname.split("/").filter(Boolean).at(-1) || "");
  const initialProvision = new URLSearchParams(location.search).get("provision") || "";
  const initialTab = new URLSearchParams(location.search).get("tab") || "";
  const pageSize = 100;
  const text = (value, missing = "Chưa có dữ liệu") => typeof value === "string" && value.trim() ? value : missing;
  const make = (tag, className = "", value) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (value !== undefined) node.textContent = value;
    return node;
  };
  const safeUrl = (value) => {
    if (typeof value !== "string") return null;
    try {
      const url = new URL(value);
      return ["http:", "https:"].includes(url.protocol) && !url.username && !url.password ? url.href : null;
    } catch { return null; }
  };
  async function getJson(url) {
    const response = await fetch(url, { headers: { Accept: "application/json" } });
    if (!response.ok) {
      let detail = null;
      if (response.status === 422) {
        try { detail = await response.json(); } catch { /* Body lỗi có thể không phải JSON. */ }
      }
      const error = new Error(typeof detail?.detail === "string" ? detail.detail : `HTTP ${response.status}`);
      error.status = response.status;
      throw error;
    }
    return response.json();
  }
  function appendSource(host, value, label = "Mở nguồn văn bản") {
    if (typeof value === "string" && /^\/documents\/[^/?]+\/source(?:\?|$)/.test(value)) {
      const link = make("a", "", label);
      link.href = value;
      host.append(link);
      return;
    }
    const url = safeUrl(value);
    if (!url) return;
    if (new URL(url).hostname === "vbpl-bientap-gateway.moj.gov.vn") return;
    const link = make("a", "", label);
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    host.append(link);
  }
  function status(value) { return labels[value] || "Chưa có thông tin xác minh"; }
  function intervalLabel(interval) {
    const start = text(interval.valid_from, "Chưa xác định");
    const end = text(interval.valid_to, interval.end_bound_state === "OPEN_ENDED_VERIFIED" ? "Biên mở đã xác minh" : "Chưa xác định");
    const layer = ({ RECONSTRUCTION: "Tái dựng nguồn", DOMAIN_BOUNDARY: "Phạm vi lao động" })[interval.layer] || text(interval.layer, "Nguồn");
    return `${layer}: ${start} → ${end} · ${status(interval.verification_status)}`;
  }
  function metadata(data) {
    const host = $("#documentMeta");
    host.replaceChildren();
    for (const [label, value] of [
      ["Loại văn bản", data.kind], ["Cơ quan ban hành", data.issuer], ["Ngày ban hành", data.issue_date],
      ["Ngày hiệu lực nguồn công bố", data.effective_from], ["Ngày kết thúc nguồn công bố", data.effective_to],
      ["Tình trạng văn bản", data.source_status],
    ]) {
      if (value == null || value === "") continue;
      const row = make("div");
      row.append(make("dt", "", label), make("dd", "", String(value)));
      host.append(row);
    }
    if (data.identity_status === "CONFLICT") host.append(make("p", "document-note", "Thông tin nhận diện văn bản giữa các nguồn chưa thống nhất."));
    const sources = data.source_reader_url ? [data.source_reader_url] : Array.isArray(data.source_urls) ? data.source_urls : [data.source_url];
    sources.forEach((url, index) => appendSource(host, url, `Mở nguồn${sources.length > 1 ? ` ${index + 1}` : ""}`));
    if (Array.isArray(data.aliases) && data.aliases.length) {
      const aliases = make("details", "version-tools");
      aliases.append(make("summary", "", `Tên văn bản theo nguồn (${data.aliases.length})`));
      const list = make("ul");
      for (const alias of data.aliases) {
        const values = [alias.document_number, alias.title]
          .filter((value) => typeof value === "string" && value.trim());
        list.append(make("li", "", values.join(" · ")));
      }
      aliases.append(list); host.append(aliases);
    }
  }
  function tocText(row) {
    return row.heading_text || [row.node_type, row.label_raw].filter(Boolean).join(" ") || row.path_raw || "Vị trí chưa có nhãn";
  }
  function renderToc() {
    const host = $("#provisionToc");
    host.replaceChildren();
    if (!state.provisions.length) { host.append(make("p", "quiet-state", "Mục lục cấu trúc chưa có dữ liệu.")); return; }
    const byParent = new Map();
    for (const row of state.provisions) {
      const parent = row.parent_id || "";
      if (!byParent.has(parent)) byParent.set(parent, []);
      byParent.get(parent).push(row);
    }
    for (const rows of byParent.values()) rows.sort((a, b) => (a.display_order ?? 0) - (b.display_order ?? 0));
    const seen = new Set();
    const branch = (rows) => {
      const list = make("ul", "toc-list");
      for (const row of rows) {
        if (seen.has(row.provision_id)) continue;
        seen.add(row.provision_id);
        const item = make("li");
        const button = make("button", "toc-item", tocText(row));
        button.type = "button";
        button.title = tocText(row);
        button.setAttribute("aria-label", tocText(row));
        button.setAttribute("aria-current", String(row.provision_id === state.provisionId));
        button.addEventListener("click", () => selectProvision(row.provision_id));
        item.append(button);
        const children = byParent.get(row.provision_id) || [];
        if (children.length) item.append(branch(children));
        list.append(item);
      }
      return list;
    };
    const roots = state.provisions.filter((row) => !row.parent_id || !state.provisions.some((item) => item.provision_id === row.parent_id));
    host.append(branch(roots));
    const orphans = state.provisions.filter((row) => !seen.has(row.provision_id));
    if (orphans.length) host.append(branch(orphans));
  }
  function field(host, label, value) {
    const dt = make("dt", "", label);
    const dd = make("dd", "", text(value));
    host.append(dt, dd);
  }
  function renderVersion(version) {
    const section = make("article", "provision-version");
    const label = versionName(version, state.versions.indexOf(version));
    section.append(make("h3", "version-heading", label));
    if (version.domain_verification_status === "CONFLICT")
      section.append(make("p", "document-note", "Có xung đột giữa các nguồn về phạm vi áp dụng của bản này."));
    if (version.verification_status !== "VERIFIED" && version.verification_status !== "VERIFIED_LEGISLATIVE_TRANSITION")
      section.append(make("p", "document-note", `${status(version.verification_status)}. Lịch sử thay đổi của bản này chưa được xác minh đầy đủ. Hãy đối chiếu nguồn trước khi áp dụng.`));
    const body = make("div", "provision-text");
    for (const paragraph of text(version.text, "Chưa có nội dung phiên bản.").split(/\n+/))
      body.append(make("p", "", paragraph));
    section.append(body);
    const links = make("div", "version-tools");
    appendSource(links, version.source_reader_url || version.source_url, "Đọc bản nguồn");
    const details = make("details");
    details.append(make("summary", "", "Thời gian theo từng nguồn"));
    for (const interval of version.intervals || []) details.append(make("p", "", intervalLabel(interval)));
    if (!(version.intervals || []).length) details.append(make("p", "", "Chưa đủ thông tin để xác định thời gian áp dụng."));
    links.append(details);
    section.append(links);
    return section;
  }
  function renderReading() {
    const host = $("#readingContent");
    host.replaceChildren();
    const provision = state.provisions.find((row) => row.provision_id === state.provisionId);
    if (!provision) { host.append(make("p", "quiet-state", "Chọn một vị trí trong mục lục để đọc nội dung.")); return; }
    host.append(make("h2", "", tocText(provision)));
    const ask = make("a", "ask-provision", "Hỏi Lexi về quy định này");
    const question = `Văn bản ${state.document.document_number}; ${tocText(provision)}. Hãy giải thích quy định tại vị trí này và nêu căn cứ.`;
    ask.href = `/?${new URLSearchParams({ ask: question.slice(0, 1000) })}#chat`;
    host.append(ask);
    if (!state.versions.length) host.append(make("p", "quiet-state", "Chưa có nội dung phiên bản để hiển thị."));
    else for (const version of state.versions) host.append(renderVersion(version));
  }
  async function loadAllVersions(provisionId, request) {
    const first = await getJson(`/api/provisions/${encodeURIComponent(provisionId)}?page=1&page_size=${pageSize}`);
    if (request !== state.provisionRequest) return null;
    if (first.document?.document_id !== documentId || first.provision?.provision_id !== provisionId || !Array.isArray(first.versions))
      throw new Error("Vị trí không khớp văn bản đang mở.");
    const versions = [...first.versions];
    const total = Number(first.total) || versions.length;
    const pages = Math.ceil(total / (Number(first.page_size) || pageSize));
    for (let pageNo = 2; pageNo <= pages; pageNo += 1) {
      const result = await getJson(`/api/provisions/${encodeURIComponent(provisionId)}?page=${pageNo}&page_size=${pageSize}`);
      if (request !== state.provisionRequest) return null;
      if (result.document?.document_id !== documentId || result.provision?.provision_id !== provisionId || !Array.isArray(result.versions))
        throw new Error("Vị trí không khớp văn bản đang mở.");
      versions.push(...result.versions);
    }
    state.versionTotal = total;
    return versions;
  }
  async function selectProvision(provisionId) {
    const request = ++state.provisionRequest;
    state.provisionId = provisionId;
    state.versions = [];
    state.graphRequest += 1;
    $("#graphPanel").replaceChildren(make("p", "quiet-state", "Đang chọn vị trí trong văn bản…"));
    const url = new URL(location.href);
    url.searchParams.set("provision", provisionId);
    history.replaceState(null, "", url);
    renderToc();
    $("#readingContent").replaceChildren(make("p", "quiet-state", "Đang tải nội dung và phiên bản…"));
    $("#comparePanel").replaceChildren(make("p", "quiet-state", "Đang tải các phiên bản để đối chiếu…"));
    try {
      const versions = await loadAllVersions(provisionId, request);
      if (!versions || request !== state.provisionRequest) return;
      state.versions = versions;
      renderReading();
      renderCompareControls();
      if (state.tab === "tabGraph") loadGraph(1);
    } catch (error) {
      if (request !== state.provisionRequest) return;
      const message = error.message === "Vị trí không khớp văn bản đang mở."
        ? "Vị trí này không thuộc văn bản đang mở."
        : "Không tải được nội dung và các phiên bản. Hãy thử tải lại trang.";
      $("#readingContent").replaceChildren(make("p", "error-state", message));
      $("#comparePanel").replaceChildren(make("p", "error-state", message));
    }
  }
  function tabPanel(button) { return $(`#${button.getAttribute("aria-controls")}`); }
  function activateTab(button, focus = false) {
    for (const tab of document.querySelectorAll('[role="tab"]')) {
      const selected = tab === button;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      tabPanel(tab).hidden = !selected;
    }
    state.tab = button.id;
    const url = new URL(location.href);
    url.searchParams.set("tab", ({ tabContent: "content", tabCompare: "compare", tabGraph: "graph" })[button.id]);
    history.replaceState(null, "", url);
    if (focus) button.focus();
    if (button.id === "tabGraph") loadGraph(1);
    if (button.id === "tabCompare" && state.provisionId && state.versions.length) renderCompareControls();
  }
  for (const tab of document.querySelectorAll('[role="tab"]')) {
    tab.addEventListener("click", () => activateTab(tab));
    tab.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const tabs = [...document.querySelectorAll('[role="tab"]')];
      const index = tabs.indexOf(tab);
      const next = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1
        : (index + (event.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length;
      activateTab(tabs[next], true);
    });
  }
  function versionName(version, index) {
    const source = version.version_kind === "SOURCE_SNAPSHOT_CANDIDATE" ? "Bản theo nguồn" : "Bản đối chiếu";
    const interval = (version.intervals || []).find((item) => item.valid_from);
    const bound = interval?.start_bound_state === "KNOWN" ? "đã xác định" : "chưa xác định";
    return `Phiên bản ${index + 1}: ${source}${interval ? `, mốc nguồn ${interval.valid_from} (biên đầu ${bound})` : ", chưa đủ mốc thời gian"}`;
  }
  function renderCompareControls() {
    const host = $("#comparePanel");
    if (!state.versions.length) {
      host.replaceChildren(make("p", "quiet-state", "Chưa có phiên bản để đối chiếu."));
      return;
    }
    if (state.versions.length < 2) {
      host.replaceChildren(make("p", "quiet-state", "Vị trí này hiện có một phiên bản trong dữ liệu, nên chưa thể đối chiếu."));
      return;
    }
    const controls = make("div", "compare-controls");
    const leftLabel = make("label", "", "Bản A");
    const left = make("select"); left.id = "compareLeft";
    const rightLabel = make("label", "", "Bản B");
    const right = make("select"); right.id = "compareRight";
    state.versions.forEach((version, index) => {
      for (const select of [left, right]) {
        const option = make("option", "", versionName(version, index));
        option.value = version.version_id;
        select.append(option);
      }
    });
    left.value = state.versions[0].version_id;
    right.value = state.versions[1].version_id;
    leftLabel.append(left); rightLabel.append(right);
    const toggleLabel = make("label", "toggle-unchanged");
    const toggle = make("input"); toggle.type = "checkbox"; toggle.id = "showUnchanged"; toggle.checked = true;
    toggleLabel.append(toggle, document.createTextNode("Hiện phần câu chữ không đổi"));
    controls.append(leftLabel, rightLabel, toggleLabel);
    host.replaceChildren(controls, make("p", "compare-notice", "So sánh câu chữ; không xác nhận lịch sử sửa đổi hoặc hiệu lực áp dụng."));
    const resultHost = make("div", "compare-result");
    host.append(resultHost);
    let compareRequest = 0;
    let latestResult = null;
    const load = async () => {
      const request = ++compareRequest;
      const params = new URLSearchParams({ left_version: left.value, right_version: right.value });
      resultHost.replaceChildren(make("p", "quiet-state", "Đang đối chiếu câu chữ…"));
      try {
        const result = await getJson(`/api/provisions/${encodeURIComponent(state.provisionId)}/compare?${params}`);
        if (request !== compareRequest || state.provisionId !== result.provision_id) return;
        if (result.left_version?.version_id !== left.value || result.right_version?.version_id !== right.value)
          throw new Error("Kết quả không khớp phiên bản được chọn.");
        latestResult = result;
        renderComparison(resultHost, result, toggle.checked);
      } catch (error) {
        if (request === compareRequest) resultHost.replaceChildren(make("p", "error-state", error.status === 422 ? error.message : "Không tải được kết quả đối chiếu."));
      }
    };
    left.addEventListener("change", load); right.addEventListener("change", load);
    toggle.addEventListener("change", () => { if (latestResult) renderComparison(resultHost, latestResult, toggle.checked); });
    if (state.tab === "tabCompare") load();
  }
  function versionPanel(version, side, segments, showUnchanged) {
    const section = make("section", "compare-side");
    const header = make("header");
    header.append(make("h3", "", side === "left" ? "Bản A" : "Bản B"));
    header.append(make("p", "", status(version.verification_status)));
    for (const interval of version.intervals || []) header.append(make("p", "", `Khoảng: ${intervalLabel(interval)}`));
    const body = make("div", "compare-body");
    const textKey = side === "left" ? "left_text" : "right_text";
    for (const segment of segments || []) {
      const value = segment[textKey] || "";
      if (!value || (segment.kind === "equal" && !showUnchanged)) continue;
      if (segment.kind === "equal") body.append(document.createTextNode(value));
      else {
        const mark = make("span", `diff-segment diff-${side === "left" ? "delete" : "insert"}`, value);
        mark.setAttribute("aria-label", `Câu chữ riêng của bản ${side === "left" ? "A" : "B"}: ${value}`);
        body.append(mark);
      }
    }
    const source = make("div", "compare-source");
    appendSource(source, version.source_reader_url || version.source_url, "Đọc bản nguồn");
    section.append(header, body, source);
    return section;
  }
  function renderComparison(host, result, showUnchanged) {
    const columns = make("div", "compare-columns");
    columns.append(versionPanel(result.left_version || {}, "left", result.segments, showUnchanged));
    columns.append(versionPanel(result.right_version || {}, "right", result.segments, showUnchanged));
    const note = make("p", "compare-notice", result.changed === false ? "Câu chữ hai bản trùng nhau." : "Gạch ngang: câu chữ riêng của bản A. Gạch dưới: câu chữ riêng của bản B.");
    host.replaceChildren(note, columns);
  }

  function svgElement(name, attrs = {}, label = "") {
    const node = document.createElementNS("http://www.w3.org/2000/svg", name);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
    if (label) node.textContent = label;
    return node;
  }
  function nodeType(node) {
    return ({ DOCUMENT: "Văn bản", PROVISION_VERSION: "Phiên bản", UNRESOLVED: "Chưa xác định" })[node.entity_type]
      || ({ CHAPTER: "Chương", SECTION: "Mục", ARTICLE: "Điều", CLAUSE: "Khoản", POINT: "Điểm" })[node.node_type]
      || "Quy định";
  }
  function relationType(edge) {
    return ({ CONTAINS: "Thuộc cấu trúc", HAS_VERSION: "Có phiên bản", REFERENCES: "Dẫn chiếu",
      AMENDS: "Sửa đổi", REPEALS: "Bãi bỏ", REPLACES: "Thay thế", GUIDES: "Hướng dẫn" })[edge.type]
      || "Liên quan theo nguồn";
  }
  function renderGraph(result) {
    const host = $("#graphPanel");
    host.replaceChildren(make("p", "graph-intro", "Chọn nút để mở văn bản hoặc quy định; chọn đường nối để xem căn cứ. Nét đứt biểu thị trạng thái đang chờ hoặc chưa xác định."));
    if (Number(result.omitted_structure_children) > 0)
      host.append(make("p", "graph-intro", `${result.omitted_structure_children} đơn vị cấu trúc cùng cấp chưa được vẽ trong phạm vi sơ đồ này. Xem đầy đủ trong mục lục.`));
    const nodes = new Map((result.nodes || []).map((node) => [node.id, node]));
    const edges = Array.isArray(result.edges) ? result.edges : [];
    const rows = [...edges.filter((edge) => edge.kind === "structure"), ...edges.filter((edge) => edge.kind !== "structure")];
    const rowHeight = 100;
    const svg = svgElement("svg", { class: "graph-svg", viewBox: `0 0 1040 ${Math.max(120, rows.length * rowHeight + 30)}`,
      role: "group", "aria-label": "Sơ đồ cấu trúc và quan hệ của văn bản" });
    svg.append(svgElement("title", {}, "Các quan hệ một bước từ dữ liệu nguồn, giữ nguyên chiều và trạng thái xác minh"));
    const defs = svgElement("defs");
    const marker = svgElement("marker", { id: "graphArrow", viewBox: "0 0 10 10", refX: 9, refY: 5,
      markerWidth: 6, markerHeight: 6, orient: "auto-start-reverse" });
    marker.append(svgElement("path", { class: "edge-arrow", d: "M 0 0 L 10 5 L 0 10 z" }));
    defs.append(marker); svg.append(defs);
    const selection = make("section", "graph-selection");
    selection.tabIndex = -1;
    selection.append(make("p", "quiet-state", "Căn cứ của quan hệ sẽ hiện ở đây khi chọn đường nối."));
    function showEdge(edge) {
      selection.replaceChildren(make("h3", "", relationType(edge)));
      selection.append(make("p", "", `${text(nodes.get(edge.source)?.label)} → ${text(nodes.get(edge.target)?.label)}`));
      const fields = make("dl", "technical-fields");
      for (const [label, value] of [["Trạng thái", status(edge.verification_status)],
        ["Đoạn làm căn cứ", edge.source_span_text]])
        if (value != null && value !== "") field(fields, label, value);
      selection.append(fields);
      if (edge.kind === "relation") {
        field(fields, "Mốc bắt đầu", text(edge.valid_from, "Chưa xác định"));
        field(fields, "Mốc kết thúc", text(edge.valid_to, edge.end_bound_state === "OPEN_ENDED_VERIFIED" ? "Biên mở đã xác minh" : "Chưa xác định"));
      }
      appendSource(selection, edge.source_reader_url || edge.source_url, "Đọc nguồn của quan hệ");
      selection.focus?.();
    }
    function interactive(group, action) {
      group.addEventListener("click", action);
      group.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") { event.preventDefault(); action(); }
      });
    }
    function drawNode(node, x, y) {
      if (!node) return;
      const canOpen = Boolean(node.document_id || node.provision_id);
      const attrs = { class: "graph-node", role: canOpen ? "button" : "group",
        "aria-label": `${nodeType(node)}: ${text(node.label)}` };
      if (canOpen) attrs.tabindex = 0;
      const group = svgElement("g", attrs);
      const cls = `node${node.id === result.focus_id ? " node-focus" : ""}${node.entity_type === "UNRESOLVED" ? " node-unresolved" : ""}`;
      group.append(svgElement("rect", { class: cls, x, y, width: 306, height: 78,
        rx: node.entity_type === "PROVISION_VERSION" ? 14 : 3 }));
      group.append(svgElement("text", { class: "node-type", x: x + 14, y: y + 20 }, nodeType(node)));
      const label = text(node.label);
      const words = label.split(/\s+/); let lines = [""];
      for (const word of words) {
        if ((lines.at(-1) + " " + word).trim().length > 32 && lines.at(-1)) lines.push("");
        lines[lines.length - 1] = (lines.at(-1) + " " + word).trim();
      }
      lines = lines.slice(0, 2);
      if (label.length > lines.join(" ").length) lines[lines.length - 1] += "…";
      lines.forEach((line, index) => group.append(svgElement("text", { class: "node-label", x: x + 14, y: y + 42 + index * 18 }, line)));
      group.append(svgElement("title", {}, `${label} (${status(node.verification_status)})`));
      if (canOpen) interactive(group, () => openGraphNode(node));
      svg.append(group);
    }
    rows.forEach((edge, index) => {
      const y = 16 + index * rowHeight;
      const uncertain = !edge.verification_status || /CANDIDATE|UNKNOWN|CONFLICT|UNRESOLVED|PARTIAL|NOT_CERTIFIED/.test(edge.verification_status);
      const group = svgElement("g", { class: "graph-edge", role: "button", tabindex: 0,
        "aria-label": `Xem căn cứ ${relationType(edge)} ${index + 1}` });
      group.append(svgElement("path", { class: `edge${uncertain ? " is-candidate" : ""}`,
        d: `M 330 ${y + 39} L 710 ${y + 39}`, "marker-end": "url(#graphArrow)" }));
      group.append(svgElement("rect", { class: "edge-label-bg", x: 377, y: y + 12, width: 290, height: 54 }));
      const edgeLabel = relationType(edge);
      group.append(svgElement("text", { class: "edge-label", x: 522, y: y + 34, "text-anchor": "middle" }, edgeLabel.length > 38 ? edgeLabel.slice(0, 36) + "…" : edgeLabel));
      group.append(svgElement("text", { class: "edge-status", x: 522, y: y + 53, "text-anchor": "middle" }, status(edge.verification_status).slice(0, 42)));
      group.append(svgElement("title", {}, `${edgeLabel}: ${text(edge.verification_status)}`));
      interactive(group, () => showEdge(edge)); svg.append(group);
      drawNode(nodes.get(edge.source), 16, y); drawNode(nodes.get(edge.target), 718, y);
    });
    const viewport = make("div", "graph-viewport");
    if (rows.length) viewport.append(svg);
    else viewport.append(make("p", "quiet-state", "Chưa có cạnh cấu trúc hoặc quan hệ trong phạm vi này."));
    host.append(viewport, selection);
    const nodeList = make("ul", "graph-node-list");
    for (const node of result.nodes || []) {
      const item = make("li");
      const canOpen = node.document_id || node.provision_id;
      if (canOpen) {
        const button = make("button", "", text(node.label)); button.type = "button";
        button.addEventListener("click", () => openGraphNode(node));
        item.append(button);
      } else item.append(make("strong", "", text(node.label)));
      item.append(make("small", "", `${nodeType(node)}${node.verification_status ? ` · ${status(node.verification_status)}` : ""}`));
      nodeList.append(item);
    }
    host.append(make("h3", "", "Các nút trong sơ đồ"), nodeList);
    const edgeList = make("ol", "graph-edge-list");
    for (const edge of edges) {
      const item = make("li");
      item.append(make("strong", "", `${relationType(edge)} · ${status(edge.verification_status)}`));
      const details = make("details", "evidence-details"); details.append(make("summary", "", "Xem đoạn nguồn và thông tin quan hệ"));
      const dl = make("dl", "technical-fields");
      for (const [label, value] of [["Văn bản dẫn", nodes.get(edge.source)?.label], ["Văn bản được dẫn", nodes.get(edge.target)?.label], ["Đoạn làm căn cứ", edge.source_span_text], ["Từ ngày", edge.valid_from], ["Đến ngày", edge.valid_to]])
        if (value != null && value !== "") field(dl, label, value);
      details.append(dl);
      if (edge.kind === "relation") {
        if (!edge.valid_from) field(dl, "Từ ngày", "Chưa xác định");
        if (!edge.valid_to) field(dl, "Đến ngày", edge.end_bound_state === "OPEN_ENDED_VERIFIED" ? "Biên mở đã xác minh" : "Chưa xác định");
      }
      appendSource(details, edge.source_reader_url || edge.source_url, "Đọc nguồn của quan hệ");
      item.append(details); edgeList.append(item);
    }
    host.append(make("h3", "", "Bằng chứng quan hệ"), edgeList);
    const controls = make("div", "graph-tools");
    const previous = make("button", "", "Trang trước"); previous.type = "button"; previous.disabled = (Number(result.page) || 1) <= 1; previous.addEventListener("click", () => loadGraph(state.graphPage - 1));
    const next = make("button", "", "Trang sau"); next.type = "button"; next.disabled = state.graphPage * (Number(result.page_size) || 40) >= state.graphTotal; next.addEventListener("click", () => loadGraph(state.graphPage + 1));
    controls.append(previous, make("span", "", `Trang ${state.graphPage} · ${state.graphTotal} quan hệ`), next);
    host.insertBefore(controls, viewport);
    if (result.notice) host.append(make("p", "graph-intro", result.notice));
  }
  function openGraphNode(node) {
    if (node.document_id && node.document_id !== documentId) {
      const url = new URL(`/documents/${encodeURIComponent(node.document_id)}`, location.origin);
      if (node.provision_id) url.searchParams.set("provision", node.provision_id);
      location.assign(url.href);
      return;
    }
    if (node.provision_id) {
      activateTab($("#tabContent"));
      selectProvision(node.provision_id);
    } else if (node.document_id === documentId) {
      $("#documentTitle").scrollIntoView?.({ behavior: "auto", block: "start" });
    }
  }
  async function loadGraph(pageNo) {
    const request = ++state.graphRequest;
    state.graphPage = Math.max(1, pageNo);
    const host = $("#graphPanel"); host.replaceChildren(make("p", "quiet-state", "Đang tải các mối liên hệ…"));
    const params = new URLSearchParams({ page: String(state.graphPage), page_size: "40" });
    if (state.provisionId) params.set("provision_id", state.provisionId);
    try {
      const result = await getJson(`/api/documents/${encodeURIComponent(documentId)}/graph?${params}`);
      if (request !== state.graphRequest || state.tab !== "tabGraph") return;
      if (result.focus_id !== (state.provisionId || documentId))
        throw new Error("Sơ đồ không khớp vị trí đang xem.");
      state.graphTotal = Number(result.total_relations) || 0;
      renderGraph(result);
    } catch (error) {
      if (request !== state.graphRequest) return;
      host.replaceChildren(make("p", "error-state", error.message === "Sơ đồ không khớp vị trí đang xem."
        ? error.message : "Không tải được sơ đồ quan hệ. Hãy thử lại."));
    }
  }
  async function loadDocument() {
    const request = ++state.documentRequest;
    if (!documentId) { $("#documentTitle").textContent = "Không tìm thấy mã văn bản"; return; }
    try {
      const result = await getJson(`/api/documents/${encodeURIComponent(documentId)}`);
      if (request !== state.documentRequest) return;
      if (!result.document || !Array.isArray(result.provisions) || result.document.document_id !== documentId)
        throw new Error("Dữ liệu văn bản không hợp lệ.");
      state.document = result.document;
      state.provisions = result.provisions;
      $("#documentNumber").textContent = text(result.document.document_number, "");
      $("#documentTitle").textContent = text(result.document.title);
      $("#crumbTitle").textContent = text(result.document.document_number, result.document.title);
      document.title = `${text(result.document.document_number, result.document.title)} — Lexi`;
      metadata(result.document);
      $("#coverageNote").textContent = "Chọn điều khoản trong mục lục để đọc, đối chiếu các bản và xem văn bản liên quan.";
      renderToc();
      if (initialProvision) {
        if (state.provisions.some((row) => row.provision_id === initialProvision)) await selectProvision(initialProvision);
        else $("#readingContent").replaceChildren(make("p", "error-state", "Vị trí trong liên kết không thuộc văn bản này. Chọn lại trong mục lục."));
      } else {
        const first = state.provisions.find((row) => row.node_type === "ARTICLE" && row.version_count > 0)
          || state.provisions.find((row) => row.version_count > 0);
        if (first) await selectProvision(first.provision_id);
      }
      const tab = ({ compare: "#tabCompare", graph: "#tabGraph" })[initialTab];
      if (tab) activateTab($(tab));
    } catch {
      if (request !== state.documentRequest) return;
      $("#documentTitle").textContent = "Không tải được văn bản";
      $("#crumbTitle").textContent = "Văn bản chưa khả dụng";
      $("#readingContent").replaceChildren(make("p", "error-state", "Không tải được chi tiết văn bản. Hãy quay lại danh mục và thử lại."));
    }
  }
  loadDocument();
})();
