<script setup>
import { ref, onMounted } from "vue";
import { createToaster } from "@meforma/vue-toaster";

const toaster = createToaster({ position: "top-right", duration: 3000 });

const data = ref({ audiobooks: [], scripts: [], nameplates: [] });
const isLoading = ref(false);
const editingTaskId = ref(null);
const draftName = ref("");

const fetchAudiobooks = async () => {
  isLoading.value = true;
  try {
    const res = await fetch("http://127.0.0.1:8000/audiobooks/");
    if (!res.ok) throw new Error("Błąd pobierania listy");
    data.value = await res.json();
  } catch (error) {
    toaster.error(error.message || "Błąd komunikacji z serwerem.");
  } finally {
    isLoading.value = false;
  }
};

const standaloneScripts = () =>
  data.value.scripts.filter((s) => !s.has_audiobook);

const startRename = (book) => {
  editingTaskId.value = book.task_id;
  draftName.value = book.name;
};

const cancelRename = () => {
  editingTaskId.value = null;
  draftName.value = "";
};

const saveRename = async (book) => {
  const name = draftName.value.trim();
  if (!name) {
    toaster.warning("Nazwa nie może być pusta.");
    return;
  }
  try {
    const res = await fetch(
      `http://127.0.0.1:8000/audiobooks/${book.task_id}/name`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      },
    );
    if (!res.ok) {
      const err = await res.json().catch(() => null);
      throw new Error(err?.detail || "Błąd zmiany nazwy");
    }
    book.name = name;
    toaster.success("Nazwa zapisana.");
  } catch (error) {
    toaster.error(error.message);
  } finally {
    cancelRename();
  }
};

const deleteAudiobook = async (book) => {
  if (
    !confirm(
      `⚠️ Usunąć audiobook "${book.name}"?\nUsunięte zostaną: audio, SRT i FCPXML.`,
    )
  ) {
    return;
  }
  try {
    const res = await fetch(
      `http://127.0.0.1:8000/audiobooks/${book.task_id}`,
      { method: "DELETE" },
    );
    if (!res.ok) throw new Error("Błąd usuwania");
    toaster.success("Audiobook usunięty.");
    fetchAudiobooks();
  } catch (error) {
    toaster.error(error.message);
  }
};

const deleteScript = async (script) => {
  if (!confirm(`Usunąć skrypt "${script.filename}"?`)) return;
  try {
    const res = await fetch(
      `http://127.0.0.1:8000/audiobooks/script/${encodeURIComponent(
        script.filename,
      )}`,
      { method: "DELETE" },
    );
    if (!res.ok) throw new Error("Błąd usuwania");
    toaster.success("Skrypt usunięty.");
    fetchAudiobooks();
  } catch (error) {
    toaster.error(error.message);
  }
};

const deleteNameplate = async (np) => {
  if (!confirm(`Usunąć nameplate "${np.name}"?`)) return;
  try {
    const res = await fetch(
      `http://127.0.0.1:8000/audiobooks/nameplate/${encodeURIComponent(
        np.filename,
      )}`,
      { method: "DELETE" },
    );
    if (!res.ok) throw new Error("Błąd usuwania");
    toaster.success("Nameplate usunięty.");
    fetchAudiobooks();
  } catch (error) {
    toaster.error(error.message);
  }
};

onMounted(fetchAudiobooks);
</script>

