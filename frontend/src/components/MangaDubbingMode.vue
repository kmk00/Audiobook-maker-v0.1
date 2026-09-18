<script setup>
import { ref, onBeforeUnmount } from "vue";
import { createToaster } from "@meforma/vue-toaster";
import LoadingOverlay from "./LoadingOverlay.vue";
import draggable from "vuedraggable";

const props = defineProps({
  activeCharacter: Object,
});

const toaster = createToaster({ position: "top-right", duration: 3000 });
const isLoading = ref(false);
const loadingText = ref("");

const ocrLanguage = ref("ja");
const pages = ref([]);
const isDragging = ref(false);
const isBulkRunning = ref(false);

// --- PODGLĄD OBRAZÓW (w tym LONG STRIP) ---
const STATUS_LABELS = {
  idle: "Gotowa",
  loading: "Wczytywanie",
  detecting: "Detekcja",
  review_boxes: "Edytuj ramki",
  transcribing: "Odczytywanie",
  ready: "Do dubbingu",
  generating: "Generowanie",
  done: "Ukończona",
  error: "Błąd",
};

const statusLabel = (s) => STATUS_LABELS[s] || s;

const sortBlocksByPosition = (blocks) => {
  return [...blocks].sort((a, b) => {
    if (a.box.y !== b.box.y) return a.box.y - b.box.y;
    return a.box.x - b.box.x;
  });
};

const loadImage = (url, timeoutMs = 10000) =>
  new Promise((resolve, reject) => {
    const img = new Image();
    const timer = setTimeout(() => {
      img.src = "";
      reject(new Error("timeout"));
    }, timeoutMs);
    img.onload = () => {
      clearTimeout(timer);
      resolve(img);
    };
    img.onerror = () => {
      clearTimeout(timer);
      reject(new Error("decode-error"));
    };
    img.src = url;
  });

const preparePagePreview = async (page) => {
  try {
    const img = await loadImage(page.url);
    page.info = `${img.naturalWidth} × ${img.naturalHeight}`;
  } catch (error) {
    // timeout -> nie blokujemy podglądu (przeglądarka i tak spróbuje wyświetlić)
    if (error.message === "decode-error") {
      page.error =
        "Nie udało się odczytać obrazu. Sprawdź format pliku lub czy plik nie jest uszkodzony.";
    }
  }
};

const handleFileUpload = (event) => {
  const files = event.target.files;
  if (!files.length) return;

  for (let i = 0; i < files.length; i++) {
    const file = files[i];
    const page = {
      id: Date.now() + Math.random(),
      file: file,
      url: URL.createObjectURL(file),
      blocks: [],
      audioUrl: null,
      status: "idle",
      info: "",
      error: null,
    };
    pages.value.push(page);
    preparePagePreview(page);
  }
  event.target.value = "";
};

const removePage = (pageIdx) => {
  const page = pages.value[pageIdx];
  if (page && page.url) URL.revokeObjectURL(page.url);
  pages.value.splice(pageIdx, 1);
};

// --- ETAP 1: DETEKCJA DYMKÓW ---
const detectBubbles = async (pageIndex) => {
  const page = pages.value[pageIndex];
  page.status = "detecting";
  isLoading.value = true;
  loadingText.value = "Szukanie dymków na stronie...";

  const formData = new FormData();
  formData.append("file", page.file);
  formData.append("language", ocrLanguage.value);

  try {
    const response = await fetch(
      "http://127.0.0.1:8000/audiobook_utils/detect-bubbles",
      {
        method: "POST",
        body: formData,
      },
    );

    if (!response.ok) throw new Error("Błąd podczas detekcji dymków.");
    const data = await response.json();

    page.blocks = sortBlocksByPosition(
      data.blocks.map((b) => ({
        id: b.id,
        box: b.box,
        text: "",
        characterId: null,
        characterName: "Nieprzypisany",
        avatar: null,
        voiceDirection: "",
        emotion: "",
      })),
    );

    page.status = "review_boxes";
    toaster.success("Znaleziono dymki! Sprawdź je na obrazku po prawej.");
  } catch (error) {
    page.status = "idle";
    toaster.error("Błąd serwera: " + error.message);
  } finally {
    isLoading.value = false;
  }
};

// --- POMINIĘCIE AI (RYSUJ RĘCZNIE) ---
const startManualMode = (pageIndex) => {
  const page = pages.value[pageIndex];
  page.blocks = [];
  page.status = "review_boxes";
  toaster.info("Możesz teraz ręcznie zaznaczyć dymki na obrazku.");
};

// --- RYSOWANIE WŁASNYCH RAMEK ---
const isDrawing = ref(false);
const startPoint = ref({ x: 0, y: 0 });
const tempBox = ref(null);

const startDraw = (e) => {
  const rect = e.currentTarget.getBoundingClientRect();
  startPoint.value = {
    x: ((e.clientX - rect.left) / rect.width) * 100,
    y: ((e.clientY - rect.top) / rect.height) * 100,
  };
  isDrawing.value = true;
  tempBox.value = {
    x: startPoint.value.x,
    y: startPoint.value.y,
    width: 0,
    height: 0,
  };
};

const onDrawMove = (e) => {
  if (!isDrawing.value) return;
  const rect = e.currentTarget.getBoundingClientRect();
  const currentX = ((e.clientX - rect.left) / rect.width) * 100;
  const currentY = ((e.clientY - rect.top) / rect.height) * 100;

  tempBox.value.x = Math.min(startPoint.value.x, currentX);
  tempBox.value.y = Math.min(startPoint.value.y, currentY);
  tempBox.value.width = Math.abs(currentX - startPoint.value.x);
  tempBox.value.height = Math.abs(currentY - startPoint.value.y);
};

const stopDraw = (page) => {
  if (!isDrawing.value) return;
  isDrawing.value = false;

  if (tempBox.value.width > 2 && tempBox.value.height > 2) {
    page.blocks.push({
      id: "manual_" + Date.now(),
      box: { ...tempBox.value },
      text: "",
      characterId: null,
      characterName: "Nieprzypisany",
      avatar: null,
      voiceDirection: "",
      emotion: "",
    });
    page.blocks = sortBlocksByPosition(page.blocks);
  }
  tempBox.value = null;
};

