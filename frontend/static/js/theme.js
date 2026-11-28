// Chuyển giao diện sáng/tối. Nạp trong <head> để áp chế độ trước khi trang vẽ.
// Thứ tự ưu tiên: lựa chọn đã lưu của người dùng, sau đó là cài đặt của hệ điều hành.
(() => {
  const KEY = "lexi.theme";
  const root = document.documentElement;
  const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  const saved = () => {
    try {
      const value = window.localStorage.getItem(KEY);
      return value === "dark" || value === "light" ? value : null;
    } catch {
      return null;
    }
  };
  const save = (value) => {
    try {
      window.localStorage.setItem(KEY, value);
    } catch {
      // Trình duyệt chặn lưu trữ: chế độ chỉ giữ trong phiên hiện tại.
    }
  };
  const preferred = () => saved() || (media && media.matches ? "dark" : "light");
  const sync = () => {
    const dark = root.dataset.theme === "dark";
    const label = dark ? "Chuyển sang giao diện sáng" : "Chuyển sang giao diện tối";
    for (const button of document.querySelectorAll("[data-theme-toggle]")) {
      button.setAttribute("aria-pressed", String(dark));
      button.setAttribute("aria-label", label);
      button.title = label;
    }
  };
  const apply = (value) => {
    root.dataset.theme = value;
    sync();
  };

  apply(preferred());
  if (media && media.addEventListener) media.addEventListener("change", () => saved() || apply(preferred()));
  document.addEventListener("DOMContentLoaded", sync);
  document.addEventListener("click", (event) => {
    const button = event.target.closest && event.target.closest("[data-theme-toggle]");
    if (!button) return;
    const next = root.dataset.theme === "dark" ? "light" : "dark";
    save(next);
    apply(next);
  });
})();
