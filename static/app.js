const state = {
  selectedFiles: [],
  scoreId: null,
  score: null,
  validation: null,
  systems: [],
  analyzeController: null,
  elapsedTimer: null,
};

const STORAGE_KEY_API = "melody_gemini_api_key";

const els = {
  statusBadges: document.getElementById("status-badges"),
  dropzone: document.getElementById("dropzone"),
  dropzoneContent: document.getElementById("dropzone-content"),
  fileInput: document.getElementById("file-input"),
  previewImg: document.getElementById("preview-img"),
  selectedFilesWrap: document.getElementById("selected-files-wrap"),
  selectedFilesCount: document.getElementById("selected-files-count"),
  selectedFilesList: document.getElementById("selected-files-list"),
  addPageBtn: document.getElementById("add-page-btn"),
  clearPagesBtn: document.getElementById("clear-pages-btn"),
  modelSelect: document.getElementById("model-select"),
  thinkingSelect: document.getElementById("thinking-select"),
  apiKeyInput: document.getElementById("api-key-input"),
  apiKeyField: document.getElementById("api-key-field"),
  apiKeyHint: document.getElementById("api-key-hint"),
  saveKeyBtn: document.getElementById("save-key-btn"),
  forceReanalyze: document.getElementById("force-reanalyze"),
  analyzeBtn: document.getElementById("analyze-btn"),
  cancelAnalyzeBtn: document.getElementById("cancel-analyze-btn"),
  sampleBtn: document.getElementById("sample-btn"),
  analyzeStatus: document.getElementById("analyze-status"),
  progressWrap: document.getElementById("progress-wrap"),
  progressFill: document.getElementById("progress-fill"),
  lineProgressList: document.getElementById("line-progress-list"),
  savedList: document.getElementById("saved-scores-list"),
  refreshScoresBtn: document.getElementById("refresh-scores-btn"),
  scoreMeta: document.getElementById("score-meta"),
  bpmSlider: document.getElementById("bpm-slider"),
  bpmValue: document.getElementById("bpm-value"),
  transposeSlider: document.getElementById("transpose-slider"),
  transposeValue: document.getElementById("transpose-value"),
  instrumentSelect: document.getElementById("instrument-select"),
  repeatSelect: document.getElementById("repeat-select"),
  keyFixSelect: document.getElementById("key-fix-select"),
  applyKeyBtn: document.getElementById("apply-key-btn"),
  metronomeCheck: document.getElementById("metronome-check"),
  sendToPlayMainBtn: document.getElementById("send-to-play-main-btn"),
  renderBtn: document.getElementById("render-btn"),
  playerBox: document.getElementById("player-box"),
  audioPlayer: document.getElementById("audio-player"),
  downloadAudio: document.getElementById("download-audio"),
  downloadWav: document.getElementById("download-wav"),
  downloadMidi: document.getElementById("download-midi"),
  renderEngineBadge: document.getElementById("render-engine-badge"),
  renderDurationText: document.getElementById("render-duration-text"),
  validationSummary: document.getElementById("validation-summary"),
  measuresGrid: document.getElementById("measures-grid"),
  playFullSongBtn: document.getElementById("play-full-song-btn"),
  stopPreviewBtn: document.getElementById("stop-preview-btn"),
  jsonEditor: document.getElementById("json-editor"),
  saveJsonBtn: document.getElementById("save-json-btn"),
};

function showNotice(msg, type = "info") {
  els.analyzeStatus.textContent = msg;
  els.analyzeStatus.className = `notice ${type}`;
}

function updateBpmCalculator(bpm) {
  const secPerBeat = 60.0 / bpm;
  els.bpmValue.textContent = `${bpm} BPM`;
  document.getElementById("dur-whole").textContent = `${(4 * secPerBeat).toFixed(3)}초`;
  document.getElementById("dur-half").textContent = `${(2 * secPerBeat).toFixed(3)}초`;
  document.getElementById("dur-quarter").textContent = `${(1 * secPerBeat).toFixed(3)}초`;
  document.getElementById("dur-eighth").textContent = `${(0.5 * secPerBeat).toFixed(3)}초`;
  document.getElementById("dur-sixteenth").textContent = `${(0.25 * secPerBeat).toFixed(3)}초`;
}

function updateTransposeLabel(val) {
  const n = Number(val);
  if (n === 0) els.transposeValue.textContent = "0 (원키)";
  else els.transposeValue.textContent = `${n > 0 ? "+" : ""}${n} 반음`;
}

async function fetchStatus() {
  const res = await fetch("/api/status");
  const data = await res.json();
  const badges = [];

  if (data.homr_available) {
    badges.push(`<span class="badge badge-ok">로컬 OMR (homr · 무료)</span>`);
  }

  badges.push(
    data.gemini_api_key_configured
      ? `<span class="badge badge-ok">Gemini API 연결됨</span>`
      : `<span class="badge badge-warn">Gemini API 키 미설정</span>`
  );

  if (data.fluidsynth_available && data.soundfont_available) {
    badges.push(`<span class="badge badge-ok">FluidSynth + ${data.soundfont_name}</span>`);
  } else {
    badges.push(`<span class="badge badge-warn">NumPy 피아노 폴백 (SoundFont 미감지)</span>`);
  }

  badges.push(
    data.ffmpeg_available
      ? `<span class="badge badge-ok">FFmpeg MP3 (192 kbps)</span>`
      : `<span class="badge badge-warn">FFmpeg 미설치 (WAV 출력)</span>`
  );

  els.statusBadges.innerHTML = badges.join("");
  if (data.gemini_api_key_configured) {
    els.apiKeyHint.textContent = "(서버 .env에 저장됨 ✓)";
    els.apiKeyInput.placeholder = "저장됨 (변경 시 새 키 입력)";
  } else {
    els.apiKeyHint.textContent = "(한 번 입력하면 .env에 자동 저장)";
  }
  if (data.default_model) {
    els.modelSelect.value = data.default_model;
  }

  els.instrumentSelect.innerHTML = data.instruments
    .map((inst) => `<option value="${inst.program}">${inst.name}</option>`)
    .join("");
}

