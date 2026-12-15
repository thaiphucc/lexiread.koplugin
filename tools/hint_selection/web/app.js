"use strict";

(function () {
  const session = document.querySelector('meta[name="lexiread-session"]').content;
  const initialSplit = document.querySelector('meta[name="lexiread-initial-split"]').content;
  const sentenceEl = document.getElementById("sentence");
  const progressEl = document.getElementById("progress");
  const statusEl = document.getElementById("status");
  const confirmBtn = document.getElementById("confirm");
  const knowAllBtn = document.getElementById("know-all");
  const skipBtn = document.getElementById("skip");
  const backBtn = document.getElementById("back");
  const EMPTY_HINT_DELAY_MS = 250;

  let state = null;
  let selected = new Set();
  let revision = 0;
  let sentenceVersion = "";
  let sentenceId = "";
  let batchId = "";
  let busy = false;
  let dirty = false;
  let saveTimer = null;
  let saveChain = Promise.resolve();
  let selectionEpoch = 0;
  let lastSavedEpoch = 0;

  function setStatus(message, isError) {
    statusEl.textContent = message || "";
    statusEl.className = isError ? "status error" : "status";
  }

  function setBusy(value) {
    busy = value;
    confirmBtn.disabled = value;
    knowAllBtn.disabled = value;
    skipBtn.disabled = value;
    backBtn.disabled = value || !state || state.batch.current_index <= 0;
  }

  async function apiGet(query) {
    const response = await fetch("/api/state?" + query.toString(), {
      method: "GET",
      headers: { "X-Session-Token": session },
      credentials: "same-origin",
      cache: "no-store",
    });
    const data = await response.json().catch(() => ({ ok: false, message: "Phản hồi không hợp lệ" }));
    if (!response.ok || !data.ok) {
      const error = new Error(data.message || "Không tải được trạng thái");
      error.code = data.error;
      error.status = response.status;
      throw error;
    }
    return data;
  }

  async function apiPost(path, payload) {
    const response = await fetch(path, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Session-Token": session,
      },
      credentials: "same-origin",
      cache: "no-store",
      body: JSON.stringify(payload),
    });
    const data = await response.json().catch(() => ({ ok: false, message: "Phản hồi không hợp lệ" }));
    if (!response.ok || !data.ok) {
      const error = new Error(data.message || "Không ghi được dữ liệu");
      error.code = data.error;
      error.status = response.status;
      throw error;
    }
    return data;
  }

  function applyItemPayload(item) {
    sentenceId = item.id;
    sentenceVersion = item.sentence_version;
    revision = item.revision;
    selected = new Set(item.selected_word_ids || []);
    batchId = state ? state.batch.id : batchId;
    renderSentence();
    renderProgress();
    setBusy(false);
  }

  function renderProgress() {
    if (!state) return;
    const batch = state.batch;
    const position = batch.current_index + 1;
    const totalItems = batch.items.length;
    let text = `Lô ${batch.id} — ${batch.answered}/${batch.target} câu đã xác nhận`;
    if (batch.skipped > 0) text += ` · ${batch.skipped} bỏ qua`;
    text += ` · câu ${position}/${totalItems}`;
    if (batch.complete) text += " · đã hoàn tất lô";
    progressEl.textContent = text;
  }

  function renderSentence() {
    sentenceEl.textContent = "";
    if (!state || !state.item) return;
    const text = state.item.text;
    const words = state.item.words.slice().sort((a, b) => a.start - b.start || a.end - b.end);
    let cursor = 0;
    const fragment = document.createDocumentFragment();
    for (const word of words) {
      if (word.start > cursor) {
        fragment.appendChild(document.createTextNode(text.slice(cursor, word.start)));
      }
      const button = document.createElement("button");
      button.type = "button";
      button.className = "word";
      button.dataset.wordId = word.id;
      button.textContent = text.slice(word.start, word.end);
      const isSelected = selected.has(word.id);
      button.classList.toggle("selected", isSelected);
      button.setAttribute("aria-pressed", isSelected ? "true" : "false");
      button.addEventListener("click", () => toggleWord(word.id));
      fragment.appendChild(button);
      cursor = word.end;
    }
    if (cursor < text.length) {
      fragment.appendChild(document.createTextNode(text.slice(cursor)));
    }
    sentenceEl.appendChild(fragment);
  }

  function updateWordButtons() {
    for (const button of sentenceEl.querySelectorAll("button.word")) {
      const isSelected = selected.has(button.dataset.wordId);
      button.classList.toggle("selected", isSelected);
      button.setAttribute("aria-pressed", isSelected ? "true" : "false");
    }
  }

  function toggleWord(wordId) {
    if (busy) return;
    if (selected.has(wordId)) {
      selected.delete(wordId);
    } else {
      selected.add(wordId);
    }
    selectionEpoch += 1;
    dirty = true;
    updateWordButtons();
    setStatus("Đang chờ lưu nháp…", false);
    scheduleDraftSave();
  }

  function cancelDraftTimer() {
    if (saveTimer !== null) {
      clearTimeout(saveTimer);
      saveTimer = null;
    }
  }

  function scheduleDraftSave() {
    cancelDraftTimer();
    saveTimer = setTimeout(() => {
      saveTimer = null;
      enqueueDraftSave();
    }, EMPTY_HINT_DELAY_MS);
  }

  function draftPayload(epoch) {
    return {
      sentence_id: sentenceId,
      sentence_version: sentenceVersion,
      expected_revision: revision,
      selected_word_ids: Array.from(selected),
      split: state.split,
      batch_id: state.batch.id,
      epoch,
    };
  }

  function enqueueDraftSave() {
    saveChain = saveChain.then(async () => {
      const epoch = selectionEpoch;
      if (!dirty || busy) return;
      setStatus("Đang lưu nháp…", false);
      try {
        const payload = draftPayload(epoch);
        const data = await apiPost("/api/draft", payload);
        revision = data.item.revision;
        sentenceVersion = data.item.sentence_version;
        state.batch = data.batch;
        lastSavedEpoch = epoch;
        if (epoch === selectionEpoch) {
          dirty = false;
          setStatus("Đã lưu nháp", false);
        } else if (!busy) {
          scheduleDraftSave();
        }
      } catch (error) {
        setStatus("Không lưu được nháp: " + error.message, true);
      }
    });
    return saveChain;
  }

  async function loadState(batch, sentence) {
    if (busy) return;
    setBusy(true);
    cancelDraftTimer();
    try {
      await saveChain;
      const query = new URLSearchParams();
      query.set("split", state ? state.split : initialSplit);
      if (batch) query.set("batch", batch);
      if (sentence) query.set("sentence", sentence);
      const data = await apiGet(query);
      state = data;
      dirty = false;
      selectionEpoch = 0;
      lastSavedEpoch = 0;
      applyItemPayload(data.item);
      setStatus("", false);
    } catch (error) {
      setStatus("Không tải được câu: " + error.message, true);
      setBusy(false);
    }
  }

  function confirmPayload(mode) {
    return {
      sentence_id: sentenceId,
      sentence_version: sentenceVersion,
      expected_revision: revision,
      selected_word_ids: mode === "selected" ? Array.from(selected) : [],
      mode,
      split: state.split,
      batch_id: state.batch.id,
    };
  }

  async function confirm(mode) {
    if (busy || !state) return;
    setBusy(true);
    cancelDraftTimer();
    dirty = false;
    setStatus("Đang lưu…", false);
    try {
      await saveChain;
      const data = await apiPost("/api/confirm", confirmPayload(mode));
      state = data;
      applyItemPayload(data.item);
      if (data.batch.complete) {
        // Move on to the next incomplete batch, or show the completed batch.
        const nextQuery = new URLSearchParams();
        nextQuery.set("split", state.split);
        try {
          const next = await apiGet(nextQuery);
          if (next.batch.id !== state.batch.id) {
            state = next;
            applyItemPayload(next.item);
            setStatus("", false);
          } else {
            setStatus("Đã hoàn tất lô " + state.batch.id, false);
          }
        } catch (error) {
          // Final batch complete: keep the completed state and say so.
          setStatus("Đã hoàn tất lô " + state.batch.id, false);
        }
      } else {
        setStatus(mode === "skip" ? "Đã bỏ qua và bù câu cùng nhóm" : "Đã lưu", false);
      }
    } catch (error) {
      dirty = true;
      setStatus("Không lưu được: " + error.message, true);
      setBusy(false);
    }
  }

  function goBack() {
    if (busy || !state) return;
    const index = state.batch.current_index;
    if (index <= 0) return;
    const previous = state.batch.items[index - 1];
    loadState(state.batch.id, previous.sentence_id);
  }

  function goForward() {
    if (busy || !state) return;
    const index = state.batch.current_index;
    const next = state.batch.items[index + 1];
    if (!next) return;
    loadState(state.batch.id, next.sentence_id);
  }

  confirmBtn.addEventListener("click", () => confirm("selected"));
  knowAllBtn.addEventListener("click", () => confirm("know_all"));
  skipBtn.addEventListener("click", () => confirm("skip"));
  backBtn.addEventListener("click", goBack);

  document.addEventListener("keydown", (event) => {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const target = event.target;
    const inWord = target && target.closest && target.closest("button.word");
    if (event.key === "Enter") {
      if (inWord) return; // native click on selected word
      event.preventDefault();
      confirm("selected");
    } else if (event.key === "k" || event.key === "K") {
      event.preventDefault();
      confirm("know_all");
    } else if (event.key === "s" || event.key === "S") {
      event.preventDefault();
      confirm("skip");
    } else if (event.key === "b" || event.key === "B" || event.key === "ArrowLeft") {
      event.preventDefault();
      goBack();
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      goForward();
    }
  });

  loadState(null, null);
})();
