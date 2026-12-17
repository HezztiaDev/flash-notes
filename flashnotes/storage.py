"""Utilidades de almacenamiento, estado persistente y sistema de archivos."""

from dataclasses import dataclass, field
import json
import os
import shutil
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path


DEFAULT_INDENT_WIDTH = 4
DEFAULT_DOUBLE_NEWLINE_ON_ENTER = True
DEFAULT_DELETE_AUDIO_AFTER_TRANSCRIPTION = False
DEFAULT_AUDIO_CAPTURE_MODE = "system"
DEFAULT_AUDIO_INPUT_DEVICE = ""
DEFAULT_MIC_ACTOR_NAME = "Micrófono"
DEFAULT_APP_ACTOR_NAME = "App de charlas"
DEFAULT_TRANSCRIPTION_LANGUAGE = "es"
DEFAULT_TRANSCRIPTION_MODEL = "small"
VALID_AUDIO_CAPTURE_MODES = ("system", "apps")
VALID_TRANSCRIPTION_MODELS = ("tiny", "base", "small", "medium", "large-v3")


@dataclass(slots=True)
class AppSettings:
    """Configuración persistente del editor de FlashNotes."""

    indent_width: int = DEFAULT_INDENT_WIDTH
    double_newline_on_enter: bool = DEFAULT_DOUBLE_NEWLINE_ON_ENTER
    delete_audio_after_transcription: bool = DEFAULT_DELETE_AUDIO_AFTER_TRANSCRIPTION
    audio_capture_mode: str = DEFAULT_AUDIO_CAPTURE_MODE
    audio_input_device: str = DEFAULT_AUDIO_INPUT_DEVICE
    audio_target_apps: list[str] = field(default_factory=list)
    mic_actor_name: str = DEFAULT_MIC_ACTOR_NAME
    app_actor_name: str = DEFAULT_APP_ACTOR_NAME
    app_actor_names: dict[str, str] = field(default_factory=dict)
    transcription_language: str = DEFAULT_TRANSCRIPTION_LANGUAGE
    transcription_model: str = DEFAULT_TRANSCRIPTION_MODEL


def get_notes_dir() -> Path:
    """Devuelve la carpeta de notas y la crea si no existe."""
    env_dir = os.environ.get("FLASHNOTES_DIR")
    notes_dir = Path(env_dir).expanduser() if env_dir else Path.home() / "FlashNotes"
    notes_dir.mkdir(parents=True, exist_ok=True)
    return notes_dir


def get_state_file() -> Path:
    """Devuelve la ruta del archivo de estado persistente."""
    env_state = os.environ.get("FLASHNOTES_STATE_FILE")
    if env_state:
        state_file = Path(env_state).expanduser()
    else:
        state_file = Path.home() / ".config" / "flashnotes" / "state.json"
    state_file.parent.mkdir(parents=True, exist_ok=True)
    return state_file


def get_config_file() -> Path:
    """Devuelve la ruta del archivo de configuración de FlashNotes."""
    env_config = os.environ.get("FLASHNOTES_CONFIG_FILE")
    if env_config:
        return Path(env_config).expanduser()
    return Path.home() / ".config" / "flashnotes" / "config.json"