async function loadSavedScores() {
  const res = await fetch("/api/scores");
  const data = await res.json();
  if (!data.scores || data.scores.length === 0) {
    els.savedList.innerHTML = `<li class="empty-hint">저장된 악보가 없습니다.</li>`;
    return;
  }
  els.savedList.innerHTML = data.scores
    .map(
      (s) => `
      <li class="saved-item ${s.score_id === state.scoreId ? "active" : ""}" data-id="${s.score_id}">
        <div class="saved-item-main">
          <div class="saved-item-title">${escapeHtml(s.title)}</div>
          <div class="saved-item-meta">${escapeHtml(s.key_signature)} · ${escapeHtml(s.time_signature)} · ${s.measure_count}마디 · ${s.bpm} BPM</div>
        </div>
        <div class="saved-item-actions">
          <button type="button" class="saved-item-play" data-send-play="${s.score_id}" data-bpm="${s.bpm}" data-title="${escapeHtml(s.title)}" title="/play 플레이리스트로 보내기">Play</button>
          <button type="button" class="saved-item-del" data-del-id="${s.score_id}" data-title="${escapeHtml(s.title)}" title="저장된 악보 삭제">삭제</button>
        </div>
      </li>
    `
    )
    .join("");

  els.savedList.querySelectorAll(".saved-item").forEach((item) => {
    item.addEventListener("click", () => selectSavedScore(item.dataset.id));
  });

  els.savedList.querySelectorAll(".saved-item-play").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const id = btn.dataset.sendPlay;
      const title = btn.dataset.title || id;
      const useBpm = state.scoreId === id ? Number(els.bpmSlider.value) : Number(btn.dataset.bpm) || 80;
      const useTr = state.scoreId === id ? Number(els.transposeSlider.value) : 0;
      const useProg = state.scoreId === id ? Number(els.instrumentSelect.value) : 0;
      btn.disabled = true;
      btn.textContent = "전송 중...";
      try {
        const res = await fetch("/api/playlist", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            score_id: id,
            options: { bpm: useBpm, transpose: useTr, program: useProg, repeat: 1, expand_repeats: true },
          }),
        });
        const resData = await res.json();
        if (!res.ok) throw new Error(resData.detail || "Play 전송에 실패했습니다.");
        showNotice(`"${title}"을(를) /play 플레이어에 추가했습니다! 상단 '▶ /play 플레이어'에서 들으실 수 있습니다.`, "ok");
      } catch (err) {
        showNotice(err.message, "err");
      } finally {
        btn.disabled = false;
        btn.textContent = "Play";
      }
    });
  });

  els.savedList.querySelectorAll(".saved-item-del").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const id = btn.dataset.delId;
      const title = btn.dataset.title || id;
      if (!confirm(`"${title}" 악보를 삭제할까요?`)) return;
      try {
        const delRes = await fetch(`/api/scores/${encodeURIComponent(id)}`, { method: "DELETE" });
        if (!delRes.ok) {
          const errData = await delRes.json();
          throw new Error(errData.detail || "삭제에 실패했습니다.");
        }
        if (state.scoreId === id) {
          state.scoreId = null;
          state.score = null;
          state.validation = null;
          els.scoreMeta.innerHTML = "";
          els.measuresGrid.innerHTML = "";
          els.jsonEditor.value = "";
          els.validationSummary.innerHTML = "악보를 판독하거나 샘플 악보를 불러오면 마디별 박자 검증 결과가 표시됩니다.";
          els.renderBtn.disabled = true;
          els.saveJsonBtn.disabled = true;
          els.applyKeyBtn.disabled = true;
          els.playerBox.classList.add("hidden");
        }
        showNotice(`"${title}" 악보를 삭제했습니다.`, "info");
        loadSavedScores();
      } catch (err) {
        showNotice(err.message, "err");
      }
    });
  });
}

async function selectSavedScore(scoreId) {
  const res = await fetch(`/api/scores/${scoreId}`);
  if (!res.ok) return;
  const data = await res.json();
  applyScoreData(data.record, data.validation);
  showNotice(`저장된 악보 "${data.record.score.title}"을(를) 불러왔습니다. (API 재호출 없음)`, "ok");
  loadSavedScores();
}

function applyScoreData(record, validation) {
  const prevScoreId = state.scoreId;
  state.scoreId = record.score_id;
  state.score = record.score;
  state.validation = validation;

  if (record.image_url) {
    els.previewImg.src = record.image_url;
    els.previewImg.classList.remove("hidden");
    els.dropzoneContent.classList.add("hidden");
  }

  const bpm = record.score.bpm || 90;
  els.bpmSlider.value = bpm;
  updateBpmCalculator(bpm);

  els.scoreMeta.innerHTML = `
    <span class="badge badge-muted">${escapeHtml(record.score.title)}</span>
    <span class="badge badge-muted">${escapeHtml(record.score.key_signature)}</span>
    <span class="badge badge-muted">${escapeHtml(record.score.time_signature)}</span>
  `;

  els.renderBtn.disabled = false;
  els.sendToPlayMainBtn.disabled = false;
  els.saveJsonBtn.disabled = false;
  els.applyKeyBtn.disabled = false;
  els.playFullSongBtn.disabled = false;
  if (record.score.key_signature && [...els.keyFixSelect.options].some((o) => o.value === record.score.key_signature)) {
    els.keyFixSelect.value = record.score.key_signature;
  }

  els.jsonEditor.value = JSON.stringify(record.score, null, 2);

  if (prevScoreId !== state.scoreId) {
    state.systems = [];
    renderValidationAndMeasures(record.score, validation);
    loadScoreSystems(state.scoreId);
  } else {
    renderValidationAndMeasures(record.score, validation);
  }
}

