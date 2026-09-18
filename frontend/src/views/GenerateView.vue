<script setup>
import { ref, computed, onMounted } from "vue";
import { useCharacterStore } from "../stores/characterStore";
import { useGenerateStore } from "../stores/generateStore";
import { createToaster } from "@meforma/vue-toaster";
import BuilderMode from "../components/BuilderMode.vue";
import LongTextMode from "../components/LongTextMode.vue";
import ReZeroMode from "../components/ReZeroMode.vue";
import MangaDubbingMode from "../components/MangaDubbingMode.vue";
import MultiFilesMode from "../components/MultiFilesMode.vue";

const characterStore = useCharacterStore();
const generateStore = useGenerateStore();

const searchQuery = ref("");
const isSearchOpen = ref(false);
const activeCharacter = ref(null);
const hoveredCharacter = ref(null);
const selectedTags = ref([]);
const isDeleteMode = ref(false);
const isEditMode = ref(false);
const editingCharacter = ref(null);
const editName = ref("");
const editAvatarFile = ref(null);
const avatarVersion = ref({});

onMounted(() => {
  characterStore.fetchCharacters();
});

const toaster = createToaster({ position: "top-right", duration: 3000 });

const allAvailableTags = computed(() => {
  const tagsSet = new Set();
  characterStore.characters.forEach((char) => {
    if (char.tags && Array.isArray(char.tags)) {
      char.tags.forEach((tag) => tagsSet.add(tag));
    }
  });
  return Array.from(tagsSet).sort();
});

const toggleTagFilter = (tag) => {
  const index = selectedTags.value.indexOf(tag);
  if (index > -1) {
    selectedTags.value.splice(index, 1);
  } else {
    selectedTags.value.push(tag);
  }
};

const toggleSearch = () => {
  isSearchOpen.value = !isSearchOpen.value;
  if (!isSearchOpen.value) {
    searchQuery.value = "";
    selectedTags.value = [];
  }
};

const filteredCharacters = computed(() => {
  let result = characterStore.characters;

  if (searchQuery.value) {
    const query = searchQuery.value.toLowerCase();
    result = result.filter((char) => {
      const matchName = char.name.toLowerCase().includes(query);

      const matchTag =
        char.tags && char.tags.some((t) => t.toLowerCase().includes(query));

      const matchCategory =
        char.category && char.category.toLowerCase().includes(query);

      return matchName || matchTag || matchCategory;
    });
  }

  if (selectedTags.value.length > 0) {
    result = result.filter((char) => {
      if (!char.tags) return false;
      return selectedTags.value.every((t) => char.tags.includes(t));
    });
  }

  return result;
});

const groupedCharacters = computed(() => {
  const groups = {};

  filteredCharacters.value.forEach((char) => {
    const cat = char.category ? char.category.trim() : "Inne";
    if (!groups[cat]) {
      groups[cat] = [];
    }
    groups[cat].push(char);
  });

  return Object.keys(groups)
    .sort((a, b) => {
      if (a === "Inne") return 1;
      if (b === "Inne") return -1;
      return a.localeCompare(b);
    })
    .map((cat) => ({
      category: cat,
      characters: groups[cat],
    }));
});

const selectCharacter = (char) => {
  if (activeCharacter.value && activeCharacter.value.id === char.id) {
    activeCharacter.value = null;
  } else {
    activeCharacter.value = char;
  }
};

const toggleEditMode = () => {
  isEditMode.value = !isEditMode.value;
  closeEditPopup();
  if (isEditMode.value && isDeleteMode.value) {
    isDeleteMode.value = false;
  }
};

const openEditPopup = (char) => {
  editingCharacter.value = char;
  editName.value = char.name;
  editAvatarFile.value = null;
};

const closeEditPopup = () => {
  editingCharacter.value = null;
  editAvatarFile.value = null;
};

const onEditAvatarChange = (event) => {
  const file = event.target.files[0];
  editAvatarFile.value = file || null;
};