<template>
  <div class="audiobooks-view">
    <h2 class="view-title">AUDIOBOOKS</h2>
    <p class="view-desc">
      Wygenerowane audiobooki wraz ze skryptami (SRT/FCPXML) i kartami postaci.
    </p>

    <div class="section-head">
      <h3 class="section-title">AUDIOBOOKI ({{ data.audiobooks.length }})</h3>
      <button class="nav-btn refresh-btn" :disabled="isLoading" @click="fetchAudiobooks">
        ⟳ ODŚWIEŻ
      </button>
    </div>

    <div v-if="data.audiobooks.length === 0" class="empty-box">
      Brak wygenerowanych audiobooków.
    </div>

    <div v-else class="books-grid">
      <div class="book-card" v-for="book in data.audiobooks" :key="book.task_id">
        <div class="book-header">
          <div class="book-title">
            <template v-if="editingTaskId === book.task_id">
              <input
                v-model="draftName"
                class="name-input"
                @keyup.enter="saveRename(book)"
                placeholder="Nowa nazwa..."
              />
            </template>
            <template v-else>
              <h4>{{ book.name }}</h4>
              <span class="book-meta"
                >{{ book.size_mb }} MB • {{ book.created }}</span
              >
            </template>
          </div>
          <div class="book-actions">
            <button
              v-if="editingTaskId !== book.task_id"
              class="nav-btn icon-btn"
              title="Zmień nazwę"
              @click="startRename(book)"
            >
              ✏️
            </button>
            <template v-else>
              <button class="nav-btn icon-btn" title="Zapisz" @click="saveRename(book)">
                ✔
              </button>
              <button class="nav-btn icon-btn" title="Anuluj" @click="cancelRename">
                ✖
              </button>
            </template>
            <button
              class="nav-btn icon-btn del"
              title="Usuń audiobook"
              @click="deleteAudiobook(book)"
            >
              🗑️
            </button>
          </div>
        </div>

        <audio
          :src="book.audio_url"
          controls
          preload="none"
          class="book-player"
        ></audio>

        <div class="book-files">
          <a
            v-if="book.srt_url"
            :href="book.srt_url"
            download
            class="nav-btn file-btn"
          >
            ⬇ SRT
          </a>
          <a
            v-if="book.fcpxml_url"
            :href="book.fcpxml_url"
            download
            class="nav-btn file-btn"
          >
            ⬇ FCPXML
          </a>
          <span v-if="!book.srt_url && !book.fcpxml_url" class="no-files"
            >Brak plików timeline</span
          >
        </div>
      </div>
    </div>

    <h3 class="section-title">SKRYPTY TIMELINE ({{ standaloneScripts().length }})</h3>
    <div v-if="standaloneScripts().length === 0" class="empty-box">
      Brak samodzielnych skryptów (bez powiązanego audiobooka).
    </div>
    <div v-else class="scripts-list">
      <div
        class="script-row"
        v-for="script in standaloneScripts()"
        :key="script.filename"
      >
        <div class="script-info">
          <span class="script-kind" :class="script.kind">
            {{ script.kind === "srt" ? "SRT" : "FCPXML" }}
          </span>
          <span class="script-name">{{ script.filename }}</span>
          <span class="book-meta">{{ script.size_kb }} KB • {{ script.created }}</span>
        </div>
        <div class="script-actions">
          <a :href="script.url" download class="nav-btn file-btn">⬇ POBIERZ</a>
          <button
            class="nav-btn icon-btn del"
            title="Usuń skrypt"
            @click="deleteScript(script)"
          >
            🗑️
          </button>
        </div>
      </div>
    </div>

    <h3 class="section-title">NAMEPLATES ({{ data.nameplates.length }})</h3>
    <div v-if="data.nameplates.length === 0" class="empty-box">
      Brak wygenerowanych kart postaci.
    </div>
    <div v-else class="nameplates-grid">
      <div class="nameplate-card" v-for="np in data.nameplates" :key="np.filename">
        <div class="np-thumb">
          <img :src="np.url" :alt="np.name" />
        </div>
        <div class="np-info">
          <span class="np-name">{{ np.name }}</span>
          <button
            class="nav-btn icon-btn del"
            title="Usuń nameplate"
            @click="deleteNameplate(np)"
          >
            🗑️
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.audiobooks-view {
  flex: 1;
  overflow-y: auto;
  padding: 20px 40px;
}

.view-title {
  font-family: var(--font-bitroad);
  color: var(--col-brown);
  margin-bottom: 5px;
}