async function loadScoreSystems(scoreId) {
  if (!scoreId) return;
  try {
    const res = await fetch(`/api/scores/${encodeURIComponent(scoreId)}/systems`);
    if (!res.ok) return;
    const data = await res.json();
    if (state.scoreId === scoreId) {
      state.systems = data.systems || [];
      if (state.score && state.validation) {
        renderValidationAndMeasures(state.score, state.validation);
      }
    }
  } catch (_) {
    // Optional visual aid; ignore errors
  }
}

function renderValidationAndMeasures(score, validation) {
  const statusBadge = validation.is_fully_valid
    ? `<span class="badge badge-ok">모든 마디 박자 일치</span>`
    : `<span class="badge badge-warn">확인 필요 마디 ${validation.invalid_measures.length}개</span>`;

  const pitchWarnCount = (validation.pitch_warnings || []).length;
  const pitchWarnHtml = pitchWarnCount
    ? `<div class="hint" style="margin-top:6px;color:#92400e;">음높이/붙임줄 교차 검증 확인 항목: ${pitchWarnCount}건</div>`
    : "";

  els.validationSummary.innerHTML = `
    ${statusBadge}
    &nbsp; 총 <strong>${validation.total_measures}마디</strong> (${validation.time_signature}, 마디당 ${validation.expected_beats_per_measure}박) ·
    정상 ${validation.valid_measures}마디 · 예상 길이 <strong>${validation.estimated_duration_seconds}초</strong>
    ${pitchWarnHtml}
    ${score.notes_comment ? `<div class="hint" style="margin-top:6px;">메모: ${escapeHtml(score.notes_comment)}</div>` : ""}
  `;

  const valMap = new Map(validation.all_measures.map((m) => [m.measure_number, m]));

  const buildMeasureCardHtml = (m, mIdx) => {
    const v = valMap.get(m.number);
    const cls = v && !v.is_valid ? (v.is_pickup_or_ending ? "pickup" : "invalid") : "";

    const tags = [];
    if (m.repeat === "start") tags.push(`<span class="volta-tag">|: 시작</span>`);
    if (m.repeat === "end") tags.push(`<span class="volta-tag">:| 되돌이</span>`);
    if (m.repeat === "both") tags.push(`<span class="volta-tag">:| |:</span>`);
    if (m.ending) tags.push(`<span class="volta-tag">${m.ending}. 괄호</span>`);

    const notesHtml = m.notes
      .map((n, nIdx) => {
        const isRest = n.midi === null || n.midi === undefined;
        const label = isRest ? "쉼표" : `${n.pitch_name || n.midi} (${n.midi})`;
        const tie = n.tie_to_next ? " ⌒" : "";
        const lyric = n.lyric ? `<span class="lyric">${escapeHtml(n.lyric)}</span>` : "";
        return `<button type="button" class="note-chip ${isRest ? "rest" : ""}" data-m-idx="${mIdx}" data-n-idx="${nIdx}" title="클릭해서 음높이·길이 수정">${escapeHtml(label)} · ${n.beats}박${tie}${lyric}</button>`;
      })
      .join("");

    return `
      <div class="measure-card ${cls}">
        <div class="measure-head">
          <span class="measure-num">${m.number}마디</span>
          <span class="measure-msg">${v ? escapeHtml(v.message) : ""}</span>
        </div>
        <div class="measure-tags">
          <button type="button" class="measure-play-btn" data-play-m="${mIdx}" title="이 마디만 미리듣기">▶ 듣기</button>
          <button type="button" class="measure-stop-btn" data-stop-all title="재생 정지">■</button>
          ${tags.join("")}
          <button type="button" class="measure-edit-btn" data-m-idx="${mIdx}">도돌이·괄호</button>
        </div>
        <div class="note-chips">${notesHtml}</div>
      </div>
    `;
  };

  if (state.systems && state.systems.length > 0 && score.measures.length > 0) {
    els.measuresGrid.classList.add("system-layout");
    const totalM = score.measures.length;
    const numSys = state.systems.length;
    const hasExactSystemTags = score.measures.some((m) => Number.isInteger(m.system) && m.system >= 1);

    els.measuresGrid.innerHTML = state.systems
      .map((sys, sIdx) => {
        const matchedIndices = [];
        if (hasExactSystemTags) {
          for (let i = 0; i < totalM; i++) {
            const sysNum = score.measures[i].system || numSys;
            if (sysNum === sys.index || (sIdx === numSys - 1 && sysNum > numSys)) {
              matchedIndices.push(i);
            }
          }
        } else {
          // Balanced fallback for legacy saved scores without system tags
          const startIdx = Math.round((sIdx * totalM) / numSys);
          const endIdx = Math.round(((sIdx + 1) * totalM) / numSys);
          for (let i = startIdx; i < endIdx; i++) matchedIndices.push(i);
        }

        const sliceHtml = matchedIndices.map((i) => buildMeasureCardHtml(score.measures[i], i));
        const firstIdx = matchedIndices[0];
        const lastIdx = matchedIndices[matchedIndices.length - 1];
        const rangeLabel =
          matchedIndices.length > 0
            ? `${score.measures[firstIdx].number}~${score.measures[lastIdx].number}마디`
            : "";
        return `
          <div class="system-group">
            <div class="system-bar">
              <span class="system-label">${sys.index}단 악보 ${rangeLabel ? `(${rangeLabel})` : ""}</span>
              ${
                matchedIndices.length > 0
                  ? `<div class="btn-row"><button type="button" class="measure-play-btn" data-play-range="${firstIdx}:${lastIdx + 1}">▶ ${sys.index}단 전체 미리듣기</button><button type="button" class="measure-stop-btn" data-stop-all>■ 정지</button></div>`
                  : ""
              }
            </div>
            <div class="system-img-wrap">
              <img class="system-img" src="${sys.url}" alt="${sys.index}단 확대 악보" loading="lazy" />
            </div>
            <div class="system-measures">${sliceHtml.join("")}</div>
          </div>
        `;
      })
      .join("");
  } else {
    els.measuresGrid.classList.remove("system-layout");
    els.measuresGrid.innerHTML = score.measures.map((m, mIdx) => buildMeasureCardHtml(m, mIdx)).join("");
  }

  els.measuresGrid.querySelectorAll(".note-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      openNoteEditor(Number(chip.dataset.mIdx), Number(chip.dataset.nIdx));
    });
  });

  els.measuresGrid.querySelectorAll(".measure-edit-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      openMeasureEditor(Number(btn.dataset.mIdx));
    });
  });

  els.measuresGrid.querySelectorAll("[data-play-m]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const mIdx = Number(btn.dataset.playM);
      previewMeasureRange(mIdx, mIdx + 1);
    });
  });

  els.measuresGrid.querySelectorAll("[data-play-range]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const [s, e] = btn.dataset.playRange.split(":").map(Number);
      previewMeasureRange(s, e);
    });
  });

  els.measuresGrid.querySelectorAll("[data-stop-all]").forEach((btn) => {
    btn.addEventListener("click", () => stopAllPlayback());
  });
}