const saveCharacterEdit = async () => {
  const char = editingCharacter.value;
  if (!char) return;

  const trimmedName = editName.value.trim();
  if (!trimmedName) {
    toaster.warning("Nazwa postaci nie może być pusta.");
    return;
  }

  const nameChanged = trimmedName !== char.name;
  if (!nameChanged && !editAvatarFile.value) {
    toaster.info("Brak zmian do zapisania.");
    return;
  }

  const formData = new FormData();
  if (nameChanged) formData.append("name", trimmedName);
  if (editAvatarFile.value) formData.append("avatar_file", editAvatarFile.value);

  try {
    await characterStore.updateCharacter(char.id, formData);
    avatarVersion.value[char.id] = Date.now();
    toaster.success(`Postać ${trimmedName} została zaktualizowana.`);
    closeEditPopup();
  } catch (error) {
    toaster.error(error.message || "Błąd podczas aktualizacji postaci.");
  }
};

const handleCharacterClick = async (char) => {
  if (isDeleteMode.value) {
    if (
      confirm(
        `⚠️ Czy na pewno chcesz trwale usunąć postać: ${char.name.toUpperCase()}?\nZniknie ona bezpowrotnie wraz z przypisanymi plikami.`,
      )
    ) {
      try {
        const response = await fetch(
          `http://127.0.0.1:8000/characters/${char.id}`,
          {
            method: "DELETE",
          },
        );

        if (!response.ok) throw new Error("Błąd podczas usuwania na serwerze");

        const index = characterStore.characters.findIndex(
          (c) => c.id === char.id,
        );
        if (index > -1) {
          characterStore.characters.splice(index, 1);
        }

        if (activeCharacter.value?.id === char.id) {
          activeCharacter.value = null;
        }

        toaster.success(`Postać ${char.name} została usunięta.`);
      } catch (error) {
        toaster.error(error.message);
      }
    }
  } else if (isEditMode.value) {
    openEditPopup(char);
  } else {
    selectCharacter(char);
  }
};

const getAvatarUrl = (char) => {
  const path = char.avatar_path;
  if (!path) return "/emilia.png";
  const fixedPath = path.replace("characters/", "static_characters/");
  let url = `http://127.0.0.1:8000/${fixedPath}`;
  if (avatarVersion.value[char.id]) {
    url += `?v=${avatarVersion.value[char.id]}`;
  }
  return url;
};

const previewAudio = new Audio();
const playingPreviewId = ref(null);

previewAudio.addEventListener("ended", () => {
  playingPreviewId.value = null;
});

previewAudio.addEventListener("error", () => {
  if (playingPreviewId.value !== null) {
    toaster.error("Nie udało się odtworzyć podglądu głosu.");
    playingPreviewId.value = null;
  }
});

const getPreviewUrl = (char) => {
  if (!char.preview_path) return null;
  const fixedPath = char.preview_path.replace(
    "characters/",
    "static_characters/",
  );
  return `http://127.0.0.1:8000/${fixedPath}`;
};

const toggleVoicePreview = (char) => {
  const url = getPreviewUrl(char);
  if (!url) {
    toaster.info("Ta postać nie ma zapisanego podglądu głosu.");
    return;
  }

  if (playingPreviewId.value === char.id) {
    previewAudio.pause();
    previewAudio.currentTime = 0;
    playingPreviewId.value = null;
    return;
  }

  previewAudio.pause();
  previewAudio.src = url;
  previewAudio.play();
  playingPreviewId.value = char.id;
};

const editAvatarUrl = computed(() => {
  if (editAvatarFile.value) {
    return URL.createObjectURL(editAvatarFile.value);
  }
  if (editingCharacter.value) {
    return getAvatarUrl(editingCharacter.value);
  }
  return "/emilia.png";
});

const displayCharacterName = computed(() => {
  if (
    activeCharacter.value &&
    hoveredCharacter.value &&
    activeCharacter.value.id !== hoveredCharacter.value.id
  ) {
    return `Zmień na: ${hoveredCharacter.value.name.toUpperCase()}`;
  }
  if (hoveredCharacter.value) {
    return hoveredCharacter.value.name.toUpperCase();
  }
  if (activeCharacter.value) {
    return activeCharacter.value.name.toUpperCase();
  }
  return "WYBIERZ POSTAĆ";
});
</script>

