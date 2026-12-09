export interface LocalRuntimeConfig {
  api_base_url: string;
  detected_local_token: string | null;
}

export function isTauriRuntime(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

export async function getLocalRuntimeConfig(): Promise<LocalRuntimeConfig> {
  if (!isTauriRuntime()) {
    return {
      api_base_url: "http://127.0.0.1:8000",
      detected_local_token: null,
    };
  }
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<LocalRuntimeConfig>("get_local_runtime_config");
}

export async function pickAuthorizedFolder(): Promise<string | null> {
  if (!isTauriRuntime()) {
    return null;
  }
  const { open } = await import("@tauri-apps/plugin-dialog");
  const selected = await open({
    directory: true,
    multiple: false,
    title: "Select Authorized Knowledge Folder",
  });
  return typeof selected === "string" ? selected : null;
}

export async function openLocalFile(path: string): Promise<void> {
  if (!isTauriRuntime()) {
    throw new Error("Opening local files directly is available inside the Tauri desktop app.");
  }
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("open_local_file_in_os", { path });
}

export async function revealInExplorer(path: string): Promise<void> {
  if (!isTauriRuntime()) {
    throw new Error("Revealing files in Explorer is available inside the Tauri desktop app.");
  }
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("reveal_in_explorer", { path });
}

export async function getDeviceCapabilities(): Promise<import("../types/api").NativeDeviceCapabilities | null> {
  if (!isTauriRuntime()) {
    return null;
  }
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<import("../types/api").NativeDeviceCapabilities>("get_device_capabilities");
}
