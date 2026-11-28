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
      const targetScale = window.innerWidth <= 1120 ? 0.9 : window.innerWidth <= 1360 ? 0.95 : 1;
      heroIntroTl.fromTo(
        heroShowcase,
        {
          opacity: 0,
          y: 28,
          scale: tiltDesktop ? targetScale * 0.95 : 0.965,
          rotation: tiltDesktop ? 9.5 : 0,
          clipPath: "inset(7% 0% 0% 0% round 16px)",
        },
        {
          opacity: 1,
          y: 0,
          scale: tiltDesktop ? targetScale : 1,
          rotation: tiltDesktop ? 6 : 0,
          clipPath: "inset(0% 0% 0% 0% round 16px)",
          duration: 0.88,
          clearProps: "transform,clipPath",
        },
        0.16
      );
    }
    if (heroFoot) {
      // Giữ lối đi mascot luôn hiển thị ổn định, tránh xung đột opacity giữa intro và ScrollTrigger
      gsap.set(heroFoot, { clearProps: "opacity,transform" });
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

  // =========================================================================
  // LINH VẬT LEXI BƯỚC ĐI QUA LẠI SÁT CẠNH DƯỚI PANEL 1 (LẬT HƯỚNG MƯỢT)
  // =========================================================================
  const mascotTrack = document.getElementById("heroMascotTrack");
  const mascotActor = document.getElementById("heroMascotActor");
  const mascotVideo = document.getElementById("heroMascotVideo");
  const mascotShadow = document.getElementById("heroMascotShadow");
  const heroSection = document.getElementById("heroPanel");

  if (mascotTrack && mascotActor && mascotVideo && !reducedMotion()) {
    const EDGE_MARGIN = 22;
    const TURN_PAUSE_MIN = 0.75;
    const TURN_PAUSE_MAX = 1.35;
    const STRIDE_PERIOD = 0.54;

    let dir = 1; // +1: trái -> phải (hướng gốc video), -1: phải -> trái (lật ngang)
    let posX = -96;
    let initialized = false;
    let pauseLeft = 0;
    let lastTs = 0;
    let rafId = 0;
    let hovered = false;
    let retryCount = 0;

    // Bảo đảm thuộc tính muted/playsinline ở cấp property để trình duyệt luôn cho autoplay
    mascotVideo.muted = true;
    mascotVideo.defaultMuted = true;
    mascotVideo.playsInline = true;
    mascotVideo.loop = true;

    const getMetrics = () => {
      const trackW = mascotTrack.clientWidth || window.innerWidth;
      const actorW = mascotActor.offsetWidth || 118;
      // Tốc độ khớp tỉ lệ sải chân của linh vật để bước đi tự nhiên, không bị trượt
      const baseSpeed = Math.max(54, Math.min(84, actorW * 0.64));
      return { trackW, actorW, baseSpeed };
    };

    const isHeroInView = () => {
      if (!heroSection) return true;
      const rect = heroSection.getBoundingClientRect();
      return rect.bottom > 40 && rect.top < window.innerHeight - 20;
    };

    const markReady = () => {
      mascotActor.classList.add("is-ready");
    };

    const applyTransform = (x, facing, videoTime) => {
      const phase = (videoTime / STRIDE_PERIOD) * Math.PI * 2;
      // Nhún dọc vi mô & lực đạp nhịp bước chân
      const bobY = -Math.abs(Math.sin(phase)) * 1.6;
      const strideTilt = Math.sin(phase) * 0.75 * facing;
      mascotActor.style.transform = `translate3d(${x.toFixed(2)}px, ${bobY.toFixed(2)}px, 0)`;
      mascotVideo.style.transform = `scaleX(${facing}) rotate(${strideTilt.toFixed(2)}deg)`;
      if (mascotShadow) {
        const lift = Math.abs(Math.sin(phase));
        const sx = 1 - lift * 0.1;
        const op = 0.92 - lift * 0.24;
        mascotShadow.style.transform = `scaleX(${sx.toFixed(3)})`;
        mascotShadow.style.opacity = op.toFixed(3);
      }
    };

    const isPageVisible = () => (
      !document.hidden
      && !(mainTop && mainTop.hidden)
      && mascotTrack.offsetParent !== null
    );

    const ensurePlay = () => {
      if (!isPageVisible()) return;
      mascotVideo.muted = true;
      mascotVideo.playbackRate = hovered ? 0.72 : 1;
      if (mascotVideo.paused) {
        const p = mascotVideo.play();
        if (p && typeof p.catch === "function") p.catch(() => {});
      }
    };

    const step = (ts) => {
      rafId = 0;
      if (!isPageVisible()) {
        lastTs = 0;
        if (!mascotVideo.paused) mascotVideo.pause();
        return;
      }

      const { trackW, actorW, baseSpeed } = getMetrics();
      if (!initialized) {
        // Bắt đầu sát mép trái để linh vật bước vào ngay khi trang vừa hiển thị
        posX = -actorW * 0.65;
        initialized = true;
        applyTransform(posX, dir, 0);
      }

      const dt = lastTs ? Math.min(0.05, (ts - lastTs) / 1000) : 0;
      lastTs = ts;

      ensurePlay();

      if (mascotVideo.readyState >= 2 || mascotVideo.currentTime > 0) {
        markReady();
      }

      // Chỉ cập nhật bước chân khi Panel 1 trong khung nhìn; giữ video luôn chạy nhẹ để lướt lên/xuống hiện tức thì 0ms
      if (isHeroInView()) {
        if (pauseLeft > 0) {
          pauseLeft -= dt;
        } else if (!mascotVideo.paused && mascotVideo.readyState >= 2) {
          const rate = mascotVideo.playbackRate || 1;
          const phase = (mascotVideo.currentTime / STRIDE_PERIOD) * Math.PI * 2;
          // Nhịp đẩy chân nhẹ giúp bước chân có đà thật thay vì trượt đều vô hồn
          const cadenceFactor = 1 + Math.sin(phase * 2) * 0.08;
          posX += dir * baseSpeed * rate * cadenceFactor * dt;

          if (dir === 1 && posX > trackW + EDGE_MARGIN) {
            dir = -1;
            posX = trackW + EDGE_MARGIN;
            pauseLeft = TURN_PAUSE_MIN + Math.random() * (TURN_PAUSE_MAX - TURN_PAUSE_MIN);
          } else if (dir === -1 && posX < -actorW - EDGE_MARGIN) {
            dir = 1;
            posX = -actorW - EDGE_MARGIN;
            pauseLeft = TURN_PAUSE_MIN + Math.random() * (TURN_PAUSE_MAX - TURN_PAUSE_MIN);
          }
          applyTransform(posX, dir, mascotVideo.currentTime);
        }
      }

      rafId = window.requestAnimationFrame(step);
    };

    const startLoop = () => {
      if (!rafId && isPageVisible()) {
        lastTs = 0;
        rafId = window.requestAnimationFrame(step);
      }
    };

    const wakeMascot = () => {
      if (isPageVisible()) {
        ensurePlay();
        startLoop();
      } else if (!mascotVideo.paused) {
        mascotVideo.pause();
      }
    };

    for (const ev of ["loadedmetadata", "loadeddata", "canplay", "playing"]) {
      mascotVideo.addEventListener(ev, () => {
        markReady();
        wakeMascot();
      });
    }
    mascotVideo.addEventListener("error", () => {
      if (retryCount < 2) {
        retryCount += 1;
        setTimeout(() => {
          mascotVideo.load();
          wakeMascot();
        }, 600 * retryCount);
      }
    });
    if (mascotVideo.readyState >= 1) {
      markReady();
    }

    mascotActor.addEventListener("mouseenter", () => {
      hovered = true;
      mascotVideo.playbackRate = 0.72;
    });
    mascotActor.addEventListener("mouseleave", () => {
      hovered = false;
      mascotVideo.playbackRate = 1;
    });
    mascotActor.addEventListener("click", () => {
      const openBtn = document.querySelector("[data-open-chat]");
      if (openBtn) openBtn.click();
    });

    if (heroSection && "IntersectionObserver" in window) {
      const heroObs = new IntersectionObserver(() => wakeMascot(), { threshold: [0, 0.05, 0.2] });
      heroObs.observe(heroSection);
    }

    window.addEventListener("scroll", wakeMascot, { passive: true });
    window.addEventListener("hashchange", () => setTimeout(wakeMascot, 80));
    window.addEventListener("pageshow", wakeMascot);
    window.addEventListener("focus", wakeMascot);
    document.addEventListener("visibilitychange", wakeMascot);

    if (mainTop) {
      const mascotTopObs = new MutationObserver(() => {
        requestAnimationFrame(wakeMascot);
      });
      mascotTopObs.observe(mainTop, { attributes: true, attributeFilter: ["hidden"] });
    }

    window.addEventListener("resize", () => {
      const { trackW, actorW } = getMetrics();
      if (posX > trackW + EDGE_MARGIN) posX = trackW + EDGE_MARGIN;
      if (posX < -actorW - EDGE_MARGIN) posX = -actorW - EDGE_MARGIN;
      wakeMascot();
    });

    wakeMascot();
  }

  // =========================================================================
  // LINH VẬT LEXI TRONG HỎI LEXI: NGỒI CHÀO MỪNG -> NHẢY PARABOL XUỐNG BÊN PHẢI KHUNG NHẬP LIỆU
  // =========================================================================
  const chatPanelEl = document.getElementById("chatPanel");
  const chatBodyEl = document.getElementById("chatBody");
  const chatFormEl = document.getElementById("chatForm");
  const chatInputEl = document.getElementById("chatInput");
  const suggestionsEl = document.getElementById("suggestions");
  const welcomeMascotSlot = document.getElementById("welcomeMascotSlot");
  const composerMascotSlot = document.getElementById("composerMascotSlot");
  const chatMascotUnit = document.getElementById("chatMascotUnit");
  const chatMascotVideo = document.getElementById("chatMascotVideo");

  if (chatPanelEl && welcomeMascotSlot && composerMascotSlot && chatMascotUnit && chatMascotVideo) {
    let currentDock = "welcome";
    let lastWelcomeRect = null;
    let jumpAnim = null;

    const snapshotWelcomeRect = () => {
      if (currentDock !== "welcome") return;
      if (chatPanelEl.hidden) return;
      const rect = chatMascotUnit.getBoundingClientRect();
      if (rect.width > 10 && rect.height > 10) {
        lastWelcomeRect = {
          left: rect.left,
          top: rect.top,
          width: rect.width,
          height: rect.height,
        };
      }
    };

    const syncChatMascotPlayback = () => {
      const shouldPlay = !chatPanelEl.hidden && !document.hidden && !reducedMotion();
      if (shouldPlay) {
        if (chatMascotVideo.paused) {
          const p = chatMascotVideo.play();
          if (p && typeof p.catch === "function") p.catch(() => {});
        }
      } else if (!chatMascotVideo.paused) {
        chatMascotVideo.pause();
      }
    };

    const runParabolicJump = (fromRect, toRect, toComposer) => {
      if (!fromRect || !toRect || toRect.width < 10 || fromRect.width < 10) return;
      if (reducedMotion()) return;
      if (jumpAnim) {
        if (typeof jumpAnim.kill === "function") jumpAnim.kill();
        else if (typeof jumpAnim.cancel === "function") jumpAnim.cancel();
        jumpAnim = null;
      }

      const fromCx = fromRect.left + fromRect.width / 2;
      const fromCy = fromRect.top + fromRect.height / 2;
      const toCx = toRect.left + toRect.width / 2;
      const toCy = toRect.top + toRect.height / 2;
      const dx = fromCx - toCx;
      const dy = fromCy - toCy;
      const startScale = fromRect.width / toRect.width;
      const peakY = Math.min(dy, 0) - (toComposer ? 96 : 72);
      const midX = dx * 0.45;
      const midScale = (startScale + 1) * 0.52;
      const tiltDir = dx < 0 ? 1 : -1;

      if (gsap) {
        const tl = gsap.timeline({
          onComplete: () => {
            gsap.set(chatMascotUnit, { clearProps: "transform" });
            jumpAnim = null;
          },
        });
        tl.set(chatMascotUnit, { x: dx, y: dy, scaleX: startScale, scaleY: startScale, rotation: 0 });
        // 1. Nhún lấy đà
        tl.to(chatMascotUnit, {
          scaleX: startScale * 1.12,
          scaleY: startScale * 0.84,
          y: dy + 6,
          duration: 0.11,
          ease: "power2.in",
        });
        // 2. Bật nhảy vòng cung parabol
        tl.to(
          chatMascotUnit,
          {
            x: 0,
            duration: 0.56,
            ease: "power1.inOut",
          },
          "hop"
        );
        tl.to(
          chatMascotUnit,
          {
            y: peakY,
            scaleX: midScale * 0.94,
            scaleY: midScale * 1.08,
            rotation: 10 * tiltDir,
            duration: 0.27,
            ease: "power2.out",
          },
          "hop"
        );
        tl.to(
          chatMascotUnit,
          {
            y: 0,
            scaleX: 0.96,
            scaleY: 1.06,
            rotation: -5 * tiltDir,
            duration: 0.29,
            ease: "power2.in",
          },
          "hop+=0.27"
        );
        // 3. Tiếp đất đàn hồi nhẹ nhàng
        tl.to(chatMascotUnit, {
          scaleX: 1.15,
          scaleY: 0.83,
          rotation: 0,
          duration: 0.09,
          ease: "power2.out",
        });
        tl.to(chatMascotUnit, {
          scaleX: 1,
          scaleY: 1,
          duration: 0.24,
          ease: "back.out(2.4)",
        });
        jumpAnim = tl;
      } else if (typeof chatMascotUnit.animate === "function") {
        jumpAnim = chatMascotUnit.animate(
          [
            {
              transform: `translate3d(${dx}px, ${dy}px, 0) scale(${startScale}, ${startScale}) rotate(0deg)`,
              offset: 0,
            },
            {
              transform: `translate3d(${dx}px, ${dy + 6}px, 0) scale(${startScale * 1.12}, ${startScale * 0.84}) rotate(0deg)`,
              offset: 0.13,
            },
            {
              transform: `translate3d(${midX}px, ${peakY}px, 0) scale(${midScale * 0.94}, ${midScale * 1.08}) rotate(${10 * tiltDir}deg)`,
              offset: 0.48,
            },
            {
              transform: `translate3d(0px, 0px, 0) scale(0.96, 1.06) rotate(${-5 * tiltDir}deg)`,
              offset: 0.78,
            },
            {
              transform: "translate3d(0px, 2px, 0) scale(1.14, 0.84) rotate(0deg)",
              offset: 0.88,
            },
            {
              transform: "translate3d(0px, 0px, 0) scale(1, 1) rotate(0deg)",
              offset: 1,
            },
          ],
          { duration: 860, easing: "cubic-bezier(.22, 1, .36, 1)" }
        );
      }
    };

    const syncChatMascotDock = (animateJump = true) => {
      const hasMessages = Boolean(chatBodyEl && chatBodyEl.querySelector(".message"));
      const isEmpty = chatPanelEl.dataset.empty !== "false" && !hasMessages;
      const targetDock = isEmpty ? "welcome" : "composer";

      if (targetDock === currentDock) {
        if (targetDock === "welcome" && chatMascotUnit.parentElement !== welcomeMascotSlot) {
          welcomeMascotSlot.append(chatMascotUnit);
        } else if (targetDock === "composer" && chatMascotUnit.parentElement !== composerMascotSlot) {
          composerMascotSlot.append(chatMascotUnit);
        }
        syncChatMascotPlayback();
        if (targetDock === "welcome") requestAnimationFrame(snapshotWelcomeRect);
        return;
      }

      let fromRect = null;
      if (animateJump && !chatPanelEl.hidden) {
        const liveRect = chatMascotUnit.getBoundingClientRect();
        if (liveRect.width > 10 && liveRect.height > 10) {
          fromRect = liveRect;
        } else if (currentDock === "welcome" && lastWelcomeRect) {
          fromRect = lastWelcomeRect;
        }
      }

      currentDock = targetDock;
      if (targetDock === "composer") {
        composerMascotSlot.append(chatMascotUnit);
      } else {
        welcomeMascotSlot.append(chatMascotUnit);
      }

      syncChatMascotPlayback();

      if (animateJump && fromRect && !chatPanelEl.hidden) {
        const toRect = chatMascotUnit.getBoundingClientRect();
        runParabolicJump(fromRect, toRect, targetDock === "composer");
      }

      if (targetDock === "welcome") {
        requestAnimationFrame(snapshotWelcomeRect);
      } else {
        lastWelcomeRect = null;
      }
    };

    // Chụp tọa độ trước khi home.js xóa #chatWelcome lúc người dùng gửi câu hỏi đầu tiên
    if (chatFormEl) {
      chatFormEl.addEventListener("submit", snapshotWelcomeRect, { capture: true });
    }
    if (chatInputEl) {
      chatInputEl.addEventListener(
        "keydown",
        (event) => {
          if (event.key === "Enter" && !event.shiftKey) snapshotWelcomeRect();
        },
        { capture: true }
      );
    }
    if (suggestionsEl) {
      suggestionsEl.addEventListener("click", snapshotWelcomeRect, { capture: true });
    }

    const chatPanelObs = new MutationObserver(() => {
      syncChatMascotDock(true);
    });
    chatPanelObs.observe(chatPanelEl, {
      attributes: true,
      attributeFilter: ["data-empty", "hidden", "data-mode"],
    });

    document.addEventListener("visibilitychange", syncChatMascotPlayback);
    window.addEventListener("resize", snapshotWelcomeRect);

    syncChatMascotDock(false);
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