<template>
  <div class="generate-view">
    <aside class="sidebar">
      <p class="hovered-character-name">
        {{ displayCharacterName }}
      </p>

      <div class="sidebar-scroll-area">
        <div
          v-for="group in groupedCharacters"
          :key="group.category"
          class="category-group"
        >
          <div class="category-header">
            <h3>{{ group.category.toUpperCase() }}</h3>
            <div class="category-line"></div>
          </div>

          <div class="characters-grid">
            <div
              class="diamond-avatar"
              v-for="char in group.characters"
              :key="char.id"
              :class="{
                active: activeCharacter && activeCharacter.id === char.id,
                'delete-mode': isDeleteMode,
                'edit-mode': isEditMode,
                previewing: playingPreviewId === char.id,
              }"
              @click="handleCharacterClick(char)"
              @mouseover="hoveredCharacter = char"
              @mouseleave="hoveredCharacter = null"
            >
              <div class="decor-frame frame-1"></div>
              <div class="decor-frame frame-2"></div>

              <div class="avatar-inner">
                <img :src="getAvatarUrl(char)" :alt="char.name" />
              </div>

              <button
                v-if="getPreviewUrl(char)"
                class="voice-preview-btn"
                :class="{ playing: playingPreviewId === char.id }"
                :title="
                  playingPreviewId === char.id
                    ? 'Zatrzymaj podgląd głosu'
                    : 'Odtwórz podgląd głosu'
                "
                @click.stop="toggleVoicePreview(char)"
              >
                {{ playingPreviewId === char.id ? "❚❚" : "▶" }}
              </button>
            </div>
          </div>
        </div>
      </div>
      <div class="sidebar-bottom">
        <transition name="slide-fade">
          <div class="edit-popup" v-if="editingCharacter">
            <p class="edit-popup-title">EDYCJA POSTACI</p>

            <div class="edit-avatar-preview">
              <img :src="editAvatarUrl" :alt="editingCharacter.name" />
            </div>

            <label class="edit-avatar-label">
              <input
                type="file"
                accept="image/*"
                class="edit-avatar-input"
                @change="onEditAvatarChange"
              />
              ZMIEŃ OBRAZ
            </label>

            <input
              type="text"
              class="edit-name-input"
              placeholder="Nazwa postaci..."
              v-model="editName"
              @keyup.enter="saveCharacterEdit"
            />

            <div class="edit-popup-actions">
              <button class="edit-save-btn" @click="saveCharacterEdit">
                ZAPISZ
              </button>
              <button class="edit-cancel-btn" @click="closeEditPopup">
                ANULUJ
              </button>
            </div>
          </div>
        </transition>

        <transition name="slide-fade">
          <div class="filter-panel" v-if="isSearchOpen">
            <input
              type="text"
              class="search-input"
              placeholder="Wpisz nazwę lub tag..."
              v-model="searchQuery"
            />

            <div class="tags-filter-section" v-if="allAvailableTags.length > 0">
              <p class="filter-title">Filtruj po tagach:</p>
              <div class="tags-filter-list">
                <span
                  v-for="tag in allAvailableTags"
                  :key="tag"
                  class="filter-tag-pill"
                  :class="{ active: selectedTags.includes(tag) }"
                  @click="toggleTagFilter(tag)"
                >
                  {{ tag }}
                </span>
              </div>
            </div>
          </div>
        </transition>

        <div class="sidebar-actions">
          <button
            :class="['toggle-delete-btn diamond-btn', { active: isDeleteMode }]"
            @click="isDeleteMode = !isDeleteMode"
            title="Tryb usuwania postaci"
          >
            <span style="transform: rotate(-45deg); font-size: 1.2rem">🗑️</span>
          </button>

          <button
            :class="['toggle-edit-btn diamond-btn', { active: isEditMode }]"
            @click="toggleEditMode"
            title="Tryb edycji postaci"
          >
            <span style="transform: rotate(-45deg); font-size: 1.2rem">✏️</span>
          </button>

          <button
            :style="{ transform: isSearchOpen ? 'rotate(180deg)' : '' }"
            class="toggle-search-btn diamond-btn"
            @click="toggleSearch"
          >
            <img src="../assets/up-arrow.svg" alt="Szukaj postaci" />
          </button>
        </div>
      </div>
    </aside>

    <section class="editor-section">
      <BuilderMode
        v-if="generateStore.currentMode === 'builder'"
        :activeCharacter="activeCharacter"
      />
      <LongTextMode
        v-else-if="generateStore.currentMode === 'longtext'"
        :activeCharacter="activeCharacter"
      />
      <ReZeroMode
        v-else-if="generateStore.currentMode === 'rezero'"
        :activeCharacter="activeCharacter"
      />
      <MangaDubbingMode
        v-else-if="generateStore.currentMode === 'manga-dubbing'"
        :activeCharacter="activeCharacter"
      />
      <MultiFilesMode
        v-else-if="generateStore.currentMode === 'multifiles'"
        :activeCharacter="activeCharacter"
      />
    </section>
  </div>