// --- ZMIANA ROZMIARU RAMEK (także tych z detekcji AI) ---
const resizeState = ref(null);
const MIN_BOX_PX = 10;

const startResize = (e, pageIndex, blockId, corner) => {
  e.stopPropagation();
  e.preventDefault();
  const wrapper = e.currentTarget.closest(".image-wrapper");
  const block = pages.value[pageIndex].blocks.find((b) => b.id === blockId);
  if (!wrapper || !block) return;
  const rect = wrapper.getBoundingClientRect();
  resizeState.value = {
    pageIndex,
    blockId,
    corner,
    startX: e.clientX,
    startY: e.clientY,
    wrapper,
    px: {
      left: (block.box.x / 100) * rect.width,
      top: (block.box.y / 100) * rect.height,
      width: (block.box.width / 100) * rect.width,
      height: (block.box.height / 100) * rect.height,
    },
  };
  window.addEventListener("mousemove", onResizeMove);
  window.addEventListener("mouseup", onResizeEnd);
};

const onResizeMove = (e) => {
  const rs = resizeState.value;
  if (!rs) return;
  const rect = rs.wrapper.getBoundingClientRect();
  const dx = e.clientX - rs.startX;
  const dy = e.clientY - rs.startY;

  const px = rs.px;
  const right = px.left + px.width;
  const bottom = px.top + px.height;

  let left = px.left;
  let top = px.top;
  let width = px.width;
  let height = px.height;
  const c = rs.corner;

  // Pozioma zmiana prawej / lewej krawędzi
  if (c === "br" || c === "tr") {
    width = Math.min(Math.max(MIN_BOX_PX, px.width + dx), rect.width - left);
  } else if (c === "bl" || c === "tl") {
    left = Math.min(Math.max(0, px.left + dx), right - MIN_BOX_PX);
    width = right - left;
  }

  // Pionowa zmiana dolnej / górnej krawędzi
  if (c === "br" || c === "bl") {
    height = Math.min(Math.max(MIN_BOX_PX, px.height + dy), rect.height - top);
  } else if (c === "tr" || c === "tl") {
    top = Math.min(Math.max(0, px.top + dy), bottom - MIN_BOX_PX);
    height = bottom - top;
  }

  const block = pages.value[rs.pageIndex].blocks.find((b) => b.id === rs.blockId);
  if (!block) return;
  block.box.x = (left / rect.width) * 100;
  block.box.y = (top / rect.height) * 100;
  block.box.width = (width / rect.width) * 100;
  block.box.height = (height / rect.height) * 100;
};

const onResizeEnd = () => {
  resizeState.value = null;
  window.removeEventListener("mousemove", onResizeMove);
  window.removeEventListener("mouseup", onResizeEnd);
};

// --- PRZESUWANIE RAMEK ---
const moveState = ref(null);

const startMove = (e, pageIndex, blockId) => {
  e.stopPropagation();
  e.preventDefault();
  const wrapper = e.currentTarget.closest(".image-wrapper");
  const block = pages.value[pageIndex].blocks.find((b) => b.id === blockId);
  if (!wrapper || !block) return;
  moveState.value = {
    pageIndex,
    blockId,
    startX: e.clientX,
    startY: e.clientY,
    startBox: { ...block.box },
    wrapper,
  };
  window.addEventListener("mousemove", onMoveMove);
  window.addEventListener("mouseup", onMoveEnd);
};

const onMoveMove = (e) => {
  const ms = moveState.value;
  if (!ms) return;
  const rect = ms.wrapper.getBoundingClientRect();
  const dx = ((e.clientX - ms.startX) / rect.width) * 100;
  const dy = ((e.clientY - ms.startY) / rect.height) * 100;
  const block = pages.value[ms.pageIndex].blocks.find((b) => b.id === ms.blockId);
  if (!block) return;
  block.box.x = Math.min(100 - block.box.width, Math.max(0, ms.startBox.x + dx));
  block.box.y = Math.min(100 - block.box.height, Math.max(0, ms.startBox.y + dy));
};

const onMoveEnd = () => {
  moveState.value = null;
  window.removeEventListener("mousemove", onMoveMove);
  window.removeEventListener("mouseup", onMoveEnd);
};

const removeBox = (pageIndex, blockId) => {
  const page = pages.value[pageIndex];
  const index = page.blocks.findIndex((b) => b.id === blockId);
  if (index > -1) {
    page.blocks.splice(index, 1);
  }
};

const onBoxClick = (event, pageIndex, blockId) => {
  const page = pages.value[pageIndex];
  if (!page) return;
  if (page.status === "review_boxes") {
    // Shift + klik usuwa ramkę (szybkie czyszczenie)
    if (event.shiftKey) removeBox(pageIndex, blockId);
    return;
  }
  if (page.status === "ready" || page.status === "done") {
    assignCharacterToBlock(pageIndex, blockId);
  }
};

// --- ETAP 2: TRANSKRYPCJA ZATWIERDZONYCH RAMEK ---
const transcribeBubbles = async (pageIndex) => {
  const page = pages.value[pageIndex];
  if (page.blocks.length === 0) {
    toaster.warning("Brak ramek do transkrypcji!");
    return;
  }

  page.status = "transcribing";
  isLoading.value = true;
  loadingText.value = "Czytanie tekstu (OCR)...";

  const formData = new FormData();
  formData.append("file", page.file);
  formData.append("language", ocrLanguage.value);

  const boxesData = page.blocks.map((b) => ({ id: b.id, box: b.box }));
  formData.append("boxes_data", JSON.stringify(boxesData));

  try {
    const response = await fetch(
      "http://127.0.0.1:8000/audiobook_utils/transcribe-bubbles",
      {
        method: "POST",
        body: formData,
      },
    );

    if (!response.ok) throw new Error("Błąd podczas transkrypcji tekstu.");
    const data = await response.json();

    data.transcriptions.forEach((trans) => {
      const block = page.blocks.find((b) => b.id === trans.id);
      if (block) block.text = trans.text;
    });

    page.blocks = sortBlocksByPosition(page.blocks);
    page.status = "ready";
    toaster.success("Tekst gotowy do reżyserii!");
  } catch (error) {
    page.status = "review_boxes";
    toaster.error("Błąd serwera: " + error.message);
  } finally {
    isLoading.value = false;
  }
};