// ---------------------------------------------------------------------------
// Zero-Latency Web Audio API Piano Preview (per-measure, per-system, per-note)
// ---------------------------------------------------------------------------
let previewAudioCtx = null;
let previewMasterBus = null;
let previewActiveNodes = [];
let previewTimers = [];

function getAudioCtx() {
  if (!previewAudioCtx) {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    previewAudioCtx = new AudioCtx();
    // Compressor + limiter bus so preview volume is loud & clear like normalized MP3 without clipping
    const comp = previewAudioCtx.createDynamicsCompressor();
    comp.threshold.value = -10;
    comp.knee.value = 12;
    comp.ratio.value = 6;
    comp.attack.value = 0.003;
    comp.release.value = 0.15;
    comp.connect(previewAudioCtx.destination);
    previewMasterBus = comp;
  }
  if (previewAudioCtx.state === "suspended") {
    previewAudioCtx.resume();
  }
  return previewAudioCtx;
}

function stopPreviewHighlight() {
  previewTimers.forEach((t) => clearTimeout(t));
  previewTimers = [];
  previewActiveNodes.forEach((node) => {
    try {
      node.stop();
      node.disconnect();
    } catch (_) {}
  });
  previewActiveNodes = [];
  document.querySelectorAll(".note-chip.playing").forEach((el) => el.classList.remove("playing"));
  els.stopPreviewBtn.disabled = true;
}

function stopAllPlayback() {
  stopPreviewHighlight();
  if (els.audioPlayer && !els.audioPlayer.paused) {
    els.audioPlayer.pause();
  }
}

function schedulePianoTone(ctx, midi, startTime, durationSec) {
  if (midi === null || midi === undefined) return;
  const freq = 440 * Math.pow(2, (midi - 69) / 12);
  const master = ctx.createGain();
  master.connect(previewMasterBus || ctx.destination);

  const attack = 0.008;
  const gate = Math.max(0.08, durationSec * 0.94);
  const release = 0.22;

  // Louder, richer piano loudness matching normalized MP3 (-1 dBFS)
  master.gain.setValueAtTime(0.0001, startTime);
  master.gain.linearRampToValueAtTime(0.78, startTime + attack);
  master.gain.exponentialRampToValueAtTime(0.28, startTime + gate);
  master.gain.exponentialRampToValueAtTime(0.0001, startTime + gate + release);

  [
    { mult: 1, type: "triangle", gain: 0.82 },
    { mult: 2, type: "sine", gain: 0.30 },
    { mult: 3, type: "sine", gain: 0.12 },
  ].forEach(({ mult, type, gain }) => {
    const osc = ctx.createOscillator();
    const g = ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq * mult, startTime);
    g.gain.setValueAtTime(gain, startTime);
    osc.connect(g);
    g.connect(master);
    osc.start(startTime);
    osc.stop(startTime + gate + release + 0.03);
    previewActiveNodes.push(osc);
  });
}

function previewSingleMidi(midi) {
  if (midi === null || midi === undefined || midi === "") return;
  stopAllPlayback();
  const ctx = getAudioCtx();
  const tr = Number(els.transposeSlider.value) || 0;
  const transposed = Math.max(21, Math.min(108, Number(midi) + tr));
  schedulePianoTone(ctx, transposed, ctx.currentTime + 0.01, 0.35);
}