</template>

<style scoped>
.generate-view {
  display: flex;
  height: 100%;
}

.sidebar {
  width: 480px;
  background-color: var(--col-lbrown);
  padding: 20px;
  position: relative;
  display: flex;
  flex-direction: column;
}

.sidebar-scroll-area {
  flex: 1;
  overflow-y: auto;
  padding-bottom: 80px;
  margin-top: 20px;
  padding-right: 10px;
}

.sidebar-scroll-area::-webkit-scrollbar {
  width: 6px;
}
.sidebar-scroll-area::-webkit-scrollbar-thumb {
  background-color: var(--col-brown);
  border-radius: 10px;
}

.category-group {
  margin-bottom: 30px;
}

.category-header {
  display: flex;
  align-items: center;
  gap: 15px;
  margin-bottom: 10px;
}

.category-header h3 {
  font-family: var(--font-bitroad);
  color: var(--col-brown);
  margin: 0;
  font-size: 1.1rem;
  white-space: nowrap;
}

.category-line {
  flex: 1;
  height: 2px;
  background-color: var(--col-brown);
  opacity: 0.3;
}

.characters-grid {
  display: grid;
  grid-template-columns: repeat(6, 1fr);
  grid-auto-rows: 95px;
  padding-top: 15px;
}

.diamond-avatar:nth-child(5n + 1) {
  grid-column: 1 / span 2;
  justify-self: center;
}
.diamond-avatar:nth-child(5n + 2) {
  grid-column: 3 / span 2;
  justify-self: center;
}
.diamond-avatar:nth-child(5n + 3) {
  grid-column: 5 / span 2;
  justify-self: center;
}
.diamond-avatar:nth-child(5n + 4) {
  grid-column: 2 / span 2;
  justify-self: center;
}
.diamond-avatar:nth-child(5n + 5) {
  grid-column: 4 / span 2;
  justify-self: center;
}

.diamond-avatar {
  width: 120px;
  height: 120px;
  position: relative;
  cursor: pointer;
  transition: transform 0.2s;
  display: flex;
  justify-content: center;
  align-items: center;
}

.diamond-avatar:hover {
  transform: scale(1.05);
}
.diamond-avatar.active .avatar-inner {
  box-shadow: 0 0 15px var(--col-orange);
}

.decor-frame {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  background: transparent;
  z-index: 1;
}
.frame-1 {
  width: 90px;
  height: 90px;
  border: 3px solid var(--col-brown);
  transform: translate(-50%, -50%) rotate(60deg);
}
.frame-2 {
  width: 90px;
  height: 90px;
  border: 3px solid var(--col-lbrown);
  transform: translate(-50%, -50%) rotate(75deg);
}

.avatar-inner {
  position: relative;
  width: 95px;
  height: 95px;
  transform: rotate(45deg);
  background: var(--col-brown);
  border: 3px solid var(--col-light);
  overflow: hidden;
  transition: all 0.3s;
  box-sizing: border-box;
}

.avatar-inner img {
  width: 100%;
  height: 100%;
  transform: rotate(-45deg) scale(1.4);
  object-fit: cover;
}

.diamond-avatar.previewing .avatar-inner {
  border-color: var(--col-orange);
  box-shadow: 0 0 15px var(--col-orange);
}
.diamond-avatar.previewing .frame-1,
.diamond-avatar.previewing .frame-2 {
  border-color: var(--col-orange);
}

