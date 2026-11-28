(() => {
  const $ = (selector) => document.querySelector(selector);
  const form = $("#catalogSearch");
  if (!form) return;

  const query = $("#catalogQuery");
  const filterForm = $("#catalogFilters");
  const list = $("#catalogList");
  const status = $("#catalogStatus");
  const fallback = $("#catalogFallback");
  const legacy = $("#legacyCatalog");
  const pageNav = $("#pagination");
  const dialog = $("#readerDialog");
  const pageSize = 20;
  const state = { page: 1, total: 0, lastHash: "", scope: "documents" };
  let catalogRequest = 0;
  let documentRequest = 0;
  let provisionRequest = 0;
  let activeDocument = null;
  let activeProvision = null;

  const safeUrl = (value) => {
    if (typeof value !== "string") return null;
    try {
      const url = new URL(value);
      return ["http:", "https:"].includes(url.protocol) && !url.username && !url.password ? url.href : null;
    } catch {
      return null;
    }
  };
  const isGatewayApiUrl = (value) => {
    const href = safeUrl(value);
    if (!href) return false;
    const url = new URL(href);
    return url.hostname === "vbpl-bientap-gateway.moj.gov.vn" && url.pathname.startsWith("/api/");
  };
  const sourceUrls = (data) => [
    ...(Array.isArray(data.source_urls) ? data.source_urls : []), data.source_url,
  ].map(safeUrl).filter(Boolean);
  const localReaderUrl = (data) => {
    if (typeof data.source_reader_url !== "string") return null;
    try {
      const url = new URL(data.source_reader_url, window.location.origin);
      const path = `/documents/${encodeURIComponent(data.document_id)}/source`;
      return url.origin === window.location.origin && url.pathname === path && url.searchParams.has("artifact")
        ? `${url.pathname}${url.search}` : null;
    } catch {
      return null;
    }
  };
  const text = (value, missing = "Chưa có dữ liệu") => (
    typeof value === "string" && value.trim() ? value : missing
  );
  const count = (value) => Number.isFinite(Number(value))
    ? new Intl.NumberFormat("vi-VN").format(Number(value)) : "—";
  const make = (tag, className, value) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (value !== undefined) node.textContent = value;
    return node;
  };
  const optionLabel = (value) => typeof value === "object" && value !== null
    ? { value: value.value ?? value.name ?? "", label: value.label ?? value.name ?? value.value ?? "" }
    : { value, label: value };

  async function getJson(url) {
    const response = await fetch(url, { headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  function selectOptions(select, values, placeholder) {
    if (!select) return;
    const current = select.value;
    select.replaceChildren(new Option(placeholder, ""));
    for (const item of values || []) {
      const value = optionLabel(item);
      if (typeof value.value !== "string" && typeof value.value !== "number") continue;
      select.add(new Option(String(value.label), String(value.value)));
    }
    select.value = current;
  }

  function statusToneClass(effStatus, sourceStatus = "") {
    const code = String(effStatus || "").toUpperCase();
    if (code === "CHL") return "is-active";
    if (code === "HHL1P" || code === "TNHL") return "is-partial";
    if (code === "CCHL") return "is-upcoming";
    if (code === "HHL" || code === "KCPH") return "is-expired";
    const lower = String(sourceStatus || "").toLocaleLowerCase("vi");
    if (lower.includes("chưa có hiệu lực")) return "is-upcoming";
    if (lower.includes("một phần") || lower.includes("tạm ngưng")) return "is-partial";
    if (lower.includes("còn hiệu lực")) return "is-active";
    if (lower.includes("hết hiệu lực")) return "is-expired";
    return "";
  }

  function makeStatusPill(effStatus, sourceStatus) {
    if (!sourceStatus) return null;
    const tone = statusToneClass(effStatus, sourceStatus);
    return make("span", `catalog-status-pill${tone ? ` ${tone}` : ""}`, String(sourceStatus));
  }

  function appendHighlightedSnippet(container, rawSnippet) {
    const snippet = String(rawSnippet || "").trim();
    if (!snippet) return;
    const parts = snippet.split(/(\[\[H\]\][\s\S]*?\[\[\/H\]\])/g);
    for (const part of parts) {
      if (!part) continue;
      if (part.startsWith("[[H]]") && part.endsWith("[[/H]]")) {
        const inner = part.slice(5, -6);
        if (inner) container.append(make("mark", "search-hit", inner));
      } else {
        container.append(make("span", "", part));
      }
    }
  }

  let emittedDbReady = false;
  let autoQueryPlannerEnabled = false;
  function applyHeroAsOfVisibility() {
    const heroAsOfEl = $("#heroAsOf");
    if (!heroAsOfEl?.parentElement) return;
    heroAsOfEl.parentElement.hidden = form.dataset.mode !== "ask" || autoQueryPlannerEnabled;
  }
  function setStats(summary) {
    $("#qaStatus").hidden = summary.qa_available !== false;
    if (typeof summary.snapshot_cutoff === "string" && /^\d{4}-\d{2}-\d{2}$/.test(summary.snapshot_cutoff)) {
      const [yy, mm, dd] = summary.snapshot_cutoff.split("-");
      const formatted = `${dd}/${mm}/${yy}`;
      for (const el of document.querySelectorAll?.("[data-snapshot-date]") || []) {
        el.textContent = formatted;
      }
    }
    const autoQueryPlanner = Boolean(
      summary.auto_query_planner || summary.models?.c1_retrieval?.query_planner === "luna"
    );
    autoQueryPlannerEnabled = autoQueryPlanner;
    applyHeroAsOfVisibility();
    if ((Array.isArray(summary.model_profiles) && summary.model_profiles.length) || autoQueryPlanner) {
      document.dispatchEvent(new CustomEvent("lexi:models", {
        detail: {
          profiles: Array.isArray(summary.model_profiles) ? summary.model_profiles : [],
          defaultProfile: summary.default_model_profile || null,
          autoQueryPlanner,
        },
      }));
    }
    if (summary.db_enabled === true && !emittedDbReady) {
      emittedDbReady = true;
      document.dispatchEvent(new CustomEvent("lexi:db-ready"));
    }
  }

  async function loadStats() {
    let emittedModels = false;
    try {
      const summary = await getJson("/api/corpus-summary");
      if (summary && typeof summary === "object") {
        setStats(summary);
        emittedModels = Boolean(Array.isArray(summary.model_profiles) && summary.model_profiles.length);
      }
    } catch {}
    if (!emittedModels) {
      try {
        const health = await getJson("/api/health");
        const autoQueryPlanner = Boolean(
          health?.auto_query_planner || health?.models?.c1_retrieval?.query_planner === "luna"
        );
        autoQueryPlannerEnabled = autoQueryPlanner;
        applyHeroAsOfVisibility();
        if (health && ((Array.isArray(health.model_profiles) && health.model_profiles.length) || autoQueryPlanner)) {
          document.dispatchEvent(new CustomEvent("lexi:models", {
            detail: {
              profiles: Array.isArray(health.model_profiles) ? health.model_profiles : [],
              defaultProfile: health.default_model_profile || null,
              autoQueryPlanner,
            },
          }));
        }
      } catch {}
    }
  }

  function documentRow(item) {
    const row = make("article", "catalog-row");
    const numCol = make("div", "catalog-number");
    numCol.append(make("span", "catalog-number-text", text(item.document_number)));
    const stPill = makeStatusPill(item.eff_status, item.source_status);
    if (stPill) numCol.append(stPill);
    row.append(numCol);
    const content = make("div", "catalog-title-wrap");
    const open = make("a", "catalog-title", text(item.title));
    open.href = `/documents/${encodeURIComponent(item.document_id)}`;
    content.append(open);
    const detail = make("p", "catalog-details");
    const metaValues = [item.kind, item.issuer, item.issue_date];
    if (Array.isArray(item.majors) && item.majors.length) metaValues.push(item.majors[0]);
    for (const value of metaValues) {
      detail.append(make("span", "", text(value)));
    }
    content.append(detail);
    if (Array.isArray(item.matched_provisions) && item.matched_provisions.length) {
      const box = make("div", "describe-provisions");
      for (const mp of item.matched_provisions) {
        const card = make("div", "describe-prov-item");
        const provLink = make("a", "describe-prov-link", text(mp.heading_text || mp.label_raw));
        provLink.href = typeof mp.document_url === "string" && mp.document_url.startsWith("/documents/")
          ? mp.document_url
          : `/documents/${encodeURIComponent(item.document_id)}?provision=${encodeURIComponent(mp.provision_id)}`;
        card.append(provLink);
        if (mp.expiry_label) {
          card.append(make("span", "catalog-expiry-pill", mp.expiry_label));
        }
        if (mp.snippet) {
          const snip = make("p", "describe-prov-snippet");
          appendHighlightedSnippet(snip, mp.snippet);
          card.append(snip);
        }
        box.append(card);
      }
      if ((Number(item.matched_provision_count) || 0) > item.matched_provisions.length) {
        box.append(make(
          "p",
          "describe-prov-more",
          `+${Number(item.matched_provision_count) - item.matched_provisions.length} Điều khoản khác trong văn bản này khớp mô tả`
        ));
      }
      content.append(box);
    }
    row.append(content);
    const source = make("div", "catalog-source");
    const urls = sourceUrls(item);
    const reader = localReaderUrl(item);
    const external = urls.find((url) => !isGatewayApiUrl(url));
    const documentUrl = `/documents/${encodeURIComponent(item.document_id)}`;
    const url = reader || external || (urls.some(isGatewayApiUrl) ? documentUrl : null);
    if (url) {
      const isLocal = Boolean(reader) || (!external && url === documentUrl);
      const link = make("a", "", isLocal ? "Đọc văn bản" : "Mở nguồn ↗");
      link.href = url;
      if (!isLocal) {
        link.target = "_blank";
        link.rel = "noopener noreferrer";
      }
      source.append(link);
    } else source.textContent = "Nguồn chưa có";
    row.append(source);
    return row;
  }

  function provisionHitRow(item) {
    const row = make("article", "catalog-row is-provision-hit");
    const numCol = make("div", "catalog-number");
    numCol.append(make("span", "catalog-number-text", text(item.document_number)));
    const stPill = makeStatusPill(item.eff_status, item.source_status);
    if (stPill) numCol.append(stPill);
    row.append(numCol);

    const content = make("div", "catalog-title-wrap");
    const headRow = make("div", "provision-hit-head");
    const open = make("a", "catalog-title", text(item.heading_text || item.label_raw));
    open.href = typeof item.document_url === "string" && item.document_url.startsWith("/documents/")
      ? item.document_url
      : `/documents/${encodeURIComponent(item.document_id)}?provision=${encodeURIComponent(item.provision_id)}`;
    headRow.append(open);
    if (item.expiry_label) {
      const exp = make("span", "catalog-expiry-pill", item.expiry_label);
      if (item.expiry_note) exp.title = item.expiry_note;
      headRow.append(exp);
    }
    content.append(headRow);

    const pathBits = [item.doc_title];
    if (Array.isArray(item.path_raw) && item.path_raw.length > 1) {
      pathBits.push(item.path_raw.slice(0, -1).join(" · "));
    }
    if (item.effective_from) pathBits.push(`Hiệu lực từ ${item.effective_from}`);
    const pathEl = make("p", "provision-hit-path", pathBits.filter(Boolean).join(" — "));
    content.append(pathEl);

    if (item.snippet) {
      const snipEl = make("p", "provision-hit-snippet");
      appendHighlightedSnippet(snipEl, item.snippet);
      content.append(snipEl);
    }
    row.append(content);

    const source = make("div", "catalog-source");
    const link = make("a", "", "Xem Điều →");
    link.href = open.href;
    source.append(link);
    row.append(source);
    return row;
  }

  function syncFacets(facets) {
    if (!facets || typeof facets !== "object") return;
    selectOptions($("#filterKind"), facets.kinds, "Tất cả loại");
    selectOptions($("#filterIssuer"), facets.issuers, "Tất cả cơ quan");
    selectOptions($("#filterYear"), facets.years, "Tất cả năm");
    if (Array.isArray(facets.statuses)) {
      const statusItems = facets.statuses.map((s) => (
        typeof s === "object" && s !== null
          ? { value: s.value, label: s.count ? `${s.label} (${count(s.count)})` : s.label }
          : s
      ));
      selectOptions($("#filterStatus"), statusItems, "Tất cả tình trạng");
    }
    if (Array.isArray(facets.majors)) selectOptions($("#filterMajor"), facets.majors, "Tất cả ngành");
    if (Array.isArray(facets.fields)) selectOptions($("#filterField"), facets.fields, "Tất cả lĩnh vực");
  }

  function updateCatalogHeader() {
    const head = $("#catalogHead");
    if (!head) return;
    const isProv = state.scope === "provisions";
    const isDesc = state.scope === "describe";
    head.replaceChildren(
      make("span", "", "Số hiệu"),
      make("span", "", isProv ? "Điều khoản và đoạn trích khớp" : (isDesc ? "Văn bản phù hợp nhất theo mô tả" : "Tên văn bản")),
      make("span", "", isProv ? "Chi tiết" : "Nguồn"),
    );
  }

  function renderRows(result) {
    if (!Array.isArray(result.documents)) throw new Error("Danh mục trả về sai định dạng.");
    updateCatalogHeader();
    list.replaceChildren();
    const isDesc = state.scope === "describe";
    const hasQuery = Boolean(query.value.trim());
    if (isDesc && !hasQuery) {
      list.append(make(
        "p",
        "catalog-empty",
        "Mô tả tình huống hoặc nội dung bạn cần tra cứu (ví dụ: quy định bảo vệ lao động nữ mang thai khi bị sa thải, nghỉ việc không báo trước…) để hệ thống chọn ra các văn bản phù hợp nhất."
      ));
    } else if (!result.documents.length) {
      list.append(make("p", "catalog-empty", "Không tìm thấy văn bản phù hợp."));
    } else {
      for (const item of result.documents) list.append(documentRow(item));
    }
    state.total = Number(result.total) || 0;
    const page = Number(result.page) || state.page;
    const size = Number(result.page_size) || pageSize;
    state.page = page;
    $("#resultCount").textContent = `${count(state.total)} văn bản`;
    pageNav.hidden = state.total <= size;
    $("#pageLabel").textContent = `Trang ${page} / ${Math.max(1, Math.ceil(state.total / size))}`;
    $("#previousPage").disabled = page <= 1;
    $("#nextPage").disabled = page * size >= state.total;
    status.textContent = "";
    syncFacets(result.facets);
  }

  function renderProvisionRows(result) {
    if (!Array.isArray(result.items)) throw new Error("Kết quả tìm Điều luật sai định dạng.");
    updateCatalogHeader();
    list.replaceChildren();
    const hasQuery = Boolean(query.value.trim());
    if (!hasQuery) {
      list.append(make(
        "p",
        "catalog-empty",
        "Nhập từ khóa vào ô tìm kiếm (ví dụ: nghỉ phép năm, trợ cấp thôi việc, thử việc…) để tìm trực tiếp trong nội dung Điều luật."
      ));
    } else if (!result.items.length) {
      list.append(make("p", "catalog-empty", "Không tìm thấy Điều luật phù hợp với từ khóa và bộ lọc hiện tại."));
    } else {
      for (const item of result.items) list.append(provisionHitRow(item));
    }
    state.total = Number(result.total) || 0;
    const page = Number(result.page) || state.page;
    const size = Number(result.page_size) || pageSize;
    state.page = page;
    $("#resultCount").textContent = hasQuery ? `${count(state.total)} Điều luật` : "Tìm nội dung Điều luật";
    pageNav.hidden = state.total <= size;
    $("#pageLabel").textContent = `Trang ${page} / ${Math.max(1, Math.ceil(state.total / size))}`;
    $("#previousPage").disabled = page <= 1;
    $("#nextPage").disabled = page * size >= state.total;
    status.textContent = "";
    syncFacets(result.facets);
  }

  function parameters() {
    const values = new URLSearchParams({ page: String(state.page), page_size: String(pageSize) });
    if (query.value.trim()) values.set("q", query.value.trim());
    for (const key of ["kind", "issuer", "year", "status", "major", "field", "as_of"]) {
      const value = filterForm.elements.namedItem(key)?.value;
      if (value) values.set(key, value);
    }
    return values;
  }

  async function loadCatalog() {
    const request = ++catalogRequest;
    const isProv = state.scope === "provisions";
    const isDesc = state.scope === "describe";
    status.textContent = isProv
      ? "Đang tìm trong nội dung Điều luật…"
      : (isDesc ? "Đang tìm văn bản phù hợp nhất theo mô tả…" : "Đang tải danh mục…");
    list.replaceChildren();
    fallback.hidden = true;
    try {
      const endpoint = isProv
        ? "/api/provisions/search?"
        : (isDesc ? "/api/documents/describe?" : "/api/catalog?");
      const result = await getJson(`${endpoint}${parameters()}`);
      if (request !== catalogRequest) return false;
      if (isProv) renderProvisionRows(result);
      else renderRows(result);
      legacy.hidden = true;
      return true;
    } catch {
      if (request !== catalogRequest) return false;
      status.textContent = "Danh mục mở rộng chưa khả dụng.";
      fallback.hidden = false;
      legacy.hidden = false;
      pageNav.hidden = true;
      return false;
    }
  }

  function updateHash(documentId, provisionId = "") {
    const params = new URLSearchParams({ document: documentId });
    if (provisionId) params.set("provision", provisionId);
    state.lastHash = `#${params}`;
    history.replaceState(null, "", state.lastHash);
  }

  function closeReader() {
    documentRequest += 1;
    provisionRequest += 1;
    if (dialog.open) dialog.close();
    activeDocument = null;
    if (location.hash.startsWith("#document=")) history.replaceState(null, "", `${location.pathname}${location.search}`);
  }

  function metadata(documentData) {
    const host = $("#readerMeta");
    host.replaceChildren();
    const entries = [
      ["Loại", documentData.kind], ["Cơ quan", documentData.issuer],
      ["Ngày ban hành", documentData.issue_date], ["Ngày hiệu lực nguồn công bố", documentData.effective_from],
      ["Ngày kết thúc nguồn công bố", documentData.effective_to],
      ["Tình trạng văn bản", text(documentData.source_status)],
      ["Xác minh định danh", statusLabel(documentData.identity_status)],
    ];
    for (const [label, value] of entries) {
      const item = make("span", "", `${label}: ${text(value)}`);
      host.append(item);
    }
    if (Array.isArray(documentData.aliases) && documentData.aliases.length) {
      const aliases = make("details", "document-aliases");
      aliases.append(make("summary", "", `Biến thể định danh nguồn (${documentData.aliases.length})`));
      const list = make("ul", "");
      for (const alias of documentData.aliases) {
        const item = make("li", "");
        item.textContent = [
          alias.document_number, alias.title,
          alias.identity_status && `Định danh: ${statusLabel(alias.identity_status)}`,
          alias.content_identity_status && `Nội dung: ${statusLabel(alias.content_identity_status)}`,
        ].filter((value) => typeof value === "string" && value.trim()).join(" · ");
        list.append(item);
      }
      aliases.append(list);
      host.append(aliases);
    }
    const reader = localReaderUrl(documentData);
    const source = reader || sourceUrls(documentData).find((url) => !isGatewayApiUrl(url));
    if (source) {
      const link = make("a", "", reader ? "Đọc văn bản ↗" : "Nguồn văn bản ↗");
      link.href = source;
      if (!reader) {
        link.target = "_blank";
        link.rel = "noopener noreferrer";
      }
      host.append(link);
    }
  }

  function renderToc(provisions) {
    const host = $("#readerToc");
    host.replaceChildren();
    if (!Array.isArray(provisions) || !provisions.length) {
      host.append(make("p", "reader-placeholder", "Mục lục cấu trúc chưa có dữ liệu."));
      return;
    }
    const byParent = new Map();
    for (const provision of provisions) {
      const parent = provision.parent_id || "";
      if (!byParent.has(parent)) byParent.set(parent, []);
      byParent.get(parent).push(provision);
    }
    for (const rows of byParent.values()) rows.sort((a, b) => (a.display_order ?? 0) - (b.display_order ?? 0));
    const seen = new Set();
    const tocText = (row) => {
      const full = row.heading_text || [row.node_type, row.label_raw].filter(Boolean).join(" ") || row.path_raw || "Vị trí chưa có nhãn";
      if (!["CLAUSE", "POINT"].includes(row.node_type)) return { visible: full, full };
      const prefix = row.node_type === "CLAUSE" ? "Khoản" : "Điểm";
      const raw = text(row.label_raw, "").replace(/^(khoản|điểm)\s*/iu, "").trim();
      const locatorPattern = /^(?:khoản|điểm)\s+([^\s.:–—-]+)[.:–—-]?\s*/iu;
      const match = full.match(locatorPattern);
      const number = raw || match?.[1] || "";
      const remainder = full.replace(locatorPattern, "").trim();
      return { visible: `${prefix}${number ? ` ${number}` : ""}${remainder ? ` · ${remainder}` : ""}`, full };
    };
    const listFor = (rows, depth) => {
      const listNode = make("ul", "toc-list");
      for (const row of rows) {
        if (seen.has(row.provision_id)) continue;
        seen.add(row.provision_id);
        const item = make("li", "");
        const label = tocText(row);
        const button = make("button", "toc-item", label.visible);
        button.type = "button";
        button.title = label.full;
        button.setAttribute("aria-label", label.full);
        button.dataset.level = text(row.node_type, "UNKNOWN");
        button.dataset.depth = String(Math.min(depth, 4));
        button.dataset.provisionId = row.provision_id;
        button.addEventListener("click", () => loadProvision(row.provision_id, 1, true));
        item.append(button);
        const children = byParent.get(row.provision_id) || [];
        if (children.length) item.append(listFor(children, depth + 1));
        listNode.append(item);
      }
      return listNode;
    };
    const roots = provisions.filter((row) => !row.parent_id || !provisions.some((candidate) => candidate.provision_id === row.parent_id));
    host.append(listFor(roots, 0));
    const orphans = provisions.filter((row) => !seen.has(row.provision_id));
    if (orphans.length) host.append(listFor(orphans, 0));
  }

  function displayInterval(interval) {
    const start = text(interval.valid_from, "Chưa xác định");
    const end = text(interval.valid_to, interval.end_bound_state === "OPEN_ENDED_VERIFIED"
      ? "Biên mở đã xác minh" : "Chưa xác định");
    return `${start} → ${end}`;
  }

  function statusLabel(value) {
    return ({
      VERIFIED: "Đã xác minh", CANDIDATE: "Đang chờ xác minh", UNKNOWN: "Chưa xác định",
      CONFLICT: "Có xung đột", NOT_CERTIFIED: "Chưa được chứng nhận", PARTIAL: "Chưa đầy đủ",
      REJECTED: "Không được chấp nhận",
      SOURCE_CONTENT_VERIFIED: "Nội dung khớp nguồn",
      CANDIDATE_TRANSITION_UNRESOLVED: "Chưa xác minh chuyển đổi",
      VERIFIED_LEGISLATIVE_TRANSITION: "Chuyển đổi đã xác minh",
      OPEN_ENDED_VERIFIED: "Biên mở đã xác minh",
      PARTIAL_START_VERIFIED_END_UNKNOWN: "Chưa xác định biên kết thúc",
      VERIFIED_BOUNDED: "Khoảng thời gian đã xác minh",
      VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY: "Khoảng thời gian đã xác minh",
      SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED: "Đã khớp đoạn nguồn, chưa xác minh thời gian",
    })[value] || (value ? "Chưa xác định" : "Chưa có dữ liệu");
  }

  function showChatQuestion(question) {
    document.dispatchEvent(new CustomEvent("lexi:ask", { detail: { question } }));
  }

  function renderProvision(result, page) {
    const provision = result.provision || {};
    const host = $("#provisionReader");
    host.replaceChildren();
    const heading = provision.heading_text || [provision.node_type, provision.label_raw].filter(Boolean).join(" ") || provision.path_raw || "Vị trí văn bản";
    host.append(make("p", "section-eyebrow", "NỘI DUNG VÀ CĂN CỨ"), make("h3", "provision-heading", heading));
    const tools = make("div", "provision-tools");
    const ask = make("button", "", "Hỏi Lexi về vị trí này");
    ask.type = "button";
    ask.addEventListener("click", () => {
      const documentData = result.document || activeDocument || {};
      closeReader();
      showChatQuestion(`Văn bản ${text(documentData.document_number)} — ${text(documentData.title)}; ${heading}. Hãy giải thích quy định tại vị trí này và nêu căn cứ.`);
    });
    tools.append(ask);
    const versionsTotal = Number(result.total) || 0;
    const relationsTotal = Number(result.relations_total) || 0;
    const lastPage = Math.max(1, Math.ceil(Math.max(versionsTotal, relationsTotal) / pageSize));
    if (lastPage > 1) {
      const prev = make("button", "", "Trang trước");
      prev.type = "button";
      prev.disabled = page <= 1;
      prev.addEventListener("click", () => loadProvision(activeProvision, page - 1, false));
      const next = make("button", "", "Trang sau");
      next.type = "button";
      next.disabled = page >= lastPage;
      next.addEventListener("click", () => loadProvision(activeProvision, page + 1, false));
      tools.append(prev, make("span", "", `Trang dữ liệu ${page} / ${lastPage}`), next);
    }
    host.append(tools);
    const versions = Array.isArray(result.versions) ? result.versions : [];
    if (!versions.length) host.append(make("p", "reader-placeholder", "Chưa có nội dung phiên bản để hiển thị."));
    for (const version of versions) {
      const section = make("section", "version-entry");
      const versionState = make("p", "version-state", `Nội dung: ${statusLabel(version.content_verification_status)} · Phiên bản: ${statusLabel(version.verification_status)} · Phạm vi: ${statusLabel(version.domain_verification_status)}`);
      section.append(versionState);
      if (Array.isArray(version.intervals) && version.intervals.length) {
        for (const interval of version.intervals) {
          const summary = make("p", "interval-summary", `Thời gian: ${displayInterval(interval)} · Trạng thái: ${statusLabel(interval.verification_status)}`);
          section.append(summary);
        }
      }
      section.append(make("p", "provision-text", text(version.text, "Nội dung phiên bản chưa có dữ liệu.")));
      const sourceUrl = safeUrl(version.source_url);
      if (sourceUrl && !isGatewayApiUrl(sourceUrl)) {
        const link = make("a", "version-source", "Mở nguồn của phiên bản ↗");
        link.href = sourceUrl;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        section.append(link);
      }
      host.append(section);
    }
    const relations = make("section", "relations");
    relations.append(make("h3", "", `Quan hệ (${count(result.relations_total)})`));
    if (Array.isArray(result.relations) && result.relations.length) {
      for (const relation of result.relations) {
        const row = make("article", "relation-row");
        row.append(make("strong", "", text(relation.relation_type, "Loại quan hệ chưa xác định")));
        row.append(make("span", "relation-status", statusLabel(relation.verification_status)));
        const source = text(relation.source_label || relation.source_document_id || relation.source_entity_id);
        const target = text(relation.target_label || relation.target_document_id || relation.target_entity_id);
        const endpoints = make("p", "relation-direction");
        const sourceOpen = relation.source_document_id ? make("button", "relation-open", source) : make("span", "", source);
        if (relation.source_document_id) {
          sourceOpen.type = "button";
          sourceOpen.addEventListener("click", () => openLegacyDocument(relation.source_document_id));
        }
        const targetOpen = relation.target_document_id ? make("button", "relation-open", target) : make("span", "", target);
        if (relation.target_document_id) {
          targetOpen.type = "button";
          targetOpen.addEventListener("click", () => openLegacyDocument(relation.target_document_id, relation.target_provision_id || ""));
        }
        endpoints.append(sourceOpen, make("span", "", " → "), targetOpen);
        row.append(endpoints);
        row.append(make("p", "", `Thời gian: ${text(relation.valid_from, "Chưa xác định")} → ${text(relation.valid_to, "Chưa xác định")}`));
        relations.append(row);
      }
    } else relations.append(make("p", "reader-placeholder", "Chưa có quan hệ được cung cấp cho vị trí này."));
    host.append(relations);
    for (const button of $("#readerToc").querySelectorAll(".toc-item"))
      button.setAttribute("aria-current", String(button.dataset.provisionId === provision.provision_id));
  }

  async function loadProvision(provisionId, page = 1, update = true) {
    if (!provisionId) return;
    const request = ++provisionRequest;
    activeProvision = provisionId;
    if (update && activeDocument) updateHash(activeDocument.document_id, provisionId);
    $("#provisionReader").replaceChildren(make("p", "reader-placeholder", "Đang tải phiên bản và quan hệ…"));
    for (const button of $("#readerToc").querySelectorAll(".toc-item")) button.removeAttribute("aria-current");
    try {
      const result = await getJson(`/api/provisions/${encodeURIComponent(provisionId)}?page=${page}&page_size=${pageSize}`);
      if (request !== provisionRequest || !dialog.open || activeProvision !== provisionId) return;
      if (result.document?.document_id !== activeDocument?.document_id || result.provision?.provision_id !== provisionId) {
        throw new Error("Vị trí không khớp văn bản đang mở.");
      }
      if (!Array.isArray(result.versions) || !Array.isArray(result.relations)) throw new Error("Dữ liệu phiên bản không hợp lệ.");
      renderProvision(result, page);
    } catch (error) {
      if (request !== provisionRequest || !dialog.open || activeProvision !== provisionId) return;
      const message = error.message === "Vị trí không khớp văn bản đang mở."
        ? "Vị trí này không thuộc văn bản đang mở. Hãy mở văn bản chứa vị trí từ danh mục."
        : "Không tải được nội dung vị trí này. Vui lòng chọn lại để thử.";
      $("#provisionReader").replaceChildren(make("p", "reader-error", message));
    }
  }

  async function openLegacyDocument(documentId, provisionId = "") {
    if (!documentId) return;
    const request = ++documentRequest;
    provisionRequest += 1;
    activeDocument = { document_id: documentId };
    activeProvision = provisionId || null;
    updateHash(documentId, provisionId);
    $("#readerNumber").textContent = "";
    $("#readerTitle").textContent = "Đang tải văn bản…";
    $("#readerMeta").replaceChildren();
    $("#readerCoverage").textContent = "";
    $("#readerToc").replaceChildren();
    $("#provisionReader").replaceChildren(make("p", "reader-placeholder", "Đang tải cấu trúc văn bản…"));
    if (!dialog.open) dialog.showModal();
    try {
      const result = await getJson(`/api/documents/${encodeURIComponent(documentId)}`);
      if (request !== documentRequest || !dialog.open || activeDocument?.document_id !== documentId) return;
      if (!result.document || !Array.isArray(result.provisions)) throw new Error("Dữ liệu văn bản không hợp lệ.");
      activeDocument = { ...result.document, document_id: documentId };
      $("#readerNumber").textContent = text(result.document.document_number);
      $("#readerTitle").textContent = text(result.document.title);
      metadata(result.document);
      $("#readerCoverage").textContent = text(result.coverage_note, "");
      renderToc(result.provisions);
      if (provisionId) await loadProvision(provisionId, 1, false);
      else $("#provisionReader").replaceChildren(make("p", "reader-placeholder", "Chọn một điều khoản trong mục lục để xem phiên bản và quan hệ."));
    } catch {
      if (request !== documentRequest || !dialog.open || activeDocument?.document_id !== documentId) return;
      $("#readerToc").replaceChildren();
      $("#provisionReader").replaceChildren(make("p", "reader-error", "Không tải được chi tiết văn bản. Hãy đóng cửa sổ rồi thử lại."));
      $("#readerTitle").textContent = "Không tải được văn bản";
    }
  }

  // Ô tìm kiếm ở hero có ba chế độ: tra văn bản, tìm nội dung Điều luật, hoặc tìm văn bản phù hợp theo mô tả.
  const heroAsOf = $("#heroAsOf");
  const submitLabel = $("#catalogSearch .search-submit-label");
  const scopeSwitch = $("#catalogScopeSwitch");
  const syncScopeButtons = () => {
    if (!scopeSwitch) return;
    for (const btn of scopeSwitch.querySelectorAll("[data-catalog-scope]")) {
      const active = btn.dataset.catalogScope === state.scope;
      btn.setAttribute("aria-pressed", String(active));
      btn.classList?.toggle("is-active", active);
    }
  };
  const setCatalogScope = (scope, { reload = true } = {}) => {
    const next = scope === "provisions" || scope === "describe" ? scope : "documents";
    state.scope = next;
    syncScopeButtons();
    const mappedMode = next === "documents" ? "search" : next;
    setSearchMode(mappedMode, { syncScope: false });
    if (reload) {
      state.page = 1;
      loadCatalog();
    }
  };
  const setSearchMode = (mode, { syncScope = true } = {}) => {
    form.dataset.mode = mode;
    for (const button of form.querySelectorAll("[data-search-mode]")) {
      button.setAttribute("aria-pressed", String(button.dataset.searchMode === mode));
    }
    if (heroAsOf) heroAsOf.parentElement.hidden = mode !== "ask" || autoQueryPlannerEnabled;
    if (submitLabel) {
      submitLabel.textContent = mode === "ask"
        ? "Hỏi Lexi"
        : (mode === "provisions" ? "Tìm Điều" : (mode === "describe" ? "Tìm văn bản" : "Tìm kiếm"));
    }
    query.placeholder = mode === "ask"
      ? "Nhập câu hỏi, ví dụ: nghỉ việc cần báo trước bao lâu?"
      : (mode === "provisions"
        ? "Tìm cụm từ trong nội dung Điều luật, ví dụ: trợ cấp thôi việc, thử việc…"
        : (mode === "describe"
          ? "Mô tả tình huống hoặc nội dung cần tìm, ví dụ: quy định bảo vệ lao động nữ mang thai khi bị sa thải…"
          : "Số hiệu, tên văn bản hoặc nội dung điều khoản"));
    if (syncScope && (mode === "search" || mode === "provisions" || mode === "describe")) {
      state.scope = mode === "search" ? "documents" : mode;
      syncScopeButtons();
    }
  };
  const askLexi = (question) => {
    document.dispatchEvent(new CustomEvent("lexi:ask", { detail: { question } }));
    const legalAsOf = $("#legalAsOf");
    if (legalAsOf && heroAsOf?.value) {
      legalAsOf.value = heroAsOf.value;
      legalAsOf.dispatchEvent(new Event("change", { bubbles: true }));
    }
  };
  const searchCatalog = (value) => {
    setSearchMode("search");
    query.value = value;
    state.page = 1;
    loadCatalog();
    $("#documents")?.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  for (const button of form.querySelectorAll("[data-search-mode]")) {
    button.addEventListener("click", () => { setSearchMode(button.dataset.searchMode); query.focus(); });
  }
  if (scopeSwitch) {
    for (const button of scopeSwitch.querySelectorAll("[data-catalog-scope]")) {
      button.addEventListener("click", () => {
        setCatalogScope(button.dataset.catalogScope);
        if ((button.dataset.catalogScope === "provisions" || button.dataset.catalogScope === "describe") && !query.value.trim()) {
          query.focus();
        }
      });
    }
  }
  document.addEventListener("click", (event) => {
    const trigger = event.target.closest?.("[data-catalog-query], [data-ask-question]");
    if (!trigger) return;
    if (trigger.dataset.askQuestion) askLexi(trigger.dataset.askQuestion);
    else searchCatalog(trigger.dataset.catalogQuery);
  });

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (form.dataset.mode === "ask") {
      const question = query.value.trim();
      if (question) askLexi(question);
      else query.focus();
      return;
    }
    if (form.dataset.mode === "provisions" || form.dataset.mode === "describe") {
      state.scope = form.dataset.mode;
      syncScopeButtons();
    }
    state.page = 1;
    loadCatalog();
    if (form.dataset.mode === "provisions" || form.dataset.mode === "describe") {
      $("#documents")?.scrollIntoView?.({ behavior: "smooth", block: "start" });
    }
  });
  filterForm.addEventListener("change", () => { state.page = 1; loadCatalog(); });
  filterForm.addEventListener("reset", () => setTimeout(() => { state.page = 1; loadCatalog(); }, 0));
  $("#previousPage").addEventListener("click", () => { if (state.page > 1) { state.page -= 1; loadCatalog(); } });
  $("#nextPage").addEventListener("click", () => { state.page += 1; loadCatalog(); });
  $("#retryCatalog").addEventListener("click", loadCatalog);
  $("#closeReader").addEventListener("click", closeReader);
  dialog.addEventListener("close", () => {
    documentRequest += 1;
    provisionRequest += 1;
    activeDocument = null;
    activeProvision = null;
    if (location.hash.startsWith("#document=")) history.replaceState(null, "", `${location.pathname}${location.search}`);
  });
  document.addEventListener("keydown", (event) => { if (event.key === "Escape" && dialog.open) closeReader(); });
  document.addEventListener("lexi:ask", (event) => {
    if (typeof event.detail?.question !== "string") return;
    const input = $("#chatInput");
    input.value = event.detail.question;
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  window.addEventListener("hashchange", () => {
    const params = new URLSearchParams(location.hash.slice(1));
    const documentId = params.get("document");
    if (documentId && location.hash !== state.lastHash) openLegacyDocument(documentId, params.get("provision") || "");
  });

  const lifecycleVideoFrame = $("#lifecycleVideoFrame");
  const lifecycleVideo = $("#lifecycleVideo");
  if (lifecycleVideoFrame && lifecycleVideo) {
    const setVideoState = (next) => { lifecycleVideoFrame.dataset.videoState = next; };
    lifecycleVideo.addEventListener("loadedmetadata", () => setVideoState("ready"));
    lifecycleVideo.addEventListener("loadeddata", () => setVideoState("ready"));
    lifecycleVideo.addEventListener("canplay", () => setVideoState("ready"));
    lifecycleVideo.addEventListener("error", () => setVideoState("empty"));
    if (lifecycleVideo.readyState >= 1) setVideoState("ready");
    if (typeof IntersectionObserver === "function") {
      const vidObserver = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            if (entry.isIntersecting) lifecycleVideo.play?.().catch?.(() => {});
            else lifecycleVideo.pause?.();
          }
        },
        { threshold: 0.3 }
      );
      vidObserver.observe(lifecycleVideoFrame);
    }
  }

  loadStats();
  loadCatalog().then(() => {
    const params = new URLSearchParams(location.hash.slice(1));
    if (params.has("document")) openLegacyDocument(params.get("document"), params.get("provision") || "");
  });
})();
