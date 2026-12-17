# FlashNotes

FlashNotes is a lightweight, fast-launching terminal note-taking application built with Python and [Textual](https://textual.textualize.io/). It is designed to be bound to a global OS keyboard shortcut inside a terminal emulator for instant note capture and retrieval.

## Features

- **Instant Session Restore**: Automatically reopens your last active note on startup.
- **Clean TUI Editor**: Full-viewport framed editor with a centered note title, unsaved-changes (`*`) indicator, and responsive terminal resizing.
- **Smart Markdown Lists & Tasks**:
  - Automatically continues `- `, `* `, `1. `, `- [ ] `, and `[ ] ` lists on `Enter`, preserving indentation and incrementing ordered numbers.
  - Pressing `Enter` on an empty list/task item cleanly exits the list.
  - Dedicated shortcuts to toggle tasks (`[ ] ` / `[x] `), ordered lists, and unordered lists across single or multi-line selections (skipping blank lines).
- **Double-Newline Editing**: `Enter` inserts a blank line between paragraphs (`Shift+Enter` or `Ctrl+J` for a single newline), configurable in Settings.
- **Inline Link Detection**: Underlines Markdown links (`[text](url)`) and bare URLs (`http://`, `https://`, `www.`), allowing you to open them in your default browser with `Ctrl+Click` or `Ctrl+Enter`.
- **Quick Note Finder**: Fuzzy/substring search across all `.md` files in your notes directory (`Ctrl+F`), with a second `Ctrl+F` to open the folder in your system file explorer.
- **Command Palette & Settings**: Access `Rename` and `Settings` via `Ctrl+P` to rename the current note or adjust indentation width and `Enter` behavior live.
- **System Clipboard Integration**: Syncs copy/paste with `wl-copy`/`wl-paste`, `xclip`/`xsel`, or `pbcopy`/`pbpaste` when available.
- **Dual-Channel Audio Recording & Local Transcription**: Record microphone and desktop/app audio simultaneously with `Ctrl+R` (non-blocking, with a minimal top-right corner microphone indicator) and transcribe locally on CPU via `faster-whisper` (`int8`) into a timestamped dialogue note (`record-{timestamp}.md`).
- **X11 Window Focus**: Uses `wmctrl` on startup (when running under X11) to bring the terminal window to the foreground when launched via a global shortcut.

## Requirements

- **Python**: 3.12 or higher
- **Dependencies**: `textual>=8.0.0`, `faster-whisper>=1.0.0` (listed in `requirements.txt`)
- **Optional System Tools (Linux)**:
  - `wmctrl` for automatic X11 window focus on startup
  - `xdg-open` for opening links and the notes folder
  - `wl-clipboard` (Wayland), `xclip`, or `xsel` (X11) for system clipboard synchronization
  - `pw-record` / `parec` and `pactl` (PipeWire / PulseAudio CLI tools) for dual-channel audio capture

## Installation & Usage

1. Clone the repository:
   ```bash
   git clone https://github.com/hezztia/FlashNotes.git
   cd FlashNotes
   ```

2. Create a virtual environment and install dependencies:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

3. Run FlashNotes:
   ```bash
   python main.py
   ```

> **Tip**: Bind your terminal emulator to launch `.venv/bin/python /path/to/FlashNotes/main.py` using a global OS shortcut for instant note-taking from anywhere.

## Keyboard Shortcuts

### Files & Navigation
| Shortcut | Action |
| :--- | :--- |
| `Ctrl+S` | Save note |
| `Ctrl+Shift+S` | Save note as |
| `Ctrl+N` | New empty note |
| `Ctrl+F` | Find note (press `Ctrl+F` again inside the finder to open the notes folder) |
| `Ctrl+R` | Start / stop dual-channel audio recording |
| `Ctrl+P` | Open Command Palette (`Start/Stop Recording`, `Rename`, `Settings`, etc.) |
| `Ctrl+K` | Show all shortcuts |
| `Ctrl+Q` | Quit |

### Lists & Tasks
| Shortcut | Action |
| :--- | :--- |
| `Ctrl+T` | Toggle task (`[ ] `) |
| `Ctrl+D` | Toggle task done (`[x] `) |
| `Ctrl+Y` | Ordered list (`1.`, `2.`, ...) |
| `Ctrl+U` | Cycle unordered list (`-` → `*` → off) |
| `Enter` | Continue active list/task (or exit if empty) |

### Editing
| Shortcut | Action |
| :--- | :--- |
| `Enter` | Double newline (or continue list) |
| `Shift+Enter` / `Ctrl+J` | Single newline |
| `Tab` / `Shift+Tab` | Indent / dedent |
| `Alt+Up` / `Alt+Down` | Move current line or selected lines up / down |
| `Ctrl+Up` / `Ctrl+Down` | Jump logical line up / down (skipping wrapped lines) |
| `Ctrl+Enter` | Open link under cursor |
| `Ctrl+Click` | Open clicked link |
| `Ctrl+Z` / `Ctrl+Shift+Z` | Undo / Redo |
| `Ctrl+C` / `Ctrl+X` / `Ctrl+V` | Copy / Cut / Paste |
| `Ctrl+Shift+C` / `Ctrl+Shift+V` | Copy / Paste |

## Configuration & Storage

- **Notes Directory**: Defaults to `~/FlashNotes`. Override with the `FLASHNOTES_DIR` environment variable.
- **Session State**: Stored in `~/.config/flashnotes/state.json` to remember the last opened note.
- **Settings File**: Stored in `~/.config/flashnotes/config.json` (overridable via `FLASHNOTES_CONFIG_FILE`). Available options:
  - `indent_width` (`1`–`16`, default `4`; also overridable via `FLASHNOTES_INDENT_WIDTH`)
  - `double_newline_on_enter` (`true` / `false`, default `true`)
  - `delete_audio_after_transcription` (`true` / `false`, default `false`)
  - `audio_capture_mode` (`"system"` / `"apps"`, default `"system"`)
  - `audio_input_device` (PipeWire/PulseAudio input source name, empty = `Auto (Default)`)
  - `audio_target_apps` (list of app names/binaries for `"apps"` mode)
  - `mic_actor_name` (default `"Micrófono"`)
  - `app_actor_name` (default `"App de charlas"`)
  - `app_actor_names` (per-app speaker label overrides)
  - `transcription_language` (default `"es"`, supports `"en"`, `"auto"`, etc.)
  - `transcription_model` (default `"small"`, supports `"tiny"`, `"base"`, `"small"`, `"medium"`, `"large-v3"`)

## AI-Generated Code Notice

> **Note:** The source code of this project was generated with AI assistance.

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
