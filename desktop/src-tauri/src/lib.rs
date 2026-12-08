use serde::Serialize;
use std::fs;
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::Duration;
use tauri::Manager;

#[derive(Serialize)]
pub struct LocalRuntimeConfig {
    pub api_base_url: String,
    pub detected_local_token: Option<String>,
}

struct ManagedSidecars(Mutex<Vec<Child>>);

impl Drop for ManagedSidecars {
    fn drop(&mut self) {
        if let Ok(mut children) = self.0.lock() {
            for child in children.iter_mut() {
                let _ = child.kill();
            }
            children.clear();
        }
    }
}

fn find_workspace_backend_dir() -> Option<PathBuf> {
    let mut candidates = vec![
        PathBuf::from("../backend"),
        PathBuf::from("../../backend"),
        PathBuf::from("backend"),
    ];
    if let Ok(exe) = std::env::current_exe() {
        for ancestor in exe.ancestors().take(6) {
            candidates.push(ancestor.join("backend"));
        }
    }
    candidates.into_iter().find(|p| p.join("app").join("main.py").is_file())
}

fn read_dev_env_token() -> Option<String> {
    if let Ok(token) = std::env::var("EKA_LOCAL_API_TOKEN") {
        let trimmed = token.trim().to_string();
        if !trimmed.is_empty() {
            return Some(trimmed);
        }
    }

    if let Some(backend_dir) = find_workspace_backend_dir() {
        let env_path = backend_dir.join(".env");
        if let Ok(contents) = fs::read_to_string(env_path) {
            for line in contents.lines() {
                let trimmed = line.trim();
                if let Some(val) = trimmed.strip_prefix("LOCAL_API_AUTH_TOKEN=") {
                    let clean = val.trim().trim_matches('"').trim_matches('\'').to_string();
                    if !clean.is_empty() && !clean.starts_with("change-me") {
                        return Some(clean);
                    }
                }
            }
        }
    }
    None
}

fn validate_local_file_path(raw: &str) -> Result<PathBuf, String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() || trimmed.contains('\0') {
        return Err("Invalid empty or null-byte file path.".to_string());
    }
    let lower = trimmed.to_ascii_lowercase();
    if lower.starts_with("http://") || lower.starts_with("https://") {
        return Err("External URLs cannot be opened via local file launcher.".to_string());
    }
    let candidate = Path::new(trimmed);
    if !candidate.is_absolute() {
        return Err("Only absolute local file paths are permitted.".to_string());
    }
    let canonical = fs::canonicalize(candidate)
        .map_err(|err| format!("Could not resolve local file '{}': {}", trimmed, err))?;
    if !canonical.is_file() {
        return Err("Target path is not an existing file.".to_string());
    }
    Ok(canonical)
}

#[tauri::command]
fn get_local_runtime_config() -> LocalRuntimeConfig {
    LocalRuntimeConfig {
        api_base_url: "http://127.0.0.1:8000".to_string(),
        detected_local_token: read_dev_env_token(),
    }
}

#[tauri::command]
fn check_backend_tcp_health(host: Option<String>, port: Option<u16>) -> bool {
    let target_host = host.unwrap_or_else(|| "127.0.0.1".to_string());
    let target_port = port.unwrap_or(8000);
    if target_host != "127.0.0.1" && target_host != "localhost" {
        return false;
    }
    let addr_str = format!("127.0.0.1:{}", target_port);
    match addr_str.parse::<SocketAddr>() {
        Ok(addr) => TcpStream::connect_timeout(&addr, Duration::from_millis(800)).is_ok(),
        Err(_) => false,
    }
}

#[tauri::command]
fn start_local_backend(state: tauri::State<'_, ManagedSidecars>) -> Result<String, String> {
    if check_backend_tcp_health(Some("127.0.0.1".to_string()), Some(8000)) {
        return Ok("Backend already listening on 127.0.0.1:8000".to_string());
    }

    let backend_dir = find_workspace_backend_dir()
        .ok_or_else(|| "Could not locate backend directory for sidecar startup.".to_string())?;
    let venv_python = backend_dir.join(".venv").join("Scripts").join("python.exe");
    if !venv_python.is_file() {
        return Err(format!(
            "Python virtual environment not found at {}",
            venv_python.display()
        ));
    }

    let api_child = Command::new(&venv_python)
        .args(["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"])
        .current_dir(&backend_dir)
        .spawn()
        .map_err(|err| format!("Failed to start Uvicorn backend: {}", err))?;

    let mut guard = state
        .0
        .lock()
        .map_err(|_| "Sidecar state lock poisoned.".to_string())?;
    guard.push(api_child);
    Ok("Started local FastAPI backend on 127.0.0.1:8000".to_string())
}

#[tauri::command]
fn open_local_file_in_os(path: String) -> Result<(), String> {
    let canonical = validate_local_file_path(&path)?;
    #[cfg(target_os = "windows")]
    {
        let display = canonical.to_string_lossy().to_string();
        let clean = display.strip_prefix(r"\\?\").unwrap_or(&display);
        Command::new("cmd")
            .args(["/C", "start", "", clean])
            .spawn()
            .map_err(|err| format!("Failed to open file: {}", err))?;
        return Ok(());
    }
    #[cfg(not(target_os = "windows"))]
    {
        let _ = canonical;
        Err("OS file launch is configured for Windows.".to_string())
    }
}

#[tauri::command]
fn reveal_in_explorer(path: String) -> Result<(), String> {
    let canonical = validate_local_file_path(&path)?;
    #[cfg(target_os = "windows")]
    {
        let display = canonical.to_string_lossy().to_string();
        let clean = display.strip_prefix(r"\\?\").unwrap_or(&display);
        Command::new("explorer")
            .arg(format!("/select,{}", clean))
            .spawn()
            .map_err(|err| format!("Failed to reveal file in Explorer: {}", err))?;
        return Ok(());
    }
    #[cfg(not(target_os = "windows"))]
    {
        let _ = canonical;
        Err("Explorer reveal is configured for Windows.".to_string())
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .manage(ManagedSidecars(Mutex::new(Vec::new())))
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![
            get_local_runtime_config,
            check_backend_tcp_health,
            start_local_backend,
            open_local_file_in_os,
            reveal_in_explorer
        ])
        .build(tauri::generate_context!())
        .expect("error while building Enterprise Knowledge AI desktop shell");

    app.run(|app_handle, event| {
        if matches!(event, tauri::RunEvent::Exit) {
            if let Some(sidecars) = app_handle.try_state::<ManagedSidecars>() {
                if let Ok(mut children) = sidecars.0.lock() {
                    for child in children.iter_mut() {
                        let _ = child.kill();
                    }
                    children.clear();
                }
            }
        }
    });
}
