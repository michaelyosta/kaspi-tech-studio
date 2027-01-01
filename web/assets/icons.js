export const SVG_PATHS = {
  index: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V20h14V9.5"/>',
  monitors: '<rect x="2" y="4" width="20" height="13" rx="2"/><path d="M8 21h8M12 17v4"/>',
  cpus: '<rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
  gpus: '<rect x="2" y="6" width="20" height="11" rx="2"/><circle cx="8" cy="11.5" r="2.2"/><circle cx="15.5" cy="11.5" r="2.2"/><path d="M6 17v3M10 17v3"/>',
  motherboards: '<rect x="3" y="3" width="18" height="18" rx="2"/><rect x="7" y="7" width="5" height="5" rx="1"/><path d="M16 7v4M16 14v3M7 16h5"/>',
  ram: '<rect x="2" y="7" width="20" height="9" rx="1.5"/><path d="M6 10.5v2M10 10.5v2M14 10.5v2M18 10.5v2M6 16v2.5M12 16v2.5M18 16v2.5"/>',
  ssds: '<rect x="3" y="7" width="18" height="10" rx="2"/><path d="M7 11h4M7 13.5h2M16 10.5v3"/>',
  hdds: '<rect x="4" y="3" width="16" height="18" rx="2"/><circle cx="12" cy="10" r="4"/><circle cx="12" cy="10" r="1"/><path d="M8 17h8"/>',
  psu: '<path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z"/>',
  coolers: '<circle cx="12" cy="12" r="2"/><path d="M12 10V4a3 3 0 0 1 3 3c0 2-1.5 3-3 3ZM14 12h6a3 3 0 0 1-3 3c-2 0-3-1.5-3-3ZM12 14v6a3 3 0 0 1-3-3c0-2 1.5-3 3-3ZM10 12H4a3 3 0 0 1 3-3c2 0 3 1.5 3 3Z"/>',
  cases: '<rect x="6" y="2" width="12" height="20" rx="2"/><path d="M10 6h4"/><circle cx="12" cy="15" r="2.5"/>',
  laptops: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M2 20h20"/>',
  smartphones: '<rect x="6" y="2" width="12" height="20" rx="2"/><path d="M11 18h2"/>',
  tablets: '<rect x="4" y="2" width="16" height="20" rx="2"/><path d="M11 18h2"/>',
  tvs: '<rect x="2" y="4" width="20" height="13" rx="2"/><path d="M7 21h10M9 17l-1 4M15 17l1 4"/>',
  tv_boxes: '<rect x="2" y="5" width="20" height="12" rx="2"/><path d="M7 21h10M12 17v4"/><path d="m10 8 4 2.5-4 2.5V8Z"/>',
  mice: '<rect x="6" y="3" width="12" height="18" rx="6"/><path d="M12 7v4"/>',
  keyboards: '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>',
  headphones: '<path d="M4 14v-2a8 8 0 0 1 16 0v2"/><rect x="3" y="13" width="4" height="7" rx="1.5"/><rect x="17" y="13" width="4" height="7" rx="1.5"/>',
  controllers: '<path d="M6 11h4M8 9v4M15 11h.01M18 11h.01"/><path d="M17.3 5H6.7a4 4 0 0 0-3.9 3.2L2 14a3.5 3.5 0 0 0 6.2 2.4L10 14h4l1.8 2.4A3.5 3.5 0 0 0 22 14l-.8-5.8A4 4 0 0 0 17.3 5Z"/>',
  fridges: '<rect x="5" y="2" width="14" height="20" rx="2"/><path d="M5 10h14M9 6v2M9 13v4"/>',
  washers: '<rect x="4" y="2" width="16" height="20" rx="2"/><path d="M4 7h16"/><circle cx="12" cy="14" r="4.5"/><path d="M8 4.5h.01M11 4.5h.01M16 4.5h2"/>',
  vacuums: '<path d="M12 3v12"/><rect x="9" y="6" width="6" height="7" rx="1.5"/><path d="M7 19h10l-1-4H8l-1 4Z"/>',
  robot_vacuums: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/><path d="M12 3v3M8 17h8"/>',
  coffee: '<path d="M4 8h12v7a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4V8Z"/><path d="M16 9h2.5a2.5 2.5 0 0 1 0 5H16M8 4v2M12 4v2M4 21h12"/>',
  kettles: '<path d="M6 8h10l1 12H5L6 8Z"/><path d="M16 10h2.5a2.5 2.5 0 0 1 0 6H17M4 8h13M9 5h4M5 20h12"/>',
  meat_grinders: '<path d="M5 3h10l-1.5 5H6.5L5 3Z"/><rect x="5" y="8" width="12" height="10" rx="2"/><path d="M17 10.5h3v5h-3M8 21h6"/>',
  ladder: '<path d="M4 18h4v-4h4v-4h4V6h4"/><path d="M4 21h16"/>',
  sliders: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
  book: '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2V5Z"/><path d="M8 7h7M8 11h5M4 19a2 2 0 0 1 2-2h13"/>',
  star: '<path d="m12 3 2.7 5.5 6.1.9-4.4 4.3 1 6-5.4-2.8-5.4 2.8 1-6-4.4-4.3 6.1-.9L12 3Z"/>',
  shield: '<path d="M12 3 5 6v6c0 4.5 3 7.8 7 9 4-1.2 7-4.5 7-9V6l-7-3Z"/><path d="m9 12 2 2 4-4"/>',
  scale: '<path d="M12 3v18M5 21h14M5 7h14M5 7l-3 7h6l-3-7ZM19 7l-3 7h6l-3-7Z"/>',
  download: '<path d="M12 3v12m0 0-4-4m4 4 4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/>',
  x: '<path d="m6 6 12 12M18 6 6 18"/>',
  rotate: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2m-7.1-17.1 1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4m11.4-11.4 1.4-1.4"/>',
  moon: '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z"/>',
  lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
  check: '<path d="m5 12 5 5 9-9"/>',
  alert: '<path d="m12 3 9 16H3l9-16Z"/><path d="M12 9v4M12 16h.01"/>',
  ext: '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  chevron: '<path d="m6 9 6 6 6-6"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  layers: '<path d="m12 3 9 4.5-9 4.5-9-4.5L12 3Z"/><path d="m3 12 9 4.5 9-4.5"/><path d="m3 16.5 9 4.5 9-4.5"/>',
  chart: '<path d="M3 3v18h18"/><path d="m7 14 4-4 4 4 5-6"/>',
  filter: '<path d="M4 5h16l-6 7v6l-4 2v-8L4 5Z"/>',
  trophy: '<path d="M6 9H4a2 2 0 0 1-2-2V5h4M18 9h2a2 2 0 0 0 2-2V5h-4"/><path d="M6 4h12v5a6 6 0 0 1-12 0V4Z"/><path d="M12 15v5M8 20h8"/>',
  flame: '<path d="M12 3c.5 3.5 4 5.5 4 9.5a4 4 0 1 1-8 0c0-1.8.8-3.4 2-4.6 0 1.4.8 2.1 1.5 2.1C12.5 8 11.5 5.5 12 3Z"/>',
  sparkles: '<path d="m12 3 1.7 4.3L18 9l-4.3 1.7L12 15l-1.7-4.3L6 9l4.3-1.7L12 3Z"/><path d="m19 15 .8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15Z"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
  arrowUp: '<path d="M12 19V5M5 12l7-7 7 7"/>',
  tag: '<path d="M12 2H2v10l9.3 9.3a2.4 2.4 0 0 0 3.4 0l6.6-6.6a2.4 2.4 0 0 0 0-3.4L12 2Z"/><circle cx="7" cy="7" r="1"/>',
  flag: '<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" x2="4" y1="22" y2="15"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/>',
  radar: '<circle cx="12" cy="12" r="9"/><path d="M12 12 18.5 5.5"/><circle cx="12" cy="12" r="5"/>',
};