// --- PRZESUWANIE POZYCJI STRZAŁKAMI I RĘCZNIE ---
const moveBlockUp = (pageIndex, blockIdx) => {
  if (blockIdx === 0) return;
  const blocks = pages.value[pageIndex].blocks;
  const item = blocks.splice(blockIdx, 1)[0];
  blocks.splice(blockIdx - 1, 0, item);
};

const moveBlockDown = (pageIndex, blockIdx) => {
  const blocks = pages.value[pageIndex].blocks;
  if (blockIdx === blocks.length - 1) return;
  const item = blocks.splice(blockIdx, 1)[0];
  blocks.splice(blockIdx + 1, 0, item);
};

const updateBlockPosition = (pageIndex, oldIndex, event) => {
  const blocks = pages.value[pageIndex].blocks;
  let newIndex = parseInt(event.target.value, 10) - 1;

  if (isNaN(newIndex)) {
    event.target.value = oldIndex + 1;
    return;
  }

  if (newIndex < 0) newIndex = 0;
  if (newIndex >= blocks.length) newIndex = blocks.length - 1;

  event.target.value = newIndex + 1;

  if (oldIndex === newIndex) return;

  const item = blocks.splice(oldIndex, 1)[0];
  blocks.splice(newIndex, 0, item);
};

// --- PRZYPISANIE POSTACI ---
const assignCharacterToBlock = (pageIndex, blockId) => {
  if (!props.activeCharacter) {
    toaster.warning("Wybierz najpierw postać z lewego panelu bocznego!");
    return;
  }

  const block = pages.value[pageIndex].blocks.find((b) => b.id === blockId);
  if (!block) return;

  if (block.characterId === props.activeCharacter.id) {
    block.characterId = null;
    block.characterName = "Nieprzypisany";
    block.avatar = null;
    return;
  }

  block.characterId = props.activeCharacter.id;
  block.characterName = props.activeCharacter.name;
  block.avatar = props.activeCharacter.avatar_path;
};

const onBlocksReorder = (pageIndex, newBlocks) => {
  if (!Array.isArray(newBlocks)) {
    console.error("newBlocks nie jest tablicą:", newBlocks);
    return;
  }
  if (!pages.value[pageIndex]) {
    console.error("Nie znaleziono strony o indeksie:", pageIndex);
    return;
  }
  pages.value[pageIndex].blocks = [...newBlocks];
};

const getAvatarUrl = (path) => {
  if (!path) return "/emilia.png";
  return `http://127.0.0.1:8000/${path.replace("characters/", "static_characters/")}`;
};

// --- DETEKCJA EMOCJI / REŻYSERIA GŁOSU (Ollama) ---
const analyzingBlockId = ref(null);

const runEmotionAnalysis = async (pageIndex, blockIndex) => {
  const page = pages.value[pageIndex];
  const block = page.blocks[blockIndex];
  const lines = page.blocks.map((b) => ({
    speaker: b.characterName,
    text: b.text,
  }));
  const res = await fetch("http://127.0.0.1:8000/emotions/analyze", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      lines,
      target_index: blockIndex,
      language: ocrLanguage.value,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => null);
    throw new Error(err?.detail || "Błąd analizy emocji.");
  }
  const data = await res.json();
  block.voiceDirection = data.direction || "";
  block.emotion = data.emotion || "";
};

const analyzeEmotion = async (pageIndex, blockIndex) => {
  const block = pages.value[pageIndex].blocks[blockIndex];
  if (!block || !block.text.trim()) {
    toaster.warning("Ta kwestia nie ma tekstu do analizy.");
    return;
  }
  analyzingBlockId.value = block.id;
  try {
    await runEmotionAnalysis(pageIndex, blockIndex);
  } catch (error) {
    toaster.error(error.message);
  } finally {
    analyzingBlockId.value = null;
  }
};

const analyzeAllEmotions = async (pageIndex) => {
  const page = pages.value[pageIndex];
  const targets = page.blocks
    .map((block, index) => ({ block, index }))
    .filter(({ block }) => block.text.trim() !== "");
  if (targets.length === 0) {
    toaster.info("Brak kwestii z tekstem do analizy.");
    return;
  }
  isBulkRunning.value = true;
  let ok = 0;
  let fail = 0;
  for (const { index } of targets) {
    analyzingBlockId.value = page.blocks[index].id;
    try {
      await runEmotionAnalysis(pageIndex, index);
      ok++;
    } catch (error) {
      fail++;
      if (ok === 0 && fail === 1) toaster.error(error.message);
    }
  }
  analyzingBlockId.value = null;
  isBulkRunning.value = false;
  if (fail) {
    toaster.warning(`Wykryto emocje dla ${ok} kwestii, błędy: ${fail}.`);
  } else {
    toaster.success(`Wykryto emocje dla ${ok} kwestii.`);
  }
};

// --- ETAP 3: GENEROWANIE AUDIO ---
const generateAudioForPage = async (pageIndex) => {
  const page = pages.value[pageIndex];
  const validBlocks = page.blocks.filter((b) => b.text.trim() !== "");

  if (validBlocks.length === 0) {
    toaster.warning("Ta strona nie ma przypisanego żadnego tekstu!");
    return;
  }

  const payload = {
    mode: "manga",
    language: ocrLanguage.value,
    page_id: page.id,
    blocks: validBlocks.map((block) => ({
      character_id: block.characterId,
      text: block.voiceDirection
        ? `<<${block.voiceDirection}>> ${block.text.trim()}`
        : block.text.trim(),
    })),
  };

  page.status = "generating";
  isLoading.value = true;
  loadingText.value = `Generowanie dubbingu strony ${pageIndex + 1}...`;

  try {
    const response = await fetch(
      "http://127.0.0.1:8000/tts/generate-audiobook",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      },
    );

    if (!response.ok) throw new Error("Błąd podczas wysyłania zadań.");

    const data = await response.json();
    await pollTaskStatus(data.task_id, pageIndex);
  } catch (error) {
    page.status = "ready";
    isLoading.value = false;
    toaster.error(error.message);
  }
};

