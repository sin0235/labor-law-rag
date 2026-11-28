(() => {
  const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const Motion = window.Motion;
  const gsap = window.gsap;
  const ScrollTrigger = window.ScrollTrigger;
  const ScrollToPlugin = window.ScrollToPlugin;
  const EASE_OUT = [0.22, 1, 0.36, 1];
  const NAV_HEIGHT = 69;

  const mainTop = document.getElementById("top");
  const rail = document.getElementById("panelRail");
  const progressBar = document.getElementById("scrollProgressBar");
  const panelIds = ["heroPanel", "stagesSection", "catalogPanel"];
  const panels = panelIds.map((id) => document.getElementById(id)).filter(Boolean);

  const isDesktopSnap = () => (
    window.innerWidth >= 961
    && window.innerHeight >= 620
    && !reducedMotion()
    && Boolean(mainTop && !mainTop.hidden)
  );

  const setActivePanelDot = (activeId) => {
    if (!rail) return;
    for (const dot of rail.querySelectorAll("[data-panel-target]")) {
      const isCurrent = dot.dataset.panelTarget === activeId;
      dot.classList.toggle("is-active", isCurrent);
      dot.setAttribute("aria-current", isCurrent ? "true" : "false");
    }
  };

  // =========================================================================
  // HIỆU ỨNG CHUYỂN PANEL CINEMATIC BẰNG GSAP + SCROLLTRIGGER + SCROLLTOPLUGIN
  // =========================================================================
  if (gsap && ScrollTrigger && ScrollToPlugin && mainTop && panels.length >= 2 && !reducedMotion()) {
    gsap.registerPlugin(ScrollTrigger, ScrollToPlugin);
    document.documentElement.classList.add("lx-gsap-panels");

    const panelTop = (panel) => {
      if (!panel) return 0;
      if (panel.id === "heroPanel") return 0;
      return Math.max(0, Math.round(panel.getBoundingClientRect().top + window.scrollY - NAV_HEIGHT));
    };

    let currentIndex = 0;
    let isAnimatingScroll = false;
    let cooldownTimer = null;
    let scrollTween = null;

    const unlockAfterCooldown = (ms = 180) => {
      if (cooldownTimer) clearTimeout(cooldownTimer);
      cooldownTimer = setTimeout(() => { isAnimatingScroll = false; }, ms);
    };

    const goToPanel = (index) => {
      const clamped = Math.max(0, Math.min(panels.length - 1, index));
      const target = panels[clamped];
      if (!target) return;
      currentIndex = clamped;
      setActivePanelDot(target.id);
      isAnimatingScroll = true;
      if (scrollTween) scrollTween.kill();
      scrollTween = gsap.to(window, {
        duration: 0.88,
        scrollTo: { y: panelTop(target), autoKill: false },
        ease: "power3.inOut",
        onComplete: () => unlockAfterCooldown(160),
        onInterrupt: () => unlockAfterCooldown(120),
      });
    };

    // 1. Thanh tiến độ đọc mảnh chạy mượt theo toàn trang
    if (progressBar) {
      gsap.to(progressBar, {
        scaleX: 1,
        ease: "none",
        scrollTrigger: {
          trigger: mainTop,
          start: "top top",
          end: "bottom bottom",
          scrub: 0.2,
        },
      });
    }

    // 2. Panel 1: Hiệu ứng mở màn giàu chiều sâu + scrub thu nhẹ khi lướt xuống Panel 2
    const heroPanel = panels[0];
    const heroCopyItems = heroPanel.querySelectorAll(
      ".hero-kicker, #heroTitle, .hero-intro, .portal-search, .hero-chips, .hero-quick-docs"
    );
    const heroShowcase = heroPanel.querySelector(".hero-showcase");
    const heroFoot = heroPanel.querySelector(".hero-foot-strip");

    const heroIntroTl = gsap.timeline({ defaults: { ease: "power3.out" } });
    if (heroCopyItems.length) {
      heroIntroTl.fromTo(
        heroCopyItems,
        { opacity: 0, y: 22 },
        { opacity: 1, y: 0, duration: 0.68, stagger: 0.06, clearProps: "transform" },
        0.05
      );
    }
    if (heroShowcase) {
      const tiltDesktop = window.innerWidth > 960;
      const targetScale = window.innerWidth <= 1120 ? 0.86 : window.innerWidth <= 1360 ? 0.93 : 1;
      heroIntroTl.fromTo(
        heroShowcase,
        {
          opacity: 0,
          y: 28,
          scale: tiltDesktop ? targetScale * 0.95 : 0.965,
          rotation: tiltDesktop ? 16 : 0,
          clipPath: "inset(7% 0% 0% 0% round 16px)",
        },
        {
          opacity: 1,
          y: 0,
          scale: tiltDesktop ? targetScale : 1,
          rotation: tiltDesktop ? 12.5 : 0,
          clipPath: "inset(0% 0% 0% 0% round 16px)",
          duration: 0.88,
          clearProps: "transform,clipPath",
        },
        0.16
      );
    }
    if (heroFoot) {
      heroIntroTl.fromTo(
        heroFoot,
        { opacity: 0, y: 14 },
        { opacity: 1, y: 0, duration: 0.55, clearProps: "transform" },
        0.34
      );
    }

    const heroStage = heroPanel.querySelector(".hero-stage");
    if (heroStage) {
      gsap.to(heroStage, {
        y: -44,
        scale: 0.96,
        opacity: 0.25,
        ease: "none",
        scrollTrigger: {
          trigger: heroPanel,
          start: "top top",
          end: "bottom top",
          scrub: true,
        },
      });
    }
    if (heroFoot) {
      gsap.to(heroFoot, {
        opacity: 0,
        y: -14,
        ease: "none",
        scrollTrigger: {
          trigger: heroPanel,
          start: "top top",
          end: "45% top",
          scrub: true,
        },
      });
    }

    // 3. Panel 2: Mở rèm khung video 16:9 + 5 thẻ giai đoạn bung nhịp sóng 3D nhẹ + scrub khi rời cảnh
    const stagesPanel = panels[1];
    if (stagesPanel) {
      const introBits = stagesPanel.querySelectorAll(
        ".stages-intro-col .section-eyebrow, #stagesTitle, .stages-lead, .stages-intro-actions, .stages-highlights"
      );
      const videoFrame = stagesPanel.querySelector(".stages-video-frame");
      const stageCards = stagesPanel.querySelectorAll(".stage");

      const stagesTl = gsap.timeline({
        paused: true,
        defaults: { ease: "power3.out" },
      });
      if (introBits.length) {
        stagesTl.fromTo(
          introBits,
          { opacity: 0, y: 24 },
          { opacity: 1, y: 0, duration: 0.62, stagger: 0.055, clearProps: "transform" },
          0
        );
      }
      if (videoFrame) {
        stagesTl.fromTo(
          videoFrame,
          { opacity: 0, y: 26, scale: 0.96 },
          {
            opacity: 1,
            y: 0,
            scale: 1,
            duration: 0.82,
            clearProps: "transform",
          },
          0.1
        );
      }
      if (stageCards.length) {
        stagesTl.fromTo(
          stageCards,
          { opacity: 0, y: 34, scale: 0.96 },
          { opacity: 1, y: 0, scale: 1, duration: 0.6, stagger: 0.065, clearProps: "transform" },
          0.2
        );
      }

      ScrollTrigger.create({
        trigger: stagesPanel,
        start: "top 72%",
        end: "bottom 25%",
        onEnter: () => stagesTl.restart(),
        onEnterBack: () => stagesTl.restart(),
      });

      const stagesShell = stagesPanel.querySelector(".stages-shell");
      if (stagesShell) {
        gsap.to(stagesShell, {
          y: -34,
          scale: 0.968,
          opacity: 0.3,
          ease: "none",
          scrollTrigger: {
            trigger: stagesPanel,
            start: "top top",
            end: "bottom top",
            scrub: true,
          },
        });
      }
    }

    // 4. Panel 3: Bộ lọc 4x2 và khung danh mục trồi lên mượt mà
    const catalogPanel = panels[2];
    if (catalogPanel) {
      const catHead = catalogPanel.querySelector(".section-title-row > div:first-child");
      const filterItems = catalogPanel.querySelectorAll("#catalogFilters > *");
      const catBox = catalogPanel.querySelector(".catalog-box");

      const catTl = gsap.timeline({ paused: true, defaults: { ease: "power3.out" } });
      if (catHead) {
        catTl.fromTo(
          catHead,
          { opacity: 0, y: 20 },
          { opacity: 1, y: 0, duration: 0.55, clearProps: "transform" },
          0
        );
      }
      if (filterItems.length) {
        catTl.fromTo(
          filterItems,
          { opacity: 0, y: 16 },
          { opacity: 1, y: 0, duration: 0.44, stagger: 0.032, clearProps: "transform" },
          0.08
        );
      }
      if (catBox) {
        catTl.fromTo(
          catBox,
          { opacity: 0, y: 24 },
          { opacity: 1, y: 0, duration: 0.6, clearProps: "transform" },
          0.18
        );
      }

      ScrollTrigger.create({
        trigger: catalogPanel,
        start: "top 75%",
        onEnter: () => catTl.restart(),
      });
    }

    // 5. Đồng bộ active dot trên Panel Rail theo ScrollTrigger
    panels.forEach((panel, idx) => {
      ScrollTrigger.create({
        trigger: panel,
        start: "top 52%",
        end: "bottom 48%",
        onEnter: () => {
          currentIndex = idx;
          setActivePanelDot(panel.id);
        },
        onEnterBack: () => {
          currentIndex = idx;
          setActivePanelDot(panel.id);
        },
      });
    });

    // 6. Điều khiển lăn chuột thông minh: Panel 1 <-> Panel 2 <-> đầu Panel 3 mượt như nhung,
    //    trong khi bên trong Panel 3 vẫn cuộn hoàn toàn tự do qua danh sách văn bản.
    const canInterceptEvent = (eventTarget) => {
      if (!isDesktopSnap()) return false;
      if (document.querySelector("dialog[open]")) return false;
      const chatPanel = document.getElementById("chatPanel");
      if (chatPanel && !chatPanel.hidden && eventTarget && chatPanel.contains(eventTarget)) {
        return false;
      }
      if (chatPanel && !chatPanel.hidden && chatPanel.dataset.mode === "page") return false;
      const tag = eventTarget?.tagName?.toLowerCase() || "";
      if (["input", "textarea", "select", "option"].includes(tag)) return false;
      return true;
    };

    const detectCurrentPanelIndex = () => {
      const y = window.scrollY;
      const p2 = panelTop(panels[1]);
      const p3 = panels[2] ? panelTop(panels[2]) : Infinity;
      if (y < p2 * 0.6) return 0;
      if (y < p3 - 60) return 1;
      return 2;
    };

    window.addEventListener(
      "wheel",
      (event) => {
        if (event.ctrlKey || event.metaKey) return;
        if (!canInterceptEvent(event.target)) return;
        if (Math.abs(event.deltaY) < 10) return;

        if (isAnimatingScroll) {
          event.preventDefault();
          return;
        }

        const dir = event.deltaY > 0 ? 1 : -1;
        const idx = detectCurrentPanelIndex();
        const p3Top = panels[2] ? panelTop(panels[2]) : Infinity;

        if (idx === 0) {
          if (dir > 0) {
            event.preventDefault();
            goToPanel(1);
          }
          return;
        }
        if (idx === 1) {
          event.preventDefault();
          goToPanel(dir > 0 ? 2 : 0);
          return;
        }
        // Ở Panel 3: chỉ bắt lăn lên khi đang nằm sát mép trên Panel 3; cuộn xuống hoặc cuộn bên trong hoàn toàn tự do
        if (idx === 2 && dir < 0 && window.scrollY <= p3Top + 14) {
          event.preventDefault();
          goToPanel(1);
        }
      },
      { passive: false }
    );

    // 7. Phím PageDown / PageUp & click dot trên Panel Rail / link neo nội bộ
    window.addEventListener("keydown", (event) => {
      if (!["PageDown", "PageUp"].includes(event.key)) return;
      if (!canInterceptEvent(document.activeElement)) return;
      const dir = event.key === "PageDown" ? 1 : -1;
      const idx = detectCurrentPanelIndex();
      const p3Top = panels[2] ? panelTop(panels[2]) : Infinity;
      if (idx === 0 && dir > 0) {
        event.preventDefault();
        goToPanel(1);
      } else if (idx === 1) {
        event.preventDefault();
        goToPanel(dir > 0 ? 2 : 0);
      } else if (idx === 2 && dir < 0 && window.scrollY <= p3Top + 14) {
        event.preventDefault();
        goToPanel(1);
      }
    });

    if (rail) {
      for (const dot of rail.querySelectorAll("[data-panel-target]")) {
        dot.addEventListener("click", () => {
          const idx = panelIds.indexOf(dot.dataset.panelTarget || "");
          if (idx >= 0) goToPanel(idx);
        });
      }
    }

    for (const anchor of document.querySelectorAll('a[href="#stagesSection"], a[href="#documents"], a[href="#top"]')) {
      anchor.addEventListener("click", (event) => {
        if (!isDesktopSnap()) return;
        const href = anchor.getAttribute("href");
        if (href === "#top") {
          event.preventDefault();
          goToPanel(0);
        } else if (href === "#stagesSection") {
          event.preventDefault();
          goToPanel(1);
        } else if (href === "#documents") {
          event.preventDefault();
          goToPanel(2);
        }
      });
    }

    const syncRailVisibility = () => {
      if (rail) rail.hidden = Boolean(mainTop.hidden);
      if (!mainTop.hidden) ScrollTrigger.refresh();
    };
    syncRailVisibility();
    const topVisibilityObserver = new MutationObserver(syncRailVisibility);
    topVisibilityObserver.observe(mainTop, { attributes: true, attributeFilter: ["hidden"] });
  } else if (Motion && !reducedMotion()) {
    const hero = document.querySelector(".hero-inner");
    if (hero) {
      Motion.animate(
        hero.children,
        { opacity: [0.45, 1], y: [14, 0] },
        { duration: 0.58, delay: Motion.stagger(0.09), ease: EASE_OUT }
      );
    }
    if (rail && mainTop) {
      for (const dot of rail.querySelectorAll("[data-panel-target]")) {
        dot.addEventListener("click", () => {
          const target = document.getElementById(dot.dataset.panelTarget || "");
          target?.scrollIntoView({ behavior: "smooth", block: "start" });
        });
      }
    }
  }

  // Hiệu ứng mượt cho danh sách động & tin nhắn chat (giữ Motion nhẹ cho cả trang đọc văn bản)
  if (!Motion) return;
  const { animate } = Motion;
  const active = new Map();
  const regions = ["catalogList", "readingContent", "comparePanel", "graphPanel", "panelContent", "panelCompare", "panelGraph"];
  const observer = new MutationObserver((changes) => {
    if (reducedMotion()) return;
    for (const host of new Set(changes.map((change) => change.target))) {
      if (!regions.includes(host.id) || host.hidden || !host.getClientRects().length) continue;
      active.get(host)?.stop();
      active.set(host, animate(host, { opacity: [0.65, 1], y: [6, 0] }, { duration: 0.28, ease: EASE_OUT }));
    }
  });
  for (const id of regions) {
    const host = document.getElementById(id);
    if (host) observer.observe(host, { childList: true, attributes: true, attributeFilter: ["hidden"] });
  }
  const chatBody = document.getElementById("chatBody");
  if (chatBody) {
    const chatObserver = new MutationObserver((changes) => {
      if (reducedMotion()) return;
      for (const change of changes) {
        for (const node of change.addedNodes) {
          if (node.nodeType !== 1 || !node.classList?.contains("message")) continue;
          animate(node, { opacity: [0, 1], y: [10, 0] }, { duration: 0.26, ease: EASE_OUT });
        }
      }
    });
    chatObserver.observe(chatBody, { childList: true });
  }
})();