function previewMeasureRange(startMIdx, endMIdx) {
  if (!state.score) return;
  stopAllPlayback();
  const ctx = getAudioCtx();
  const bpm = Number(els.bpmSlider.value) || state.score.bpm || 80;
  const tr = Number(els.transposeSlider.value) || 0;
  const secPerBeat = 60.0 / bpm;

  // Flatten notes in the selected range with their chip references
  const flat = [];
  for (let mIdx = startMIdx; mIdx < endMIdx && mIdx < state.score.measures.length; mIdx++) {
    const m = state.score.measures[mIdx];
    for (let nIdx = 0; nIdx < m.notes.length; nIdx++) {
      flat.push({ mIdx, nIdx, note: m.notes[nIdx] });
    }
  }

  let offsetSec = 0.03;
  const now = ctx.currentTime;
  let i = 0;

  while (i < flat.length) {
    const first = flat[i];
    const midi = first.note.midi;
    let totalBeats = Number(first.note.beats);
    const group = [{ mIdx: first.mIdx, nIdx: first.nIdx, beats: Number(first.note.beats) }];

    // Merge consecutive tied notes of the same pitch (sustain continuously without re-striking)
    let cur = first.note;
    while (cur.tie_to_next && i + 1 < flat.length && midi !== null && midi !== undefined) {
      const nxt = flat[i + 1];
      if (nxt.note.midi === midi) {
        totalBeats += Number(nxt.note.beats);
        group.push({ mIdx: nxt.mIdx, nIdx: nxt.nIdx, beats: Number(nxt.note.beats) });
        i += 1;
        cur = nxt.note;
      } else {
        break;
      }
    }

    const totalDurSec = Math.max(0.05, totalBeats * secPerBeat);
    if (midi !== null && midi !== undefined) {
      const transposed = Math.max(21, Math.min(108, Number(midi) + tr));
      schedulePianoTone(ctx, transposed, now + offsetSec, totalDurSec);
    }

    // Highlight each chip in the tied group sequentially while the single sustained tone rings
    let chipOffset = offsetSec;
    for (const item of group) {
      const itemDur = Math.max(0.05, item.beats * secPerBeat);
      const chip = els.measuresGrid.querySelector(
        `.note-chip[data-m-idx="${item.mIdx}"][data-n-idx="${item.nIdx}"]`
      );
      if (chip) {
        const startMs = Math.round(chipOffset * 1000);
        const endMs = Math.round((chipOffset + itemDur * 0.94) * 1000);
        previewTimers.push(setTimeout(() => chip.classList.add("playing"), startMs));
        previewTimers.push(setTimeout(() => chip.classList.remove("playing"), endMs));
      }
      chipOffset += itemDur;
    }

    offsetSec += totalDurSec;
    i += 1;
  }

  els.stopPreviewBtn.disabled = false;
  previewTimers.push(
    setTimeout(() => {
      els.stopPreviewBtn.disabled = true;
    }, Math.round((offsetSec + 0.3) * 1000))
  );
}

els.audioPlayer.addEventListener("play", () => {
  // Stop Web Audio preview whenever the MP3 audio player starts
  stopPreviewHighlight();
});

els.playFullSongBtn.addEventListener("click", () => {
  if (!state.score || !state.score.measures.length) return;
  previewMeasureRange(0, state.score.measures.length);
});
els.stopPreviewBtn.addEventListener("click", stopAllPlayback);

els.sendToPlayMainBtn.addEventListener("click", async () => {
  if (!state.scoreId || !state.score) return;
  els.sendToPlayMainBtn.disabled = true;
  els.sendToPlayMainBtn.textContent = "Play 전송 중...";
  try {
    const res = await fetch("/api/playlist", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        score_id: state.scoreId,
        options: {
          bpm: Number(els.bpmSlider.value),
          transpose: Number(els.transposeSlider.value),
          program: Number(els.instrumentSelect.value),
          repeat: Number(els.repeatSelect.value),
          expand_repeats: true,
        },
      }),
    });
    const resData = await res.json();
    if (!res.ok) throw new Error(resData.detail || "Play 전송에 실패했습니다.");
    showNotice(`"${state.score.title}"을(를) /play 플레이어에 추가했습니다! 상단 '▶ /play 플레이어'를 눌러 재생하세요.`, "ok");
  } catch (err) {
    showNotice(err.message, "err");
  } finally {
    els.sendToPlayMainBtn.disabled = false;
    els.sendToPlayMainBtn.textContent = "▶ /play로 보내기";
  }
});

// ---------------------------------------------------------------------------
// Interactive Note & Measure Repeat/Ending Editors
// ---------------------------------------------------------------------------
const NOTE_NAMES_JS = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"];
const editState = { mIdx: 0, nIdx: 0 };

function midiToNameJs(midi) {
  if (midi === null || midi === undefined || midi === "") return "REST";
  const m = Number(midi);
  const oct = Math.floor(m / 12) - 1;
  return `${NOTE_NAMES_JS[m % 12]}${oct}`;
}

function populatePitchSelect() {
  const sel = document.getElementById("edit-note-midi");
  const opts = [`<option value="">쉼표 (REST)</option>`];
  for (let m = 48; m <= 84; m++) {
    opts.push(`<option value="${m}">${midiToNameJs(m)} (${m})</option>`);
  }
  sel.innerHTML = opts.join("");
}

