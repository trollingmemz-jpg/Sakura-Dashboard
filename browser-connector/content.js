const api = browser;
const isTop = (() => { try { return window.self === window.top; } catch (e) { return false; } })();

function findEpisode() {
  const text = [
    document.title,
    document.querySelector("h1")?.textContent || "",
    document.querySelector("h2")?.textContent || "",
    document.querySelector("[class*=episode i], [data-episode]")?.textContent || ""
  ].join(" ");
  const m = text.match(/(?:episode|ep\.?)\s*[:#-]?\s*(\d+(?:\.\d+)?)/i);
  if (m) return "Episode " + m[1];
  const qp = new URLSearchParams(location.search).get("episode") || new URLSearchParams(location.search).get("ep");
  if (qp) return "Episode " + qp;
  const pathMatch = location.pathname.match(/(?:episode|ep)[-_/]?(\d+(?:\.\d+)?)/i);
  return pathMatch ? "Episode " + pathMatch[1] : "";
}

function report() {
  if (document.hidden) return;
  const diag = status => api.runtime.sendMessage({ type: "sakura-diagnostic", status }).catch(() => {});

  if (isTop && location.hostname === "mangadex.org") {
    if (!/^\/chapter\//.test(location.pathname)) return;
    const heading = document.title;
    const part = (heading.match(/(?:chapter|ch\.?)\s*[\d.]+/i) || [])[0];
    if (!part) return;
    const title = heading.replace(part, "").replace(/\s*[-|]\s*MangaDex.*$/i, "").trim() || "MangaDex";
    const pageNum = Number(location.pathname.split("/")[3]) || 0;
    api.runtime.sendMessage({
      type: "sakura-media",
      data: { url: location.origin + location.pathname, title, episode: part, position: pageNum, duration: 0, playing: false }
    }).catch(() => {});
    return;
  }

  const videos = [...document.querySelectorAll("video")].sort((a, b) => (b.videoWidth * b.videoHeight) - (a.videoWidth * a.videoHeight));
  const v = videos[0] || null;

  if (isTop) {
    if (!/miruro\./i.test(location.hostname)) return;
    const meta = navigator.mediaSession?.metadata;
    let title = meta?.title || document.querySelector("meta[property=\"og:title\"]")?.content || document.title;
    const episode = findEpisode();
    if (!episode) { diag("Miruro detected — episode metadata missing"); return; }
    title = title.replace(/(?:episode|ep\.?)\s*[:#-]?\s*\d+(?:\.\d+)?/i, "").replace(/\s*[-|]\s*Miruro.*$/i, "").trim() || "Miruro";
    const url = location.origin + location.pathname;
    if (v) {
      if (v.currentTime < 1 && v.paused) { diag("Video detected — waiting for playback"); return; }
      api.runtime.sendMessage({
        type: "sakura-media",
        data: {
          url, title, episode,
          playing: !v.paused && !v.ended,
          position: Number.isFinite(v.currentTime) ? v.currentTime : 0,
          duration: Number.isFinite(v.duration) ? v.duration : 0
        }
      }).catch(() => {});
    } else {
      api.runtime.sendMessage({ type: "sakura-meta", data: { url, title, episode } }).catch(() => {});
    }
  } else if (v) {
    if (v.currentTime < 1 && v.paused) return;
    api.runtime.sendMessage({
      type: "sakura-video",
      data: {
        playing: !v.paused && !v.ended,
        position: Number.isFinite(v.currentTime) ? v.currentTime : 0,
        duration: Number.isFinite(v.duration) ? v.duration : 0
      }
    }).catch(() => {});
  }
}

setInterval(report, 2000);
api.runtime.onMessage.addListener(({ command }) => {
  const v = document.querySelector("video");
  if (!v) return;
  if (command === "pause" || (command === "toggle" && !v.paused)) v.pause();
  else if (command === "play" || command === "toggle") v.play().catch(() => {});
});

(function autoFindOnMiruro() {
  if (!isTop || !location.hostname.includes("miruro")) return;
  const m = location.hash.match(/sakura_find=([^&]+)/);
  if (!m) return;
  const query = decodeURIComponent(m[1]).trim();
  history.replaceState(null, "", location.pathname + location.search);
  let attempts = 0;
  const timer = setInterval(() => {
    attempts++;
    let input = document.querySelector('input[type="search"], input[placeholder*="Search" i], input[placeholder*="anime" i]');
    if (!input) {
      const btn = Array.from(document.querySelectorAll('button, [role="button"]')).find(el => /search/i.test(el.textContent || el.getAttribute("aria-label") || ""));
      if (btn) btn.click();
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "k", ctrlKey: true, bubbles: true }));
    } else {
      clearInterval(timer);
      input.focus();
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
      setter.call(input, query);
      input.dispatchEvent(new Event("input", { bubbles: true }));
      setTimeout(() => {
        const links = Array.from(document.querySelectorAll('a[href*="/watch/"], a[href*="/info/"]'));
        const best = links.find(a => (a.textContent || "").toLowerCase().includes(query.toLowerCase())) || links[0];
        if (best) best.click();
      }, 1100);
    }
    if (attempts > 25) clearInterval(timer);
  }, 250);
})();
