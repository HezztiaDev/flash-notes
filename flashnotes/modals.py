"""Pantallas modales para guardar notas nuevas y buscar notas existentes."""

from pathlib import Path

from dataclasses import dataclass

from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, OptionList
from textual.widgets.option_list import Option

from flashnotes.audio import AudioInputDevice, list_input_devices
from flashnotes.storage import (
    DEFAULT_APP_ACTOR_NAME,
    DEFAULT_MIC_ACTOR_NAME,
    DEFAULT_TRANSCRIPTION_LANGUAGE,
    VALID_AUDIO_CAPTURE_MODES,
    VALID_TRANSCRIPTION_MODELS,
    AppSettings,
    list_notes,
    open_in_explorer,
)


class SaveAsModal(ModalScreen[str | None]):
    """Modal para pedir el nombre de archivo al guardar o renombrar una nota."""

    CSS = """
    SaveAsModal {
        align: center middle;
    }

    #save-dialog {
        width: 56;
        height: auto;
        border: round $accent;
        background: $surface;
        padding: 1 2;
    }

    #save-title {
        text-style: bold;
        margin-bottom: 1;
    }

    #save-hint {
        color: $text-muted;
        margin-top: 1;
    }
    """

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(
        self,
        title: str = "Save note as (.md)",
        initial_value: str = "",
        placeholder: str = "e.g. quick-idea",
        submit_label: str = "Save",
    ) -> None:
        super().__init__()
        self._title = title
        self._initial_value = initial_value
        self._placeholder = placeholder
        self._submit_label = submit_label

    def compose(self) -> ComposeResult:
        with Vertical(id="save-dialog"):
            yield Label(self._title, id="save-title")
            yield Input(
                value=self._initial_value,
                placeholder=self._placeholder,
                id="filename-input",
            )
            yield Label(f"Enter: {self._submit_label}  |  Esc: Cancel", id="save-hint")

    def on_mount(self) -> None:
        self.query_one("#filename-input", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        filename = event.value.strip()
        if filename:
            self.dismiss(filename)

    def action_cancel(self) -> None:
        self.dismiss(None)


class NoteFinderModal(ModalScreen[Path | None]):
    """Buscador en terminal para abrir una nota o saltar al explorador."""

    CSS = """
    NoteFinderModal {
        align: center middle;
    }

    #finder-dialog {
        width: 72;
        max-width: 90%;
        height: 70%;
        border: round $accent;
        background: $surface;
        padding: 1 2;
    }

    #finder-title {
        text-style: bold;
        margin-bottom: 1;
    }

    #search-input {
        margin-bottom: 1;
    }

    #note-list {
        height: 1fr;
    }

    #finder-hint {
        color: $text-muted;
        margin-top: 1;
    }
    """

    BINDINGS = [
        Binding("escape", "cancel", "Close"),
        Binding("ctrl+f", "open_explorer", "Open folder", priority=True),
    ]

    def __init__(self, notes_dir: Path) -> None:
        super().__init__()
        self._notes_dir = notes_dir
        self._all_notes: list[Path] = []
        self._filtered_notes: list[Path] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="finder-dialog"):
            yield Label(f"Find note in {self._notes_dir}", id="finder-title")
            yield Input(
                placeholder="Type to filter...",
                select_on_focus=False,
                id="search-input",
            )
            yield OptionList(id="note-list")
            yield Label(
                "Enter: Open  |  Ctrl+F: Open explorer  |  Esc: Back",
                id="finder-hint",
            )

    def on_mount(self) -> None:
        self._all_notes = list_notes(self._notes_dir)
        self._refresh_options("")
        self.query_one("#search-input", Input).focus()

    def _refresh_options(self, query: str) -> None:
        """Actualiza la lista filtrada según el texto de búsqueda."""
        normalized = query.strip().lower()
        if normalized:
            self._filtered_notes = [
                p for p in self._all_notes if normalized in p.name.lower()
            ]
        else:
            self._filtered_notes = list(self._all_notes)

        option_list = self.query_one("#note-list", OptionList)
        option_list.clear_options()
        if not self._filtered_notes:
            option_list.add_option(Option("No .md notes found", disabled=True))
            return

        for note in self._filtered_notes:
            option_list.add_option(Option(note.name, id=str(note)))
        option_list.highlighted = 0

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "search-input":
            self._refresh_options(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "search-input" and self._filtered_notes:
            option_list = self.query_one("#note-list", OptionList)
            index = option_list.highlighted if option_list.highlighted is not None else 0
            if 0 <= index < len(self._filtered_notes):
                self.dismiss(self._filtered_notes[index])

    def on_key(self, event: events.Key) -> None:
        """Permite saltar entre el buscador y la lista, y volver al escribir."""
        focused = self.focused
        if focused is None:
            return

        if event.key == "down" and focused.id == "search-input":
            option_list = self.query_one("#note-list", OptionList)
            if self._filtered_notes:
                option_list.focus()
                event.prevent_default()
            return

        if focused.id == "note-list":
            search_input = self.query_one("#search-input", Input)
            if event.key == "backspace":
                search_input.focus()
                search_input.action_delete_left()
                event.stop()
                event.prevent_default()
            elif event.is_printable and event.character:
                search_input.focus()
                search_input.insert_text_at_cursor(event.character)
                event.stop()
                event.prevent_default()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_index < len(self._filtered_notes):
            self.dismiss(self._filtered_notes[event.option_index])

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_open_explorer(self) -> None:
        """Cierra el buscador para volver al editor y abre el explorador de archivos."""
        open_in_explorer(self._notes_dir)
        self.dismiss(None)


class ShortcutsModal(ModalScreen[None]):
    """Modal con la lista completa de atajos de teclado."""

    CSS = """
    ShortcutsModal {
        align: center middle;
    }

    #shortcuts-dialog {
        width: 66;
        max-width: 92%;
        height: auto;
        border: round $accent;
        background: $surface;
        padding: 1 2;
    }

    #shortcuts-title {
        text-style: bold;
        margin-bottom: 1;
    }

    #shortcuts-body {
        height: auto;
    }

    #shortcuts-hint {
        color: $text-muted;
        margin-top: 1;
    }
    """

    BINDINGS = [
        Binding("escape", "close", "Close"),
        Binding("ctrl+k", "close", "Close", priority=True),
    ]

    _SHORTCUTS_TEXT = "\n".join(
        [
            "[b]Files & Navigation[/b]",
            "  [b]Ctrl+S[/b]         Save note",
            "  [b]Ctrl+Shift+S[/b]   Save note as",
            "  [b]Ctrl+N[/b]         New empty note",
            "  [b]Ctrl+F[/b]         Find note (Ctrl+F again: open folder)",
            "  [b]Ctrl+R[/b]         Start / stop dual audio recording",
            "  [b]Ctrl+K[/b]         Show all shortcuts",
            "  [b]Ctrl+Q[/b]         Quit",
            "",
            "[b]Lists & Tasks[/b]",
            "  [b]Ctrl+T[/b]         Toggle task ([ ] )",
            "  [b]Ctrl+D[/b]         Toggle task done ([x] )",
            "  [b]Ctrl+Y[/b]         Ordered list (1., 2., ...)",
            "  [b]Ctrl+U[/b]         Cycle unordered list (- → * → off)",
            "  [b]Enter[/b]          Continue active list/task (or exit if empty)",
            "",
            "[b]Editing[/b]",
            "  [b]Enter[/b]          Double newline (or continue list)",
            "  [b]Shift+Enter / Ctrl+J[/b]  Single newline",
            "  [b]Tab / Shift+Tab[/b] Indent / dedent",
            "  [b]Alt+Up / Down[/b]  Move line(s) up / down",
            "  [b]Ctrl+Up / Down[/b] Jump logical line up / down",
            "  [b]Ctrl+Enter[/b]     Open link under cursor",
            "  [b]Ctrl+Click[/b]     Open clicked link",
            "  [b]Ctrl+Z[/b]         Undo",
            "  [b]Ctrl+Shift+Z[/b]   Redo",
            "  [b]Ctrl+C / X / V[/b] Copy / Cut / Paste",
            "  [b]Ctrl+Shift+C / V[/b] Copy / Paste",
        ]
    )

    def compose(self) -> ComposeResult:
        with Vertical(id="shortcuts-dialog"):
            yield Label("Keyboard Shortcuts", id="shortcuts-title")
            yield Label(self._SHORTCUTS_TEXT, id="shortcuts-body")
            yield Label("Esc / Ctrl+K: Close", id="shortcuts-hint")

    def action_close(self) -> None:
        self.dismiss(None)


@dataclass(frozen=True, slots=True)
class _SettingItem:
    """Elemento configurable mostrado en una sola línea en SettingsModal."""

    key: str
    label: str
    kind: str  # "toggle" | "int"


class SettingsModal(ModalScreen[AppSettings]):
    """Modal compacto con búsqueda y lista navegable para configurar FlashNotes."""

    CSS = """
    SettingsModal {
        align: center middle;
    }

    #settings-dialog {
        width: 66;
        max-width: 92%;
        height: auto;
        border: round $accent;
        background: $surface;
        padding: 1 2;
    }

    #settings-title {
        text-style: bold;
        margin-bottom: 1;
    }

    #settings-search {
        margin-bottom: 1;
    }

    #settings-list {
        height: auto;
        max-height: 12;
    }

    #settings-edit-input {
        display: none;
        margin-top: 1;
    }

    #settings-edit-input.editing {
        display: block;
    }

    #settings-hint {
        color: $text-muted;
        margin-top: 1;
    }
    """

    BINDINGS = [
        Binding("escape", "close_or_cancel_edit", "Close", priority=True),
    ]

    _ITEMS: tuple[_SettingItem, ...] = (
        _SettingItem(
            key="indent_width",
            label="Indentation spaces",
            kind="int",
        ),
        _SettingItem(
            key="double_newline_on_enter",
            label="Enter inserts two newlines",
            kind="toggle",
        ),
        _SettingItem(
            key="delete_audio_after_transcription",
            label="Delete audio after transcription",
            kind="toggle",
        ),
        _SettingItem(
            key="audio_capture_mode",
            label="Audio capture mode",
            kind="choice",
        ),
        _SettingItem(
            key="audio_input_device",
            label="Mic input device",
            kind="choice",
        ),
        _SettingItem(
            key="audio_target_apps",
            label="Target apps (comma-separated)",
            kind="text",
        ),
        _SettingItem(
            key="mic_actor_name",
            label="Mic actor name",
            kind="text",
        ),
        _SettingItem(
            key="app_actor_name",
            label="App actor name",
            kind="text",
        ),
        _SettingItem(
            key="app_actor_names",
            label="Per-app actor names (app=Name)",
            kind="text",
        ),
        _SettingItem(
            key="transcription_language",
            label="Transcription language",
            kind="text",
        ),
        _SettingItem(
            key="transcription_model",
            label="Transcription model",
            kind="choice",
        ),
    )

    def __init__(self, settings: AppSettings) -> None:
        super().__init__()
        self._settings = AppSettings(
            indent_width=settings.indent_width,
            double_newline_on_enter=settings.double_newline_on_enter,
            delete_audio_after_transcription=settings.delete_audio_after_transcription,
            audio_capture_mode=settings.audio_capture_mode,
            audio_input_device=settings.audio_input_device,
            audio_target_apps=list(settings.audio_target_apps),
            mic_actor_name=settings.mic_actor_name,
            app_actor_name=settings.app_actor_name,
            app_actor_names=dict(settings.app_actor_names),
            transcription_language=settings.transcription_language,
            transcription_model=settings.transcription_model,
        )
        self._input_devices: list[AudioInputDevice] = list_input_devices()
        self._filtered_items: list[_SettingItem] = list(self._ITEMS)
        self._editing_key: str | None = None

    def compose(self) -> ComposeResult:
        with Vertical(id="settings-dialog"):
            yield Label("Settings", id="settings-title")
            yield Input(
                placeholder="Type to filter settings...",
                select_on_focus=False,
                id="settings-search",
            )
            yield OptionList(id="settings-list")
            yield Input(
                placeholder="Enter value (1-16) and press Enter...",
                id="settings-edit-input",
            )
            yield Label(
                "Up/Down: Navigate  |  Enter: Edit / Toggle  |  Esc: Close",
                id="settings-hint",
            )

    def on_mount(self) -> None:
        self._refresh_options("")
        self.query_one("#settings-list", OptionList).focus()

    def _format_option(self, item: _SettingItem) -> str:
        """Formatea una opción de configuración en una sola línea con color en el valor."""
        if item.key == "indent_width":
            value_text = f"[bold #8be9fd]{self._settings.indent_width}[/bold #8be9fd] spaces"
        elif item.key == "double_newline_on_enter":
            value_text = (
                "[bold #5af78e]ON[/bold #5af78e]"
                if self._settings.double_newline_on_enter
                else "[bold #ff6e6e]OFF[/bold #ff6e6e]"
            )
        elif item.key == "delete_audio_after_transcription":
            value_text = (
                "[bold #5af78e]ON[/bold #5af78e]"
                if self._settings.delete_audio_after_transcription
                else "[bold #ff6e6e]OFF[/bold #ff6e6e]"
            )
        elif item.key == "audio_capture_mode":
            mode_label = "All System" if self._settings.audio_capture_mode == "system" else "Specific Apps"
            value_text = f"[bold #8be9fd]{mode_label}[/bold #8be9fd]"
        elif item.key == "audio_input_device":
            if not self._settings.audio_input_device:
                dev_label = "Auto (Default)"
            else:
                dev_label = next(
                    (
                        dev.description
                        for dev in self._input_devices
                        if dev.name == self._settings.audio_input_device
                    ),
                    self._settings.audio_input_device,
                )
            value_text = f"[bold #8be9fd]{dev_label}[/bold #8be9fd]"
        elif item.key == "audio_target_apps":
            apps = ", ".join(self._settings.audio_target_apps) if self._settings.audio_target_apps else "(none)"
            value_text = f"[bold #8be9fd]{apps}[/bold #8be9fd]"
        elif item.key == "mic_actor_name":
            value_text = f"[bold #8be9fd]{self._settings.mic_actor_name}[/bold #8be9fd]"
        elif item.key == "app_actor_name":
            value_text = f"[bold #8be9fd]{self._settings.app_actor_name}[/bold #8be9fd]"
        elif item.key == "app_actor_names":
            mapping = (
                ", ".join(f"{k}={v}" for k, v in self._settings.app_actor_names.items())
                if self._settings.app_actor_names
                else "(none)"
            )
            value_text = f"[bold #8be9fd]{mapping}[/bold #8be9fd]"
        elif item.key == "transcription_language":
            value_text = f"[bold #8be9fd]{self._settings.transcription_language}[/bold #8be9fd]"
        else:
            value_text = f"[bold #8be9fd]{self._settings.transcription_model}[/bold #8be9fd]"
        return f"{item.label}: {value_text}"

    def _refresh_options(self, query: str, *, preserve_key: str | None = None) -> None:
        """Actualiza la lista filtrada de opciones manteniendo la selección si es posible."""
        normalized = query.strip().lower()
        if normalized:
            self._filtered_items = [
                item for item in self._ITEMS if normalized in item.label.lower()
            ]
        else:
            self._filtered_items = list(self._ITEMS)

        option_list = self.query_one("#settings-list", OptionList)
        option_list.clear_options()
        if not self._filtered_items:
            option_list.add_option(Option("No matching settings", disabled=True))
            return

        target_index = 0
        for index, item in enumerate(self._filtered_items):
            option_list.add_option(Option(self._format_option(item), id=item.key))
            if preserve_key and item.key == preserve_key:
                target_index = index
        option_list.highlighted = target_index

    def _activate_item(self, index: int) -> None:
        """Alterna un toggle/selector o abre la edición inline para texto/números."""
        if not (0 <= index < len(self._filtered_items)):
            return
        item = self._filtered_items[index]
        search_query = self.query_one("#settings-search", Input).value

        if item.kind == "toggle":
            if item.key == "double_newline_on_enter":
                self._settings.double_newline_on_enter = not self._settings.double_newline_on_enter
            elif item.key == "delete_audio_after_transcription":
                self._settings.delete_audio_after_transcription = (
                    not self._settings.delete_audio_after_transcription
                )
            self._refresh_options(search_query, preserve_key=item.key)
            return

        if item.kind == "choice":
            if item.key == "audio_capture_mode":
                modes = VALID_AUDIO_CAPTURE_MODES
                idx = modes.index(self._settings.audio_capture_mode) if self._settings.audio_capture_mode in modes else 0
                self._settings.audio_capture_mode = modes[(idx + 1) % len(modes)]
                self._refresh_options(search_query, preserve_key=item.key)
                return
            if item.key == "audio_input_device":
                if self._input_devices:
                    choices = ["", *[dev.name for dev in self._input_devices]]
                    current = self._settings.audio_input_device
                    idx = choices.index(current) if current in choices else 0
                    self._settings.audio_input_device = choices[(idx + 1) % len(choices)]
                    self._refresh_options(search_query, preserve_key=item.key)
                    return
                # Si no se detectaron dispositivos, permite edición manual del nombre de fuente
            elif item.key == "transcription_model":
                models = VALID_TRANSCRIPTION_MODELS
                idx = models.index(self._settings.transcription_model) if self._settings.transcription_model in models else 0
                self._settings.transcription_model = models[(idx + 1) % len(models)]
                self._refresh_options(search_query, preserve_key=item.key)
                return

        self._editing_key = item.key
        edit_input = self.query_one("#settings-edit-input", Input)
        if item.key == "indent_width":
            edit_input.placeholder = "Enter value (1-16) and press Enter..."
            edit_input.value = str(self._settings.indent_width)
        elif item.key == "audio_input_device":
            edit_input.placeholder = "PulseAudio/PipeWire source name (empty = Auto)"
            edit_input.value = self._settings.audio_input_device
        elif item.key == "audio_target_apps":
            edit_input.placeholder = "e.g. discord, chrome, zoom (empty to clear)"
            edit_input.value = ", ".join(self._settings.audio_target_apps)
        elif item.key == "mic_actor_name":
            edit_input.placeholder = "Microphone speaker label..."
            edit_input.value = self._settings.mic_actor_name
        elif item.key == "app_actor_name":
            edit_input.placeholder = "Default desktop/app speaker label..."
            edit_input.value = self._settings.app_actor_name
        elif item.key == "app_actor_names":
            edit_input.placeholder = "e.g. discord=Equipo, zoom=Cliente"
            edit_input.value = ", ".join(
                f"{k}={v}" for k, v in self._settings.app_actor_names.items()
            )
        elif item.key == "transcription_language":
            edit_input.placeholder = "e.g. es, en, pt, fr, auto"
            edit_input.value = self._settings.transcription_language

        edit_input.add_class("editing")
        edit_input.focus()
        edit_input.action_select_all()

    def _finish_inline_edit(self, *, save: bool) -> None:
        """Confirma o cancela la edición inline y vuelve a la lista de opciones."""
        edit_input = self.query_one("#settings-edit-input", Input)
        if save and self._editing_key is not None:
            raw_value = edit_input.value.strip()
            if self._editing_key == "indent_width":
                try:
                    indent_width = int(raw_value)
                except ValueError:
                    indent_width = 0

                if not (1 <= indent_width <= 16):
                    self.notify("Indent width must be a number between 1 and 16.", severity="warning")
                    edit_input.focus()
                    return
                self._settings.indent_width = indent_width
            elif self._editing_key == "audio_input_device":
                self._settings.audio_input_device = raw_value
            elif self._editing_key == "audio_target_apps":
                self._settings.audio_target_apps = [
                    part.strip() for part in raw_value.split(",") if part.strip()
                ]
            elif self._editing_key == "mic_actor_name":
                self._settings.mic_actor_name = raw_value or DEFAULT_MIC_ACTOR_NAME
            elif self._editing_key == "app_actor_name":
                self._settings.app_actor_name = raw_value or DEFAULT_APP_ACTOR_NAME
            elif self._editing_key == "app_actor_names":
                parsed_map: dict[str, str] = {}
                for entry in raw_value.split(","):
                    if "=" not in entry:
                        continue
                    k, v = entry.split("=", 1)
                    if k.strip() and v.strip():
                        parsed_map[k.strip()] = v.strip()
                self._settings.app_actor_names = parsed_map
            elif self._editing_key == "transcription_language":
                self._settings.transcription_language = (
                    raw_value.lower() if raw_value else DEFAULT_TRANSCRIPTION_LANGUAGE
                )

        edited_key = self._editing_key
        self._editing_key = None
        edit_input.remove_class("editing")
        search_query = self.query_one("#settings-search", Input).value
        self._refresh_options(search_query, preserve_key=edited_key)
        self.query_one("#settings-list", OptionList).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "settings-search":
            self._refresh_options(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "settings-edit-input":
            self._finish_inline_edit(save=True)
            return
        if event.input.id == "settings-search" and self._filtered_items:
            option_list = self.query_one("#settings-list", OptionList)
            index = option_list.highlighted if option_list.highlighted is not None else 0
            self._activate_item(index)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self._activate_item(event.option_index)

    def on_key(self, event: events.Key) -> None:
        """Permite navegar con flechas y filtrar escribiendo desde la lista."""
        if self._editing_key is not None:
            return
        focused = self.focused
        if focused is None:
            return

        if event.key == "down" and focused.id == "settings-search":
            option_list = self.query_one("#settings-list", OptionList)
            if self._filtered_items:
                option_list.focus()
                event.prevent_default()
            return

        if focused.id == "settings-list":
            search_input = self.query_one("#settings-search", Input)
            if event.key == "backspace":
                search_input.focus()
                search_input.action_delete_left()
                event.stop()
                event.prevent_default()
            elif event.is_printable and event.character:
                search_input.focus()
                search_input.insert_text_at_cursor(event.character)
                event.stop()
                event.prevent_default()

    def action_close_or_cancel_edit(self) -> None:
        if self._editing_key is not None:
            self._finish_inline_edit(save=False)
            return
        self.dismiss(self._settings)
