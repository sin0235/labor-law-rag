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

  const linkTypeLabels = {
    EQUIVALENT: "Điều tương đương",
    AMEND: "Sửa đổi, bổ sung",
    AMENDS: "Sửa đổi, bổ sung",
    REPLACE: "Thay thế",
    REPLACES: "Thay thế",
    REPEAL: "Bãi bỏ",
    REPEALS: "Bãi bỏ",
    INSERT: "Bổ sung điều khoản",
  };

  const state = {
    document: null,
    provisions: [],
    relations: [],
    relationCounts: {},
    relationsTotal: 0,
    comparableCount: 0,
    expiredProvisionCount: 0,
    activeEquivalents: [],
    activeReplacementDocs: [],
    provisionId: "",
    fullHtml: "",
    tocQuery: "",
    tocFilterMode: "ALL",
    compareQuery: "",
    compareOnlyLinked: true,
    graphTypeFilter: "ALL",
    graphSearch: "",
    graphDirection: "ALL",
    graphData: null,
    tab: "tabContent",
    versions: [],
    versionTotal: 0,
    provisionRequest: 0,
    documentRequest: 0,
    graphRequest: 0,
    compareRequest: 0,
    graphPage: 1,
    graphTotal: 0,
  };

  const documentId = decodeURIComponent(location.pathname.split("/").filter(Boolean).at(-1) || "");
  const initialParams = new URLSearchParams(location.search);
  const initialProvision = initialParams.get("provision") || "";
  const initialVersion = initialParams.get("version") || "";
  const initialQuote = (initialParams.get("quote") || "").trim();
  const initialCite = (initialParams.get("cite") || "").trim();
  const initialTab = initialParams.get("tab") || "";
  state.highlight = {
    active: Boolean(initialProvision && (initialVersion || initialQuote)),
    provisionId: initialProvision,
    versionId: initialVersion,
    quote: initialQuote,
    cite: initialCite,
  };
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

  function appendSource(host, value, label = "Mở văn bản nguồn") {
    if (typeof value === "string" && /^\/documents\/[^/?]+\/source(?:\?|$)/.test(value)) {
      const link = make("a", "doc-source-link", label);
      link.href = value;
      host.append(link);
      return;
    }
    const url = safeUrl(value);
    if (!url) return;
    if (new URL(url).hostname === "vbpl-bientap-gateway.moj.gov.vn") return;
    const link = make("a", "doc-source-link", `${label} ↗`);
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    host.append(link);
  }

  function status(value) { return labels[value] || "Chưa có thông tin xác minh"; }
  function intervalLabel(interval) {
    const start = text(interval.valid_from, "Chưa xác định");
    const end = text(interval.valid_to, interval.end_bound_state === "OPEN_ENDED_VERIFIED" ? "Biên mở đã xác minh" : "Chưa xác định");
    const layer = ({ RECONSTRUCTION: "Văn bản nguồn", DOMAIN_BOUNDARY: "Pháp luật lao động", OFFICIAL_V2: "Văn bản chính thức" })[interval.layer] || "Văn bản nguồn";
    return `${layer}: ${start} → ${end} · ${status(interval.verification_status)}`;
  }

  function relationTypeLabel(code) {
    return ({
      CONTAINS: "Thuộc cấu trúc",
      HAS_VERSION: "Có phiên bản",
      REFERENCES: "Dẫn chiếu",
      LEGAL_BASIS: "Căn cứ pháp lý",
      DETAILS_OR_GUIDES: "Quy định chi tiết / hướng dẫn",
      GUIDES_APPLICATION: "Hướng dẫn áp dụng",
      GUIDES: "Quy định chi tiết / hướng dẫn",
      GUIDE: "Quy định chi tiết / hướng dẫn",
      AMENDS: "Sửa đổi, bổ sung",
      AMEND: "Sửa đổi, bổ sung",
      REPEALS: "Bãi bỏ",
      REPEAL: "Bãi bỏ",
      REPLACES: "Thay thế",
      REPLACE: "Thay thế",
      CONSOLIDATES: "Hợp nhất văn bản",
      CORRECTS: "Đính chính",
      SUSPENDS: "Tạm ngưng hiệu lực",
      EXPLAINS: "Giải thích / liên quan",
      RELATED: "Liên quan theo nguồn",
    })[code] || "Liên quan theo nguồn";
  }

  function relationType(edge) { return relationTypeLabel(edge?.type); }

  function metadata(data) {
    const host = $("#documentMeta");
    host.replaceChildren();
    const statusPill = $("#headingStatusPill");
    if (statusPill) {
      if (data.source_status) {
        statusPill.hidden = false;
        statusPill.textContent = String(data.source_status);
        const lower = String(data.source_status).toLocaleLowerCase("vi");
        statusPill.className = "heading-status-pill"
          + (lower.includes("còn hiệu lực") ? " is-active"
            : (lower.includes("một phần") || lower.includes("tạm ngưng")) ? " is-partial"
            : lower.includes("hết hiệu lực") ? " is-expired" : "");
      } else {
        statusPill.hidden = true;
      }
    }
    const majorsText = Array.isArray(data.majors) && data.majors.length ? data.majors.join(", ") : "";
    const fieldsList = Array.isArray(data.fields)
      ? data.fields.filter((f) => typeof f === "string" && f.trim() && f.trim().toLocaleLowerCase("vi") !== "chưa phân loại")
      : [];
    const fieldsText = fieldsList.length ? fieldsList.join(", ") : "";
    for (const [label, value] of [
      ["Loại văn bản", data.kind], ["Cơ quan ban hành", data.issuer], ["Ngày ban hành", data.issue_date],
      ["Ngày hiệu lực", data.effective_from], ["Hết hiệu lực", data.effective_to],
      ["Ngành", majorsText], ["Lĩnh vực", fieldsText],
      ["Tình trạng", data.source_status],
    ]) {
      if (value == null || value === "") continue;
      const row = make("div");
      const dd = make("dd", "", String(value));
      if (label === "Tình trạng") {
        const lower = String(value).toLocaleLowerCase("vi");
        if (lower.includes("còn hiệu lực")) dd.className = "status-active";
        else if (lower.includes("một phần") || lower.includes("tạm ngưng")) dd.className = "status-partial";
        else if (lower.includes("hết hiệu lực")) dd.className = "status-expired";
      }
      row.append(make("dt", "", label), dd);
      host.append(row);
    }
    if (data.identity_status === "CONFLICT") host.append(make("p", "document-note", "Thông tin nhận diện văn bản giữa các nguồn chưa thống nhất."));
    const actionsHost = $("#headingActions");
    const sources = data.source_reader_url ? [data.source_reader_url] : Array.isArray(data.source_urls) ? data.source_urls : [data.source_url];
    if (actionsHost) {
      actionsHost.replaceChildren();
      sources.forEach((url, index) => appendSource(actionsHost, url, `Mở trên VBPL${sources.length > 1 ? ` ${index + 1}` : ""}`));
      const askDoc = make("a", "ask-doc-btn", "Hỏi Lexi về văn bản này");
      const docQ = `Hãy tóm tắt những quy định đáng chú ý trong ${text(data.document_number, data.title)}.`;
      askDoc.href = `/?${new URLSearchParams({ ask: docQ.slice(0, 1000), new: "1" })}#chat`;
      askDoc.addEventListener("click", (event) => {
        if (typeof openDocChat === "function") {
          event.preventDefault();
          openDocChat({ newChat: true, attachDocument: true });
        }
      });
      actionsHost.append(askDoc);
    } else {
      sources.forEach((url, index) => appendSource(host, url, `Mở văn bản nguồn${sources.length > 1 ? ` ${index + 1}` : ""}`));
    }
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

  function renderSidebar() {
    const metricsHost = $("#sidebarMetrics");
    const relCard = $("#sidebarRelationsCard");
    const relHost = $("#sidebarRelations");
    const promptsCard = $("#sidebarPromptsCard");
    const promptsHost = $("#sidebarPrompts");
    const compareBadge = $("#tabCompareBadge");
    const graphBadge = $("#tabGraphBadge");
    const tocCount = $("#tocCount");

    if (tocCount) tocCount.textContent = state.provisions.length ? `${state.provisions.length} Điều` : "";
    if (compareBadge) {
      if (state.comparableCount > 0) {
        compareBadge.textContent = String(state.comparableCount);
        compareBadge.hidden = false;
      } else {
        compareBadge.hidden = true;
      }
    }
    if (graphBadge) {
      if (state.relationsTotal > 0) {
        graphBadge.textContent = String(state.relationsTotal);
        graphBadge.hidden = false;
      } else {
        graphBadge.hidden = true;
      }
    }

    if (metricsHost) {
      metricsHost.replaceChildren();
      const artTile = make("div", "metric-tile");
      artTile.append(make("strong", "", String(state.provisions.length)), make("span", "", "Điều khoản"));
      const cmpTile = make("button", "metric-tile");
      cmpTile.type = "button";
      cmpTile.append(make("strong", "", String(state.comparableCount)), make("span", "", "Đối chiếu"));
      cmpTile.addEventListener("click", () => activateTab($("#tabCompare")));
      const relTile = make("button", "metric-tile");
      relTile.type = "button";
      relTile.append(make("strong", "", String(state.relationsTotal)), make("span", "", "Liên hệ"));
      relTile.addEventListener("click", () => activateTab($("#tabGraph")));
      metricsHost.append(artTile, cmpTile, relTile);
      if (state.expiredProvisionCount > 0) {
        const expTile = make("button", "metric-tile is-warning");
        expTile.type = "button";
        expTile.title = "Lọc các Điều có cảnh báo hiệu lực trong mục lục";
        expTile.append(make("strong", "", String(state.expiredProvisionCount)), make("span", "", "Cảnh báo"));
        expTile.addEventListener("click", () => {
          state.tocFilterMode = state.tocFilterMode === "EXPIRY" ? "ALL" : "EXPIRY";
          renderToc();
          $("#provisionToc")?.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
        });
        metricsHost.append(expTile);
      }
    }

    const eqCard = $("#sidebarEquivalentsCard");
    const eqHost = $("#sidebarEquivalents");
    if (eqCard && eqHost) {
      eqHost.replaceChildren();
      const repDocs = Array.isArray(state.activeReplacementDocs) ? state.activeReplacementDocs : [];
      const eqItems = Array.isArray(state.activeEquivalents) ? state.activeEquivalents : [];
      if (repDocs.length || eqItems.length) {
        eqCard.hidden = false;
        if (repDocs.length) {
          const docList = make("ul", "sidebar-equiv-list");
          for (const docItem of repDocs.slice(0, 4)) {
            const li = make("li", "sidebar-equiv-item");
            const link = make("a", "sidebar-rel-link", text(docItem.document_number, docItem.title));
            link.href = docItem.document_url || `/documents/${encodeURIComponent(docItem.document_id)}`;
            const badge = make("span", "sidebar-equiv-count", `${docItem.matched_articles} Điều`);
            const headLine = make("div", "sidebar-equiv-head");
            headLine.append(link, badge);
            li.append(headLine);
            if (docItem.title && docItem.title !== docItem.document_number) {
              li.append(make("span", "sidebar-rel-title", docItem.title));
            }
            docList.append(li);
          }
          eqHost.append(docList);
        }
        if (eqItems.length) {
          const provTitle = make("p", "sidebar-rel-group-label", "Nhảy nhanh sang Điều còn hiệu lực");
          const provList = make("ul", "sidebar-equiv-articles");
          for (const eq of eqItems.slice(0, 5)) {
            const li = make("li", "sidebar-equiv-article-item");
            const a = make(
              "a",
              "sidebar-equiv-article-link",
              `${eq.source_label} → ${eq.target_label} (${eq.target_document_number})`
            );
            a.href = eq.target_url || `/documents/${encodeURIComponent(eq.target_document_id)}?provision=${encodeURIComponent(eq.target_provision_id)}`;
            a.title = `${eq.target_heading || eq.target_label} — ${eq.target_source_status || "Còn hiệu lực"}`;
            li.append(a);
            provList.append(li);
          }
          eqHost.append(provTitle, provList);
        }
      } else {
        eqCard.hidden = true;
      }
    }

    if (relCard && relHost) {
      relHost.replaceChildren();
      const rels = state.relations || [];
      if (rels.length) {
        relCard.hidden = false;
        const grouped = new Map();
        const seenOther = new Set();
        for (const r of rels) {
          const isOut = r.source_document_id === documentId;
          const otherId = isOut ? r.target_document_id : r.source_document_id;
          if (!otherId || seenOther.has(otherId)) continue;
          seenOther.add(otherId);
          const groupName = relationTypeLabel(r.relation_type);
          if (!grouped.has(groupName)) grouped.set(groupName, []);
          grouped.get(groupName).push({
            id: otherId,
            label: isOut ? r.target_document_number : r.source_document_number,
            title: isOut ? r.target_title : r.source_title,
            inCatalog: isOut ? r.target_in_catalog : r.source_in_catalog,
            url: isOut ? r.target_url : r.source_url,
          });
        }
        let shown = 0;
        for (const [groupName, items] of grouped.entries()) {
          if (shown >= 10) break;
          relHost.append(make("p", "sidebar-rel-group-label", groupName));
          const list = make("ul", "sidebar-rel-list");
          for (const item of items.slice(0, 4)) {
            if (shown >= 10) break;
            const li = make("li", "sidebar-rel-item");
            const link = make("a", "sidebar-rel-link", text(item.label));
            if (item.inCatalog) {
              link.href = `/documents/${encodeURIComponent(item.id)}`;
            } else {
              const ext = safeUrl(item.url);
              if (ext) {
                link.href = ext;
                link.target = "_blank";
                link.rel = "noopener noreferrer";
                link.textContent = `${text(item.label)} ↗`;
              } else {
                link.href = "#";
              }
            }
            li.append(link);
            if (item.title && item.title !== item.label) {
              li.append(make("span", "sidebar-rel-title", item.title));
            }
            list.append(li);
            shown += 1;
          }
          relHost.append(list);
        }
      } else {
        relCard.hidden = true;
      }
    }

    if (promptsCard && promptsHost && state.document) {
      promptsHost.replaceChildren();
      const docRef = text(state.document.document_number, state.document.title);
      const prompts = [
        `Tóm tắt phạm vi điều chỉnh và đối tượng áp dụng của ${docRef}.`,
        `Những điểm mới hoặc quyền lợi quan trọng cần lưu ý trong ${docRef}?`,
        `${docRef} hiện còn hiệu lực hay đã có văn bản nào sửa đổi, bổ sung?`,
      ];
      for (const q of prompts) {
        const a = make("a", "sidebar-prompt-link", q);
        a.href = `/?${new URLSearchParams({ ask: q.slice(0, 1000), new: "1" })}#chat`;
        a.addEventListener("click", (event) => {
          if (typeof openDocChat === "function") {
            event.preventDefault();
            openDocChat({ newChat: true, attachDocument: true, autoAsk: q });
          }
        });
        promptsHost.append(a);
      }
      promptsCard.hidden = false;
    }

    const shortcut = $("#openGraphShortcut");
    if (shortcut && !shortcut.dataset.bound) {
      shortcut.dataset.bound = "1";
      shortcut.addEventListener("click", () => activateTab($("#tabGraph")));
    }
  }

  function tocText(row) {
    return row.heading_text || [row.node_type, row.label_raw].filter(Boolean).join(" ") || (Array.isArray(row.path_raw) ? row.path_raw.at(-1) : row.path_raw) || "Vị trí chưa có nhãn";
  }

  function extractArticleKey(row) {
    if (!row) return "";
    const candidates = [row.label_raw, row.heading_text, row.provision_id];
    for (const item of candidates) {
      if (typeof item !== "string") continue;
      const m = item.match(/(?:điều\s+|article:)(\d+[a-z]?)/i);
      if (m) return m[1].toLocaleLowerCase("vi");
    }
    return "";
  }

  function isDocNonActive() {
    const code = String(state.document?.eff_status || "").toUpperCase();
    if (code && code !== "CHL") return true;
    const st = String(state.document?.source_status || "").toLocaleLowerCase("vi");
    return Boolean(st && !st.includes("còn hiệu lực") && (st.includes("hết hiệu lực") || st.includes("tạm ngưng")));
  }

  function expiryShortLabel(row) {
    if (!row?.expiry_state) return "";
    return String(row.expiry_state).toUpperCase().startsWith("TNHL") ? "Tạm ngưng" : "Hiệu lực 1 phần";
  }

  function buildTocButton(row, onSelectToc) {
    const label = tocText(row);
    const button = make("button", `toc-item${row.expiry_state ? " has-expiry" : ""}`);
    button.type = "button";
    button.title = row.expiry_label
      ? `${label} — ${row.expiry_label}${row.expiry_note ? ` (${row.expiry_note})` : ""}`
      : label;
    button.setAttribute("aria-label", label);
    button.setAttribute("aria-current", String(row.provision_id === state.provisionId));
    button.append(make("span", "toc-item-label", label));
    if (row.expiry_state) {
      const expTag = make("span", "toc-item-expiry", expiryShortLabel(row));
      expTag.title = row.expiry_label || "Điều có thay đổi hiệu lực";
      button.append(expTag);
    }
    if ((Number(row.version_count) || 0) >= 2) {
      const dot = make("span", "toc-item-dot", `${row.version_count}`);
      dot.title = `${row.version_count} phiên bản đối chiếu`;
      button.append(dot);
    }
    button.addEventListener("click", () => onSelectToc(row.provision_id));
    return button;
  }

  function renderTocQuickFilters() {
    const host = $("#tocQuickFilters");
    if (!host) return;
    const expCount = state.provisions.filter((r) => Boolean(r.expiry_state)).length;
    const cmpCount = state.provisions.filter((r) => (Number(r.version_count) || 0) >= 2).length;
    if (!expCount && !cmpCount) {
      host.hidden = true;
      host.replaceChildren();
      return;
    }
    host.hidden = false;
    host.replaceChildren();
    const modes = [
      ["ALL", `Tất cả (${state.provisions.length})`],
      ...(expCount ? [["EXPIRY", `Cảnh báo (${expCount})`]] : []),
      ...(cmpCount ? [["COMPARABLE", `Đối chiếu (${cmpCount})`]] : []),
    ];
    for (const [mode, label] of modes) {
      const btn = make("button", `toc-quick-pill${state.tocFilterMode === mode ? " is-active" : ""}${mode === "EXPIRY" ? " is-warning" : ""}`, label);
      btn.type = "button";
      btn.addEventListener("click", () => {
        state.tocFilterMode = mode;
        renderToc();
      });
      host.append(btn);
    }
  }

  function renderToc() {
    const host = $("#provisionToc");
    host.replaceChildren();
    renderTocQuickFilters();
    if (!state.provisions.length) { host.append(make("p", "quiet-state", "Mục lục văn bản chưa có dữ liệu.")); return; }
    const filterTerm = normalizeForMatch(state.tocQuery || "");
    let visibleProvisions = state.provisions;
    if (state.tocFilterMode === "EXPIRY") {
      visibleProvisions = visibleProvisions.filter((row) => Boolean(row.expiry_state));
    } else if (state.tocFilterMode === "COMPARABLE") {
      visibleProvisions = visibleProvisions.filter((row) => (Number(row.version_count) || 0) >= 2);
    }
    if (filterTerm) {
      visibleProvisions = visibleProvisions.filter((row) => normalizeForMatch(tocText(row)).includes(filterTerm));
    }
    if (!visibleProvisions.length) {
      host.append(make("p", "quiet-state", "Không tìm thấy điều khoản phù hợp."));
      return;
    }

    const onSelectToc = (provisionId) => {
      if (state.fullHtml && state.tab === "tabContent") {
        jumpToPaperProvision(provisionId, { clearHighlight: true });
      } else {
        selectProvision(provisionId, { clearHighlight: true });
      }
    };

    const hasChapters = visibleProvisions.some(
      (row) => Array.isArray(row.path_raw) && row.path_raw.some((p) => typeof p === "string" && p.startsWith("Chương "))
    );
    if (hasChapters && state.fullHtml) {
      const groups = [];
      const groupByKey = new Map();
      for (const row of visibleProvisions) {
        const chap = (Array.isArray(row.path_raw) ? row.path_raw.find((p) => typeof p === "string" && p.startsWith("Chương ")) : null) || "Nội dung văn bản";
        if (!groupByKey.has(chap)) {
          const g = { title: chap, items: [] };
          groupByKey.set(chap, g);
          groups.push(g);
        }
        groupByKey.get(chap).items.push(row);
      }
      for (const group of groups) {
        const details = make("details", "toc-chapter");
        const containsActive = group.items.some((r) => r.provision_id === state.provisionId);
        if (groups.length <= 6 || containsActive || Boolean(filterTerm) || group === groups[0]) {
          details.open = true;
        }
        details.append(make("summary", "", group.title));
        const list = make("ul", "toc-list");
        for (const row of group.items) {
          const item = make("li");
          item.append(buildTocButton(row, onSelectToc));
          list.append(item);
        }
        details.append(list);
        host.append(details);
      }
      return;
    }

    const byParent = new Map();
    for (const row of visibleProvisions) {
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
        item.append(buildTocButton(row, onSelectToc));
        const children = byParent.get(row.provision_id) || [];
        if (children.length) item.append(branch(children));
        list.append(item);
      }
      return list;
    };
    const roots = visibleProvisions.filter((row) => !row.parent_id || !visibleProvisions.some((item) => item.provision_id === row.parent_id));
    host.append(branch(roots));
    const orphans = visibleProvisions.filter((row) => !seen.has(row.provision_id));
    if (orphans.length) host.append(branch(orphans));
  }

  function field(host, label, value) {
    const dt = make("dt", "", label);
    const dd = make("dd", "", text(value));
    host.append(dt, dd);
  }

  function buildNormalizedIndex(source) {
    let normalized = "";
    const map = [];
    let inSpace = true;
    for (let i = 0; i < source.length; i += 1) {
      const ch = source[i];
      if (/\s/.test(ch)) {
        if (!inSpace) {
          normalized += " ";
          map.push(i);
          inSpace = true;
        }
      } else {
        const lowered = ch.toLocaleLowerCase("vi");
        for (let k = 0; k < lowered.length; k += 1) {
          normalized += lowered[k];
          map.push(i);
        }
        inSpace = false;
      }
    }
    if (normalized.endsWith(" ")) {
      normalized = normalized.slice(0, -1);
      map.pop();
    }
    return { normalized, map };
  }

  function normalizeForMatch(value) {
    return String(value || "").replace(/\s+/g, " ").trim().toLocaleLowerCase("vi");
  }

  function mergeRanges(ranges) {
    if (!ranges.length) return [];
    const sorted = [...ranges].sort((a, b) => a[0] - b[0]);
    const merged = [sorted[0]];
    for (let i = 1; i < sorted.length; i += 1) {
      const [start, end] = sorted[i];
      const last = merged[merged.length - 1];
      if (start <= last[1]) last[1] = Math.max(last[1], end);
      else merged.push([start, end]);
    }
    return merged;
  }

  function findHighlightRanges(sourceText, quoteText) {
    if (!sourceText || !quoteText) return [];
    const { normalized, map } = buildNormalizedIndex(sourceText);
    if (!normalized) return [];
    const findProbe = (probe) => {
      const clean = normalizeForMatch(probe);
      if (clean.length < 12) return null;
      const pos = normalized.indexOf(clean);
      if (pos < 0) return null;
      const start = map[pos];
      const endIndex = Math.min(map.length - 1, pos + clean.length - 1);
      const end = map[endIndex] + 1;
      return start < end ? [start, end] : null;
    };
    const direct = findProbe(quoteText);
    if (direct) return [direct];
    const compact = normalizeForMatch(quoteText);
    for (const len of [180, 120, 75, 45]) {
      if (compact.length > len) {
        const prefixHit = findProbe(compact.slice(0, len));
        if (prefixHit) return [prefixHit];
      }
    }
    const candidates = quoteText
      .split(/\n+|(?<=[.;:])\s+/)
      .map((part) => part.trim())
      .filter((part) => part.length >= 16);
    const hits = [];
    for (const piece of candidates) {
      const hit = findProbe(piece);
      if (hit) {
        hits.push(hit);
        continue;
      }
      const normPiece = normalizeForMatch(piece);
      if (normPiece.length > 56) {
        const subHit = findProbe(normPiece.slice(0, 56)) || findProbe(normPiece.slice(-56));
        if (subHit) hits.push(subHit);
      }
    }
    if (hits.length) return mergeRanges(hits);
    if (compact.length >= 36) {
      const win = Math.min(48, Math.max(28, Math.floor(compact.length / 3)));
      const step = Math.max(12, Math.floor(win / 2));
      for (let offset = 0; offset + win <= compact.length; offset += step) {
        const slideHit = findProbe(compact.slice(offset, offset + win));
        if (slideHit) {
          let end = slideHit[1];
          const rest = sourceText.slice(end, Math.min(sourceText.length, end + 260));
          const stopMatch = rest.match(/^[^\n]{0,220}?(?:[.!?](?=\s|$)|\n|$)/);
          if (stopMatch) end += stopMatch[0].length;
          return [[slideHit[0], end]];
        }
      }
    }
    return [];
  }

  function appendHighlightedParagraphs(body, rawText, quoteText) {
    const ranges = findHighlightRanges(rawText, quoteText);
    if (!ranges.length) {
      for (const paragraph of rawText.split(/\n+/)) body.append(make("p", "", paragraph));
      return false;
    }
    let cursor = 0;
    let marked = false;
    const regex = /[^\n]+/g;
    let match;
    while ((match = regex.exec(rawText)) !== null) {
      const pStart = match.index;
      const pEnd = pStart + match[0].length;
      const p = make("p");
      cursor = pStart;
      for (const [rStart, rEnd] of ranges) {
        if (rEnd <= pStart || rStart >= pEnd) continue;
        const hStart = Math.max(pStart, rStart);
        const hEnd = Math.min(pEnd, rEnd);
        if (hStart > cursor) p.append(document.createTextNode(rawText.slice(cursor, hStart)));
        const mark = make("mark", "evidence-highlight", rawText.slice(hStart, hEnd));
        p.append(mark);
        marked = true;
        cursor = hEnd;
      }
      if (cursor < pEnd) p.append(document.createTextNode(rawText.slice(cursor, pEnd)));
      body.append(p);
    }
    return marked;
  }

  function clearCitationHighlight() {
    if (!state.highlight.active) return;
    state.highlight = { active: false, provisionId: "", versionId: "", quote: "", cite: "" };
    const url = new URL(location.href);
    url.searchParams.delete("version");
    url.searchParams.delete("quote");
    url.searchParams.delete("cite");
    history.replaceState(null, "", url);
    if (state.fullHtml) renderFullDocumentPaper();
    else renderReading();
  }

  function findPaperArticleElement(paper, provisionId) {
    if (!paper || !provisionId || typeof paper.querySelector !== "function") return null;
    const prov = state.provisions.find((row) => row.provision_id === provisionId);
    const byId = paper.querySelector(`[data-provision-id="${CSS?.escape ? CSS.escape(provisionId) : provisionId}"]`);
    if (byId) return byId;
    const artKey = extractArticleKey(prov) || extractArticleKey({ provision_id: provisionId });
    if (artKey) {
      const byAttr = paper.querySelector(`[data-article-label="${artKey}"]`) || paper.querySelector(`#article-${artKey}`);
      if (byAttr) return byAttr;
    }
    return null;
  }

  function collectArticleNodes(paper, startEl) {
    if (!startEl) return [paper];
    const nodes = [startEl];
    let cur = startEl.nextElementSibling;
    while (cur) {
      if (cur.hasAttribute?.("data-article-label") || cur.classList?.contains("vbpl-article-head") || cur.classList?.contains("vbpl-chapter-head")) {
        break;
      }
      nodes.push(cur);
      cur = cur.nextElementSibling;
    }
    return nodes;
  }

  function highlightQuoteInsideNodes(roots, quoteText) {
    if (!quoteText || typeof document.createTreeWalker !== "function" || typeof NodeFilter === "undefined") {
      return null;
    }
    const textEntries = [];
    let combined = "";
    for (const root of roots) {
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      let node;
      while ((node = walker.nextNode())) {
        const val = node.nodeValue || "";
        if (!val) continue;
        const start = combined.length;
        combined += val;
        textEntries.push({ node, start, end: combined.length });
      }
      combined += "\n";
    }
    const ranges = findHighlightRanges(combined, quoteText);
    if (!ranges.length) return null;
    let firstMark = null;
    for (let r = ranges.length - 1; r >= 0; r -= 1) {
      const [rStart, rEnd] = ranges[r];
      for (let i = textEntries.length - 1; i >= 0; i -= 1) {
        const entry = textEntries[i];
        if (entry.end <= rStart || entry.start >= rEnd) continue;
        const localStart = Math.max(0, rStart - entry.start);
        const localEnd = Math.min(entry.node.nodeValue.length, rEnd - entry.start);
        if (localStart >= localEnd) continue;
        const targetNode = entry.node;
        const parent = targetNode.parentNode;
        if (!parent) continue;
        const full = targetNode.nodeValue;
        const before = full.slice(0, localStart);
        const mid = full.slice(localStart, localEnd);
        const after = full.slice(localEnd);
        const frag = document.createDocumentFragment();
        if (before) frag.append(document.createTextNode(before));
        const mark = make("mark", "evidence-highlight", mid);
        frag.append(mark);
        if (after) frag.append(document.createTextNode(after));
        parent.replaceChild(frag, targetNode);
        firstMark = mark;
      }
    }
    return firstMark;
  }

  function buildReplacementBanner() {
    if (!isDocNonActive()) return null;
    const repDocs = Array.isArray(state.activeReplacementDocs) ? state.activeReplacementDocs : [];
    if (!repDocs.length) return null;
    const banner = make("div", "doc-replacement-banner");
    banner.setAttribute("role", "note");
    const copy = make("div", "doc-replacement-copy");
    copy.append(
      make("strong", "", `Văn bản này có trạng thái: ${text(state.document?.source_status, "không còn hiệu lực toàn phần")}`),
      make("span", "", "Có văn bản tương đương đang còn hiệu lực để đối chiếu hoặc tra cứu bản mới hơn:")
    );
    const links = make("div", "doc-replacement-links");
    for (const item of repDocs.slice(0, 3)) {
      const a = make(
        "a",
        "doc-replacement-link",
        `${text(item.document_number, item.title)} (${item.matched_articles} Điều liên kết) →`
      );
      a.href = item.document_url || `/documents/${encodeURIComponent(item.document_id)}`;
      a.title = item.title || item.document_number || "";
      links.append(a);
    }
    banner.append(copy, links);
    return banner;
  }

  function decoratePaperProvisions(paper) {
    if (!paper || !state.provisions.length || typeof paper.querySelector !== "function") return;
    const showEquivOnAll = isDocNonActive();
    for (const prov of state.provisions) {
      const hasExpiry = Boolean(prov.expiry_state);
      const eq = prov.active_equivalent;
      const showEq = Boolean(eq && (showEquivOnAll || hasExpiry));
      if (!hasExpiry && !showEq) continue;
      const el = findPaperArticleElement(paper, prov.provision_id);
      if (!el) continue;
      const bar = make("span", "article-inline-meta");
      if (hasExpiry) {
        const badge = make("span", "article-expiry-badge", prov.expiry_label || "Hết hiệu lực một phần");
        if (prov.expiry_note) badge.title = prov.expiry_note;
        bar.append(badge);
      }
      if (showEq) {
        const chip = make(
          "a",
          "article-equiv-chip",
          `Bản còn hiệu lực: ${eq.target_label} · ${eq.target_document_number} →`
        );
        chip.href = eq.target_url || `/documents/${encodeURIComponent(eq.target_document_id)}?provision=${encodeURIComponent(eq.target_provision_id)}`;
        chip.title = `${eq.target_heading || eq.target_label} (${eq.target_source_status || "Còn hiệu lực"})`;
        bar.append(chip);
      }
      el.append(bar);
    }
  }

  function renderFullDocumentPaper() {
    const host = $("#readingContent");
    host.replaceChildren();
    const repBanner = buildReplacementBanner();
    if (repBanner) host.append(repBanner);
    const hasHighlight = Boolean(state.highlight.active && (state.highlight.provisionId || state.highlight.quote));
    if (hasHighlight) {
      const banner = make("div", "citation-focus-banner");
      banner.setAttribute("role", "status");
      const info = make("div", "citation-focus-copy");
      info.append(
        make("strong", "", "Đang tô sáng phần căn cứ được trích dẫn"),
        ...(state.highlight.cite ? [make("span", "citation-focus-label", state.highlight.cite)] : [])
      );
      const actions = make("div", "citation-focus-actions");
      const jump = make("button", "citation-focus-btn", "Tới phần tô sáng");
      jump.type = "button";
      jump.addEventListener("click", () => scrollToHighlightedEvidence(host, { force: true }));
      const dismiss = make("button", "citation-focus-dismiss", "Bỏ tô sáng");
      dismiss.type = "button";
      dismiss.addEventListener("click", clearCitationHighlight);
      actions.append(jump, dismiss);
      banner.append(info, actions);
      host.append(banner);
    }

    const paper = make("article", "vbpl-paper");
    paper.id = "vbplPaper";
    paper.innerHTML = state.fullHtml;
    decoratePaperProvisions(paper);
    host.append(paper);

    const focusProvId = state.highlight.provisionId || state.provisionId;
    const articleEl = focusProvId ? findPaperArticleElement(paper, focusProvId) : null;
    if (articleEl && hasHighlight) {
      articleEl.classList?.add("is-cited-article");
    }
    let firstMark = null;
    if (hasHighlight && state.highlight.quote) {
      const scopeNodes = articleEl ? collectArticleNodes(paper, articleEl) : [paper];
      firstMark = highlightQuoteInsideNodes(scopeNodes, state.highlight.quote);
      if (!firstMark && articleEl) {
        firstMark = highlightQuoteInsideNodes([paper], state.highlight.quote);
      }
    }
    if (hasHighlight) {
      scrollToHighlightedEvidence(host, { force: true });
    } else if (articleEl && initialProvision) {
      scrollElementIntoCenter(articleEl);
    }
  }

  function scrollElementIntoCenter(target) {
    if (!target) return;
    const go = () => {
      if (typeof window !== "undefined" && typeof window.scrollTo === "function" && typeof target.getBoundingClientRect === "function") {
        const rect = target.getBoundingClientRect();
        const top = Math.max(0, (window.scrollY || 0) + rect.top - 110);
        window.scrollTo({ top, behavior: "smooth" });
      }
      target.scrollIntoView?.({ behavior: "smooth", block: "start" });
    };
    go();
    if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(() => requestAnimationFrame(go));
    }
  }

  function jumpToPaperProvision(provisionId, options = {}) {
    if (options.clearHighlight && state.highlight.active && provisionId !== state.highlight.provisionId) {
      state.highlight = { active: false, provisionId: "", versionId: "", quote: "", cite: "" };
      renderFullDocumentPaper();
    }
    state.provisionId = provisionId;
    const url = new URL(location.href);
    url.searchParams.set("provision", provisionId);
    if (!state.highlight.active) {
      url.searchParams.delete("version");
      url.searchParams.delete("quote");
      url.searchParams.delete("cite");
    }
    history.replaceState(null, "", url);
    renderToc();
    const paper = $("#vbplPaper");
    const target = findPaperArticleElement(paper, provisionId);
    if (target) {
      for (const el of paper.querySelectorAll?.(".is-cited-article") || []) {
        if (!state.highlight.active) el.classList.remove("is-cited-article");
      }
      target.classList?.add("is-cited-article");
      scrollElementIntoCenter(target);
      scrollTocToActive();
    }
  }

  function renderVersion(version) {
    const isHighlightTarget = Boolean(
      state.highlight.active
      && state.highlight.provisionId === state.provisionId
      && (!state.highlight.versionId || version.version_id === state.highlight.versionId)
    );
    const section = make("article", isHighlightTarget ? "provision-version is-cited-version" : "provision-version");
    const label = versionName(version, state.versions.indexOf(version));
    section.append(make("h3", "version-heading", label));
    if (isHighlightTarget) {
      section.append(make("p", "cited-version-badge", "Phiên bản chứa căn cứ được trích dẫn"));
    }
    if (version.domain_verification_status === "CONFLICT")
      section.append(make("p", "document-note", "Có xung đột giữa các nguồn về phạm vi áp dụng của bản này."));
    if (version.verification_status !== "VERIFIED" && version.verification_status !== "VERIFIED_LEGISLATIVE_TRANSITION")
      section.append(make("p", "document-note", `${status(version.verification_status)}. Lịch sử thay đổi của bản này chưa được xác minh đầy đủ. Hãy đối chiếu nguồn trước khi áp dụng.`));
    const body = make("div", "provision-text");
    const rawBody = text(version.text, "Chưa có nội dung phiên bản.");
    if (isHighlightTarget && state.highlight.quote) {
      appendHighlightedParagraphs(body, rawBody, state.highlight.quote);
    } else {
      for (const paragraph of rawBody.split(/\n+/)) body.append(make("p", "", paragraph));
    }
    section.append(body);
    const links = make("div", "version-tools");
    appendSource(links, version.source_reader_url || version.source_url, "Mở văn bản nguồn");
    const details = make("details");
    details.append(make("summary", "", "Thời gian theo từng nguồn"));
    for (const interval of version.intervals || []) details.append(make("p", "", intervalLabel(interval)));
    if (!(version.intervals || []).length) details.append(make("p", "", "Chưa đủ thông tin để xác định thời gian áp dụng."));
    links.append(details);
    section.append(links);
    return section;
  }

  function scrollTocToActive() {
    const tocHost = $("#provisionToc");
    const nav = tocHost?.parentElement;
    if (!tocHost || !nav) return;
    const findCurrent = (root) => {
      if (!root) return null;
      if (root.getAttribute?.("aria-current") === "true") return root;
      for (const child of root.children || []) {
        const hit = findCurrent(child);
        if (hit) return hit;
      }
      return null;
    };
    const tocCurrent = findCurrent(tocHost);
    if (!tocCurrent || typeof nav.getBoundingClientRect !== "function" || typeof tocCurrent.getBoundingClientRect !== "function") {
      return;
    }
    const navRect = nav.getBoundingClientRect();
    const itemRect = tocCurrent.getBoundingClientRect();
    const offset = itemRect.top - navRect.top - navRect.height / 2 + itemRect.height / 2;
    nav.scrollTop = Math.max(0, (nav.scrollTop || 0) + offset);
  }

  let userScrolledManually = false;
  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    for (const evt of ["wheel", "touchstart", "keydown"]) {
      window.addEventListener(evt, () => { userScrolledManually = true; }, { passive: true, once: true });
    }
  }

  function scrollToHighlightedEvidence(host, { force = false } = {}) {
    const findFirst = (root, predicate) => {
      if (!root) return null;
      if (predicate(root)) return root;
      for (const child of root.children || []) {
        const hit = findFirst(child, predicate);
        if (hit) return hit;
      }
      return null;
    };
    const mark = findFirst(host, (node) => node.tagName === "mark" || String(node.className || "").includes("evidence-highlight"));
    const target = mark
      || findFirst(host, (node) => String(node.className || "").includes("is-cited-article"))
      || findFirst(host, (node) => String(node.className || "").includes("is-cited-version"));
    if (!target) return;

    const performScroll = (behavior) => {
      if (typeof window !== "undefined" && typeof window.scrollTo === "function" && typeof target.getBoundingClientRect === "function") {
        const rect = target.getBoundingClientRect();
        const headerOffset = Math.max(108, Math.round((window.innerHeight || 720) * 0.28));
        const top = Math.max(0, (window.scrollY || 0) + rect.top - headerOffset);
        window.scrollTo({ top, behavior });
      }
      target.scrollIntoView?.({ behavior, block: "center" });
    };

    scrollTocToActive();
    performScroll("smooth");
    if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          if (force || !userScrolledManually) {
            scrollTocToActive();
            performScroll("smooth");
          }
        });
      });
    }
    if (typeof document !== "undefined" && document.fonts && typeof document.fonts.ready?.then === "function") {
      document.fonts.ready.then(() => {
        if (force || !userScrolledManually) performScroll("smooth");
      });
    }
  }

  function renderReading() {
    const host = $("#readingContent");
    host.replaceChildren();
    const provision = state.provisions.find((row) => row.provision_id === state.provisionId);
    if (!provision) { host.append(make("p", "quiet-state", "Chọn một vị trí trong mục lục để đọc nội dung.")); return; }
    const hasHighlight = Boolean(state.highlight.active && state.highlight.provisionId === state.provisionId);
    if (hasHighlight) {
      const banner = make("div", "citation-focus-banner");
      banner.setAttribute("role", "status");
      const info = make("div", "citation-focus-copy");
      info.append(
        make("strong", "", "Đang tô sáng phần căn cứ được trích dẫn"),
        ...(state.highlight.cite ? [make("span", "citation-focus-label", state.highlight.cite)] : [])
      );
      const actions = make("div", "citation-focus-actions");
      const jump = make("button", "citation-focus-btn", "Tới phần tô sáng");
      jump.type = "button";
      jump.addEventListener("click", () => scrollToHighlightedEvidence(host, { force: true }));
      const dismiss = make("button", "citation-focus-dismiss", "Bỏ tô sáng");
      dismiss.type = "button";
      dismiss.addEventListener("click", clearCitationHighlight);
      actions.append(jump, dismiss);
      banner.append(info, actions);
      host.append(banner);
    }
    host.append(make("h2", "", tocText(provision)));
    if (provision.expiry_state || provision.active_equivalent) {
      const metaRow = make("div", "provision-status-row");
      if (provision.expiry_state) {
        const badge = make("span", "article-expiry-badge", provision.expiry_label || "Hết hiệu lực một phần");
        if (provision.expiry_note) badge.title = provision.expiry_note;
        metaRow.append(badge);
      }
      if (provision.active_equivalent) {
        const eq = provision.active_equivalent;
        const chip = make(
          "a",
          "article-equiv-chip",
          `Bản còn hiệu lực: ${eq.target_label} · ${eq.target_document_number} →`
        );
        chip.href = eq.target_url || `/documents/${encodeURIComponent(eq.target_document_id)}?provision=${encodeURIComponent(eq.target_provision_id)}`;
        metaRow.append(chip);
      }
      host.append(metaRow);
    }
    const ask = make("a", "ask-provision", "Hỏi Lexi về quy định này");
    const question = `Văn bản ${state.document.document_number}; ${tocText(provision)}. Hãy giải thích quy định tại vị trí này và nêu căn cứ.`;
    ask.href = `/?${new URLSearchParams({ ask: question.slice(0, 1000), new: "1" })}#chat`;
    ask.addEventListener("click", (event) => {
      if (typeof openDocChat === "function") {
        event.preventDefault();
        openDocChat({ newChat: true, attachProvision: provision });
      }
    });
    host.append(ask);
    if (!state.versions.length) host.append(make("p", "quiet-state", "Chưa có nội dung phiên bản để hiển thị."));
    else {
      for (const version of state.versions) host.append(renderVersion(version));
      if (hasHighlight) scrollToHighlightedEvidence(host);
    }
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

  async function selectProvision(provisionId, options = {}) {
    if (options.clearHighlight && state.highlight.active && provisionId !== state.highlight.provisionId) {
      state.highlight = { active: false, provisionId: "", versionId: "", quote: "", cite: "" };
    }
    const request = ++state.provisionRequest;
    state.provisionId = provisionId;
    state.versions = [];
    state.graphRequest += 1;
    $("#graphPanel").replaceChildren(make("p", "quiet-state", "Đang chọn vị trí trong văn bản…"));
    const url = new URL(location.href);
    url.searchParams.set("provision", provisionId);
    if (!state.highlight.active) {
      url.searchParams.delete("version");
      url.searchParams.delete("quote");
      url.searchParams.delete("cite");
    }
    history.replaceState(null, "", url);
    renderToc();
    if (!state.fullHtml) {
      $("#readingContent").replaceChildren(make("p", "quiet-state", "Đang tải nội dung và phiên bản…"));
    }
    $("#comparePanel").replaceChildren(make("p", "quiet-state", "Đang tải các phiên bản để đối chiếu…"));
    try {
      const versions = await loadAllVersions(provisionId, request);
      if (!versions || request !== state.provisionRequest) return;
      state.versions = versions;
      if (!state.fullHtml) renderReading();
      renderCompareControls();
      if (state.tab === "tabGraph") loadGraph(1);
    } catch (error) {
      if (request !== state.provisionRequest) return;
      const message = error.message === "Vị trí không khớp văn bản đang mở."
        ? "Vị trí này không thuộc văn bản đang mở."
        : "Không tải được nội dung và các phiên bản. Hãy thử tải lại trang.";
      if (!state.fullHtml) $("#readingContent").replaceChildren(make("p", "error-state", message));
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
    if (button.id === "tabCompare") {
      // Nếu đang ở chế độ toàn văn và Điều hiện tại chỉ có 1 bản, tự chọn Điều đầu tiên có >= 2 bản để người dùng thấy kết quả ngay
      if (state.fullHtml && !state.versions.length) {
        const curProv = state.provisions.find((r) => r.provision_id === state.provisionId);
        if (curProv && (Number(curProv.version_count) || 0) < 2) {
          const firstComparable = state.provisions.find((r) => (Number(r.version_count) || 0) >= 2);
          if (firstComparable) state.provisionId = firstComparable.provision_id;
        }
      }
      if (state.versions.length) {
        renderCompareControls();
      } else if (state.provisionId) {
        const req = ++state.provisionRequest;
        $("#comparePanel").replaceChildren(make("p", "quiet-state", "Đang tải phiên bản để đối chiếu…"));
        loadAllVersions(state.provisionId, req).then((vers) => {
          if (!vers || req !== state.provisionRequest) return;
          state.versions = vers;
          renderCompareControls();
        }).catch(() => {});
      }
    }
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
    const linkLabel = version.link_type ? linkTypeLabels[version.link_type] : "";
    const source = version.source_locator && version.document_number
      ? `${version.source_locator}${linkLabel ? ` (${linkLabel})` : ""}`
      : (version.version_kind === "SOURCE_SNAPSHOT_CANDIDATE" ? "Bản theo nguồn" : "Bản đối chiếu");
    const interval = (version.intervals || []).find((item) => item.valid_from);
    const bound = interval?.start_bound_state === "KNOWN" ? "đã xác định" : "chưa xác định";
    return `Phiên bản ${index + 1}: ${source}${interval ? `, mốc nguồn ${interval.valid_from} (biên đầu ${bound})` : ", chưa đủ mốc thời gian"}`;
  }

  function buildCompareSidebar(onPickProvision) {
    const sidebar = make("aside", "compare-sidebar");
    const head = make("div", "compare-sidebar-head");
    head.append(make("h3", "", "Điều khoản đối chiếu"));
    const search = make("input", "panel-search-input");
    search.type = "search";
    search.placeholder = "Tìm Điều cần đối chiếu…";
    search.value = state.compareQuery;

    const pills = make("div", "compare-filter-pills");
    const comparableTotal = state.provisions.filter((r) => (Number(r.version_count) || 0) >= 2).length;
    const onlyBtn = make("button", `compare-filter-pill${state.compareOnlyLinked ? " is-active" : ""}`, `Có đối chiếu (${comparableTotal})`);
    onlyBtn.type = "button";
    const allBtn = make("button", `compare-filter-pill${!state.compareOnlyLinked ? " is-active" : ""}`, `Tất cả (${state.provisions.length})`);
    allBtn.type = "button";
    pills.append(onlyBtn, allBtn);
    head.append(search, pills);

    const list = make("ul", "compare-prov-list");
    const paintList = () => {
      list.replaceChildren();
      const q = normalizeForMatch(state.compareQuery);
      let rows = state.compareOnlyLinked && comparableTotal > 0
        ? state.provisions.filter((r) => (Number(r.version_count) || 0) >= 2)
        : state.provisions;
      if (q) rows = rows.filter((r) => normalizeForMatch(tocText(r)).includes(q));
      if (!rows.length) {
        list.append(make("li", "quiet-state", "Không có điều khoản phù hợp."));
        return;
      }
      for (const row of rows) {
        const li = make("li");
        const btn = make("button", `compare-prov-btn${row.provision_id === state.provisionId ? " is-active" : ""}`);
        btn.type = "button";
        btn.append(make("span", "toc-item-label", tocText(row)));
        const cnt = Number(row.version_count) || 1;
        if (cnt >= 2) btn.append(make("span", "compare-prov-count", String(cnt)));
        btn.addEventListener("click", () => onPickProvision(row.provision_id));
        li.append(btn);
        list.append(li);
      }
    };
    search.addEventListener("input", () => { state.compareQuery = search.value || ""; paintList(); });
    onlyBtn.addEventListener("click", () => {
      state.compareOnlyLinked = true;
      onlyBtn.className = "compare-filter-pill is-active";
      allBtn.className = "compare-filter-pill";
      paintList();
    });
    allBtn.addEventListener("click", () => {
      state.compareOnlyLinked = false;
      onlyBtn.className = "compare-filter-pill";
      allBtn.className = "compare-filter-pill is-active";
      paintList();
    });
    paintList();
    sidebar.append(head, list);
    return sidebar;
  }

  function renderCompareControls() {
    const host = $("#comparePanel");
    const onPickProvision = (provId) => {
      if (provId === state.provisionId) return;
      state.provisionId = provId;
      renderToc();
      const req = ++state.provisionRequest;
      state.versions = [];
      renderCompareControls();
      loadAllVersions(provId, req).then((vers) => {
        if (!vers || req !== state.provisionRequest) return;
        state.versions = vers;
        renderCompareControls();
      }).catch(() => {});
    };

    const useWorkspace = state.provisions.length > 0 && Boolean(state.fullHtml);
    const main = make("div", "compare-main");

    if (!state.versions.length) {
      main.append(make("p", "quiet-state", "Đang tải phiên bản để đối chiếu…"));
    } else if (state.versions.length < 2) {
      const comparable = state.provisions.filter((row) => (Number(row.version_count) || 0) >= 2 && row.provision_id !== state.provisionId);
      main.append(make("p", "quiet-state", "Vị trí này hiện có một phiên bản trong dữ liệu, nên chưa thể đối chiếu."));
      if (comparable.length && !useWorkspace) {
        const bar = make("div", "graph-tools");
        for (const item of comparable.slice(0, 10)) {
          const btn = make("button", "", tocText(item));
          btn.type = "button";
          btn.addEventListener("click", () => onPickProvision(item.provision_id));
          bar.append(btn);
        }
        main.append(bar);
      }
    } else {
      const curProv = state.provisions.find((r) => r.provision_id === state.provisionId);
      const head = make("div", "compare-main-head");
      head.append(make("h2", "", curProv ? tocText(curProv) : "Đối chiếu phiên bản"));
      const statsHost = make("div", "compare-diff-stats");
      head.append(statsHost);
      main.append(head);

      const controls = make("div", "compare-controls");
      const leftLabel = make("label", "", "Bản A");
      const left = make("select"); left.id = "compareLeft";
      const swap = make("button", "compare-swap-btn", "⇄");
      swap.type = "button"; swap.title = "Đổi vị trí Bản A và Bản B"; swap.setAttribute("aria-label", "Đổi vị trí Bản A và Bản B");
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
      controls.append(leftLabel, swap, rightLabel, toggleLabel);
      main.append(controls, make("p", "compare-notice", "So sánh câu chữ; không xác nhận lịch sử sửa đổi hoặc hiệu lực áp dụng."));
      const resultHost = make("div", "compare-result");
      main.append(resultHost);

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
          renderComparison(resultHost, result, toggle.checked, statsHost);
        } catch (error) {
          if (request === compareRequest) resultHost.replaceChildren(make("p", "error-state", error.status === 422 ? error.message : "Không tải được kết quả đối chiếu."));
        }
      };
      left.addEventListener("change", load);
      right.addEventListener("change", load);
      swap.addEventListener("click", () => {
        const prev = left.value;
        left.value = right.value;
        right.value = prev;
        load();
      });
      toggle.addEventListener("change", () => {
        if (latestResult) renderComparison(resultHost, latestResult, toggle.checked, statsHost);
      });
      if (state.tab === "tabCompare") load();
    }

    if (useWorkspace) {
      const workspace = make("div", "compare-workspace");
      workspace.append(buildCompareSidebar(onPickProvision), main);
      host.replaceChildren(workspace);
    } else {
      host.replaceChildren(main);
    }
  }

  function versionPanel(version, side, segments, showUnchanged) {
    const section = make("section", "compare-side");
    const header = make("header");
    const top = make("div", "compare-side-top");
    top.append(make("h3", "", side === "left" ? "Bản A" : "Bản B"));
    if (version.document_number && version.document_reader_url && version.document_id !== documentId) {
      const docLink = make("a", "compare-doc-link", version.source_locator || version.document_number);
      docLink.href = version.document_reader_url;
      top.append(docLink);
    } else if (version.source_locator && version.document_number) {
      top.append(make("span", "", version.source_locator));
    }
    header.append(top);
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

  function renderComparison(host, result, showUnchanged, statsHost) {
    if (statsHost) {
      statsHost.replaceChildren();
      let deletedWords = 0;
      let insertedWords = 0;
      for (const seg of result.segments || []) {
        if (seg.kind === "delete" || seg.kind === "replace") {
          deletedWords += (seg.left_text || "").trim().split(/\s+/).filter(Boolean).length;
        }
        if (seg.kind === "insert" || seg.kind === "replace") {
          insertedWords += (seg.right_text || "").trim().split(/\s+/).filter(Boolean).length;
        }
      }
      if (result.changed === false) {
        statsHost.append(make("span", "diff-stat-same", "Nội dung giống nhau 100%"));
      } else {
        if (deletedWords) statsHost.append(make("span", "diff-stat-del", `−${deletedWords} từ ở bản A`));
        if (insertedWords) statsHost.append(make("span", "diff-stat-ins", `+${insertedWords} từ ở bản B`));
      }
    }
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

  function openGraphNode(node) {
    if (node.document_id && node.document_id !== documentId) {
      const url = new URL(`/documents/${encodeURIComponent(node.document_id)}`, location.origin);
      if (node.provision_id) url.searchParams.set("provision", node.provision_id);
      location.assign(url.href);
      return;
    }
    if (!node.document_id && node.source_url) {
      const ext = safeUrl(node.source_url);
      if (ext && typeof window !== "undefined" && typeof window.open === "function") {
        window.open(ext, "_blank", "noopener,noreferrer");
        return;
      }
    }
    if (node.provision_id) {
      activateTab($("#tabContent"));
      selectProvision(node.provision_id);
    } else if (node.document_id === documentId) {
      $("#documentTitle").scrollIntoView?.({ behavior: "auto", block: "start" });
    }
  }

  function renderGraph(result) {
    const host = $("#graphPanel");
    const shell = make("div", "graph-shell");
    const toolbar = make("div", "graph-toolbar");
    toolbar.append(make("p", "graph-intro", "Chọn nút văn bản để mở trực tiếp; chọn đường nối để xem chi tiết quan hệ. Nét đứt biểu thị trạng thái đang chờ hoặc chưa xác định."));
    shell.append(toolbar);
    if (Number(result.omitted_structure_children) > 0) {
      shell.append(make("p", "graph-intro", `${result.omitted_structure_children} đơn vị cấu trúc cùng cấp chưa được vẽ trong phạm vi sơ đồ này. Xem đầy đủ trong mục lục.`));
    }

    const allNodes = new Map((result.nodes || []).map((node) => [node.id, node]));
    const allEdges = Array.isArray(result.edges) ? result.edges : [];
    const centerId = result.center_document_id || result.focus_id;

    // Bộ lọc theo loại quan hệ (chỉ hiện khi có >= 2 loại hoặc có relation_counts)
    const typeCounts = new Map();
    for (const e of allEdges) {
      typeCounts.set(e.type, (typeCounts.get(e.type) || 0) + 1);
    }
    if (typeCounts.size > 1) {
      const chipRow = make("div", "graph-filter-row");
      const mkChip = (code, label, count) => {
        const chip = make("button", `graph-chip${state.graphTypeFilter === code ? " is-active" : ""}`);
        chip.type = "button";
        chip.append(document.createTextNode(label), make("span", "graph-chip-count", String(count)));
        chip.addEventListener("click", () => {
          state.graphTypeFilter = code;
          renderGraph(result);
        });
        return chip;
      };
      chipRow.append(mkChip("ALL", "Tất cả", allEdges.length));
      for (const [code, cnt] of [...typeCounts.entries()].sort((a, b) => b[1] - a[1])) {
        chipRow.append(mkChip(code, relationTypeLabel(code), cnt));
      }
      shell.append(chipRow);
    }

    // Thanh tìm kiếm & phân trang
    const controlsBar = make("div", "graph-controls-bar");
    const searchWrap = make("div", "graph-search-wrap");
    const searchInput = make("input", "panel-search-input");
    searchInput.type = "search";
    searchInput.placeholder = "Lọc nhanh theo số hiệu hoặc tên văn bản…";
    searchInput.value = state.graphSearch;
    searchInput.addEventListener("input", () => {
      state.graphSearch = searchInput.value || "";
      renderGraph(result);
    });
    searchWrap.append(searchInput);

    const controls = make("div", "graph-tools");
    const previous = make("button", "", "Trang trước");
    previous.type = "button";
    previous.disabled = (Number(result.page) || 1) <= 1;
    previous.addEventListener("click", () => loadGraph(state.graphPage - 1));
    const next = make("button", "", "Trang sau");
    next.type = "button";
    next.disabled = state.graphPage * (Number(result.page_size) || 40) >= state.graphTotal;
    next.addEventListener("click", () => loadGraph(state.graphPage + 1));
    controls.append(previous, make("span", "", `Trang ${state.graphPage} · ${state.graphTotal} quan hệ`), next);
    controlsBar.append(searchWrap, controls);
    shell.append(controlsBar);

    const searchTerm = normalizeForMatch(state.graphSearch);
    const filteredEdges = allEdges.filter((edge) => {
      if (state.graphTypeFilter !== "ALL" && edge.type !== state.graphTypeFilter) return false;
      if (!searchTerm) return true;
      const src = allNodes.get(edge.source);
      const tgt = allNodes.get(edge.target);
      const hay = normalizeForMatch(`${src?.label || ""} ${src?.title || ""} ${tgt?.label || ""} ${tgt?.title || ""} ${relationType(edge)}`);
      return hay.includes(searchTerm);
    });
    const rows = [
      ...filteredEdges.filter((edge) => edge.kind === "structure"),
      ...filteredEdges.filter((edge) => edge.kind !== "structure"),
    ];
    const visibleNodeIds = new Set();
    for (const e of rows) {
      visibleNodeIds.add(e.source);
      visibleNodeIds.add(e.target);
    }
    const visibleNodes = (result.nodes || []).filter((n) => !rows.length || visibleNodeIds.has(n.id));

    const rowHeight = 96;
    const svgWidth = 960;
    const svg = svgElement("svg", {
      class: "graph-svg",
      viewBox: `0 0 ${svgWidth} ${Math.max(124, rows.length * rowHeight + 28)}`,
      role: "group",
      "aria-label": "Sơ đồ cấu trúc và quan hệ của văn bản",
    });
    svg.append(svgElement("title", {}, "Các quan hệ một bước từ dữ liệu nguồn, giữ nguyên chiều và trạng thái xác minh"));
    const defs = svgElement("defs");
    const marker = svgElement("marker", {
      id: "graphArrow", viewBox: "0 0 10 10", refX: 9, refY: 5,
      markerWidth: 6, markerHeight: 6, orient: "auto-start-reverse",
    });
    marker.append(svgElement("path", { d: "M 0 0 L 10 5 L 0 10 z", fill: "#374151" }));
    defs.append(marker); svg.append(defs);

    const selection = make("aside", "graph-selection");
    selection.tabIndex = -1;
    function showNodeDetail(node) {
      selection.replaceChildren(make("h3", "", text(node.label)));
      if (node.title && node.title !== node.label) selection.append(make("p", "", node.title));
      const fields = make("dl", "technical-fields");
      field(fields, "Loại nút", nodeType(node));
      if (node.issue_date) field(fields, "Ngày ban hành", node.issue_date);
      if (node.source_status) field(fields, "Tình trạng", node.source_status);
      field(fields, "Trạng thái", status(node.verification_status));
      selection.append(fields);
      const actions = make("div", "graph-selection-actions");
      if (node.document_id && node.document_id !== documentId) {
        const open = make("a", "graph-open-btn", "Mở văn bản này →");
        open.href = `/documents/${encodeURIComponent(node.document_id)}`;
        actions.append(open);
      } else if (node.source_url) {
        appendSource(actions, node.source_url, "Mở trên VBPL");
      }
      if (state.document && node.id !== centerId) {
        const ask = make("a", "ask-doc-btn", "Hỏi Lexi về mối liên hệ");
        const q = `Mối liên hệ pháp lý giữa ${text(state.document.document_number)} và ${text(node.label)} là gì?`;
        ask.href = `/?${new URLSearchParams({ ask: q.slice(0, 1000), new: "1" })}#chat`;
        ask.addEventListener("click", (event) => {
          if (typeof openDocChat === "function") {
            event.preventDefault();
            openDocChat({
              newChat: true,
              attachDocument: true,
              extraContext: {
                kind: "relation",
                document_id: node.document_id || node.id,
                document_number: text(node.label),
                document_title: node.title || text(node.label),
              },
              prefill: q,
            });
          }
        });
        actions.append(ask);
      }
      if (actions.children.length) selection.append(actions);
    }

    function showEdge(edge) {
      const src = allNodes.get(edge.source);
      const tgt = allNodes.get(edge.target);
      selection.replaceChildren(make("h3", "", relationType(edge)));
      selection.append(make("p", "", `${text(src?.label)} → ${text(tgt?.label)}`));
      const fields = make("dl", "technical-fields");
      for (const [label, value] of [
        ["Văn bản dẫn", src?.title && src.title !== src.label ? `${src.label} — ${src.title}` : src?.label],
        ["Văn bản được dẫn", tgt?.title && tgt.title !== tgt.label ? `${tgt.label} — ${tgt.title}` : tgt?.label],
        ["Trạng thái", status(edge.verification_status)],
        ["Đoạn làm căn cứ", edge.source_span_text],
      ]) {
        if (value != null && value !== "") field(fields, label, value);
      }
      if (edge.kind === "relation") {
        field(fields, "Mốc bắt đầu", text(edge.valid_from, "Chưa xác định"));
        field(fields, "Mốc kết thúc", text(edge.valid_to, edge.end_bound_state === "OPEN_ENDED_VERIFIED" ? "Biên mở đã xác minh" : "Chưa xác định"));
      }
      selection.append(fields);
      const actions = make("div", "graph-selection-actions");
      const other = edge.source === centerId ? tgt : src;
      if (other?.document_id && other.document_id !== documentId) {
        const open = make("a", "graph-open-btn", `Mở ${text(other.label)} →`);
        open.href = `/documents/${encodeURIComponent(other.document_id)}`;
        actions.append(open);
      }
      appendSource(actions, edge.source_reader_url || edge.source_url, "Đọc nguồn của quan hệ");
      selection.append(actions);
      selection.focus?.();
    }

    if (rows.length) {
      showEdge(rows[0]);
    } else {
      selection.append(make("p", "quiet-state", "Căn cứ của quan hệ sẽ hiện ở đây khi chọn đường nối."));
    }

    function interactive(group, action) {
      group.addEventListener("click", action);
      group.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") { event.preventDefault(); action(); }
      });
    }

    function clipText(str, maxLen) {
      const s = String(str || "").trim();
      return s.length > maxLen ? `${s.slice(0, maxLen - 1)}…` : s;
    }

    function drawNode(node, x, y) {
      if (!node) return;
      const isCenter = node.id === centerId || node.id === result.focus_id;
      const canOpen = Boolean(node.document_id || node.provision_id || node.source_url);
      const attrs = {
        class: "graph-node",
        role: canOpen ? "button" : "group",
        "aria-label": `${nodeType(node)}: ${text(node.label)}`,
      };
      if (canOpen) attrs.tabindex = 0;
      const group = svgElement("g", attrs);
      const cls = `node${isCenter ? " node-focus" : ""}${node.entity_type === "UNRESOLVED" ? " node-unresolved" : ""}`;
      group.append(svgElement("rect", {
        class: cls, x, y, width: 312, height: 74,
        rx: node.entity_type === "PROVISION_VERSION" ? 8 : 4,
      }));
      group.append(svgElement("text", { class: "node-type", x: x + 14, y: y + 19 },
        isCenter ? "Văn bản đang xem" : (node.in_catalog === false ? "Văn bản ngoài kho · VBPL ↗" : nodeType(node))
      ));
      group.append(svgElement("text", { class: "node-label", x: x + 14, y: y + 40 }, clipText(text(node.label), 34)));
      const subText = node.title && node.title !== node.label ? clipText(node.title, 42) : status(node.verification_status);
      group.append(svgElement("text", { class: "node-sub", x: x + 14, y: y + 59 }, subText));
      group.append(svgElement("title", {}, `${text(node.label)}${node.title ? ` — ${node.title}` : ""}`));
      if (canOpen) interactive(group, () => { showNodeDetail(node); openGraphNode(node); });
      svg.append(group);
    }

    rows.forEach((edge, index) => {
      const y = 14 + index * rowHeight;
      const uncertain = !edge.verification_status || /CANDIDATE|UNKNOWN|CONFLICT|UNRESOLVED|PARTIAL|NOT_CERTIFIED/.test(edge.verification_status);
      const group = svgElement("g", {
        class: "graph-edge", role: "button", tabindex: 0,
        "aria-label": `Xem căn cứ ${relationType(edge)} ${index + 1}`,
      });
      group.append(svgElement("path", {
        class: `edge${uncertain ? " is-candidate" : ""}`,
        d: `M 332 ${y + 37} L 628 ${y + 37}`,
        "marker-end": "url(#graphArrow)",
      }));
      group.append(svgElement("rect", {
        class: "edge-pill", x: 374, y: y + 13, width: 212, height: 48, rx: 4,
      }));
      const edgeLabel = relationType(edge);
      group.append(svgElement("text", { class: "edge-label", x: 480, y: y + 33, "text-anchor": "middle" }, clipText(edgeLabel, 28)));
      group.append(svgElement("text", { class: "edge-status", x: 480, y: y + 50, "text-anchor": "middle" }, clipText(status(edge.verification_status), 32)));
      group.append(svgElement("title", {}, `${edgeLabel}: ${text(edge.verification_status)}`));
      interactive(group, () => showEdge(edge));
      svg.append(group);
      drawNode(allNodes.get(edge.source), 14, y);
      drawNode(allNodes.get(edge.target), 634, y);
    });

    const workspace = make("div", "graph-workspace");
    const graphMain = make("div", "graph-main");
    const viewport = make("div", "graph-viewport");
    if (rows.length) viewport.append(svg);
    else viewport.append(make("p", "quiet-state", "Chưa có cạnh cấu trúc hoặc quan hệ khớp bộ lọc hiện tại."));
    graphMain.append(viewport);
    workspace.append(graphMain, selection);
    shell.append(workspace);

    const nodeList = make("ul", "graph-node-list");
    for (const node of visibleNodes) {
      const item = make("li");
      const canOpen = Boolean(node.document_id || node.provision_id);
      if (canOpen) {
        const button = make("button", "", text(node.label));
        button.type = "button";
        button.addEventListener("click", () => openGraphNode(node));
        item.append(button);
      } else if (node.source_url && safeUrl(node.source_url)) {
        const extLink = make("a", "graph-ext-link", `${text(node.label)} ↗`);
        extLink.href = safeUrl(node.source_url);
        extLink.target = "_blank";
        extLink.rel = "noopener noreferrer";
        item.append(extLink);
      } else {
        item.append(make("strong", "", text(node.label)));
      }
      if (node.title && node.title !== node.label) {
        item.append(make("span", "graph-node-title", node.title));
      }
      const metaParts = [nodeType(node)];
      if (node.issue_date) metaParts.push(node.issue_date);
      if (node.verification_status) metaParts.push(status(node.verification_status));
      item.append(make("small", "", metaParts.join(" · ")));
      nodeList.append(item);
    }
    shell.append(make("h3", "graph-section-title", `Các nút trong sơ đồ (${visibleNodes.length})`), nodeList);

    const edgeList = make("ol", "graph-edge-list");
    for (const edge of rows) {
      const item = make("li");
      const src = allNodes.get(edge.source);
      const tgt = allNodes.get(edge.target);
      item.append(make("strong", "", `${relationType(edge)} · ${status(edge.verification_status)}`));
      item.append(make("p", "", `${text(src?.label)} → ${text(tgt?.label)}`));
      const details = make("details", "evidence-details");
      details.append(make("summary", "", "Xem đoạn nguồn và thông tin quan hệ"));
      const dl = make("dl", "technical-fields");
      for (const [label, value] of [
        ["Văn bản dẫn", src?.label],
        ["Văn bản được dẫn", tgt?.label],
        ["Đoạn làm căn cứ", edge.source_span_text],
        ["Từ ngày", edge.valid_from],
        ["Đến ngày", edge.valid_to],
      ]) {
        if (value != null && value !== "") field(dl, label, value);
      }
      details.append(dl);
      if (edge.kind === "relation") {
        if (!edge.valid_from) field(dl, "Từ ngày", "Chưa xác định");
        if (!edge.valid_to) field(dl, "Đến ngày", edge.end_bound_state === "OPEN_ENDED_VERIFIED" ? "Biên mở đã xác minh" : "Chưa xác định");
      }
      appendSource(details, edge.source_reader_url || edge.source_url, "Đọc nguồn của quan hệ");
      item.append(details);
      edgeList.append(item);
    }
    shell.append(make("h3", "graph-section-title", `Bằng chứng quan hệ (${rows.length})`), edgeList);
    if (result.notice) shell.append(make("p", "graph-intro", result.notice));
    host.replaceChildren(shell);
  }

  async function loadGraph(pageNo) {
    const request = ++state.graphRequest;
    state.graphPage = Math.max(1, pageNo);
    const host = $("#graphPanel"); host.replaceChildren(make("p", "quiet-state", "Đang tải các mối liên hệ…"));
    const params = new URLSearchParams({ page: String(state.graphPage), page_size: "60" });
    if (state.provisionId) params.set("provision_id", state.provisionId);
    try {
      const result = await getJson(`/api/documents/${encodeURIComponent(documentId)}/graph?${params}`);
      if (request !== state.graphRequest || state.tab !== "tabGraph") return;
      if (result.focus_id !== (state.provisionId || documentId))
        throw new Error("Sơ đồ không khớp vị trí đang xem.");
      state.graphTotal = Number(result.total_relations) || 0;
      state.graphData = result;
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
      if (typeof result.snapshot_cutoff === "string" && /^\d{4}-\d{2}-\d{2}$/.test(result.snapshot_cutoff)) {
        const [yy, mm, dd] = result.snapshot_cutoff.split("-");
        const formatted = `${dd}/${mm}/${yy}`;
        for (const el of document.querySelectorAll?.("[data-snapshot-date]") || []) {
          el.textContent = formatted;
        }
      }
      state.document = result.document;
      state.provisions = result.provisions;
      state.relations = Array.isArray(result.relations) ? result.relations : [];
      state.relationCounts = result.relation_counts || {};
      state.relationsTotal = Number(result.relations_total) || state.relations.length;
      state.comparableCount = Number(result.comparable_count)
        || state.provisions.filter((r) => (Number(r.version_count) || 0) >= 2).length;
      state.expiredProvisionCount = Number(result.expired_provision_count)
        || state.provisions.filter((r) => Boolean(r.expiry_state)).length;
      state.activeEquivalents = Array.isArray(result.active_equivalents) ? result.active_equivalents : [];
      state.activeReplacementDocs = Array.isArray(result.active_replacement_docs) ? result.active_replacement_docs : [];
      state.fullHtml = typeof result.full_html === "string" && result.full_html.trim() ? result.full_html : "";
      $("#documentNumber").textContent = text(result.document.document_number, "");
      $("#documentTitle").textContent = text(result.document.title);
      $("#crumbTitle").textContent = text(result.document.document_number, result.document.title);
      document.title = `${text(result.document.document_number, result.document.title)} — Lexi`;
      metadata(result.document);
      renderSidebar();
      $("#coverageNote").textContent = state.fullHtml
        ? ""
        : "Chọn điều khoản trong mục lục để đọc, đối chiếu các bản và xem văn bản liên quan.";
      if (state.fullHtml) {
        state.provisionId = initialProvision && state.provisions.some((r) => r.provision_id === initialProvision)
          ? initialProvision
          : (state.provisions[0]?.provision_id || "");
        renderToc();
        renderFullDocumentPaper();
      } else {
        renderToc();
        if (initialProvision) {
          if (state.provisions.some((row) => row.provision_id === initialProvision)) await selectProvision(initialProvision);
          else $("#readingContent").replaceChildren(make("p", "error-state", "Vị trí trong liên kết không thuộc văn bản này. Chọn lại trong mục lục."));
        } else {
          const first = state.provisions.find((row) => row.node_type === "ARTICLE" && row.version_count > 0)
            || state.provisions.find((row) => row.version_count > 0);
          if (first) await selectProvision(first.provision_id);
        }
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

  // Bộ điều khiển cỡ chữ & lọc nhanh mục lục
  let paperScale = 1;
  const zoomOutBtn = $("#zoomOut");
  const zoomInBtn = $("#zoomIn");
  const zoomVal = $("#zoomValue");
  function applyScale(next) {
    paperScale = Math.min(1.35, Math.max(0.85, Math.round(next * 20) / 20));
    if (typeof document !== "undefined" && document.documentElement?.style?.setProperty) {
      document.documentElement.style.setProperty("--paper-scale", String(paperScale));
    }
    if (zoomVal) zoomVal.textContent = `${Math.round(paperScale * 100)}%`;
  }
  zoomOutBtn?.addEventListener("click", () => applyScale(paperScale - 0.05));
  zoomInBtn?.addEventListener("click", () => applyScale(paperScale + 0.05));
  const tocFilterInput = $("#tocFilter");
  tocFilterInput?.addEventListener("input", () => {
    state.tocQuery = tocFilterInput.value || "";
    renderToc();
  });

  // =========================================================================
  // KẾT NỐI CHÍNH POPUP CHATBOT SẴN CÓ (home.js + workspace.css) & BÔI ĐEN NGỮ CẢNH IDE-STYLE
  // =========================================================================
  let openDocChat = null;

  function initDocumentAssistant() {
    if (typeof document === "undefined" || !document.body || typeof window === "undefined") return;

    const MAX_SPAN_CHARS = 750;
    let homeLoaded = false;
    const pendingDispatches = [];

    const dispatchToPopup = (name, detail) => {
      if (homeLoaded) {
        document.dispatchEvent(new CustomEvent(name, { detail }));
      } else {
        pendingDispatches.push([name, detail]);
      }
    };

    // Nạp dùng chung đúng script popup sẵn có (/static/js/home.js) trên trình duyệt thật
    const homeScript = document.createElement("script");
    homeScript.src = "/static/js/home.js?v=lexi-v2-12";
    homeScript.addEventListener("load", () => {
      homeLoaded = true;
      while (pendingDispatches.length) {
        const [evName, evDetail] = pendingDispatches.shift();
        document.dispatchEvent(new CustomEvent(evName, { detail: evDetail }));
      }
    });
    document.body.append(homeScript);

    const buildDocumentContext = () => {
      if (!state.document) return null;
      return {
        kind: "document",
        document_id: state.document.document_id,
        document_number: state.document.document_number || "",
        document_title: state.document.title || "",
        effective_from: state.document.effective_from || "",
        source_status: state.document.source_status || "",
      };
    };

    const buildProvisionContext = (prov) => {
      if (!state.document || !prov) return buildDocumentContext();
      const pathParts = Array.isArray(prov.path_raw)
        ? prov.path_raw.filter((x) => typeof x === "string" && x.trim())
        : [];
      return {
        kind: "structure",
        document_id: state.document.document_id,
        document_number: state.document.document_number || "",
        document_title: state.document.title || "",
        effective_from: state.document.effective_from || "",
        source_status: state.document.source_status || "",
        structure_path: pathParts,
        articles: [tocText(prov)],
        provision_ids: [prov.provision_id],
        truncated: false,
      };
    };

    openDocChat = (options = {}) => {
      selBar.hidden = true;
      const attachments = [];
      if (options.attachDocument) {
        const dc = buildDocumentContext();
        if (dc) attachments.push(dc);
      }
      if (options.attachProvision) {
        const pc = buildProvisionContext(options.attachProvision);
        if (pc) attachments.push(pc);
      }
      if (options.selectionContext) {
        attachments.push(options.selectionContext);
      }
      if (options.extraContext) {
        attachments.push(options.extraContext);
      }
      dispatchToPopup("lexi:doc-open", {
        newChat: Boolean(options.newChat),
        attachments,
        prefill: options.prefill || "",
        autoAsk: options.autoAsk || "",
      });
    };

    // Thanh thao tác nổi khi bôi đen văn bản (kiểu IDE inline selection)
    const selBar = make("div", "selection-action-bar");
    selBar.hidden = true;
    const selLoc = make("span", "selection-loc-label");
    const selAskBtn = make("button", "selection-action-btn is-primary", "Hỏi Lexi");
    selAskBtn.type = "button";
    const selNewBtn = make("button", "selection-action-btn", "Chat mới");
    selNewBtn.type = "button";
    selBar.append(selLoc, selAskBtn, selNewBtn);
    document.body.append(selBar);
    let latestSelectionCtx = null;

    const extractSelectionContext = () => {
      const sel = window.getSelection?.();
      if (!sel || sel.isCollapsed || !sel.rangeCount) return null;
      const readingRoot = $("#readingContent");
      if (!readingRoot) return null;
      const range = sel.getRangeAt(0);
      if (!readingRoot.contains(range.commonAncestorContainer)) return null;
      const rawText = sel.toString().replace(/\s+/g, " ").trim();
      if (rawText.length < 6) return null;

      const paper = $("#vbplPaper");
      const matchedProvs = [];
      if (paper && state.provisions.length) {
        const heads = [...paper.querySelectorAll("[data-article-label], .vbpl-article-head")];
        let lastBeforeStart = -1;
        const insideIndices = [];
        for (let i = 0; i < heads.length; i += 1) {
          const h = heads[i];
          let cmp = 1;
          try {
            cmp = range.comparePoint(h, 0);
          } catch {
            continue;
          }
          if (cmp < 0) lastBeforeStart = i;
          else if (cmp === 0) insideIndices.push(i);
          else break;
        }
        const pickedIndices = [];
        if (insideIndices.length) {
          if (lastBeforeStart >= 0) {
            const firstInside = heads[insideIndices[0]];
            let startsAtFirstInside = false;
            try {
              const rCheck = document.createRange();
              rCheck.setStartBefore(firstInside);
              rCheck.collapse(true);
              startsAtFirstInside = range.compareBoundaryPoints(Range.START_TO_START, rCheck) >= 0;
            } catch {}
            if (!startsAtFirstInside) pickedIndices.push(lastBeforeStart);
          }
          pickedIndices.push(...insideIndices);
        } else if (lastBeforeStart >= 0) {
          pickedIndices.push(lastBeforeStart);
        }
        const seenPids = new Set();
        for (const i of pickedIndices) {
          const h = heads[i];
          const pid = h.getAttribute("data-provision-id");
          const artLbl = (h.getAttribute("data-article-label") || "").toLocaleLowerCase("vi");
          const hit = (pid && state.provisions.find((p) => p.provision_id === pid))
            || (artLbl && state.provisions.find((p) => extractArticleKey(p) === artLbl));
          if (hit && !seenPids.has(hit.provision_id)) {
            seenPids.add(hit.provision_id);
            matchedProvs.push(hit);
          }
        }
      } else if (state.provisionId) {
        const cur = state.provisions.find((p) => p.provision_id === state.provisionId);
        if (cur) matchedProvs.push(cur);
      }

      const structureSet = [];
      const addPath = (val) => { if (val && !structureSet.includes(val)) structureSet.push(val); };
      for (const p of matchedProvs) {
        for (const step of Array.isArray(p.path_raw) ? p.path_raw : []) {
          if (typeof step === "string" && (step.startsWith("Chương ") || step.startsWith("Mục "))) {
            addPath(step);
          }
        }
      }
      const articles = matchedProvs.map((p) => tocText(p));
      if (!structureSet.length && !articles.length) {
        addPath("Phần mở đầu / Căn cứ ban hành");
      } else if (articles.length === 1) {
        addPath(articles[0]);
      } else if (articles.length > 1) {
        addPath(`${articles[0]} → ${articles.at(-1)}`);
      }

      const tooLong = rawText.length > MAX_SPAN_CHARS || matchedProvs.length >= 3;
      return {
        kind: tooLong ? "structure" : "span",
        truncated: tooLong,
        document_id: state.document?.document_id || documentId,
        document_number: state.document?.document_number || "",
        document_title: state.document?.title || "",
        effective_from: state.document?.effective_from || "",
        source_status: state.document?.source_status || "",
        structure_path: structureSet,
        articles: articles.slice(0, 12),
        provision_ids: matchedProvs.map((p) => p.provision_id).slice(0, 12),
        excerpt: tooLong ? `${rawText.slice(0, 200)}…` : rawText,
        char_count: rawText.length,
        rect: range.getBoundingClientRect(),
      };
    };

    const handleSelectionChange = () => {
      const ctx = extractSelectionContext();
      if (!ctx || !ctx.rect || (!ctx.rect.width && !ctx.rect.height)) {
        selBar.hidden = true;
        return;
      }
      latestSelectionCtx = { ...ctx };
      delete latestSelectionCtx.rect;
      // Tự động đính kèm span/cấu trúc vừa bôi đen vào context của popup sẵn có cho lượt hỏi tiếp theo
      dispatchToPopup("lexi:doc-context", { context: latestSelectionCtx });
      const shortLoc = ctx.articles.length
        ? (ctx.articles.length === 1 ? ctx.articles[0] : `${ctx.articles[0]} – ${ctx.articles.at(-1)}`)
        : (ctx.structure_path[0] || text(ctx.document_number, "Đoạn chọn"));
      selLoc.textContent = ctx.truncated ? `${shortLoc} · rút gọn cấu trúc` : shortLoc;
      selBar.hidden = false;
      const barRect = selBar.getBoundingClientRect();
      const top = Math.max(66, ctx.rect.top - barRect.height - 10);
      const left = Math.min(
        Math.max(12, ctx.rect.left + (ctx.rect.width - barRect.width) / 2),
        window.innerWidth - barRect.width - 12
      );
      selBar.style.top = `${Math.round(top)}px`;
      selBar.style.left = `${Math.round(left)}px`;
    };

    let selTimer = null;
    const scheduleSelection = () => {
      if (selTimer) clearTimeout(selTimer);
      selTimer = setTimeout(handleSelectionChange, 90);
    };
    document.addEventListener("mouseup", (event) => {
      const popupEl = $("#chatPanel");
      if (selBar.contains(event.target) || (popupEl && popupEl.contains(event.target))) return;
      scheduleSelection();
    });
    document.addEventListener("keyup", (event) => {
      if (event.shiftKey || event.key === "a") scheduleSelection();
    });
    document.addEventListener("mousedown", (event) => {
      if (!selBar.contains(event.target)) selBar.hidden = true;
    });

    selAskBtn.addEventListener("click", () => {
      if (!latestSelectionCtx) return;
      openDocChat({ newChat: false, selectionContext: latestSelectionCtx });
    });
    selNewBtn.addEventListener("click", () => {
      if (!latestSelectionCtx) return;
      openDocChat({ newChat: true, selectionContext: latestSelectionCtx });
    });
  }

  initDocumentAssistant();
  loadDocument();
})();
