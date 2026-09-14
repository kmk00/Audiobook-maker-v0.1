import { defineStore } from "pinia";
import { ref } from "vue";

export const useGenerateStore = defineStore("generate", () => {
  const currentMode = ref("builder");

  const setMode = (mode: string) => {
    currentMode.value = mode;
  };

  return { currentMode, setMode };
});