const pollTaskStatus = async (taskId, pageIndex) => {
  try {
    const res = await fetch(`http://127.0.0.1:8000/tts/task-status/${taskId}`);
    const data = await res.json();
    const page = pages.value[pageIndex];

    if (data.status === "completed") {
      isLoading.value = false;
      page.audioUrl = data.file_url;
      page.status = "done";
      toaster.success(`Dubbing strony ${pageIndex + 1} gotowy!`);
    } else if (data.status === "error") {
      isLoading.value = false;
      page.status = "ready";
      toaster.error("Błąd generowania: " + data.error);
    } else {
      loadingText.value = data.message || "Nagrywanie w studiu...";
      setTimeout(() => pollTaskStatus(taskId, pageIndex), 3000);
    }
  } catch (error) {
    isLoading.value = false;
    pages.value[pageIndex].status = "ready";
    toaster.error("Błąd komunikacji z serwerem.");
  }
};

// --- STEROWANIE ZBIORCZE DLA WSZYSTKICH STRON ---
const detectAllBubbles = async () => {
  if (isBulkRunning.value) return;
  const targets = pages.value
    .map((page, index) => ({ page, index }))
    .filter(({ page }) => page.status === "idle" && !page.error);

  if (targets.length === 0) {
    toaster.info("Brak stron gotowych do detekcji dymków.");
    return;
  }

  isBulkRunning.value = true;
  try {
    for (const { index } of targets) {
      await detectBubbles(index);
    }
    toaster.success(`Detekcja zakończona dla ${targets.length} stron.`);
  } finally {
    isBulkRunning.value = false;
  }
};

const generateAllAudio = async () => {
  if (isBulkRunning.value) return;
  const targets = pages.value
    .map((page, index) => ({ page, index }))
    .filter(
      ({ page }) =>
        (page.status === "ready" || page.status === "done") &&
        page.blocks.some((b) => b.text.trim() !== ""),
    );

  if (targets.length === 0) {
    toaster.info("Brak stron z tekstem gotowym do wygenerowania dubbingu.");
    return;
  }

  isBulkRunning.value = true;
  try {
    for (const { index } of targets) {
      await generateAudioForPage(index);
    }
    toaster.success(`Generowanie dubbingu zakończone dla ${targets.length} stron.`);
  } finally {
    isBulkRunning.value = false;
  }
};

onBeforeUnmount(() => {
  window.removeEventListener("mousemove", onResizeMove);
  window.removeEventListener("mouseup", onResizeEnd);
  window.removeEventListener("mousemove", onMoveMove);
  window.removeEventListener("mouseup", onMoveEnd);
  pages.value.forEach((p) => {
    if (p.url) URL.revokeObjectURL(p.url);
  });
});
</script>

