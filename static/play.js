const audio = document.getElementById("bg-audio");
const els = {
  art: document.getElementById("track-art"),
  title: document.getElementById("track-title"),
  meta: document.getElementById("track-meta"),
  seekBar: document.getElementById("seek-bar"),
  curTime: document.getElementById("cur-time"),
  durTime: document.getElementById("dur-time"),
  playPauseBtn: document.getElementById("play-pause-btn"),
  prevBtn: document.getElementById("prev-btn"),
  nextBtn: document.getElementById("next-btn"),
  repeatBtn: document.getElementById("repeat-mode-btn"),
  downloadBtn: document.getElementById("download-cur-btn"),
  playlistUl: document.getElementById("playlist-ul"),
  playlistCount: document.getElementById("playlist-count"),
  refreshBtn: document.getElementById("refresh-playlist-btn"),
  installBtn: document.getElementById("install-pwa-btn"),
};

let playlist = [];
let currentIndex = -1;
let repeatMode = "all"; // "all" | "one" | "off"
let deferredPrompt = null;

function fmtTime(sec) {
  if (!Number.isFinite(sec) || sec < 0) return "0:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s < 10 ? "0" : ""}${s}`;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function updateMediaSession(item) {
  if (!("mediaSession" in navigator) || !item) return;
  navigator.mediaSession.metadata = new MediaMetadata({
    title: item.title || "Melody Play",
    artist: `${item.key_signature || ""} · ${item.bpm || 80} BPM`,
    album: "Melody Studio",
    artwork: [
      { src: "/static/icons/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/static/icons/icon-512.png", sizes: "512x512", type: "image/png" },
    ],
  });
  navigator.mediaSession.setActionHandler("play", () => audio.play().catch(() => {}));
  navigator.mediaSession.setActionHandler("pause", () => audio.pause());
  navigator.mediaSession.setActionHandler("previoustrack", () => playPrev());
  navigator.mediaSession.setActionHandler("nexttrack", () => playNext());
  navigator.mediaSession.setActionHandler("seekto", (details) => {
    if (details.seekTime !== undefined && Number.isFinite(details.seekTime)) {
      audio.currentTime = details.seekTime;
    }
  });
}

function renderPlaylist() {
  els.playlistCount.textContent = String(playlist.length);
  if (playlist.length === 0) {
    els.playlistUl.innerHTML = `<li class="empty-msg">플레이리스트가 비어 있습니다. 편집기에서 'Play' 버튼으로 곡을 보내보세요!</li>`;
    return;
  }

  els.playlistUl.innerHTML = playlist
    .map(
      (it, idx) => `
      <li class="pl-item ${idx === currentIndex ? "active" : ""}" data-idx="${idx}">
        <div class="pl-main">
          <div class="pl-title">${idx === currentIndex ? "♪ " : ""}${escapeHtml(it.title)}</div>
          <div class="pl-meta">${escapeHtml(it.key_signature)} · ${it.bpm} BPM · ${fmtTime(it.duration_seconds)}</div>
        </div>
        <button type="button" class="pl-del" data-del="${escapeHtml(it.item_id)}">삭제</button>
      </li>
    `
    )
    .join("");

  els.playlistUl.querySelectorAll(".pl-item").forEach((li) => {
    li.addEventListener("click", () => loadTrack(Number(li.dataset.idx), true));
  });

  els.playlistUl.querySelectorAll(".pl-del").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const id = btn.dataset.del;
      await fetch(`/api/playlist/${encodeURIComponent(id)}`, { method: "DELETE" });
      await fetchPlaylist();
    });
  });
}

function loadTrack(idx, autoPlay = false) {
  if (idx < 0 || idx >= playlist.length) return;
  currentIndex = idx;
  const item = playlist[idx];

  els.title.textContent = item.title;
  els.meta.textContent = `${item.key_signature} · ${item.time_signature} · ${item.bpm} BPM`;
  els.art.src = item.image_url || "/static/icons/icon-512.png";
  els.downloadBtn.href = item.audio_url;
  els.downloadBtn.download = `${item.title || "melody"}.mp3`;

  audio.src = item.audio_url;
  audio.load();
  updateMediaSession(item);
  renderPlaylist();

  if (autoPlay) {
    audio.play().catch(() => {});
  }
}

