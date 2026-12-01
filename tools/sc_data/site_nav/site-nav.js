// The site header's height as --site-top, so a full-screen page (the map) starts below it. Runs where the header ends,
// before the page's own scripts, so their first layout already sees it; a later change (a phone turned) fires a resize.
(() => {
  const band = document.querySelector(".mf-band");
  if (!band) return;
  let last = -1;
  const set = () => {
    const h = Math.ceil(band.getBoundingClientRect().height);
    if (h === last) return;
    const first = last < 0;
    last = h;
    document.documentElement.style.setProperty("--site-top", h + "px");
    if (!first) window.dispatchEvent(new Event("resize"));
  };
  set();
  if (window.ResizeObserver) new ResizeObserver(set).observe(band);
})();
