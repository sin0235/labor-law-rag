// Ô tìm kiếm hai chế độ ở trang chủ và các thẻ chủ đề. "Tìm văn bản" để catalog.js tra danh mục;
// "Hỏi Lexi" gửi câu hỏi sang khung chat qua sự kiện lexi:ask (home.js mở chat và gửi).
(() => {
  const form = document.querySelector("#catalogSearch");
  const input = document.querySelector("#catalogQuery");
  if (!form || !input) return;
  const submit = form.querySelector('button[type="submit"]');
  const label = form.querySelector('label[for="catalogQuery"]');
  const hint = document.querySelector("#searchHint");
  const modes = {
    find: {
      label: "Từ khóa tìm kiếm",
      placeholder: "Tìm số hiệu, tên văn bản hoặc nội dung điều khoản",
      button: "Tìm kiếm",
      hint: "Bạn có thể tìm bằng số hiệu, tên văn bản hoặc một cụm từ trong điều khoản.",
    },
    ask: {
      label: "Câu hỏi cho Lexi",
      placeholder: "Ví dụ: Thời gian thử việc tối đa là bao lâu?",
      button: "Hỏi Lexi",
      hint: "Lexi trả lời kèm căn cứ trích từ văn bản để bạn đối chiếu. Thông tin chỉ để tham khảo.",
    },
  };
  const buttons = [...document.querySelectorAll("[data-search-mode]")];

  function setMode(mode) {
    const value = modes[mode] ? mode : "find";
    form.dataset.mode = value;
    for (const button of buttons) button.setAttribute("aria-pressed", String(button.dataset.searchMode === value));
    input.placeholder = modes[value].placeholder;
    input.type = value === "ask" ? "text" : "search";
    if (submit) submit.textContent = modes[value].button;
    if (label) label.textContent = modes[value].label;
    if (hint) hint.textContent = modes[value].hint;
  }

  for (const button of buttons) {
    button.addEventListener("click", () => {
      setMode(button.dataset.searchMode);
      input.focus();
    });
  }

  form.addEventListener("submit", (event) => {
    if (form.dataset.mode !== "ask") return;
    event.preventDefault();
    const question = input.value.trim();
    if (!question) { input.focus(); return; }
    input.value = "";
    document.dispatchEvent(new CustomEvent("lexi:ask", { detail: { question, submit: true } }));
  });

  // Thẻ chủ đề chỉ điền sẵn câu hỏi, để người dùng chỉnh hoặc chọn ngày trước khi gửi.
  for (const topic of document.querySelectorAll("[data-ask-question]")) {
    topic.addEventListener("click", () => {
      document.dispatchEvent(new CustomEvent("lexi:ask", { detail: { question: topic.dataset.askQuestion } }));
    });
  }

  setMode(form.dataset.mode);
})();