.voice-preview-btn {
  position: absolute;
  bottom: 2px;
  right: 2px;
  width: 30px;
  height: 30px;
  border-radius: 50%;
  border: 2px solid var(--col-brown);
  background-color: var(--col-light);
  color: var(--col-brown);
  cursor: pointer;
  z-index: 5;
  display: flex;
  justify-content: center;
  align-items: center;
  font-size: 0.75rem;
  font-weight: bold;
  padding: 0;
  line-height: 1;
  transition: all 0.2s;
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.25);
}

.voice-preview-btn:hover {
  background-color: var(--col-orange);
  color: var(--col-light);
  transform: scale(1.1);
}

.voice-preview-btn.playing {
  background-color: var(--col-orange);
  color: var(--col-light);
  animation: preview-pulse 1s infinite;
}

@keyframes preview-pulse {
  0%,
  100% {
    box-shadow: 0 0 0 0 rgba(255, 152, 0, 0.6);
  }
  50% {
    box-shadow: 0 0 0 7px rgba(255, 152, 0, 0);
  }
}

.hovered-character-name {
  font-family: var(--font-bitroad);
  font-weight: bold;
  color: var(--col-dark);
  border: 2px solid var(--col-brown);
  width: 400px;
  min-height: 50px;
  border-radius: 10px;
  margin: auto;
  display: flex;
  justify-content: center;
  align-items: center;
  text-align: center;
}

.sidebar-bottom {
  position: absolute;
  bottom: 20px;
  left: 0;
  width: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  z-index: 10;
}

.filter-panel {
  width: 90%;
  background-color: var(--col-light);
  border: 3px solid var(--col-brown);
  border-radius: 14px;
  padding: 15px;
  display: flex;
  flex-direction: column;
  gap: 15px;
  margin-bottom: 15px;
  box-shadow: 0 -5px 15px rgba(0, 0, 0, 0.15);
}

.filter-panel .search-input {
  width: 100%;
  padding: 10px;
  border: 2px solid var(--col-brown);
  background-color: #fff;
  border-radius: 10px;
  font-family: var(--font-bitroad);
  text-align: center;
  font-weight: bold;
  color: var(--col-dark);
}

.filter-panel .search-input:focus {
  outline: none;
  border-color: var(--col-orange);
}