.view-desc {
  color: var(--col-dark);
  font-family: var(--font-breite);
  margin-bottom: 20px;
}

.section-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.section-title {
  font-family: var(--font-bitroad);
  color: var(--col-dark);
  border-bottom: 3px solid var(--col-brown);
  padding-bottom: 8px;
  margin: 20px 0 15px 0;
}

.refresh-btn {
  background-color: var(--col-lbrown);
}

.nav-btn {
  padding: 5px 15px;
  border: 2px solid var(--col-brown);
  background-color: var(--col-light);
  font-family: var(--font-bitroad);
  font-weight: bold;
  cursor: pointer;
  border-radius: 6px;
  transition: all 0.2s;
}

.nav-btn:hover {
  background-color: var(--col-brown);
  color: var(--col-light);
}

.empty-box {
  background-color: var(--col-lbrown);
  border: 2px dashed var(--col-brown);
  border-radius: 10px;
  padding: 25px;
  text-align: center;
  font-family: var(--font-breite);
  color: var(--col-brown);
}

.books-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(420px, 1fr));
  gap: 20px;
}

.book-card {
  background-color: var(--col-lbrown);
  border: 3px solid var(--col-brown);
  border-radius: 14px;
  padding: 18px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.book-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
}

.book-title h4 {
  margin: 0;
  font-family: var(--font-bitroad);
  color: var(--col-dark);
  font-size: 1.05rem;
}

.book-meta {
  font-family: var(--font-breite);
  font-size: 0.8rem;
  color: var(--col-brown);
  opacity: 0.8;
}

.name-input {
  width: 100%;
  padding: 8px;
  border: 2px solid var(--col-orange);
  border-radius: 8px;
  font-family: var(--font-bitroad);
  font-weight: bold;
  background-color: var(--col-light);
  box-sizing: border-box;
}

.book-actions {
  display: flex;
  gap: 8px;
}

.icon-btn {
  font-size: 0.9rem;
  padding: 5px 10px;
}

.icon-btn.del:hover {
  background-color: #d32f2f;
  border-color: #d32f2f;
  color: #fff;
}

.book-player {
  width: 100%;
  height: 40px;
  border-radius: 20px;
  outline: none;
}

.book-files {
  display: flex;
  gap: 10px;
  align-items: center;
}

.file-btn {
  text-decoration: none;
  background-color: var(--col-brown);
  color: var(--col-light);
  font-size: 0.8rem;
}

.no-files {
  font-family: var(--font-breite);
  font-size: 0.85rem;
  color: var(--col-brown);
  opacity: 0.7;
}

.scripts-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.script-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  background-color: var(--col-lbrown);
  border: 2px solid var(--col-brown);
  border-radius: 10px;
  padding: 12px 15px;
}

.script-info {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  min-width: 0;
}

.script-kind {
  font-family: var(--font-bitroad);
  font-weight: bold;
  font-size: 0.75rem;
  padding: 2px 8px;
  border-radius: 6px;
  border: 2px solid var(--col-brown);
}

.script-kind.srt {
  background-color: var(--col-light);
  color: var(--col-brown);
}

.script-kind.fcpxml {
  background-color: var(--col-orange);
  color: var(--col-light);
  border-color: var(--col-orange);
}

.script-name {
  font-family: var(--font-breite);
  color: var(--col-dark);
  word-break: break-all;
}

.script-actions {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}

.nameplates-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 15px;
}

.nameplate-card {
  background-color: var(--col-lbrown);
  border: 3px solid var(--col-brown);
  border-radius: 12px;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.np-thumb {
  aspect-ratio: 16 / 9;
  background-color: #000;
}

.np-thumb img {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.np-info {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 10px;
  gap: 8px;
}

.np-name {
  font-family: var(--font-bitroad);
  font-size: 0.8rem;
  color: var(--col-dark);
  word-break: break-all;
}
</style>