<template>
  <div class="mode-container">
    <LoadingOverlay v-if="isLoading" :text="loadingText" />

    <div class="manga-header">
      <h2>MANGA DUBBING STUDIO</h2>

      <div class="header-actions">
        <div class="lang-switch">
          <label>Język OCR:</label>
          <select v-model="ocrLanguage" class="nav-btn">
            <option value="ja">Japoński (manga-ocr)</option>
            <option value="en">Angielski (EasyOCR)</option>
          </select>
        </div>

        <div class="upload-btn-wrapper">
          <label for="manga-upload" class="nav-btn file-label"
            >+ DODAJ STRONĘ MANGI</label
          >
          <input
            type="file"
            id="manga-upload"
            accept="image/*"
            @change="handleFileUpload"
            multiple
            hidden
          />
        </div>

        <div class="bulk-actions" v-if="pages.length > 0">
          <button
            class="nav-btn action-btn"
            :disabled="isBulkRunning"
            title="Wykryj dymki na wszystkich stronach"
            @click="detectAllBubbles"
          >
            🔍 ZNAJDŹ WSZYSTKIE
          </button>
          <button
            class="nav-btn play-btn"
            :disabled="isBulkRunning"
            title="Wygeneruj dubbing dla wszystkich stron"
            @click="generateAllAudio"
          >
            🎙️ GENERUJ WSZYSTKIE
          </button>
        </div>
      </div>
    </div>

    <div class="pages-scroll-container">
      <div v-if="pages.length === 0" class="empty-state">
        <p>Wgraj zdjęcie komiksu, aby rozpocząć!</p>
        <p class="empty-hint">
          Obsługuje pojedyncze strony oraz długie paski (long strip). Wysokie
          obrazy przewijasz wewnątrz karty — OCR zawsze działa na oryginale.
        </p>
      </div>

      <div class="page-card" v-for="(page, pageIdx) in pages" :key="page.id">
        <div class="page-card-header">
          <div class="page-title-block">
            <h3>
              Strona {{ pageIdx + 1 }}
              <span class="page-status-badge" :class="page.status">
                {{ statusLabel(page.status) }}
              </span>
            </h3>
            <p class="page-meta" v-if="page.info">
              {{ page.info }}
            </p>
          </div>

          <div class="page-actions">
            <button
              v-if="page.status === 'idle'"
              class="nav-btn action-btn"
              :disabled="isBulkRunning"
              @click="detectBubbles(pageIdx)"
            >
              1. ZNAJDŹ DYMKI (AI)
            </button>

            <button
              v-if="page.status === 'idle'"
              class="nav-btn action-btn"
              :disabled="isBulkRunning"
              @click="startManualMode(pageIdx)"
            >
              LUB RYSUJ RĘCZNIE
            </button>

            <button
              v-if="page.status === 'review_boxes'"
              class="nav-btn action-btn highlight"
              :disabled="isBulkRunning"
              @click="transcribeBubbles(pageIdx)"
            >
              2. ZATWIERDŹ I CZYTAJ TEKST
            </button>

            <button
              v-if="page.status === 'ready' || page.status === 'done'"
              class="nav-btn emotion-all-btn"
              :disabled="isBulkRunning"
              title="Wykryj emocje dla wszystkich kwestii na tej stronie (Ollama)"
              @click="analyzeAllEmotions(pageIdx)"
            >
              🎭 EMOCJE (AI)
            </button>

            <button
              v-if="page.status === 'ready' || page.status === 'done'"
              class="nav-btn play-btn"
              :disabled="isBulkRunning"
              @click="generateAudioForPage(pageIdx)"
            >
              3. 🎙️ GENERUJ DUBBING
            </button>

            <button
              class="nav-btn delete-btn"
              :disabled="isBulkRunning"
              title="Usuń stronę"
              @click="removePage(pageIdx)"
            >
              ✖
            </button>
          </div>
        </div>

        <div v-if="page.status === 'loading'" class="page-message">
          <div class="spinner"></div>
          <p>Wczytywanie obrazu...</p>
        </div>

        <div v-else-if="page.error" class="page-message error">
          <p>⚠️ {{ page.error }}</p>
          <button class="nav-btn action-btn" @click="removePage(pageIdx)">
            USUŃ STRONĘ
          </button>
        </div>

        <template v-else>
          <div class="manga-workspace">
            <div class="image-panel-scroll">
              <div
                class="image-wrapper"
                @mousedown="
                  page.status === 'review_boxes' ? startDraw($event) : null
                "
                @mousemove="
                  page.status === 'review_boxes' ? onDrawMove($event) : null
                "
                @mouseup="page.status === 'review_boxes' ? stopDraw(page) : null"
                @mouseleave="
                  page.status === 'review_boxes' ? stopDraw(page) : null
                "
              >
                <img :src="page.url" class="manga-image" draggable="false" />

                <div
                  v-if="tempBox"
                  class="bounding-box temp-box"
                  :style="{
                    left: tempBox.x + '%',
                    top: tempBox.y + '%',
                    width: tempBox.width + '%',
                    height: tempBox.height + '%',
                  }"
                ></div>

                <div
                  v-for="(block, blockIdx) in page.blocks"
                  :key="block.id"
                  class="bounding-box"
                  :class="{
                    'review-mode': page.status === 'review_boxes',
                    'ready-mode':
                      page.status === 'ready' || page.status === 'done',
                    'assigned-box': block.characterId !== null,
                  }"
                  :style="{
                    left: block.box.x + '%',
                    top: block.box.y + '%',
                    width: block.box.width + '%',
                    height: block.box.height + '%',
                  }"
                  @mousedown.stop.prevent="
                    page.status === 'review_boxes'
                      ? startMove($event, pageIdx, block.id)
                      : null
                  "
                  @click.stop="onBoxClick($event, pageIdx, block.id)"
                >
                  <div class="box-badge">{{ blockIdx + 1 }}</div>

                  <button
                    v-if="page.status === 'review_boxes'"
                    class="remove-box-btn"
                    title="Usuń tę ramkę (lub Shift + klik na ramce)"
                    @mousedown.stop
                    @click.stop="removeBox(pageIdx, block.id)"
                  >
                    ✖
                  </button>

                  <span
                    v-if="page.status === 'review_boxes'"
                    class="resize-handle tl"
                    title="Zmień rozmiar"
                    @mousedown.stop.prevent="
                      startResize($event, pageIdx, block.id, 'tl')
                    "
                  ></span>
                  <span
                    v-if="page.status === 'review_boxes'"
                    class="resize-handle tr"
                    title="Zmień rozmiar"
                    @mousedown.stop.prevent="
                      startResize($event, pageIdx, block.id, 'tr')
                    "
                  ></span>
                  <span
                    v-if="page.status === 'review_boxes'"
                    class="resize-handle bl"
                    title="Zmień rozmiar"
                    @mousedown.stop.prevent="
                      startResize($event, pageIdx, block.id, 'bl')
                    "
                  ></span>
                  <span
                    v-if="page.status === 'review_boxes'"
                    class="resize-handle br"
                    title="Zmień rozmiar"
                    @mousedown.stop.prevent="
                      startResize($event, pageIdx, block.id, 'br')
                    "
                  ></span>

                  <div class="box-avatars">
                    <div
                      v-if="
                        (page.status === 'ready' || page.status === 'done') &&
                        block.avatar
                      "
                      class="box-avatar-indicator"
                    >
                      <img :src="getAvatarUrl(block.avatar)" />
                    </div>
                  </div>
                </div>
              </div>
            </div>

            <div
              class="script-panel"
              v-if="page.status === 'ready' || page.status === 'done'"
            >
              <p class="panel-desc">
                Przypisz głos postaci klikając w [ + ] (lub w ramkę na obrazku).
                Kolejność ustalisz strzałkami, numerem lub przeciągając za ⠿.
              </p>

              <draggable
                :model-value="page.blocks"
                @update:model-value="
                  (newBlocks) => onBlocksReorder(pageIdx, newBlocks)
                "
                tag="div"
                :class="{ 'is-dragging': isDragging }"
                item-key="id"
                handle=".drag-handle"
                :animation="200"
                :force-fallback="true"
                @start="isDragging = true"
                @end="isDragging = false"
              >
                <template #item="{ element: block, index: blockIdx }">
                  <div class="script-item" :key="block.id">
                    <div class="script-main">
                      <span
                        class="drag-handle"
                        title="Przeciągnij, by zmienić kolejność"
                        >⠿</span
                      >
                      <div class="order-controls">
                        <div class="move-controls">
                          <button
                            class="move-btn"
                            title="Przesuń wyżej"
                            :disabled="blockIdx === 0"
                            @click="moveBlockUp(pageIdx, blockIdx)"
                          >
                            ▲
                          </button>
                          <button
                            class="move-btn"
                            title="Przesuń niżej"
                            :disabled="blockIdx === page.blocks.length - 1"
                            @click="moveBlockDown(pageIdx, blockIdx)"
                          >
                            ▼
                          </button>
                        </div>

                        <input
                          type="number"
                          class="order-input"
                          title="Kolejność czytania (wpisz i kliknij poza polem)"
                          :value="blockIdx + 1"
                          @change="updateBlockPosition(pageIdx, blockIdx, $event)"
                          min="1"
                          :max="page.blocks.length"
                        />
                      </div>

                      <button
                        class="script-assign-btn"
                        :class="{ assigned: block.characterId }"
                        title="Kliknij, by przypisać postać z lewego menu"
                        @click="assignCharacterToBlock(pageIdx, block.id)"
                      >
                        <img
                          v-if="block.avatar"
                          :src="getAvatarUrl(block.avatar)"
                          class="assigned-micro-avatar"
                        />
                        <span v-else>+</span>
                      </button>

                      <textarea
                        v-model="block.text"
                        class="script-textarea"
                        placeholder="Tekst..."
                      ></textarea>

                      <button
                        class="remove-script-btn"
                        title="Usuń tę kwestię"
                        @click="removeBox(pageIdx, block.id)"
                      >
                        ✖
                      </button>
                    </div>

                    <div class="script-direction">
                      <button
                        class="emotion-btn"
                        title="Wykryj emocję dla tej kwestii (Ollama)"
                        :disabled="analyzingBlockId === block.id"
                        @click="analyzeEmotion(pageIdx, blockIdx)"
                      >
                        {{ analyzingBlockId === block.id ? "…" : "✨" }}
                      </button>
                      <input
                        v-model="block.voiceDirection"
                        class="direction-input"
                        placeholder="voice direction, np. speaks softly, worried…"
                      />
                      <span v-if="block.emotion" class="emotion-tag">{{
                        block.emotion
                      }}</span>
                      <span
                        v-if="block.voiceDirection"
                        class="direction-clear"
                        title="Wyczyść kierunek"
                        @click="
                          block.voiceDirection = '';
                          block.emotion = '';
                        "
                        >✖</span
                      >
                    </div>
                  </div>
                </template>
              </draggable>
            </div>
          </div>

          <div v-if="page.audioUrl" class="page-audio-player">
            <p class="audio-label">Gotowy Dubbing Strony:</p>
            <audio :src="page.audioUrl" controls class="result-player"></audio>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<style scoped>
