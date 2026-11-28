/* Mô phỏng trực tiếp quy trình tra cứu → lọc hiệu lực → đối chiếu nguồn → trả lời của Lexi trên Hero. */
(() => {
  const root = document.getElementById("heroShowcase");
  if (!root) return;

  const SCENARIOS = [
    {
      id: "probation",
      shortLabel: "01 Thử việc",
      question: "Công việc yêu cầu trình độ đại học được thử việc tối đa bao lâu?",
      asOf: "28/11/2026",
      docCode: "45/2019/QH14 · Điều 25",
      relationTag: "Còn hiệu lực",
      relationKind: "valid",
      sourceBefore: "Thời gian thử việc do hai bên thỏa thuận nhưng chỉ được thử việc một lần và bảo đảm: ",
      sourceMark: "không quá 60 ngày",
      sourceAfter: " đối với công việc cần trình độ chuyên môn, kỹ thuật từ cao đẳng trở lên.",
      answerParts: [
        { text: "Chỉ được thử việc một lần và " },
        { text: "tối đa 60 ngày", strong: true },
        { text: " đối với công việc cần trình độ chuyên môn từ cao đẳng, đại học trở lên." },
      ],
      citations: ["1"],
      sourceFooter: "Điều 25 · Bộ luật Lao động 2019",
    },
    {
      id: "notice",
      shortLabel: "02 Báo trước",
      question: "Hợp đồng 12 tháng muốn đơn phương nghỉ việc phải báo trước bao lâu?",
      asOf: "28/11/2026",
      docCode: "45/2019/QH14 · Điều 35, Khoản 1",
      relationTag: "Còn hiệu lực",
      relationKind: "valid",
      sourceBefore: "Người lao động có quyền đơn phương chấm dứt hợp đồng lao động nhưng phải báo trước ",
      sourceMark: "ít nhất 30 ngày",
      sourceAfter: " nếu làm việc theo hợp đồng xác định thời hạn từ 12 đến 36 tháng.",
      answerParts: [
        { text: "Bạn cần báo trước cho người sử dụng lao động " },
        { text: "ít nhất 30 ngày", strong: true },
        { text: " (trừ trường hợp không cần báo trước tại Khoản 2 Điều 35)." },
      ],
      citations: ["1"],
      sourceFooter: "Điều 35 · Bộ luật Lao động 2019",
    },
    {
      id: "severance",
      shortLabel: "03 Trợ cấp",
      question: "Làm việc 3 năm nghỉ đúng luật có được tính trợ cấp thôi việc không?",
      asOf: "28/11/2026",
      docCode: "45/2019/QH14 · Đ.46 ↔ 145/2020/NĐ-CP · Đ.8",
      relationTag: "Hướng dẫn",
      relationKind: "linked",
      sourceBefore: "Làm việc thường xuyên từ đủ 12 tháng trở lên khi chấm dứt đúng luật thì ",
      sourceMark: "mỗi năm làm việc được trợ cấp một nửa tháng tiền lương",
      sourceAfter: " cho thời gian chưa tham gia bảo hiểm thất nghiệp.",
      answerParts: [
        { text: "Mỗi năm làm việc chưa đóng bảo hiểm thất nghiệp được hưởng " },
        { text: "1/2 tháng tiền lương", strong: true },
        { text: " bình quân 6 tháng liền kề theo hướng dẫn tại Nghị định 145/2020/NĐ-CP." },
      ],
      citations: ["1", "2"],
      sourceFooter: "Điều 46 BLLĐ · Điều 8 NĐ 145/2020",
    },
  ];

  const tabs = Array.from(root.querySelectorAll("[data-hs-tab]"));
  const progressBar = root.querySelector("[data-hs-progress]");
  const queryTextEl = root.querySelector("[data-hs-query]");
  const queryCaretEl = root.querySelector("[data-hs-query-caret]");
  const asOfEl = root.querySelector("[data-hs-asof]");
  const stepEls = Array.from(root.querySelectorAll("[data-hs-step]"));
  const sourceCard = root.querySelector("[data-hs-source-card]");
  const docCodeEl = root.querySelector("[data-hs-doc-code]");
  const relTagEl = root.querySelector("[data-hs-rel-tag]");
  const sourceQuoteEl = root.querySelector("[data-hs-source-quote]");
  const answerCard = root.querySelector("[data-hs-answer-card]");
  const statusEl = root.querySelector("[data-hs-status]");
  const answerTextEl = root.querySelector("[data-hs-answer]");
  const sourceFooterEl = root.querySelector("[data-hs-source-footer]");
  const tryBtn = root.querySelector("[data-hs-try]");

  const reducedMotion = Boolean(
    typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches
  );

  let currentIdx = 0;
  let runToken = 0;
  let hovered = false;
  let inViewport = true;
  let timers = [];

  function clearTimers() {
    for (const id of timers) clearTimeout(id);
    timers = [];
  }

  function later(ms, fn, token) {
    const id = setTimeout(() => {
      if (token !== runToken) return;
      fn();
    }, ms);
    timers.push(id);
    return id;
  }

  function setStepState(index, state) {
    const el = stepEls[index];
    if (!el) return;
    el.classList.remove("is-idle", "is-active", "is-done");
    el.classList.add(`is-${state}`);
  }

  function renderSourceQuote(scenario, highlighted) {
    if (!sourceQuoteEl) return;
    sourceQuoteEl.replaceChildren();
    sourceQuoteEl.append(document.createTextNode(scenario.sourceBefore));
    const mark = document.createElement("mark");
    mark.className = highlighted ? "hs-mark is-lit" : "hs-mark";
    mark.textContent = scenario.sourceMark;
    sourceQuoteEl.append(mark, document.createTextNode(scenario.sourceAfter));
  }

  function renderCompleteAnswer(scenario) {
    if (!answerTextEl) return;
    answerTextEl.replaceChildren();
    for (const part of scenario.answerParts) {
      if (part.strong) {
        const strong = document.createElement("strong");
        strong.textContent = part.text;
        answerTextEl.append(strong);
      } else {
        answerTextEl.append(document.createTextNode(part.text));
      }
    }
    for (const num of scenario.citations) {
      const pill = document.createElement("span");
      pill.className = "hs-cite is-pop";
      pill.textContent = num;
      answerTextEl.append(document.createTextNode(" "), pill);
    }
  }

  function setActiveTab(idx) {
    tabs.forEach((btn, i) => {
      const active = i === idx;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", String(active));
    });
  }

  function resetProgressAnimation(durationMs) {
    if (!progressBar) return;
    progressBar.style.animation = "none";
    void progressBar.offsetWidth;
    if (durationMs > 0 && !reducedMotion) {
      progressBar.style.animation = `hs-cycle-progress ${durationMs}ms linear forwards`;
      progressBar.style.animationPlayState = hovered ? "paused" : "running";
    }
  }

  function renderInstant(idx) {
    const sc = SCENARIOS[idx];
    currentIdx = idx;
    setActiveTab(idx);
    root.dataset.phase = "verified";
    if (queryTextEl) queryTextEl.textContent = sc.question;
    if (queryCaretEl) queryCaretEl.hidden = true;
    if (asOfEl) asOfEl.textContent = sc.asOf;
    stepEls.forEach((_, i) => setStepState(i, "done"));
    if (docCodeEl) docCodeEl.textContent = sc.docCode;
    if (relTagEl) {
      relTagEl.textContent = sc.relationTag;
      relTagEl.dataset.kind = sc.relationKind;
    }
    renderSourceQuote(sc, true);
    sourceCard?.classList.add("is-visible");
    answerCard?.classList.remove("is-verifying");
    answerCard?.classList.add("is-verified");
    if (statusEl) statusEl.textContent = "Đã kiểm chứng với nguồn";
    renderCompleteAnswer(sc);
    if (sourceFooterEl) sourceFooterEl.textContent = sc.sourceFooter;
    if (tryBtn) tryBtn.dataset.askQuestion = sc.question;
  }

  function streamAnswerWords(scenario, token, onDone) {
    if (!answerTextEl) {
      onDone();
      return;
    }
    answerTextEl.replaceChildren();
    const caret = document.createElement("span");
    caret.className = "hs-caret";
    caret.setAttribute("aria-hidden", "true");
    answerTextEl.append(caret);

    // Tách theo từng cụm 2 từ giữ nguyên định dạng in đậm cho con số pháp lý.
    const pieces = [];
    for (const part of scenario.answerParts) {
      const words = part.text.split(/(\s+)/).filter(Boolean);
      let buffer = "";
      let wordCount = 0;
      for (const piece of words) {
        buffer += piece;
        if (!/^\s+$/.test(piece)) wordCount += 1;
        if (wordCount >= 2) {
          pieces.push({ text: buffer, strong: Boolean(part.strong) });
          buffer = "";
          wordCount = 0;
        }
      }
      if (buffer) pieces.push({ text: buffer, strong: Boolean(part.strong) });
    }

    let pos = 0;
    function tick() {
      if (token !== runToken) return;
      if (pos >= pieces.length) {
        caret.remove();
        onDone();
        return;
      }
      const item = pieces[pos++];
      const el = document.createElement(item.strong ? "strong" : "span");
      el.className = "hs-chunk";
      el.textContent = item.text;
      answerTextEl.insertBefore(el, caret);
      later(78, tick, token);
    }
    tick();
  }

  function playScenario(idx) {
    clearTimers();
    runToken += 1;
    const token = runToken;
    currentIdx = idx;
    const sc = SCENARIOS[idx];

    if (reducedMotion) {
      renderInstant(idx);
      return;
    }

    const totalCycleMs = 10800;
    setActiveTab(idx);
    resetProgressAnimation(totalCycleMs);

    // Pha 0: Reset mượt sang kịch bản mới
    root.dataset.phase = "typing";
    if (asOfEl) asOfEl.textContent = sc.asOf;
    if (docCodeEl) docCodeEl.textContent = sc.docCode;
    if (relTagEl) {
      relTagEl.textContent = sc.relationTag;
      relTagEl.dataset.kind = sc.relationKind;
    }
    if (sourceFooterEl) sourceFooterEl.textContent = sc.sourceFooter;
    if (tryBtn) tryBtn.dataset.askQuestion = sc.question;

    stepEls.forEach((_, i) => setStepState(i, "idle"));
    sourceCard?.classList.remove("is-visible");
    answerCard?.classList.remove("is-verifying", "is-verified");
    if (statusEl) statusEl.textContent = "Đang tiếp nhận câu hỏi…";
    if (answerTextEl) {
      answerTextEl.replaceChildren();
      const skel = document.createElement("span");
      skel.className = "hs-answer-skeleton";
      skel.setAttribute("aria-hidden", "true");
      skel.append(document.createElement("i"), document.createElement("i"));
      answerTextEl.append(skel);
    }
    renderSourceQuote(sc, false);

    // Pha 1: Gõ câu hỏi mượt
    if (queryTextEl) queryTextEl.textContent = "";
    if (queryCaretEl) queryCaretEl.hidden = false;
    let qPos = 0;
    const qStep = Math.max(2, Math.ceil(sc.question.length / 26));
    function typeQuery() {
      if (token !== runToken) return;
      qPos = Math.min(sc.question.length, qPos + qStep);
      if (queryTextEl) queryTextEl.textContent = sc.question.slice(0, qPos);
      if (qPos < sc.question.length) {
        later(34, typeQuery, token);
        return;
      }
      if (queryCaretEl) queryCaretEl.hidden = true;

      // Pha 2: Tra cứu điều khoản & lọc hiệu lực
      root.dataset.phase = "retrieving";
      setStepState(0, "active");
      if (statusEl) statusEl.textContent = "Đang tra cứu điều khoản liên quan…";

      later(620, () => {
        setStepState(0, "done");
        setStepState(1, "active");
        if (statusEl) statusEl.textContent = `Đang kiểm tra hiệu lực tại ${sc.asOf}…`;
        sourceCard?.classList.add("is-visible");
      }, token);

      later(1280, () => {
        setStepState(1, "done");
        const markEl = sourceQuoteEl?.querySelector(".hs-mark");
        if (markEl) markEl.classList.add("is-lit");

        // Pha 3: Stream câu trả lời kiểu Claude
        root.dataset.phase = "streaming";
        if (statusEl) statusEl.textContent = "Đang tổng hợp câu trả lời…";
        streamAnswerWords(sc, token, () => {
          // Pha 4: Quét đối chiếu nguồn (VERIFICATION)
          root.dataset.phase = "verifying";
          setStepState(2, "active");
          answerCard?.classList.add("is-verifying");
          if (statusEl) statusEl.textContent = "Đang đối chiếu từng câu với văn bản gốc…";

          later(1150, () => {
            // Pha 5: Hoàn tất kiểm chứng + bật badge trích dẫn [1]
            root.dataset.phase = "verified";
            setStepState(2, "done");
            answerCard?.classList.remove("is-verifying");
            answerCard?.classList.add("is-verified");
            if (statusEl) statusEl.textContent = "Đã kiểm chứng với nguồn";
            for (const num of sc.citations) {
              const pill = document.createElement("span");
              pill.className = "hs-cite is-pop";
              pill.textContent = num;
              answerTextEl?.append(document.createTextNode(" "), pill);
            }

            // Chờ người dùng đọc rồi chuyển sang kịch bản kế tiếp (nếu không đang hover/ẩn tab)
            function queueNext(delayMs) {
              later(delayMs, () => {
                if (hovered || !inViewport || document.hidden) {
                  queueNext(600);
                  return;
                }
                playScenario((idx + 1) % SCENARIOS.length);
              }, token);
            }
            queueNext(3600);
          }, token);
        });
      }, token);
    }
    typeQuery();
  }

  tabs.forEach((btn, idx) => {
    btn.addEventListener("click", () => {
      playScenario(idx);
    });
  });

  root.addEventListener("mouseenter", () => {
    hovered = true;
    if (progressBar) progressBar.style.animationPlayState = "paused";
  });
  root.addEventListener("mouseleave", () => {
    hovered = false;
    if (progressBar) progressBar.style.animationPlayState = "running";
  });

  if (typeof IntersectionObserver === "function") {
    const io = new IntersectionObserver((entries) => {
      const visible = Boolean(entries[0]?.isIntersecting);
      inViewport = visible;
    }, { threshold: 0.15 });
    io.observe(root);
  }

  playScenario(0);
})();