async function persistCurrentScore(successMsg) {
  if (!state.scoreId || !state.score) return;
  const res = await fetch(`/api/scores/${state.scoreId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ score: state.score }),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "저장에 실패했습니다.");
  applyScoreData(data.record, data.validation);
  showNotice(successMsg, "ok");
  loadSavedScores();
}

function openNoteEditor(mIdx, nIdx) {
  if (!state.score || !state.score.measures[mIdx]) return;
  const m = state.score.measures[mIdx];
  const note = m.notes[nIdx];
  if (!note) return;

  editState.mIdx = mIdx;
  editState.nIdx = nIdx;

  document.getElementById("note-modal-title").textContent = `${m.number}마디 · ${nIdx + 1}번째 음표 편집`;
  document.getElementById("edit-note-midi").value = note.midi === null || note.midi === undefined ? "" : String(note.midi);
  document.getElementById("edit-note-beats").value = note.beats;
  document.getElementById("edit-note-tie").checked = Boolean(note.tie_to_next);
  document.getElementById("note-modal").classList.remove("hidden");
  previewSingleMidi(note.midi);
}

function openMeasureEditor(mIdx) {
  if (!state.score || !state.score.measures[mIdx]) return;
  const m = state.score.measures[mIdx];
  editState.mIdx = mIdx;
  document.getElementById("measure-modal-title").textContent = `${m.number}마디 도돌이표 / 1·2번 괄호 설정`;
  document.getElementById("edit-measure-repeat").value = m.repeat || "";
  document.getElementById("edit-measure-ending").value = m.ending ? String(m.ending) : "";
  document.getElementById("measure-modal").classList.remove("hidden");
}

document.getElementById("note-modal-close").addEventListener("click", () => {
  document.getElementById("note-modal").classList.add("hidden");
});
document.getElementById("measure-modal-close").addEventListener("click", () => {
  document.getElementById("measure-modal").classList.add("hidden");
});

document.querySelectorAll("#note-modal [data-shift]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const sel = document.getElementById("edit-note-midi");
    const cur = sel.value === "" ? 60 : Number(sel.value);
    const nxt = Math.max(48, Math.min(84, cur + Number(btn.dataset.shift)));
    sel.value = String(nxt);
    previewSingleMidi(nxt);
  });
});

document.getElementById("edit-note-midi").addEventListener("change", (e) => {
  previewSingleMidi(e.target.value);
});

document.getElementById("edit-note-rest-btn").addEventListener("click", () => {
  document.getElementById("edit-note-midi").value = "";
});

document.querySelectorAll(".dur-preset").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.getElementById("edit-note-beats").value = btn.dataset.beats;
  });
});

document.getElementById("edit-note-save").addEventListener("click", async () => {
  const m = state.score.measures[editState.mIdx];
  const rawMidi = document.getElementById("edit-note-midi").value;
  const beats = Number(document.getElementById("edit-note-beats").value);
  const tie = document.getElementById("edit-note-tie").checked;
  if (!beats || beats <= 0) {
    showNotice("박자 길이는 0보다 커야 합니다.", "err");
    return;
  }
  const midiVal = rawMidi === "" ? null : Number(rawMidi);
  m.notes[editState.nIdx] = {
    ...m.notes[editState.nIdx],
    midi: midiVal,
    pitch_name: midiToNameJs(midiVal),
    beats,
    tie_to_next: midiVal === null ? false : tie,
  };
  document.getElementById("note-modal").classList.add("hidden");
  try {
    await persistCurrentScore(`${m.number}마디 음표를 수정하고 저장했습니다.`);
  } catch (err) {
    showNotice(err.message, "err");
  }
});

document.getElementById("edit-note-add-after").addEventListener("click", async () => {
  const m = state.score.measures[editState.mIdx];
  const cur = m.notes[editState.nIdx];
  const newNote = {
    midi: cur && cur.midi !== null ? cur.midi : 64,
    pitch_name: midiToNameJs(cur && cur.midi !== null ? cur.midi : 64),
    beats: 0.5,
    tie_to_next: false,
  };
  m.notes.splice(editState.nIdx + 1, 0, newNote);
  document.getElementById("note-modal").classList.add("hidden");
  try {
    await persistCurrentScore(`${m.number}마디에 새 음표를 추가했습니다.`);
  } catch (err) {
    showNotice(err.message, "err");
  }
});

document.getElementById("edit-note-delete").addEventListener("click", async () => {
  const m = state.score.measures[editState.mIdx];
  if (m.notes.length <= 1) {
    showNotice("마디의 마지막 음표는 삭제할 수 없습니다. 쉼표로 변경해 주세요.", "err");
    return;
  }
  m.notes.splice(editState.nIdx, 1);
  document.getElementById("note-modal").classList.add("hidden");
  try {
    await persistCurrentScore(`${m.number}마디 음표를 삭제했습니다.`);
  } catch (err) {
    showNotice(err.message, "err");
  }
});

document.getElementById("edit-measure-save").addEventListener("click", async () => {
  const m = state.score.measures[editState.mIdx];
  const repVal = document.getElementById("edit-measure-repeat").value || null;
  const endVal = document.getElementById("edit-measure-ending").value;
  m.repeat = repVal;
  m.ending = endVal ? Number(endVal) : null;
  // Clear custom playback_order if user edits repeat/ending brackets so auto-expansion takes effect
  state.score.playback_order = null;
  document.getElementById("measure-modal").classList.add("hidden");
  try {
    await persistCurrentScore(`${m.number}마디 도돌이표/괄호 설정을 저장했습니다.`);
  } catch (err) {
    showNotice(err.message, "err");
  }
});

function renderSelectedFiles() {
  const files = state.selectedFiles;
  if (!files.length) {
    els.selectedFilesWrap.classList.add("hidden");
    els.previewImg.classList.add("hidden");
    els.dropzoneContent.classList.remove("hidden");
    els.analyzeBtn.disabled = true;
    return;
  }

  els.selectedFilesWrap.classList.remove("hidden");
  els.selectedFilesCount.textContent = `선택된 악보 (${files.length}장 · 위에서 아래 순서대로 연결)`;
  els.analyzeBtn.disabled = false;

  const reader = new FileReader();
  reader.onload = (e) => {
    els.previewImg.src = e.target.result;
    els.previewImg.classList.remove("hidden");
    els.dropzoneContent.classList.add("hidden");
  };
  reader.readAsDataURL(files[0]);

  els.selectedFilesList.innerHTML = files
    .map(
      (f, idx) => `
      <li class="selected-file-row">
        <span class="selected-file-name"><strong>${idx + 1}페이지</strong> · ${escapeHtml(f.name)}</span>
        <div class="btn-row">
          <button type="button" class="page-move-btn" data-up="${idx}" ${idx === 0 ? "disabled" : ""}>↑</button>
          <button type="button" class="page-move-btn" data-down="${idx}" ${idx === files.length - 1 ? "disabled" : ""}>↓</button>
          <button type="button" class="page-move-btn" data-rm="${idx}" style="color:#b91c1c;">✕</button>
        </div>
      </li>
    `
    )
    .join("");

  els.selectedFilesList.querySelectorAll("[data-up]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const i = Number(btn.dataset.up);
      if (i > 0) {
        [state.selectedFiles[i - 1], state.selectedFiles[i]] = [state.selectedFiles[i], state.selectedFiles[i - 1]];
        renderSelectedFiles();
      }
    });
  });
  els.selectedFilesList.querySelectorAll("[data-down]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const i = Number(btn.dataset.down);
      if (i < state.selectedFiles.length - 1) {
        [state.selectedFiles[i], state.selectedFiles[i + 1]] = [state.selectedFiles[i + 1], state.selectedFiles[i]];
        renderSelectedFiles();
      }
    });
  });
  els.selectedFilesList.querySelectorAll("[data-rm]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedFiles.splice(Number(btn.dataset.rm), 1);
      renderSelectedFiles();
    });
  });
}

function handleFilesSelect(fileList, append = false) {
  const incoming = Array.from(fileList || []).filter((f) => f && f.type.startsWith("image/"));
  if (!incoming.length) return;
  if (append) {
    state.selectedFiles = state.selectedFiles.concat(incoming);
  } else {
    state.selectedFiles = incoming;
  }
  renderSelectedFiles();
  const names = state.selectedFiles.map((f, i) => `${i + 1}p:${f.name}`).join(", ");
  showNotice(
    state.selectedFiles.length > 1
      ? `${state.selectedFiles.length}장 선택됨 (${names}). 순서를 확인하고 판독 버튼을 눌러주세요.`
      : `"${state.selectedFiles[0].name}" 선택됨. 판독 버튼을 눌러주세요.`,
    "info"
  );
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// Event Listeners
let appendMode = false;
els.dropzone.addEventListener("click", () => {
  appendMode = false;
  els.fileInput.value = "";
  els.fileInput.click();
});
els.addPageBtn.addEventListener("click", () => {
  appendMode = true;
  els.fileInput.value = "";
  els.fileInput.click();
});
els.clearPagesBtn.addEventListener("click", () => {
  state.selectedFiles = [];
  renderSelectedFiles();
});
els.fileInput.addEventListener("change", (e) => handleFilesSelect(e.target.files, appendMode));
els.dropzone.addEventListener("dragover", (e) => {
  e.preventDefault();
  els.dropzone.classList.add("dragover");
});
els.dropzone.addEventListener("dragleave", () => els.dropzone.classList.remove("dragover"));
els.dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  els.dropzone.classList.remove("dragover");
  handleFilesSelect(e.dataTransfer.files, state.selectedFiles.length > 0);
});

async function saveApiKey(key) {
  const cleaned = (key || "").trim();
  if (!cleaned) {
    showNotice("저장할 Gemini API Key를 입력해 주세요.", "err");
    return;
  }
  localStorage.setItem(STORAGE_KEY_API, cleaned);
  try {
    const res = await fetch("/api/settings/api-key", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ api_key: cleaned }),
    });
    if (!res.ok) {
      const data = await res.json();
      throw new Error(data.detail || "API 키 저장에 실패했습니다.");
    }
    showNotice("Gemini API Key가 저장되었습니다! 이제 매번 입력하지 않아도 됩니다.", "ok");
    fetchStatus();
  } catch (err) {
    showNotice(err.message, "err");
  }
}

els.saveKeyBtn.addEventListener("click", () => saveApiKey(els.apiKeyInput.value));

els.applyKeyBtn.addEventListener("click", async () => {
  if (!state.scoreId) return;
  const targetKey = els.keyFixSelect.value;
  els.applyKeyBtn.disabled = true;
  try {
    const res = await fetch(`/api/scores/${state.scoreId}/apply-key`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key_signature: targetKey }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "조표 보정에 실패했습니다.");
    applyScoreData(data.record, data.validation);
    showNotice(`조표를 ${targetKey}로 보정했습니다! 이제 'MP3 연주 생성'을 눌러 들어보세요.`, "ok");
    loadSavedScores();
  } catch (err) {
    showNotice(err.message, "err");
  } finally {
    els.applyKeyBtn.disabled = false;
  }
});

els.cancelAnalyzeBtn.addEventListener("click", () => {
  if (state.analyzeController) {
    state.analyzeController.abort();
  }
});

function renderLineProgress(percent, lines) {
  els.progressWrap.classList.remove("hidden");
  els.progressFill.style.width = `${Math.max(3, Math.min(100, percent || 0))}%`;
  if (!lines || !lines.length) {
    els.lineProgressList.innerHTML = "";
    return;
  }
  els.lineProgressList.innerHTML = lines
    .map(
      (ln) =>
        `<span class="line-pill ${ln.status || ""}">${ln.system}줄: ${escapeHtml(ln.message || ln.status)}</span>`
    )
    .join("");
}

els.analyzeBtn.addEventListener("click", async () => {
  if (!state.selectedFiles.length) return;

  const model = els.modelSelect.value;
  const thinking = els.thinkingSelect.value;
  const enteredKey = els.apiKeyInput.value.trim();
  if (enteredKey) {
    localStorage.setItem(STORAGE_KEY_API, enteredKey);
  }

  els.analyzeBtn.disabled = true;
  els.cancelAnalyzeBtn.classList.remove("hidden");
  state.analyzeController = new AbortController();

  const startedAt = Date.now();
  let lastMsg =
    state.selectedFiles.length > 1
      ? `${state.selectedFiles.length}페이지 악보 순차 판독 작업을 시작합니다...`
      : "악보 판독 작업을 시작합니다...";
  const updateTimer = () => {
    const sec = Math.floor((Date.now() - startedAt) / 1000);
    showNotice(`${lastMsg} (${sec}초 경과)`, "info");
  };
  updateTimer();
  renderLineProgress(4, []);
  state.elapsedTimer = setInterval(updateTimer, 1000);

  const form = new FormData();
  state.selectedFiles.forEach((f) => form.append("files", f));
  form.append("model", model);
  form.append("thinking_level", thinking);
  if (enteredKey) {
    form.append("api_key", enteredKey);
  }
  form.append("force_reanalyze", els.forceReanalyze.checked ? "true" : "false");

  try {
    const startRes = await fetch("/api/analyze/jobs", {
      method: "POST",
      body: form,
      signal: state.analyzeController.signal,
    });
    let job = await startRes.json();
    if (!startRes.ok) {
      throw new Error(job.detail || "판독 작업 시작에 실패했습니다.");
    }

    while (job.status === "queued" || job.status === "running") {
      lastMsg = job.message || lastMsg;
      renderLineProgress(job.percent, job.lines);
      await new Promise((r) => setTimeout(r, 900));
      if (state.analyzeController.signal.aborted) {
        throw Object.assign(new Error("aborted"), { name: "AbortError" });
      }
      const pollRes = await fetch(`/api/analyze/jobs/${job.job_id}`, {
        signal: state.analyzeController.signal,
      });
      job = await pollRes.json();
      if (!pollRes.ok) {
        throw new Error(job.detail || "진행률 조회에 실패했습니다.");
      }
    }

    if (job.status === "failed") {
      throw new Error(job.error || job.message || "악보 판독에 실패했습니다.");
    }

    renderLineProgress(100, job.lines);
    const sec = ((Date.now() - startedAt) / 1000).toFixed(1);
    applyScoreData(job.record, job.validation);
    const metricsInfo = job.metrics
      ? ` · ${job.metrics.model_used} · API ${job.metrics.api_calls}회 (재판독 ${job.metrics.reread_calls}회)`
      : "";
    showNotice(
      job.cached
        ? "이전에 판독한 캐시 데이터를 불러왔습니다! (Gemini API 재호출 없음)"
        : `줄 단위 악보 판독 및 박자 검증 완료! (${sec}초${metricsInfo})`,
      "ok"
    );
    fetchStatus();
    loadSavedScores();
  } catch (err) {
    if (err.name === "AbortError") {
      showNotice("악보 판독이 중단되었습니다.", "info");
    } else {
      console.error("[Melody Studio Error]", err.message);
      showNotice(err.message, "err");
      if (err.message.includes("GEMINI_API_KEY")) {
        els.apiKeyInput.focus();
      }
    }
  } finally {
    if (state.elapsedTimer) {
      clearInterval(state.elapsedTimer);
      state.elapsedTimer = null;
    }
    state.analyzeController = null;
    els.cancelAnalyzeBtn.classList.add("hidden");
    els.analyzeBtn.disabled = false;
  }
});

els.sampleBtn.addEventListener("click", async () => {
  showNotice("샘플 찬양 악보를 불러오는 중...", "info");
  try {
    const res = await fetch("/api/scores/sample", { method: "POST" });
    const data = await res.json();
    applyScoreData(data.record, data.validation);
    showNotice("샘플 악보(나 같은 죄인 살리신)를 불러왔습니다. 바로 MP3를 생성해 보세요!", "ok");
    loadSavedScores();
  } catch (err) {
    showNotice(`샘플 불러오기 오류: ${err.message}`, "err");
  }
});

els.refreshScoresBtn.addEventListener("click", loadSavedScores);

els.bpmSlider.addEventListener("input", (e) => updateBpmCalculator(Number(e.target.value)));
document.querySelectorAll(".preset-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const bpm = Number(btn.dataset.bpm);
    els.bpmSlider.value = bpm;
    updateBpmCalculator(bpm);
  });
});

els.transposeSlider.addEventListener("input", (e) => updateTransposeLabel(e.target.value));
document.querySelectorAll(".transpose-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    els.transposeSlider.value = btn.dataset.tr;
    updateTransposeLabel(btn.dataset.tr);
  });
});

els.renderBtn.addEventListener("click", async () => {
  if (!state.score) return;
  els.renderBtn.disabled = true;
  els.renderBtn.textContent = "음원 합성 중...";

  try {
    const res = await fetch("/api/render", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        score_id: state.scoreId,
        score: state.score,
        options: {
          bpm: Number(els.bpmSlider.value),
          transpose: Number(els.transposeSlider.value),
          program: Number(els.instrumentSelect.value),
          repeat: Number(els.repeatSelect.value),
          metronome: els.metronomeCheck.checked,
        },
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "음원 생성에 실패했습니다.");

    els.playerBox.classList.remove("hidden");
    els.audioPlayer.src = data.audio_url;
    els.downloadAudio.href = data.audio_url;
    els.downloadAudio.textContent = `${data.audio_format.toUpperCase()} 다운로드`;
    els.downloadWav.href = data.wav_url;
    els.downloadMidi.href = data.midi_url;

    els.renderEngineBadge.textContent =
      data.engine === "fluidsynth"
        ? "엔진: FluidSynth + SoundFont (.sf2)"
        : "엔진: NumPy 피아노 합성 (SoundFont 미감지)";
    els.renderDurationText.textContent = `연주 길이: ${data.duration_seconds}초`;
  } catch (err) {
    console.error("[Melody Studio Error]", err.message);
    showNotice(err.message, "err");
    if (err.message.includes("GEMINI_API_KEY")) {
      els.apiKeyInput.focus();
    }
  } finally {
    els.renderBtn.disabled = false;
    els.renderBtn.textContent = "MP3 연주 생성 (192 kbps)";
  }
});

els.saveJsonBtn.addEventListener("click", async () => {
  if (!state.scoreId) return;
  try {
    const parsed = JSON.parse(els.jsonEditor.value);
    const res = await fetch(`/api/scores/${state.scoreId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ score: parsed }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "저장에 실패했습니다.");
    applyScoreData(data.record, data.validation);
    showNotice("수정된 음표 JSON을 저장하고 박자를 재검증했습니다.", "ok");
    loadSavedScores();
  } catch (err) {
    showNotice(`JSON 오류: ${err.message}`, "err");
  }
});

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-pane").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
  });
});

// Init
populatePitchSelect();
const savedLocalKey = localStorage.getItem(STORAGE_KEY_API);
if (savedLocalKey) {
  els.apiKeyInput.value = savedLocalKey;
}
updateBpmCalculator(90);
updateTransposeLabel(0);
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}
fetchStatus();
loadSavedScores();
