"""Punto de entrada para ejecutar FlashNotes."""

from flashnotes.app import FlashNotesApp


def main() -> None:
    """Inicia la aplicación TUI."""
    FlashNotesApp().run()


if __name__ == "__main__":
    main()
