"""Aplicación principal de FlashNotes construida con Textual."""

from collections.abc import Iterable
from pathlib import Path
import re

from rich.style import Style
from rich.text import Text
from textual import events, work
from textual.app import App, ComposeResult, SystemCommand
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Footer, Static, TextArea
from textual.widgets.text_area import Selection

from flashnotes.audio import DualAudioRecorder, RecordingResult
from flashnotes.links import find_link_at, find_links_in_line
from flashnotes.modals import (
    NoteFinderModal,
    SaveAsModal,
    SettingsModal,
    ShortcutsModal,
)
from flashnotes.storage import (
    DEFAULT_DOUBLE_NEWLINE_ON_ENTER,
    DEFAULT_INDENT_WIDTH,
    AppSettings,
    build_note_path,
    copy_to_system_clipboard,
    focus_terminal_window,
    get_notes_dir,
    load_last_note,
    load_settings,
    open_url_in_browser,
    read_from_system_clipboard,
    save_last_note,
    save_settings,
)
from flashnotes.transcriber import transcribe_recording

_TASK_ITEM_RE = re.compile(r"^([ \t]*)([-*] )?\[([ xX])\] (.*)$")
_LIST_ITEM_RE = re.compile(r"^([ \t]*)([-*]|\d+\.) (.*)$")
_INDENT_RE = re.compile(r"^[ \t]*")
_LINK_STYLE = Style(underline=True)