.tags-filter-section {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.filter-title {
  margin: 0;
  font-family: var(--font-bitroad);
  font-size: 0.9rem;
  color: var(--col-brown);
  font-weight: bold;
  text-align: center;
}

.tags-filter-list {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  max-height: 150px;
  overflow-y: auto;
  padding-right: 5px;
}

.tags-filter-list::-webkit-scrollbar {
  width: 4px;
}
.tags-filter-list::-webkit-scrollbar-thumb {
  background-color: var(--col-brown);
  border-radius: 4px;
}

.filter-tag-pill {
  background-color: transparent;
  border: 1px solid var(--col-brown);
  color: var(--col-brown);
  padding: 4px 12px;
  border-radius: 15px;
  font-size: 0.85rem;
  cursor: pointer;
  transition: all 0.2s;
  font-weight: bold;
}

.filter-tag-pill:hover {
  background-color: rgba(60, 42, 33, 0.1);
}

.filter-tag-pill.active {
  background-color: var(--col-brown);
  color: var(--col-light);
  box-shadow: 0 0 8px rgba(0, 0, 0, 0.2);
}

.search-input {
  width: 80%;
  padding: 10px;
  border: 2px solid var(--col-brown);
  background-color: var(--col-light);
  border-radius: 10px;
  font-family: var(--font-bitroad);
  text-align: center;
}

.diamond-btn {
  width: 40px;
  height: 40px;
  transform: rotate(0);
  background-color: transparent;
  border: none;
  cursor: pointer;
  display: flex;
  justify-content: center;
  align-items: center;
}

.diamond-btn span {
  transform: rotate(-45deg);
  color: var(--col-light);
  font-weight: bold;
}

.slide-fade-enter-active {
  transition: all 0.3s ease-out;
}
.slide-fade-leave-active {
  transition: all 0.2s cubic-bezier(1, 0.5, 0.8, 1);
}
.slide-fade-enter-from,
.slide-fade-leave-to {
  transform: translateY(20px);
  opacity: 0;
}

.editor-section {
  flex: 1;
  display: flex;
  flex-direction: column;
}

.sidebar-actions {
  display: flex;
  gap: 15px;
  justify-content: center;
  align-items: center;
}

.toggle-delete-btn {
  transition: all 0.3s;
}

.toggle-delete-btn.active {
  background-color: #d32f2f;
  border: 2px solid var(--col-light);
  transform: rotate(45deg) scale(1.1);
  box-shadow: 0 0 15px rgba(211, 47, 47, 0.6);
}

.toggle-edit-btn {
  transition: all 0.3s;
}

.toggle-edit-btn.active {
  background-color: var(--col-orange);
  border: 2px solid var(--col-light);
  transform: rotate(45deg) scale(1.1);
  box-shadow: 0 0 15px rgba(255, 152, 0, 0.6);
}

.diamond-avatar.edit-mode {
  animation: shake 2s infinite ease-in-out;
}

.diamond-avatar.edit-mode:hover .avatar-inner {
  border-color: var(--col-orange);
  box-shadow: 0 0 20px var(--col-orange);
}

.diamond-avatar.edit-mode:hover .frame-1,
.diamond-avatar.edit-mode:hover .frame-2 {
  border-color: var(--col-orange);
}

.edit-popup {
  width: 90%;
  background-color: var(--col-light);
  border: 3px solid var(--col-orange);
  border-radius: 14px;
  padding: 15px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-bottom: 15px;
  box-shadow: 0 -5px 15px rgba(0, 0, 0, 0.15);
  align-items: center;
}

.edit-popup-title {
  margin: 0;
  font-family: var(--font-bitroad);
  font-weight: bold;
  color: var(--col-brown);
  text-align: center;
}

.edit-avatar-preview {
  width: 90px;
  height: 90px;
  border-radius: 50%;
  overflow: hidden;
  border: 3px solid var(--col-brown);
  background-color: var(--col-brown);
}

.edit-avatar-preview img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.edit-avatar-label {
  font-family: var(--font-bitroad);
  font-size: 0.8rem;
  font-weight: bold;
  color: var(--col-brown);
  border: 1px solid var(--col-brown);
  border-radius: 15px;
  padding: 4px 14px;
  cursor: pointer;
  transition: all 0.2s;
}

.edit-avatar-label:hover {
  background-color: rgba(60, 42, 33, 0.1);
}

.edit-avatar-input {
  display: none;
}

.edit-name-input {
  width: 100%;
  padding: 10px;
  border: 2px solid var(--col-brown);
  background-color: #fff;
  border-radius: 10px;
  font-family: var(--font-bitroad);
  text-align: center;
  font-weight: bold;
  color: var(--col-dark);
  box-sizing: border-box;
}

.edit-name-input:focus {
  outline: none;
  border-color: var(--col-orange);
}

.edit-popup-actions {
  display: flex;
  gap: 10px;
}

.edit-save-btn,
.edit-cancel-btn {
  padding: 6px 18px;
  border-radius: 10px;
  border: 2px solid var(--col-brown);
  font-family: var(--font-bitroad);
  font-weight: bold;
  cursor: pointer;
  transition: all 0.2s;
}

.edit-save-btn {
  background-color: var(--col-brown);
  color: var(--col-light);
}

.edit-save-btn:hover {
  box-shadow: 0 0 10px rgba(60, 42, 33, 0.5);
}

.edit-cancel-btn {
  background-color: transparent;
  color: var(--col-brown);
}

.edit-cancel-btn:hover {
  background-color: rgba(60, 42, 33, 0.1);
}

.diamond-avatar.delete-mode {
  animation: shake 2s infinite ease-in-out;
}

.diamond-avatar.delete-mode:hover .avatar-inner {
  border-color: #d32f2f;
  box-shadow: 0 0 20px #d32f2f;
}

.diamond-avatar.delete-mode:hover .frame-1,
.diamond-avatar.delete-mode:hover .frame-2 {
  border-color: #d32f2f;
}

@keyframes shake {
  0%,
  100% {
    transform: rotate(0deg);
  }
  25% {
    transform: rotate(-2deg);
  }
  75% {
    transform: rotate(2deg);
  }
}
</style>
