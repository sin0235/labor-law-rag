(() => {
  const svg = document.querySelector(".hero-ribbons");
  if (!svg) return;
  const hero = svg.closest(".portal-hero");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const sheen = svg.querySelector("#silkSheen");
  const ns = "http://www.w3.org/2000/svg";
  const make = (tag, attributes) => {
    const node = document.createElementNS(ns, tag);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
    return node;
  };
  const ribbons = [
    { points: [[120, 520], [620, 500], [650, -80], [1580, 220]], width: 29, phase: 2.2, opacity: .46 },
    { points: [[340, 510], [900, 300], [830, -40], [1580, 420]], width: 19, phase: 4.1, opacity: .74 },
    { points: [[520, 490], [1000, 610], [750, -200], [1620, 80]], width: 12, phase: .5, opacity: .62 },
  ].map((ribbon) => {
    const group = make("g", { class: "silk-ribbon", opacity: ribbon.opacity });
    const face = make("path", { fill: "url(#silkFace)" });
    const fold = make("path", { fill: "url(#silkFold)" });
    const gleam = make("path", { fill: "url(#silkSheen)" });
    const rim = make("path", { stroke: "url(#silkRim)", "stroke-width": .7 });
    const seam = make("path", { stroke: "url(#silkRim)", "stroke-width": .4, opacity: .28 });
    group.append(face, fold, gleam, rim, seam);
    svg.append(group);
    return { ...ribbon, face, fold, gleam, rim, seam };
  });
  let time = 0;
  let previous = null;
  let painted = null;
  let frame = null;
  let visible = true;
  const line = (points) => points.map(([x, y], index) => `${index ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const surface = (a, b) => `${line(a)} ${line([...b].reverse()).replace(/^M/, "L")} Z`;

  function draw() {
    sheen?.setAttribute("cx", `${62 + Math.sin(time * .32) * 24}%`);
    for (const ribbon of ribbons) {
      const phase = time * .43 + ribbon.phase;
      const points = ribbon.points.map(([x, y], index) => [x, y + (index === 1 || index === 2 ? Math.sin(phase + index * 1.7) * 55 : Math.sin(phase) * 14)]);
      const top = [], center = [], bottom = [];
      for (let i = 0; i <= 80; i += 1) {
        const t = i / 80, s = 1 - t;
        const x = s ** 3 * points[0][0] + 3 * s ** 2 * t * points[1][0] + 3 * s * t ** 2 * points[2][0] + t ** 3 * points[3][0];
        const y = s ** 3 * points[0][1] + 3 * s ** 2 * t * points[1][1] + 3 * s * t ** 2 * points[2][1] + t ** 3 * points[3][1];
        const dx = 3 * s ** 2 * (points[1][0] - points[0][0]) + 6 * s * t * (points[2][0] - points[1][0]) + 3 * t ** 2 * (points[3][0] - points[2][0]);
        const dy = 3 * s ** 2 * (points[1][1] - points[0][1]) + 6 * s * t * (points[2][1] - points[1][1]) + 3 * t ** 2 * (points[3][1] - points[2][1]);
        const length = Math.hypot(dx, dy) || 1;
        const twist = Math.cos(t * Math.PI * 1.7 + phase * .5);
        const width = ribbon.width * (.16 + .84 * Math.abs(twist)) * Math.sin(Math.PI * t) ** .45;
        const nx = -dy / length, ny = dx / length;
        top.push([x + nx * width, y + ny * width]);
        center.push([x + nx * width * twist * .28, y + ny * width * twist * .28]);
        bottom.push([x - nx * width, y - ny * width]);
      }
      ribbon.face.setAttribute("d", surface(top, center));
      ribbon.fold.setAttribute("d", surface(center, bottom));
      ribbon.gleam.setAttribute("d", surface(top, bottom));
      ribbon.rim.setAttribute("d", line(top));
      ribbon.seam.setAttribute("d", line(center));
    }
  }
  function tick(timestamp) {
    if (previous !== null) time += Math.min((timestamp - previous) / 1000, .05);
    previous = timestamp;
    if (painted === null || timestamp - painted >= 1000 / 30) {
      draw();
      painted = timestamp;
    }
    frame = requestAnimationFrame(tick);
  }
  function sync() {
    if (frame !== null) cancelAnimationFrame(frame);
    frame = null;
    previous = null;
    painted = null;
    if (!reduced.matches && !document.hidden && visible) frame = requestAnimationFrame(tick);
    else draw();
  }
  draw();
  svg.querySelector(".ribbon-fallback")?.remove();
  reduced.addEventListener("change", sync);
  document.addEventListener("visibilitychange", sync);
  new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; sync(); }).observe(hero);
  sync();
})();