class NoteEditor(TextArea):
    """Editor de texto con listas Markdown y atajos de tareas."""

    allow_maximize = False

    BINDINGS = [
        Binding("ctrl+shift+c", "copy", "Copy", show=False),
        Binding("ctrl+shift+v", "paste", "Paste", show=False),
        Binding("ctrl+shift+z", "redo", "Redo", show=False),
        Binding("ctrl+enter", "open_link", "Open link", show=False, priority=True),
        Binding("ctrl+up", "cursor_logical_up", "Cursor line up", show=False),
        Binding("ctrl+down", "cursor_logical_down", "Cursor line down", show=False),
        Binding("ctrl+shift+up", "cursor_logical_up(True)", "Cursor line up select", show=False),
        Binding("ctrl+shift+down", "cursor_logical_down(True)", "Cursor line down select", show=False),
    ]

    def __init__(
        self,
        *args,
        indent_width: int = DEFAULT_INDENT_WIDTH,
        double_newline_on_enter: bool = DEFAULT_DOUBLE_NEWLINE_ON_ENTER,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.indent_width = max(1, indent_width)
        self.double_newline_on_enter = double_newline_on_enter

    def get_line(self, line_index: int) -> Text:
        """Devuelve la línea estilizada subrayando los enlaces detectados."""
        text = super().get_line(line_index)
        for match in find_links_in_line(text.plain):
            text.stylize(_LINK_STYLE, match.start, match.end)
        return text

    def _open_link_at(self, row: int, col: int, *, inclusive_end: bool) -> bool:
        """Abre en el navegador el enlace ubicado en (row, col) si existe."""
        if row < 0 or row >= self.document.line_count:
            return False
        line = self.document.get_line(row)
        match = find_link_at(line, col, inclusive_end=inclusive_end)
        if match is None:
            return False
        if not open_url_in_browser(match.url):
            self.notify(f"Could not open link: {match.url}", severity="error")
        return True

    def action_open_link(self) -> None:
        """Abre el enlace bajo el cursor al presionar Ctrl+Enter."""
        row, col = self.cursor_location
        self._open_link_at(row, col, inclusive_end=True)

    def action_copy(self) -> None:
        """Copia la selección al portapapeles de la app y del sistema."""
        selected_text = self.selected_text
        super().action_copy()
        if selected_text:
            copy_to_system_clipboard(selected_text)

    def action_paste(self) -> None:
        """Pega desde el portapapeles del sistema o desde el portapapeles interno."""
        if self.read_only:
            return
        clipboard = read_from_system_clipboard() or self.app.clipboard
        if not clipboard:
            return
        if result := self._replace_via_keyboard(clipboard, *self.selection):
            self.move_cursor(result.end_location)

    async def _on_click(self, event: events.Click) -> None:
        if event.button == 1 and event.ctrl:
            row, col = self.get_target_document_location(event)
            if self._open_link_at(row, col, inclusive_end=False):
                event.stop()
                event.prevent_default()
                return
        await super()._on_click(event)

    async def _on_key(self, event: events.Key) -> None:
        if not self.read_only:
            primary_newline = "\n\n" if self.double_newline_on_enter else "\n"
            secondary_newline = "\n" if self.double_newline_on_enter else "\n\n"
            if event.key == "enter":
                start, end = self.selection
                if start == end and self._handle_list_enter(start):
                    event.stop()
                    event.prevent_default()
                    return
                self._replace_via_keyboard(primary_newline, start, end)
                event.stop()
                event.prevent_default()
                return
            if event.key in ("shift+enter", "ctrl+j"):
                start, end = self.selection
                self._replace_via_keyboard(secondary_newline, start, end)
                event.stop()
                event.prevent_default()
                return
            if event.key == "tab":
                self.indent_selection()
                event.stop()
                event.prevent_default()
                return
            if event.key == "shift+tab":
                self.dedent_selection()
                event.stop()
                event.prevent_default()
                return
        await super()._on_key(event)

    def indent_selection(self) -> None:
        """Inserta indentación al inicio de la línea actual o de las líneas seleccionadas."""
        if self.read_only:
            return
        indent_str = " " * max(1, self.indent_width)

        def transform(_start_row: int, lines: list[str]) -> list[str]:
            skip_empty = len(lines) > 1
            return [
                line if (skip_empty and not line.strip()) else f"{indent_str}{line}"
                for line in lines
            ]

        self._apply_line_transform(transform)

    def dedent_selection(self) -> None:
        """Quita un nivel de indentación en la línea actual o las líneas seleccionadas."""
        width = max(1, self.indent_width)

        def transform(_start_row: int, lines: list[str]) -> list[str]:
            result: list[str] = []
            for line in lines:
                if line.startswith("\t"):
                    result.append(line[1:])
                else:
                    leading_spaces = len(line) - len(line.lstrip(" "))
                    remove = min(width, leading_spaces)
                    result.append(line[remove:])
            return result

        self._apply_line_transform(transform)

    def _handle_list_enter(self, cursor: tuple[int, int]) -> bool:
        """Continúa o finaliza una lista Markdown activa al presionar Enter."""
        row, col = cursor
        line = self.document.get_line(row)
        line_before = line[:col]
        line_after = line[col:]

        task_match = _TASK_ITEM_RE.match(line_before)
        if task_match is not None:
            indent, bullet, _state, content = task_match.groups()
            if not content.strip() and not line_after.strip():
                self._replace_via_keyboard("", (row, 0), (row, len(line)))
                return True
            prefix = bullet or ""
            self._replace_via_keyboard(f"\n{indent}{prefix}[ ] ", cursor, cursor)
            return True

        list_match = _LIST_ITEM_RE.match(line_before)
        if list_match is None:
            return False

        indent, marker, content = list_match.groups()
        # Si el ítem está vacío (solo espacios tras el marcador), salimos de la lista y quitamos la indentación.
        if not content.strip() and not line_after.strip():
            self._replace_via_keyboard("", (row, 0), (row, len(line)))
            return True

        next_marker = f"{int(marker[:-1]) + 1}." if marker.endswith(".") else marker
        self._replace_via_keyboard(f"\n{indent}{next_marker} ", cursor, cursor)
        return True

    def _selected_line_range(self) -> tuple[int, int, bool]:
        """Devuelve (start_row, end_row, is_single_cursor) de la selección actual."""
        start, end = self.selection
        is_single = start == end
        sel_start, sel_end = (start, end) if start <= end else (end, start)
        end_row = sel_end[0]
        if not is_single and sel_end[1] == 0 and end_row > sel_start[0]:
            end_row -= 1
        return sel_start[0], end_row, is_single

    def _apply_line_transform(self, transform_fn) -> None:
        """Aplica una transformación sobre las líneas seleccionadas preservando el cursor."""
        if self.read_only:
            return
        cursor_row, cursor_col = self.cursor_location
        start_row, end_row, is_single = self._selected_line_range()
        lines = [self.document.get_line(r) for r in range(start_row, end_row + 1)]
        new_lines = transform_fn(start_row, lines)
        if new_lines == lines:
            return

        self._replace_via_keyboard(
            "\n".join(new_lines),
            (start_row, 0),
            (end_row, len(lines[-1])),
        )
        if is_single:
            delta = len(new_lines[0]) - len(lines[0])
            new_col = max(0, min(len(new_lines[0]), cursor_col + delta))
            self.cursor_location = (cursor_row, new_col)
        else:
            self.selection = Selection((start_row, 0), (end_row, len(new_lines[-1])))

    @staticmethod
    def _strip_list_prefix(line: str) -> tuple[str, str]:
        """Separa la indentación y el contenido sin prefijo de lista o tarea."""
        task_match = _TASK_ITEM_RE.match(line)
        if task_match is not None:
            indent, _bullet, _state, body = task_match.groups()
            return indent, body
        list_match = _LIST_ITEM_RE.match(line)
        if list_match is not None:
            indent, _marker, body = list_match.groups()
            return indent, body
        indent = _INDENT_RE.match(line).group(0)
        return indent, line[len(indent):]

    def toggle_task_list(self) -> None:
        """Crea o elimina una lista de tareas ([ ] ) en las líneas seleccionadas."""
        def transform(_start_row: int, lines: list[str]) -> list[str]:
            skip_empty = len(lines) > 1
            target_lines = [
                line for line in lines if not (skip_empty and not line.strip())
            ]
            all_tasks = bool(target_lines) and all(
                _TASK_ITEM_RE.match(line) is not None for line in target_lines
            )
            result: list[str] = []
            for line in lines:
                if skip_empty and not line.strip():
                    result.append(line)
                    continue
                indent, body = self._strip_list_prefix(line)
                result.append(f"{indent}{body}" if all_tasks else f"{indent}[ ] {body}")
            return result

        self._apply_line_transform(transform)

    def toggle_task_done(self) -> None:
        """Alterna el estado completado ([x] / [ ]) de las tareas seleccionadas."""
        def transform(_start_row: int, lines: list[str]) -> list[str]:
            result: list[str] = []
            for line in lines:
                match = _TASK_ITEM_RE.match(line)
                if match is None:
                    result.append(line)
                    continue
                indent, bullet, state, body = match.groups()
                prefix = bullet or ""
                next_state = " " if state.lower() == "x" else "x"
                result.append(f"{indent}{prefix}[{next_state}] {body}")
            return result

        self._apply_line_transform(transform)

    def cycle_unordered_list(self) -> None:
        """Cicla lista desordenada en las líneas seleccionadas: '' -> '- ' -> '* ' -> ''."""
        def transform(_start_row: int, lines: list[str]) -> list[str]:
            skip_empty = len(lines) > 1
            reference_line = next(
                (line for line in lines if not (skip_empty and not line.strip())),
                lines[0],
            )
            first_match = _LIST_ITEM_RE.match(reference_line)
            if _TASK_ITEM_RE.match(reference_line) is not None or first_match is None:
                target_marker = "-"
            elif first_match.group(2) == "-":
                target_marker = "*"
            elif first_match.group(2) == "*":
                target_marker = ""
            else:
                target_marker = "-"

            result: list[str] = []
            for line in lines:
                if skip_empty and not line.strip():
                    result.append(line)
                    continue
                indent, body = self._strip_list_prefix(line)
                if target_marker:
                    result.append(f"{indent}{target_marker} {body}")
                else:
                    result.append(f"{indent}{body}")
            return result

        self._apply_line_transform(transform)

    def toggle_ordered_list(self) -> None:
        """Aplica, reordena o elimina una lista ordenada tomando la línea previa."""
        def transform(start_row: int, lines: list[str]) -> list[str]:
            skip_empty = len(lines) > 1
            base_num = 1
            if start_row > 0:
                prev_line = self.document.get_line(start_row - 1)
                prev_match = _LIST_ITEM_RE.match(prev_line)
                if prev_match is not None and prev_match.group(2).endswith("."):
                    base_num = int(prev_match.group(2)[:-1]) + 1

            expected: list[str] = []
            stripped: list[str] = []
            item_index = 0
            for line in lines:
                if skip_empty and not line.strip():
                    expected.append(line)
                    stripped.append(line)
                    continue
                indent, body = self._strip_list_prefix(line)
                expected.append(f"{indent}{base_num + item_index}. {body}")
                stripped.append(f"{indent}{body}")
                item_index += 1

            # Si ya está ordenada en secuencia, desactivamos la lista; si no, la ordenamos.
            return stripped if lines == expected else expected

        self._apply_line_transform(transform)

    def move_lines(self, direction: int) -> None:
        """Mueve la línea actual o las líneas seleccionadas hacia arriba (-1) o abajo (1)."""
        if self.read_only or direction not in (-1, 1):
            return

        doc = self.document
        line_count = doc.line_count
        start, end = self.selection
        start_row, end_row, is_single = self._selected_line_range()

        if direction == -1 and start_row == 0:
            return
        if direction == 1 and end_row >= line_count - 1:
            return

        lines = [doc.get_line(r) for r in range(start_row, end_row + 1)]
        if direction == -1:
            swap_row = start_row - 1
            swap_line = doc.get_line(swap_row)
            replacement = "\n".join([*lines, swap_line])
            replace_start = (swap_row, 0)
            replace_end = (end_row, len(lines[-1]))
        else:
            swap_row = end_row + 1
            swap_line = doc.get_line(swap_row)
            replacement = "\n".join([swap_line, *lines])
            replace_start = (start_row, 0)
            replace_end = (swap_row, len(swap_line))

        self._replace_via_keyboard(replacement, replace_start, replace_end)

        if is_single:
            new_row = start_row + direction
            new_col = min(start[1], len(lines[0]))
            self.cursor_location = (new_row, new_col)
            return

        def shift_pos(pos: tuple[int, int]) -> tuple[int, int]:
            row, col = pos
            new_row = row + direction
            if new_row >= line_count:
                return (line_count - 1, len(lines[-1]))
            return (new_row, col)

        self.selection = Selection(shift_pos(start), shift_pos(end))

    def _move_logical_line(self, direction: int, select: bool = False) -> None:
        """Mueve el cursor a la línea lógica anterior o siguiente, saltando ajustes visuales."""
        if not self._has_cursor:
            if direction < 0:
                self.scroll_up()
            else:
                self.scroll_down()
            return

        doc = self.document
        row, col = self.cursor_location
        if direction < 0:
            if row <= 0:
                target = (0, 0)
            else:
                target_row = row - 1
                target = (target_row, min(col, len(doc.get_line(target_row))))
        else:
            last_row = doc.line_count - 1
            if row >= last_row:
                target = (last_row, len(doc.get_line(last_row)))
            else:
                target_row = row + 1
                target = (target_row, min(col, len(doc.get_line(target_row))))

        self.move_cursor(target, record_width=True, select=select)

    def action_cursor_logical_up(self, select: bool = False) -> None:
        """Mueve el cursor a la línea lógica anterior."""
        self._move_logical_line(-1, select=select)

    def action_cursor_logical_down(self, select: bool = False) -> None:
        """Mueve el cursor a la línea lógica siguiente."""
        self._move_logical_line(1, select=select)


class RecordingIndicator(Static):
    """Indicador minimalista de micrófono superpuesto en la esquina superior derecha del marco."""

    can_focus = False

    def __init__(self, *args, **kwargs) -> None:
        super().__init__("🎙", *args, **kwargs)
        self.state: str = "idle"
        self._refresh_display()

    def set_state(self, state: str) -> None:
        """Actualiza el estado visual del indicador (idle, recording, transcribing)."""
        if self.state == state:
            return
        self.state = state
        self._refresh_display()

    def _refresh_display(self) -> None:
        """Muestra u oculta el micrófono en rojo o amarillo según el estado."""
        self.remove_class("active", "recording", "transcribing")
        if self.state == "recording":
            self.add_class("active", "recording")
        elif self.state == "transcribing":
            self.add_class("active", "transcribing")


class EditorScreen(Screen[None]):
    """Pantalla principal con el editor enmarcado y atajos de notas."""

    BINDINGS = [
        Binding("ctrl+s", "save_note", "Save", priority=True),
        Binding("ctrl+shift+s", "save_note_as", "Save as", show=False, priority=True),
        Binding("ctrl+n", "new_note", "New", show=False, priority=True),
        Binding("ctrl+f", "find_note", "Find", priority=True),
        Binding("ctrl+k", "show_shortcuts", "Shortcuts", priority=True),
        Binding("ctrl+r", "toggle_recording", "Record", show=False, priority=True),
        Binding("ctrl+t", "toggle_task", "Task", show=False, priority=True),
        Binding("ctrl+d", "toggle_done", "Done", show=False, priority=True),
        Binding("ctrl+y", "toggle_ordered_list", "Ordered list", show=False, priority=True),
        Binding("ctrl+u", "cycle_unordered_list", "Unordered list", show=False, priority=True),
        Binding("alt+up", "move_lines_up", "Move line up", show=False, priority=True),
        Binding("alt+down", "move_lines_down", "Move line down", show=False, priority=True),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.notes_dir: Path = get_notes_dir()
        self.current_file: Path | None = None
        self.dirty: bool = False
        self._saved_text: str = ""
        self._recorder = DualAudioRecorder()
        self._transcribing_jobs: int = 0

    @property
    def is_recording(self) -> bool:
        """Indica si el grabador dual está activo."""
        return self._recorder.is_recording

    def compose(self) -> ComposeResult:
        settings = load_settings()
        yield NoteEditor(
            "",
            language="markdown",
            show_line_numbers=False,
            indent_width=settings.indent_width,
            double_newline_on_enter=settings.double_newline_on_enter,
            id="editor",
        )
        yield RecordingIndicator(id="recording-indicator")
        yield Footer()

    def on_mount(self) -> None:
        editor = self.query_one("#editor", TextArea)
        last_note = load_last_note()
        if last_note is not None:
            self._load_file(last_note)
        else:
            self._update_frame_title()
        editor.focus()
        self.call_after_refresh(editor.focus)

    def _update_frame_title(self) -> None:
        """Actualiza el nombre centrado en el borde superior del marco."""
        editor = self.query_one("#editor", TextArea)
        name = self.current_file.name if self.current_file else "New note"
        marker = " *" if self.dirty else ""
        editor.border_title = f" {name}{marker} "

    def _load_file(self, path: Path) -> None:
        """Carga un archivo .md en el editor y actualiza el estado persistente."""
        editor = self.query_one("#editor", TextArea)
        try:
            content = path.read_text(encoding="utf-8")
        except OSError as exc:
            self.notify(f"Could not read {path.name}: {exc}", severity="error")
            return

        with editor.prevent(TextArea.Changed):
            editor.load_text(content)
        self._saved_text = content
        self.current_file = path
        self.dirty = False
        save_last_note(path)
        self._update_frame_title()

    def _write_current_file(self, target: Path) -> None:
        """Escribe el contenido actual del editor en disco."""
        editor = self.query_one("#editor", TextArea)
        content = editor.text
        try:
            target.write_text(content, encoding="utf-8")
        except OSError as exc:
            self.notify(f"Save error: {exc}", severity="error")
            return

        self._saved_text = content
        self.current_file = target
        self.dirty = False
        save_last_note(target)
        self._update_frame_title()
        self.notify(f"Saved: {target.name}", timeout=1.5)

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        is_dirty = event.text_area.text != self._saved_text
        if is_dirty != self.dirty:
            self.dirty = is_dirty
            self._update_frame_title()

    def action_new_note(self) -> None:
        """Crea un nuevo buffer vacío sin archivo asignado."""
        editor = self.query_one("#editor", TextArea)
        with editor.prevent(TextArea.Changed):
            editor.load_text("")
        self._saved_text = ""
        self.current_file = None
        self.dirty = False
        self._update_frame_title()
        editor.focus()
        self.call_after_refresh(editor.focus)

    def _prompt_save_as(self) -> None:
        """Solicita un nombre de archivo y guarda el contenido actual en él."""
        def handle_filename(raw_name: str | None) -> None:
            self.query_one("#editor", TextArea).focus()
            if not raw_name:
                return
            try:
                target = build_note_path(self.notes_dir, raw_name)
            except ValueError as exc:
                self.notify(str(exc), severity="warning")
                return
            self._write_current_file(target)

        self.app.push_screen(SaveAsModal(), handle_filename)

    def action_save_note(self) -> None:
        """Guarda la nota actual o pide nombre si es una nota nueva."""
        if self.current_file is not None:
            self._write_current_file(self.current_file)
            return
        self._prompt_save_as()

    def action_save_note_as(self) -> None:
        """Guarda el contenido actual en un archivo nuevo sin alterar el anterior."""
        self._prompt_save_as()

    def action_rename_note(self) -> None:
        """Renombra el archivo actual en disco y actualiza la referencia del editor."""
        if self.current_file is None:
            self.notify("Save the note first before renaming.", severity="warning")
            self.query_one("#editor", TextArea).focus()
            return

        current_file = self.current_file

        def handle_rename(raw_name: str | None) -> None:
            self.query_one("#editor", TextArea).focus()
            if not raw_name:
                return
            try:
                target = build_note_path(self.notes_dir, raw_name)
            except ValueError as exc:
                self.notify(str(exc), severity="warning")
                return
            if target == current_file:
                return
            if target.exists():
                self.notify(f"File already exists: {target.name}", severity="warning")
                return
            try:
                current_file.rename(target)
            except OSError as exc:
                self.notify(f"Rename error: {exc}", severity="error")
                return

            self.current_file = target
            save_last_note(target)
            self._update_frame_title()
            self.notify(f"Renamed to: {target.name}", timeout=1.5)

        self.app.push_screen(
            SaveAsModal(
                title="Rename note (.md)",
                initial_value=current_file.stem,
                submit_label="Rename",
            ),
            handle_rename,
        )

    def action_find_note(self) -> None:
        """Abre el buscador de notas en la carpeta predefinida."""
        def handle_selected(selected: Path | None) -> None:
            if selected is not None:
                self._load_file(selected)
            self.query_one("#editor", TextArea).focus()

        self.app.push_screen(NoteFinderModal(self.notes_dir), handle_selected)

    def action_show_shortcuts(self) -> None:
        """Muestra el modal con todos los atajos de teclado."""
        def handle_closed(_: None) -> None:
            self.query_one("#editor", TextArea).focus()

        self.app.push_screen(ShortcutsModal(), handle_closed)

    def action_open_settings(self) -> None:
        """Abre el modal de configuración y aplica los cambios en vivo."""
        previous = load_settings()

        def handle_settings(updated: AppSettings | None) -> None:
            editor = self.query_one("#editor", NoteEditor)
            editor.focus()
            if updated is None or updated == previous:
                return
            if not save_settings(updated):
                self.notify("Could not save settings.", severity="error")
                return
            editor.indent_width = updated.indent_width
            editor.double_newline_on_enter = updated.double_newline_on_enter
            self.notify("Settings saved.", timeout=1.5)

        self.app.push_screen(SettingsModal(previous), handle_settings)

    def action_toggle_task(self) -> None:
        self.query_one("#editor", NoteEditor).toggle_task_list()

    def action_toggle_done(self) -> None:
        self.query_one("#editor", NoteEditor).toggle_task_done()

    def action_toggle_ordered_list(self) -> None:
        self.query_one("#editor", NoteEditor).toggle_ordered_list()

    def action_cycle_unordered_list(self) -> None:
        self.query_one("#editor", NoteEditor).cycle_unordered_list()

    def action_move_lines_up(self) -> None:
        self.query_one("#editor", NoteEditor).move_lines(-1)

    def action_move_lines_down(self) -> None:
        self.query_one("#editor", NoteEditor).move_lines(1)

    def _refresh_indicator(self) -> None:
        """Sincroniza el indicador de micrófono con el estado actual."""
        indicator = self.query_one("#recording-indicator", RecordingIndicator)
        if self._recorder.is_recording:
            indicator.set_state("recording")
        elif self._transcribing_jobs > 0:
            indicator.set_state("transcribing")
        else:
            indicator.set_state("idle")

    def action_toggle_recording(self) -> None:
        """Inicia o detiene la grabación dual con Ctrl+R sin bloquear la edición."""
        if self._recorder.is_recording:
            self._stop_recording()
        else:
            self._start_recording()

    def _start_recording(self) -> None:
        """Inicia la captura dual de audio y muestra el indicador en rojo."""
        settings = load_settings()
        try:
            self._recorder.start(self.notes_dir, settings)
        except Exception as exc:
            self.notify(f"Could not start recording: {exc}", severity="error")
            return

        self._refresh_indicator()
        self.notify("Recording started", timeout=1.5)

    def _stop_recording(self) -> None:
        """Detiene la grabación y lanza la transcripción en segundo plano."""
        result = self._recorder.stop()
        if result is None:
            self._refresh_indicator()
            return

        self._transcribing_jobs += 1
        self._refresh_indicator()
        if result.warnings:
            self.notify(" | ".join(result.warnings), severity="warning", timeout=12.0)
        else:
            self.notify("Recording stopped. Transcribing in background...", timeout=2.0)
        self._run_transcription(result, load_settings())

    def stop_active_recording(self) -> None:
        """Detiene y guarda limpiamente los WAV si la app se cierra durante una grabación."""
        if self._recorder.is_recording:
            self._recorder.stop()

    @work(thread=True)
    def _run_transcription(self, result: RecordingResult, settings: AppSettings) -> None:
        """Ejecuta la transcripción en CPU en un hilo secundario."""
        note_path: Path | None = None
        error_msg: str | None = None
        try:
            note_path = transcribe_recording(result, self.notes_dir, settings)
        except Exception as exc:
            error_msg = str(exc)

        def finish_on_ui() -> None:
            self._transcribing_jobs = max(0, self._transcribing_jobs - 1)
            self._refresh_indicator()
            if error_msg is not None:
                self.notify(f"Transcription error: {error_msg}", severity="error", timeout=15.0)
            elif note_path is not None:
                self.notify(f"Transcript saved: {note_path.name}", timeout=3.0)

        self.app.call_from_thread(finish_on_ui)


class FlashNotesApp(App[None]):
    """Aplicación TUI minimalista para tomar notas rápidas."""

    CSS = """
    Screen {
        background: $surface;
        layers: base overlay;
    }

    #editor {
        layer: base;
        width: 1fr;
        height: 1fr;
        border: round $accent;
        border-title-align: center;
        border-title-color: $text;
        border-title-style: bold;
        padding: 0 1;
    }

    #recording-indicator {
        layer: overlay;
        dock: right;
        display: none;
        width: auto;
        height: 1;
        background: $surface;
        padding: 0 1;
        margin: 0 1;
    }

    #recording-indicator.active {
        display: block;
    }

    #recording-indicator.recording {
        color: #ff5555;
        text-style: bold;
    }

    #recording-indicator.transcribing {
        color: #f1fa8c;
        text-style: bold;
    }

    CommandPalette SearchIcon {
        display: none;
    }
    """

    BINDINGS = [
        Binding("ctrl+p", "command_palette", "Palette", show=False, priority=True),
        Binding("ctrl+q", "quit", "Quit", priority=True),
    ]

    def get_system_commands(self, screen: Screen) -> Iterable[SystemCommand]:
        yield from super().get_system_commands(screen)
        if isinstance(screen, EditorScreen):
            yield SystemCommand(
                "Stop Recording" if screen.is_recording else "Start Recording",
                "Toggle dual-channel audio recording (Ctrl+R)",
                screen.action_toggle_recording,
            )
            yield SystemCommand(
                "Rename",
                "Rename the current note file",
                screen.action_rename_note,
            )
            yield SystemCommand(
                "Settings",
                "Configure editor, audio capture, and transcription",
                screen.action_open_settings,
            )

    def action_quit(self) -> None:
        """Finaliza la grabación activa antes de cerrar la aplicación."""
        if isinstance(self.screen, EditorScreen) and self.screen.is_recording:
            self.screen.stop_active_recording()
        self.exit()

    def on_mount(self) -> None:
        self.push_screen(EditorScreen())
        self.call_after_refresh(focus_terminal_window)