def load_settings() -> AppSettings:
    """Carga la configuración del editor desde disco (con valores por defecto)."""
    indent_width = DEFAULT_INDENT_WIDTH
    double_newline = DEFAULT_DOUBLE_NEWLINE_ON_ENTER
    delete_audio = DEFAULT_DELETE_AUDIO_AFTER_TRANSCRIPTION
    audio_capture_mode = DEFAULT_AUDIO_CAPTURE_MODE
    audio_input_device = DEFAULT_AUDIO_INPUT_DEVICE
    audio_target_apps: list[str] = []
    mic_actor_name = DEFAULT_MIC_ACTOR_NAME
    app_actor_name = DEFAULT_APP_ACTOR_NAME
    app_actor_names: dict[str, str] = {}
    transcription_language = DEFAULT_TRANSCRIPTION_LANGUAGE
    transcription_model = DEFAULT_TRANSCRIPTION_MODEL

    config_file = get_config_file()
    if config_file.is_file():
        try:
            data = json.loads(config_file.read_text(encoding="utf-8"))
            raw_indent = data.get("indent_width")
            if isinstance(raw_indent, int) and not isinstance(raw_indent, bool) and 1 <= raw_indent <= 16:
                indent_width = raw_indent
            raw_double = data.get("double_newline_on_enter")
            if isinstance(raw_double, bool):
                double_newline = raw_double
            raw_delete_audio = data.get("delete_audio_after_transcription")
            if isinstance(raw_delete_audio, bool):
                delete_audio = raw_delete_audio
            raw_capture_mode = data.get("audio_capture_mode")
            if isinstance(raw_capture_mode, str) and raw_capture_mode in VALID_AUDIO_CAPTURE_MODES:
                audio_capture_mode = raw_capture_mode
            raw_input_device = data.get("audio_input_device")
            if isinstance(raw_input_device, str):
                audio_input_device = raw_input_device.strip()
            raw_target_apps = data.get("audio_target_apps")
            if isinstance(raw_target_apps, list):
                audio_target_apps = [
                    item.strip()
                    for item in raw_target_apps
                    if isinstance(item, str) and item.strip()
                ]
            raw_mic_actor = data.get("mic_actor_name")
            if isinstance(raw_mic_actor, str) and raw_mic_actor.strip():
                mic_actor_name = raw_mic_actor.strip()
            raw_app_actor = data.get("app_actor_name")
            if isinstance(raw_app_actor, str) and raw_app_actor.strip():
                app_actor_name = raw_app_actor.strip()
            raw_app_actors = data.get("app_actor_names")
            if isinstance(raw_app_actors, dict):
                app_actor_names = {
                    k.strip(): v.strip()
                    for k, v in raw_app_actors.items()
                    if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()
                }
            raw_lang = data.get("transcription_language")
            if isinstance(raw_lang, str) and raw_lang.strip():
                transcription_language = raw_lang.strip().lower()
            raw_model = data.get("transcription_model")
            if isinstance(raw_model, str) and raw_model.strip():
                transcription_model = raw_model.strip()
        except (OSError, json.JSONDecodeError, TypeError):
            pass

    env_indent = os.environ.get("FLASHNOTES_INDENT_WIDTH")
    if env_indent is not None:
        try:
            parsed = int(env_indent)
            if 1 <= parsed <= 16:
                indent_width = parsed
        except ValueError:
            pass

    return AppSettings(
        indent_width=indent_width,
        double_newline_on_enter=double_newline,
        delete_audio_after_transcription=delete_audio,
        audio_capture_mode=audio_capture_mode,
        audio_input_device=audio_input_device,
        audio_target_apps=audio_target_apps,
        mic_actor_name=mic_actor_name,
        app_actor_name=app_actor_name,
        app_actor_names=app_actor_names,
        transcription_language=transcription_language,
        transcription_model=transcription_model,
    )


def save_settings(settings: AppSettings) -> bool:
    """Guarda la configuración del editor en disco."""
    config_file = get_config_file()
    payload = {
        "indent_width": settings.indent_width,
        "double_newline_on_enter": settings.double_newline_on_enter,
        "delete_audio_after_transcription": settings.delete_audio_after_transcription,
        "audio_capture_mode": settings.audio_capture_mode,
        "audio_input_device": settings.audio_input_device,
        "audio_target_apps": settings.audio_target_apps,
        "mic_actor_name": settings.mic_actor_name,
        "app_actor_name": settings.app_actor_name,
        "app_actor_names": settings.app_actor_names,
        "transcription_language": settings.transcription_language,
        "transcription_model": settings.transcription_model,
    }
    try:
        config_file.parent.mkdir(parents=True, exist_ok=True)
        config_file.write_text(json.dumps(payload, indent=4), encoding="utf-8")
        return True
    except OSError:
        return False


def load_indent_width() -> int:
    """Carga el ancho de indentación configurado (por defecto 4 espacios)."""
    return load_settings().indent_width


def load_last_note() -> Path | None:
    """Carga la ruta de la última nota abierta si todavía existe en disco."""
    state_file = get_state_file()
    if not state_file.is_file():
        return None
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        last_note = data.get("last_note")
        if not last_note:
            return None
        path = Path(last_note)
        return path if path.is_file() else None
    except (OSError, json.JSONDecodeError, TypeError):
        return None


def save_last_note(note_path: Path | None) -> None:
    """Guarda la ruta de la última nota abierta en el archivo de estado."""
    state_file = get_state_file()
    payload = {"last_note": str(note_path) if note_path else None}
    try:
        state_file.write_text(json.dumps(payload, indent=4), encoding="utf-8")
    except OSError:
        # Evita interrumpir el flujo del editor si falla la escritura del estado
        pass


def list_notes(notes_dir: Path) -> list[Path]:
    """Lista los archivos .md en la carpeta de notas ordenados por modificación."""
    if not notes_dir.is_dir():
        return []
    md_files = [p for p in notes_dir.iterdir() if p.is_file() and p.suffix.lower() == ".md"]
    md_files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return md_files