export function uiSvg(name, size = 16, cls = "") {
  const body = Object.hasOwn(SVG_PATHS, name) ? SVG_PATHS[name] : SVG_PATHS.monitors;
  const c = cls ? ` class="${cls}"` : "";
  return (
    `<svg${c} width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" ` +
    `stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" ` +
    `aria-hidden="true">${body}</svg>`
  );
}

/**
 * Logo #3: dark graphite rounded squircle with red (Kaspi) & blue (DNS) dot eyes
 * and a smooth upward white Pareto frontier smile ending in a sweet-spot node.
 */
export function paretoLogoSvg(size = 28) {
  return (
    `<svg class="pareto-logo-svg" width="${size}" height="${size}" viewBox="0 0 32 32" fill="none" aria-hidden="true">` +
    `<rect x="1.5" y="1.5" width="29" height="29" rx="8.5" fill="#17181c" stroke="rgba(244,244,245,0.18)" stroke-width="1.2"/>` +
    `<circle class="pl-eye pl-eye-l" cx="11.2" cy="12.2" r="2.65" fill="#ef4444"/>` +
    `<circle class="pl-eye pl-eye-r" cx="20.8" cy="12.2" r="2.65" fill="#3b82f6"/>` +
    `<path class="pl-curve" d="M 8.2 19.6 Q 16.5 23.4 23.2 16.4" stroke="#f4f4f5" stroke-width="2.1" stroke-linecap="round"/>` +
    `<circle class="pl-apex" cx="23.4" cy="16.2" r="2.05" fill="#f4f4f5"/>` +
    `</svg>`
  );
}