function playPrev() {
  if (!playlist.length) return;
  const prevIdx = currentIndex <= 0 ? playlist.length - 1 : currentIndex - 1;
  loadTrack(prevIdx, true);
}

function playNext() {
  if (!playlist.length) return;
  const nextIdx = currentIndex + 1 >= playlist.length ? 0 : currentIndex + 1;
  loadTrack(nextIdx, true);
}

async function fetchPlaylist() {
  const res = await fetch("/api/playlist");
  const data = await res.json();
  const prevId = currentIndex >= 0 && playlist[currentIndex] ? playlist[currentIndex].item_id : null;
  playlist = data.items || [];

  if (playlist.length === 0) {
    currentIndex = -1;
    audio.pause();
    audio.removeAttribute("src");
    els.title.textContent = "재생할 곡을 선택하세요";
    els.meta.textContent = "편집기에서 저장된 악보를 'Play'로 보내면 여기에 표시됩니다.";
    els.art.src = "/static/icons/icon-512.png";
    renderPlaylist();
    return;
  }

  const foundIdx = prevId ? playlist.findIndex((it) => it.item_id === prevId) : -1;
  if (foundIdx >= 0) {
    currentIndex = foundIdx;
    renderPlaylist();
  } else {
    loadTrack(0, false);
  }
}

// Audio events
audio.addEventListener("play", () => {
  els.playPauseBtn.textContent = "⏸";
  if ("mediaSession" in navigator) navigator.mediaSession.playbackState = "playing";
});
audio.addEventListener("pause", () => {
  els.playPauseBtn.textContent = "▶";
  if ("mediaSession" in navigator) navigator.mediaSession.playbackState = "paused";
});
audio.addEventListener("loadedmetadata", () => {
  els.durTime.textContent = fmtTime(audio.duration);
});
audio.addEventListener("timeupdate", () => {
  if (Number.isFinite(audio.duration) && audio.duration > 0) {
    els.seekBar.value = String((audio.currentTime / audio.duration) * 100);
    els.curTime.textContent = fmtTime(audio.currentTime);
    els.durTime.textContent = fmtTime(audio.duration);
  }
});
audio.addEventListener("ended", () => {
  if (repeatMode === "one") {
    audio.currentTime = 0;
    audio.play().catch(() => {});
  } else if (repeatMode === "all") {
    playNext();
  } else if (currentIndex + 1 < playlist.length) {
    loadTrack(currentIndex + 1, true);
  }
});

els.playPauseBtn.addEventListener("click", () => {
  if (!playlist.length) return;
  if (currentIndex < 0) {
    loadTrack(0, true);
    return;
  }
  if (audio.paused) audio.play().catch(() => {});
  else audio.pause();
});
els.prevBtn.addEventListener("click", playPrev);
els.nextBtn.addEventListener("click", playNext);
els.seekBar.addEventListener("input", () => {
  if (Number.isFinite(audio.duration) && audio.duration > 0) {
    audio.currentTime = (Number(els.seekBar.value) / 100) * audio.duration;
  }
});
els.repeatBtn.addEventListener("click", () => {
  if (repeatMode === "all") {
    repeatMode = "one";
    els.repeatBtn.textContent = "🔂 1곡";
  } else if (repeatMode === "one") {
    repeatMode = "off";
    els.repeatBtn.textContent = "➡ 1회";
  } else {
    repeatMode = "all";
    els.repeatBtn.textContent = "🔁 전체";
  }
});
els.refreshBtn.addEventListener("click", fetchPlaylist);

// PWA Install prompt + Service Worker registration
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  deferredPrompt = e;
  els.installBtn.classList.remove("hidden");
});
els.installBtn.addEventListener("click", async () => {
  if (!deferredPrompt) return;
  deferredPrompt.prompt();
  await deferredPrompt.userChoice;
  deferredPrompt = null;
  els.installBtn.classList.add("hidden");
});
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}

fetchPlaylist();