def build_note_path(notes_dir: Path, raw_name: str) -> Path:
    """Normaliza el nombre ingresado y devuelve la ruta final dentro de notes_dir."""
    # Toma solo el nombre base para evitar rutas relativas fuera de la carpeta
    clean_name = Path(raw_name.strip()).name
    if not clean_name:
        raise ValueError("Filename cannot be empty.")
    if not clean_name.lower().endswith(".md"):
        clean_name = f"{clean_name}.md"
    return notes_dir / clean_name


def open_in_explorer(notes_dir: Path) -> None:
    """Abre la carpeta de notas en el explorador de archivos del sistema."""
    try:
        subprocess.Popen(
            ["xdg-open", str(notes_dir)],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


def open_url_in_browser(url: str) -> bool:
    """Abre una URL en el navegador predeterminado sin ensuciar la salida del terminal."""
    opener: list[str] | None = None
    if sys.platform == "darwin":
        opener = ["open", url]
    elif shutil.which("xdg-open") is not None:
        opener = ["xdg-open", url]

    if opener is not None:
        try:
            subprocess.Popen(
                opener,
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except OSError:
            return False

    try:
        return webbrowser.open(url)
    except Exception:
        return False


def _ancestor_pids() -> list[int]:
    """Devuelve la cadena de PIDs ancestros desde el proceso actual hacia la raíz."""
    pids: list[int] = []
    pid = os.getpid()
    while pid > 1 and pid not in pids:
        pids.append(pid)
        try:
            stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
            rparen = stat.rfind(")")
            if rparen == -1:
                break
            fields = stat[rparen + 2 :].split()
            pid = int(fields[1])
        except (OSError, ValueError, IndexError):
            break
    return pids


def _find_x11_window_id() -> str | None:
    """Obtiene el ID de ventana X11 del emulador de terminal actual."""
    window_id = os.environ.get("WINDOWID")
    if window_id:
        return window_id

    ancestors = _ancestor_pids()
    try:
        result = subprocess.run(
            ["wmctrl", "-lp"],
            capture_output=True,
            text=True,
            timeout=0.5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    if result.returncode != 0:
        return None

    pid_to_win: dict[int, str] = {}
    for line in result.stdout.splitlines():
        parts = line.split(None, 3)
        if len(parts) >= 3:
            try:
                pid_to_win[int(parts[2])] = parts[0]
            except ValueError:
                continue

    for pid in ancestors:
        if pid in pid_to_win:
            return pid_to_win[pid]
    return None


def focus_terminal_window() -> None:
    """Trae al frente y enfoca la ventana de terminal en sesiones X11 con wmctrl."""
    if not os.environ.get("DISPLAY") or shutil.which("wmctrl") is None:
        return

    def _activate() -> None:
        win_id = _find_x11_window_id()
        if not win_id:
            return
        try:
            subprocess.run(
                ["wmctrl", "-i", "-a", win_id],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=0.5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass

    threading.Thread(target=_activate, daemon=True).start()


def _system_clipboard_command(*, write: bool) -> list[str] | None:
    """Devuelve el comando de portapapeles disponible para la sesión actual."""
    if sys.platform == "darwin":
        tool = "pbcopy" if write else "pbpaste"
        return [tool] if shutil.which(tool) is not None else None

    if os.environ.get("WAYLAND_DISPLAY"):
        if write and shutil.which("wl-copy") is not None:
            return ["wl-copy"]
        if not write and shutil.which("wl-paste") is not None:
            return ["wl-paste", "--no-newline"]

    if os.environ.get("DISPLAY"):
        if shutil.which("xclip") is not None:
            return ["xclip", "-selection", "clipboard"] if write else ["xclip", "-o", "-selection", "clipboard"]
        if shutil.which("xsel") is not None:
            return ["xsel", "--clipboard", "--input"] if write else ["xsel", "--clipboard", "--output"]

    return None


def copy_to_system_clipboard(text: str) -> bool:
    """Copia texto al portapapeles del sistema si hay una utilidad disponible."""
    cmd = _system_clipboard_command(write=True)
    if cmd is None:
        return False
    try:
        result = subprocess.run(
            cmd,
            input=text,
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=0.5,
            check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def read_from_system_clipboard() -> str | None:
    """Lee texto del portapapeles del sistema o devuelve None si no está disponible."""
    cmd = _system_clipboard_command(write=False)
    if cmd is None:
        return None
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=0.5,
            check=False,
        )
        if result.returncode == 0:
            return result.stdout
    except (OSError, subprocess.SubprocessError):
        pass
    return None

