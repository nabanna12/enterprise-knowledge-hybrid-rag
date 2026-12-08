import "@testing-library/jest-dom";
import { afterEach, vi } from "vitest";

const store = new Map<string, string>();
const memoryStorage: Storage = {
  get length() {
    return store.size;
  },
  clear() {
    store.clear();
  },
  getItem(key: string) {
    return store.get(key) ?? null;
  },
  key(index: number) {
    return Array.from(store.keys())[index] ?? null;
  },
  removeItem(key: string) {
    store.delete(key);
  },
  setItem(key: string, value: string) {
    store.set(key, String(value));
  },
};

for (const target of [globalThis, window]) {
  try {
    const existing = target.localStorage;
    if (!existing || typeof existing.getItem !== "function" || typeof existing.clear !== "function") {
      Object.defineProperty(target, "localStorage", {
        value: memoryStorage,
        configurable: true,
        writable: true,
      });
    }
  } catch {
    Object.defineProperty(target, "localStorage", {
      value: memoryStorage,
      configurable: true,
      writable: true,
    });
  }
}

afterEach(() => {
  window.localStorage.clear();
  vi.restoreAllMocks();
});