.mode-container {
  display: flex;
  flex-direction: column;
  flex: 1;
  overflow: hidden;
  padding: 20px 40px;
}

.manga-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding-bottom: 20px;
  border-bottom: 3px solid var(--col-brown);
  margin-bottom: 20px;
}

.manga-header h2 {
  font-family: var(--font-bitroad);
  color: var(--col-dark);
  margin: 0;
  letter-spacing: 2px;
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 20px;
  flex-wrap: wrap;
  justify-content: flex-end;
}

.bulk-actions {
  display: flex;
  gap: 10px;
  padding-left: 20px;
  border-left: 2px solid var(--col-brown);
}

.lang-switch {
  display: flex;
  align-items: center;
  gap: 10px;
  font-family: var(--font-bitroad);
  font-weight: bold;
  color: var(--col-brown);
}

.file-label {
  background-color: var(--col-brown);
  color: var(--col-light);
  padding: 10px 20px;
  cursor: pointer;
}
.file-label:hover {
  background-color: var(--col-orange);
}

.pages-scroll-container {
  flex: 1;
  overflow-y: auto;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 30px;
  align-items: start;
  padding-right: 10px;
}
.pages-scroll-container::-webkit-scrollbar {
  width: 8px;
}
.pages-scroll-container::-webkit-scrollbar-thumb {
  background-color: var(--col-brown);
  border-radius: 10px;
}

@media (max-width: 1350px) {
  .pages-scroll-container {
    grid-template-columns: 1fr;
  }
}

.empty-state {
  margin: auto;
  font-family: var(--font-breite);
  color: var(--col-brown);
  font-size: 1.2rem;
  opacity: 0.6;
  text-align: center;
}

.empty-hint {
  font-size: 0.9rem;
  opacity: 0.8;
}

.page-card {
  background-color: var(--col-lbrown);
  border: 3px solid var(--col-brown);
  border-radius: 14px;
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 20px;
  box-shadow: 0 4px 10px rgba(0, 0, 0, 0.1);
}

.page-card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 15px;
  flex-wrap: wrap;
}

.page-title-block h3 {
  font-family: var(--font-bitroad);
  color: var(--col-brown);
  margin: 0;
  font-size: 1.3rem;
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.page-meta {
  margin: 4px 0 0;
  font-family: var(--font-breite);
  font-size: 0.85rem;
  color: var(--col-brown);
  opacity: 0.8;
}

.page-status-badge {
  font-size: 0.7rem;
  padding: 2px 10px;
  border-radius: 20px;
  font-weight: bold;
  background-color: var(--col-light);
  border: 2px solid var(--col-brown);
  color: var(--col-brown);
  white-space: nowrap;
}

.page-status-badge.loading,
.page-status-badge.detecting,
.page-status-badge.transcribing,
.page-status-badge.generating {
  background-color: var(--col-orange);
  border-color: var(--col-orange);
  color: var(--col-light);
  animation: badge-pulse 1.2s infinite ease-in-out;
}

.page-status-badge.review_boxes {
  border-color: var(--col-orange);
  color: var(--col-orange);
}

.page-status-badge.ready {
  border-color: var(--col-brown);
}

.page-status-badge.done {
  background-color: #2e7d32;
  border-color: #2e7d32;
  color: var(--col-light);
}

.page-status-badge.error {
  background-color: #d32f2f;
  border-color: #d32f2f;
  color: var(--col-light);
}

@keyframes badge-pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.55;
  }
}

.page-actions {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}

.nav-btn {
  padding: 5px 15px;
  border: 2px solid var(--col-brown);
  background-color: var(--col-light);
  font-family: var(--font-bitroad);
  font-weight: bold;
  cursor: pointer;
  transition: all 0.2s;
  border-radius: 6px;
}
.action-btn {
  background-color: var(--col-light);
  color: var(--col-brown);
}
.action-btn:hover {
  background-color: var(--col-brown);
  color: var(--col-light);
}
.action-btn.highlight {
  background-color: var(--col-orange);
  color: var(--col-light);
  border-color: var(--col-orange);
}
.play-btn {
  background-color: var(--col-dark);
  color: var(--col-light);
  border-color: var(--col-dark);
}
.play-btn:hover {
  background-color: var(--col-orange);
  border-color: var(--col-orange);
}

