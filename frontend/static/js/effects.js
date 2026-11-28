(() => {
  if (!window.Motion || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const { animate, stagger } = window.Motion;
  const hero = document.querySelector(".hero-inner");
  if (hero) animate(hero.children, { opacity: [.5, 1], y: [10, 0] }, { duration: .55, delay: stagger(.08), ease: [.22, 1, .36, 1] });
  const active = new Map();
  const regions = ["catalogList", "readingContent", "comparePanel", "graphPanel", "panelContent", "panelCompare", "panelGraph"];
  const observer = new MutationObserver((changes) => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    for (const host of new Set(changes.map((change) => change.target))) {
      if (!regions.includes(host.id) || host.hidden || !host.getClientRects().length) continue;
      active.get(host)?.stop();
      active.set(host, animate(host, { opacity: [.65, 1], y: [6, 0] }, { duration: .28, ease: [.22, 1, .36, 1] }));
    }
  });
  for (const id of regions) {
    const host = document.getElementById(id);
    if (host) observer.observe(host, { childList: true, attributes: true, attributeFilter: ["hidden"] });
  }
  const chatBody = document.getElementById("chatBody");
  if (chatBody) {
    const chatObserver = new MutationObserver((changes) => {
      if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      for (const change of changes) {
        for (const node of change.addedNodes) {
          if (node.nodeType !== 1 || !node.classList?.contains("message")) continue;
          animate(node, { opacity: [0, 1], y: [10, 0] }, { duration: .26, ease: [.22, 1, .36, 1] });
        }
      }
    });
    chatObserver.observe(chatBody, { childList: true });
  }
})();
