"""Transcripción local en CPU con faster-whisper y formato de diálogo."""

from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
import threading
import traceback
import wave

from flashnotes.audio import RecordingResult
from flashnotes.storage import AppSettings, get_state_file

_MODEL_CACHE: dict[str, object] = {}
_MODEL_LOCK = threading.Lock()


@dataclass(frozen=True, slots=True)
class DialogueSegment:
    """Segmento transcrito con tiempo de inicio, hablante y texto."""

    start_seconds: float
    speaker: str
    text: str


def format_timestamp(seconds: float) -> str:
    """Formatea segundos a [HH:MM:SS] para las líneas del diálogo."""
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"[{hours:02d}:{minutes:02d}:{secs:02d}]"


def format_dialogue(segments: list[DialogueSegment]) -> str:
    """Ordena cronológicamente los segmentos y genera el Markdown de diálogo."""
    ordered = sorted(segments, key=lambda seg: seg.start_seconds)
    if not ordered:
        return "_No speech detected in the recording._\n"
    lines = [
        f"{format_timestamp(seg.start_seconds)} **{seg.speaker}:** {seg.text}"
        for seg in ordered
        if seg.text
    ]
    return "\n".join(lines) + "\n" if lines else "_No speech detected in the recording._\n"


def _has_audio_frames(wav_path: Path) -> bool:
    """Verifica que el archivo WAV exista y contenga frames de audio."""
    if not wav_path.is_file() or wav_path.stat().st_size <= 44:
        return False
    try:
        with wave.open(str(wav_path), "rb") as wf:
            return wf.getnframes() > 0
    except wave.Error:
        # pw-record puede usar WAVE_FORMAT_EXTENSIBLE que wave.open no soporta, pero PyAV sí
        return True
    except OSError:
        return False


def _get_whisper_model(model_size: str):
    """Carga y cachea el modelo faster-whisper en CPU con cuantización int8."""
    with _MODEL_LOCK:
        cached = _MODEL_CACHE.get(model_size)
        if cached is not None:
            return cached
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise RuntimeError(
                "faster-whisper is not installed. Run: pip install faster-whisper"
            ) from exc

        model = WhisperModel(model_size, device="cpu", compute_type="int8")
        _MODEL_CACHE[model_size] = model
        return model


def _load_audio_for_whisper(wav_path: Path):
    """Decodifica el WAV a float32 mono 16kHz vía ffmpeg para evitar errores de PyAV."""
    if shutil.which("ffmpeg") is None:
        return str(wav_path)
    try:
        import numpy as np
    except ImportError:
        return str(wav_path)

    res = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-threads",
            "0",
            "-i",
            str(wav_path),
            "-f",
            "f32le",
            "-ac",
            "1",
            "-acodec",
            "pcm_f32le",
            "-ar",
            "16000",
            "-",
        ],
        capture_output=True,
        check=False,
    )
    if res.returncode != 0 or not res.stdout:
        return str(wav_path)
    return np.frombuffer(res.stdout, dtype=np.float32)


def _transcribe_channel(
    model,
    wav_path: Path,
    speaker: str,
    language: str | None,
) -> list[DialogueSegment]:
    """Transcribe un archivo WAV individual y devuelve sus segmentos etiquetados."""
    if not _has_audio_frames(wav_path):
        return []
    audio_input = _load_audio_for_whisper(wav_path)
    segments, _info = model.transcribe(
        audio_input,
        language=language,
        vad_filter=True,
    )
    results: list[DialogueSegment] = []
    for seg in segments:
        text = seg.text.strip()
        if text:
            results.append(
                DialogueSegment(
                    start_seconds=float(seg.start),
                    speaker=speaker,
                    text=text,
                )
            )
    return results


def transcribe_recording(
    recording: RecordingResult,
    notes_dir: Path,
    settings: AppSettings,
) -> Path:
    """Transcribe ambos canales, guarda record-{ts}.md y limpia WAVs si corresponde."""
    try:
        model = _get_whisper_model(settings.transcription_model)
        lang = None if settings.transcription_language in ("", "auto") else settings.transcription_language
        app_speaker = recording.resolved_app_actor or settings.app_actor_name

        all_segments: list[DialogueSegment] = []
        all_segments.extend(
            _transcribe_channel(model, recording.app_wav, app_speaker, lang)
        )
        all_segments.extend(
            _transcribe_channel(model, recording.mic_wav, settings.mic_actor_name, lang)
        )

        markdown = format_dialogue(all_segments)
        note_path = notes_dir / f"{recording.base_name}.md"
        note_path.write_text(markdown, encoding="utf-8")
    except Exception:
        try:
            log_path = get_state_file().parent / "transcription.log"
            log_path.write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        raise

    if settings.delete_audio_after_transcription:
        for wav in (recording.mic_wav, recording.app_wav):
            try:
                if wav.is_file():
                    wav.unlink()
            except OSError:
                pass

    return note_path