.emotion-all-btn {
  background-color: var(--col-light);
  color: var(--col-brown);
}
.emotion-all-btn:hover {
  background-color: var(--col-orange);
  color: var(--col-light);
  border-color: var(--col-orange);
}
.delete-btn {
  background-color: transparent;
  border: none;
  color: #d32f2f;
  font-size: 1.2rem;
  padding: 0 10px;
}
.delete-btn:hover {
  transform: scale(1.2);
}

.nav-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.nav-btn:disabled:hover {
  background-color: var(--col-light);
  color: var(--col-brown);
}
.play-btn:disabled:hover {
  background-color: var(--col-dark);
  border-color: var(--col-dark);
  color: var(--col-light);
}

.page-message {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 30px;
  font-family: var(--font-breite);
  color: var(--col-brown);
  background-color: var(--col-light);
  border: 2px dashed var(--col-brown);
  border-radius: 10px;
  text-align: center;
}

.page-message.error {
  color: #d32f2f;
  border-color: #d32f2f;
}

.spinner {
  width: 34px;
  height: 34px;
  border: 4px solid var(--col-lbrown);
  border-top-color: var(--col-orange);
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.manga-workspace {
  display: flex;
  flex-direction: column;
  gap: 20px;
  align-items: stretch;
}

.script-panel {
  width: 100%;
  max-height: 420px;
  background-color: var(--col-light);
  border: 2px solid var(--col-brown);
  border-radius: 8px;
  padding: 15px;
  overflow-y: auto;
}
.script-panel::-webkit-scrollbar {
  width: 6px;
}
.script-panel::-webkit-scrollbar-thumb {
  background-color: var(--col-brown);
  border-radius: 10px;
}

.panel-desc {
  font-family: var(--font-breite);
  color: var(--col-brown);
  font-size: 0.9rem;
  margin-top: 0;
  margin-bottom: 15px;
  text-align: center;
}

.script-item {
  display: flex;
  flex-direction: column;
  gap: 8px;
  background-color: var(--col-lbrown);
  border: 2px solid var(--col-brown);
  padding: 8px;
  border-radius: 8px;
  transition:
    opacity 0.2s,
    background-color 0.2s;
}

.script-main {
  display: flex;
  align-items: center;
  gap: 10px;
}

.script-direction {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-left: 30px;
}

.emotion-btn {
  width: 28px;
  height: 28px;
  border: 2px solid var(--col-brown);
  background-color: var(--col-light);
  border-radius: 6px;
  cursor: pointer;
  flex-shrink: 0;
  font-size: 0.9rem;
}
.emotion-btn:hover:not(:disabled) {
  background-color: var(--col-orange);
  border-color: var(--col-orange);
}
.emotion-btn:disabled {
  opacity: 0.5;
  cursor: wait;
}

.direction-input {
  flex: 1;
  min-width: 0;
  height: 28px;
  border: 1px solid var(--col-brown);
  border-radius: 4px;
  padding: 0 8px;
  font-family: var(--font-breite);
  font-size: 0.85rem;
  color: var(--col-dark);
  background-color: #fff;
}
.direction-input:focus {
  outline: none;
  border-color: var(--col-orange);
}

.emotion-tag {
  font-family: var(--font-bitroad);
  font-size: 0.7rem;
  font-weight: bold;
  padding: 2px 8px;
  border-radius: 12px;
  background-color: rgba(211, 107, 0, 0.15);
  border: 1px solid var(--col-orange);
  color: var(--col-orange);
  white-space: nowrap;
}

.direction-clear {
  color: #d32f2f;
  cursor: pointer;
  font-weight: bold;
  font-size: 0.8rem;
  padding: 0 4px;
  flex-shrink: 0;
}
.direction-clear:hover {
  transform: scale(1.2);
}

.order-controls {
  display: flex;
  align-items: center;
  gap: 8px;
}

.move-controls {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.move-btn {
  background: var(--col-light);
  border: 1px solid var(--col-brown);
  border-radius: 4px;
  color: var(--col-brown);
  cursor: pointer;
  font-size: 0.6rem;
  padding: 3px 6px;
  transition: all 0.2s;
}

.move-btn:hover:not(:disabled) {
  background-color: var(--col-brown);
  color: var(--col-light);
}

.move-btn:disabled {
  opacity: 0.3;
  cursor: not-allowed;
  border-color: rgba(60, 42, 33, 0.3);
}

.order-input {
  width: 40px;
  height: 30px;
  text-align: center;
  background-color: var(--col-brown);
  color: var(--col-light);
  font-weight: bold;
  border: none;
  border-radius: 6px;
  font-size: 0.9rem;
  -moz-appearance: textfield;
}
.order-input::-webkit-outer-spin-button,
.order-input::-webkit-inner-spin-button {
  -webkit-appearance: none;
  margin: 0;
}
.order-input:focus {
  outline: 2px solid var(--col-orange);
  background-color: var(--col-dark);
}

.box-badge {
  position: absolute;
  top: -10px;
  left: -10px;
  background-color: var(--col-dark);
  color: var(--col-light);
  font-weight: bold;
  border-radius: 50%;
  width: 20px;
  height: 20px;
  display: flex;
  justify-content: center;
  align-items: center;
  font-size: 0.7rem;
  box-shadow: 0 2px 4px rgba(0, 0, 0, 0.3);
}

.script-assign-btn {
  width: 40px;
  height: 40px;
  border-radius: 50%;
  border: 2px dashed var(--col-brown);
  background-color: var(--col-light);
  color: var(--col-brown);
  font-weight: bold;
  cursor: pointer;
  display: flex;
  justify-content: center;
  align-items: center;
  padding: 0;
  flex-shrink: 0;
}
.script-assign-btn:hover {
  border-style: solid;
  background-color: var(--col-orange);
  color: #fff;
  border-color: var(--col-orange);
}
.script-assign-btn.assigned {
  border: 2px solid var(--col-orange);
  padding: 2px;
}

.script-textarea {
  flex: 1;
  height: 40px;
  resize: none;
  border: 1px solid var(--col-brown);
  border-radius: 4px;
  padding: 5px;
  font-family: var(--font-breite);
}
.script-textarea:focus {
  outline: none;
  border-color: var(--col-orange);
}

.remove-script-btn {
  background: transparent;
  border: none;
  color: #d32f2f;
  font-size: 1.2rem;
  cursor: pointer;
  padding: 0 5px;
  transition: transform 0.2s;
}
.remove-script-btn:hover {
  transform: scale(1.2);
}

.image-panel-scroll {
  width: 100%;
  max-height: calc(100vh - 420px);
  overflow-y: auto;
  border: 3px solid var(--col-brown);
  border-radius: 8px;
  background-color: #fff;
}
.image-panel-scroll::-webkit-scrollbar {
  width: 8px;
}
.image-panel-scroll::-webkit-scrollbar-thumb {
  background-color: var(--col-brown);
  border-radius: 10px;
}

.image-wrapper {
  position: relative;
  width: 100%;
  min-height: 200px;
  user-select: none;
}
.image-wrapper::after {
  content: "Kliknij i przeciągnij, by dodać własny dymek";
  position: absolute;
  bottom: 0;
  left: 0;
  width: 100%;
  text-align: center;
  background-color: rgba(60, 42, 33, 0.8);
  color: white;
  font-family: var(--font-breite);
  font-size: 0.8rem;
  padding: 2px;
  opacity: 0;
  transition: opacity 0.3s;
  pointer-events: none;
}
.image-wrapper:hover::after {
  opacity: 1;
}

.manga-image {
  width: 100%;
  height: auto;
  display: block;
  pointer-events: none;
}

.bounding-box {
  position: absolute;
  border-radius: 4px;
  transition:
    background-color 0.2s,
    border-color 0.2s;
  pointer-events: none;
}

.bounding-box.review-mode {
  border: 2px dashed rgba(211, 47, 47, 0.8);
  pointer-events: auto;
  cursor: move;
  background-color: rgba(211, 47, 47, 0.1);
}
.bounding-box.review-mode:hover {
  background-color: rgba(211, 47, 47, 0.3);
  border-style: solid;
  border-color: #d32f2f;
}

.bounding-box.ready-mode {
  border: 2px dashed rgba(60, 42, 33, 0.5);
  pointer-events: auto;
  cursor: pointer;
}
.bounding-box.ready-mode:hover {
  background-color: rgba(255, 165, 0, 0.3);
  border-style: solid;
  border-color: var(--col-orange);
}
.bounding-box.ready-mode.assigned-box {
  border-style: solid;
  border-color: var(--col-orange);
  background-color: rgba(255, 165, 0, 0.15);
}

.temp-box {
  background-color: rgba(255, 165, 0, 0.2);
  border: 3px solid var(--col-orange);
  pointer-events: none;
}

.remove-box-btn {
  position: absolute;
  top: -13px;
  left: 50%;
  transform: translateX(-50%);
  background-color: #d32f2f;
  color: white;
  border: none;
  border-radius: 50%;
  width: 20px;
  height: 20px;
  font-size: 0.7rem;
  cursor: pointer;
  display: flex;
  justify-content: center;
  align-items: center;
  box-shadow: 0 2px 4px rgba(0, 0, 0, 0.3);
  z-index: 8;
}
.remove-box-btn:hover {
  transform: translateX(-50%) scale(1.15);
  background-color: red;
}

.resize-handle {
  position: absolute;
  width: 14px;
  height: 14px;
  background-color: var(--col-orange);
  border: 2px solid #fff;
  border-radius: 3px;
  z-index: 6;
}
.resize-handle.tl {
  top: -7px;
  left: -7px;
  cursor: nwse-resize;
}
.resize-handle.tr {
  top: -7px;
  right: -7px;
  cursor: nesw-resize;
}
.resize-handle.bl {
  bottom: -7px;
  left: -7px;
  cursor: nesw-resize;
}
.resize-handle.br {
  bottom: -7px;
  right: -7px;
  cursor: nwse-resize;
}
.resize-handle:hover {
  transform: scale(1.15);
}

.box-avatars {
  position: absolute;
  bottom: -15px;
  right: -15px;
  z-index: 5;
  pointer-events: none;
}

.box-avatar-indicator {
  width: 35px;
  height: 35px;
  border-radius: 50%;
  border: 2px solid var(--col-orange);
  background-color: var(--col-light);
  overflow: hidden;
  box-shadow: 0 3px 6px rgba(0, 0, 0, 0.3);
}
.box-avatar-indicator img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.assigned-micro-avatar {
  width: 100%;
  height: 100%;
  border-radius: 50%;
  object-fit: cover;
}

.page-audio-player {
  display: flex;
  align-items: center;
  gap: 15px;
  background-color: var(--col-dark);
  padding: 10px 20px;
  border-radius: 10px;
  margin-top: 10px;
}
.audio-label {
  color: var(--col-orange);
  font-family: var(--font-bitroad);
  margin: 0;
}
.result-player {
  flex: 1;
  height: 40px;
  border-radius: 20px;
  outline: none;
}

.drag-handle {
  cursor: grab;
  color: var(--col-brown);
  font-size: 1.2rem;
  padding: 0 4px;
  opacity: 0.5;
  flex-shrink: 0;
}
.drag-handle:hover {
  opacity: 1;
}
.drag-handle:active {
  cursor: grabbing;
}

.no-select {
  user-select: none;
}

:deep(.sortable-ghost) {
  opacity: 0.3;
  background-color: var(--col-brown) !important;
}

:deep(.sortable-fallback) {
  opacity: 0.85 !important;
  box-shadow: 0 8px 20px rgba(0, 0, 0, 0.25);
  transform: rotate(1deg);
}
</style>