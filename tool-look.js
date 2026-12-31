/* Shared by Player Lab (lab/) and Bet desk (desk/). Puts the Tape look on when the reader has it on, marks the page as
   embedded when the main site shows it in a frame, and keeps that frame as tall as the page so only the site scrolls. */
(() => {
  const d = document.documentElement, frame = window.frameElement; let tape = true;
  try { tape = localStorage.getItem("pbp-look") !== "off"; } catch {}
  if (tape) d.classList.add("tape");
  try { if (tape && localStorage.getItem("pbp-tape-mode") === "light") d.classList.add("tapeLight"); } catch {}
  if (!frame) return;
  d.classList.add("embedded");
  addEventListener("DOMContentLoaded", () => {
    const fit = () => { const h = Math.ceil(document.body.getBoundingClientRect().height); if (h > 0) frame.style.height = h + "px"; };
    new ResizeObserver(fit).observe(document.body); fit();
  });
})();
