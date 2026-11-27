// Chọn nền sáng/tối. Chạy trong <head> để đặt nền trước khi trang hiện, tránh nháy màu.
// Chưa chọn thì theo hệ điều hành; lựa chọn chỉ lưu trong trình duyệt này.
(() => {
  const key = "lexi.theme.v1";
  const root = document.documentElement;
  const read = () => {
    try {
      const value = localStorage.getItem(key);
      return value === "light" || value === "dark" ? value : null;
    } catch {
      return null;
    }
  };
  const systemDark = () => typeof matchMedia === "function" && matchMedia("(prefers-color-scheme: dark)").matches;
  const current = () => root.dataset.theme || (systemDark() ? "dark" : "light");

  const stored = read();
  if (stored) root.dataset.theme = stored;

  function label(button) {
    const dark = current() === "dark";
    button.setAttribute("aria-pressed", String(dark));
    button.setAttribute("aria-label", dark ? "Chuyển sang nền sáng" : "Chuyển sang nền tối");
    button.title = dark ? "Nền sáng" : "Nền tối";
  }

  function wire() {
    for (const button of document.querySelectorAll("[data-theme-toggle]")) {
      label(button);
      button.addEventListener("click", () => {
        const next = current() === "dark" ? "light" : "dark";
        root.dataset.theme = next;
        try { localStorage.setItem(key, next); } catch {}
        for (const item of document.querySelectorAll("[data-theme-toggle]")) label(item);
      });
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", wire);
  else wire();
})();
