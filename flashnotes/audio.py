"""Grabación dual de audio (micrófono + sistema/apps) vía PipeWire/PulseAudio."""

from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import threading
import time
import wave

from flashnotes.storage import AppSettings

SAMPLE_RATE = 48000
CHANNELS = 2
SAMPLE_WIDTH = 2
CHUNK_BYTES = 16384


@dataclass(frozen=True, slots=True)
class AudioInputDevice:
    """Representa un dispositivo de entrada (micrófono) disponible en el sistema."""

    name: str
    description: str


@dataclass(frozen=True, slots=True)
class AudioAppStream:
    """Representa un flujo de salida de audio de una aplicación activa."""

    index: str
    name: str
    binary: str
    sink_index: str | None


@dataclass(frozen=True, slots=True)
class RecordingResult:
    """Resultado de una sesión de grabación dual finalizada."""

    base_name: str
    mic_wav: Path
    app_wav: Path
    duration_seconds: float
    resolved_app_actor: str | None = None
    warnings: tuple[str, ...] = ()


def _run_pactl(args: list[str], *, timeout: float = 1.5) -> subprocess.CompletedProcess[str] | None:
    """Ejecuta pactl de forma segura sin bloquear la interfaz."""
    if shutil.which("pactl") is None:
        return None
    try:
        return subprocess.run(
            ["pactl", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def get_default_sink() -> str | None:
    """Obtiene el sink de salida predeterminado de PipeWire/PulseAudio."""
    res = _run_pactl(["get-default-sink"])
    if res and res.returncode == 0 and res.stdout.strip():
        return res.stdout.strip()
    info = _run_pactl(["info"])
    if info and info.returncode == 0:
        for line in info.stdout.splitlines():
            if line.startswith("Default Sink:"):
                val = line.split(":", 1)[1].strip()
                if val:
                    return val
    return None


def get_default_source() -> str | None:
    """Obtiene la fuente de micrófono predeterminada evitando monitores de salida."""
    res = _run_pactl(["get-default-source"])
    candidate = res.stdout.strip() if res and res.returncode == 0 else ""
    if candidate and not candidate.endswith(".monitor"):
        return candidate

    devices = list_input_devices()
    if devices:
        return devices[0].name
    return candidate or None


def _humanize_source_name(name: str) -> str:
    """Convierte un identificador técnico de ALSA/PipeWire en un nombre legible."""
    clean = name
    for prefix in ("alsa_input.", "alsa_output.", "bluez_input.", "bluez_output."):
        if clean.startswith(prefix):
            clean = clean[len(prefix) :]
            break
    if clean.startswith("usb-"):
        clean = clean[4:]
    elif clean.startswith("pci-"):
        clean = "Built-in Audio"
        return clean
    for suffix in (".mono-fallback", ".analog-stereo", ".iec958-stereo", "-00"):
        clean = clean.replace(suffix, "")
    clean = clean.replace("_", " ").strip(" .-")
    return clean or name


def list_input_devices() -> list[AudioInputDevice]:
    """Lista los dispositivos de entrada (micrófonos) excluyendo monitores de salida."""
    res = _run_pactl(["-f", "json", "list", "sources"])
    if res and res.returncode == 0 and res.stdout.strip():
        try:
            raw_sources = json.loads(res.stdout)
        except json.JSONDecodeError:
            raw_sources = []

        devices: list[AudioInputDevice] = []
        for item in raw_sources:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name or name.endswith(".monitor") or item.get("monitor_source") is not None:
                continue
            props = item.get("properties") or {}
            description = str(
                props.get("node.nick")
                or props.get("device.product.name")
                or item.get("description")
                or props.get("device.description")
                or props.get("node.description")
                or ""
            ).strip()
            if not description or description == name:
                description = _humanize_source_name(name)
            devices.append(AudioInputDevice(name=name, description=description))
        if devices:
            return devices

    # Respaldo con texto plano de pactl list sources (compatible con versiones sin -f json)
    plain = _run_pactl(["list", "sources"])
    if plain and plain.returncode == 0 and plain.stdout.strip():
        devices = []
        cur_name = ""
        cur_desc = ""
        for raw_line in plain.stdout.splitlines():
            line = raw_line.strip()
            if line.startswith("Source #"):
                if cur_name and not cur_name.endswith(".monitor"):
                    devices.append(
                        AudioInputDevice(
                            name=cur_name,
                            description=cur_desc or _humanize_source_name(cur_name),
                        )
                    )
                cur_name = ""
                cur_desc = ""
            elif line.startswith("Name:"):
                cur_name = line.split(":", 1)[1].strip()
            elif line.startswith("Description:"):
                cur_desc = line.split(":", 1)[1].strip()
            elif line.startswith("node.nick =") and not cur_desc:
                cur_desc = line.split("=", 1)[1].strip().strip('"')
            elif line.startswith("device.product.name =") and not cur_desc:
                cur_desc = line.split("=", 1)[1].strip().strip('"')
        if cur_name and not cur_name.endswith(".monitor"):
            devices.append(
                AudioInputDevice(
                    name=cur_name,
                    description=cur_desc or _humanize_source_name(cur_name),
                )
            )
        if devices:
            return devices

    short = _run_pactl(["list", "short", "sources"])
    if short and short.returncode == 0:
        fallback: list[AudioInputDevice] = []
        for line in short.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) >= 2:
                name = parts[1].strip()
                if name and not name.endswith(".monitor"):
                    fallback.append(AudioInputDevice(name=name, description=_humanize_source_name(name)))
        return fallback
    return []


def list_active_app_streams() -> list[AudioAppStream]:
    """Lista las aplicaciones que están reproduciendo audio actualmente."""
    res = _run_pactl(["-f", "json", "list", "sink-inputs"])
    if not res or res.returncode != 0 or not res.stdout.strip():
        return []
    try:
        raw_items = json.loads(res.stdout)
    except json.JSONDecodeError:
        return []

    streams: list[AudioAppStream] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        props = item.get("properties") or {}
        app_name = str(props.get("application.name") or "").strip()
        binary = str(props.get("application.process.binary") or "").strip()
        if not app_name and not binary:
            continue
        index = str(item.get("index", "")).strip()
        if not index:
            continue
        sink_raw = item.get("sink")
        sink_index = str(sink_raw).strip() if sink_raw is not None else None
        streams.append(
            AudioAppStream(
                index=index,
                name=app_name or binary,
                binary=binary or app_name,
                sink_index=sink_index,
            )
        )
    return streams


def _stream_matches_targets(stream: AudioAppStream, targets: list[str]) -> str | None:
    """Devuelve el patrón objetivo que coincide con el flujo o None."""
    name_l = stream.name.lower()
    bin_l = stream.binary.lower()
    for target in targets:
        t = target.strip().lower()
        if t and (t in name_l or t in bin_l):
            return target.strip()
    return None


def _parse_sample_spec(spec: str) -> tuple[int, int] | None:
    """Extrae (rate, channels) desde una cadena como 's16le 2ch 44100Hz'."""
    rate: int | None = None
    channels: int | None = None
    for token in spec.split():
        lower = token.lower()
        if lower.endswith("hz") and lower[:-2].isdigit():
            rate = int(lower[:-2])
        elif lower.endswith("ch") and lower[:-2].isdigit():
            channels = int(lower[:-2])
    if rate and channels:
        return rate, channels
    return None


def _get_node_spec(node_name: str | None, *, is_sink: bool) -> tuple[int, int]:
    """Obtiene (sample_rate, channels) nativos del sink o source para evitar resampling."""
    default_channels = CHANNELS if is_sink else 1
    if not node_name:
        return SAMPLE_RATE, default_channels

    kind = "sinks" if is_sink else "sources"
    target = node_name[:-8] if (is_sink and node_name.endswith(".monitor")) else node_name

    res = _run_pactl(["-f", "json", "list", kind])
    if res and res.returncode == 0 and res.stdout.strip():
        try:
            items = json.loads(res.stdout)
        except json.JSONDecodeError:
            items = []
        for item in items:
            if isinstance(item, dict) and item.get("name") == target:
                parsed = _parse_sample_spec(str(item.get("sample_spec") or ""))
                if parsed is not None:
                    return parsed

    plain = _run_pactl(["list", kind])
    if plain and plain.returncode == 0 and plain.stdout.strip():
        in_target = False
        for raw_line in plain.stdout.splitlines():
            line = raw_line.strip()
            if line.startswith("Name:"):
                in_target = line.split(":", 1)[1].strip() == target
            elif in_target and line.startswith("Sample Specification:"):
                parsed = _parse_sample_spec(line.split(":", 1)[1].strip())
                if parsed is not None:
                    return parsed
                break

    return SAMPLE_RATE, default_channels


class _ChannelRecorder:
    """Captura un canal de audio usando pw-record (PipeWire) o parec (PulseAudio)."""

    def __init__(
        self,
        output_path: Path,
        device: str | None,
        *,
        is_monitor: bool = False,
        sample_rate: int = SAMPLE_RATE,
        channels: int | None = None,
    ) -> None:
        self.output_path = output_path
        self.device = device
        self.is_monitor = is_monitor
        self.sample_rate = sample_rate
        self._explicit_channels = channels
        self._uses_pw_record = False
        self._proc: subprocess.Popen[bytes] | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._error: Exception | None = None

    def start(self) -> None:
        """Inicia la captura: pw-record para monitores PipeWire y ffmpeg/parec para micrófonos."""
        if self.is_monitor and shutil.which("pw-record") is not None:
            self._start_pw_record()
            return
        if not self.is_monitor and shutil.which("ffmpeg") is not None:
            self._start_ffmpeg_pulse()
            return
        if shutil.which("parec") is not None:
            self._start_parec()
            return
        self._start_pw_record()

    def _start_ffmpeg_pulse(self) -> None:
        """Inicia ffmpeg leyendo desde PulseAudio/PipeWire con formato y rate explícitos."""
        self._uses_pw_record = False
        source = self.device or "default"
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "pulse",
            "-sample_rate",
            str(self.sample_rate),
            "-channels",
            str(self._channels()),
            "-i",
            source,
            "-acodec",
            "pcm_s16le",
            "-y",
            str(self.output_path),
        ]
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )

    def _channels(self) -> int:
        """Usa canales nativos del nodo (o mono para micrófonos y estéreo para monitores)."""
        if self._explicit_channels is not None:
            return self._explicit_channels
        return CHANNELS if self.is_monitor else 1

    def _start_pw_record(self) -> None:
        """Inicia pw-record escribiendo directamente el WAV sin pasar por pipewire-pulse."""
        self._uses_pw_record = True
        cmd = [
            "pw-record",
            f"--rate={self.sample_rate}",
            f"--channels={self._channels()}",
            "--format=s16",
        ]
        if self.is_monitor:
            cmd.extend(["-P", "stream.capture.sink=true"])
            if self.device:
                target = self.device[:-8] if self.device.endswith(".monitor") else self.device
                cmd.append(f"--target={target}")
        elif self.device:
            cmd.append(f"--target={self.device}")
        cmd.append(str(self.output_path))

        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

    def _start_parec(self) -> None:
        """Inicia parec escribiendo directamente un WAV con rate y canales explícitos."""
        self._uses_pw_record = False
        cmd = [
            "parec",
            "--file-format=wav",
            "--format=s16le",
            f"--rate={self.sample_rate}",
            f"--channels={self._channels()}",
            "--latency-msec=200",
        ]
        if self.device:
            cmd.append(f"--device={self.device}")
        cmd.append(str(self.output_path))

        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )

    def _pump_audio(self) -> None:
        """Lee bloques PCM de parec y los guarda en el archivo WAV."""
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        frames_written = 0
        try:
            with wave.open(str(self.output_path), "wb") as wf:
                wf.setnchannels(self._channels())
                wf.setsampwidth(SAMPLE_WIDTH)
                wf.setframerate(self.sample_rate)
                while not self._stop_event.is_set():
                    chunk = proc.stdout.read(CHUNK_BYTES)
                    if not chunk:
                        break
                    wf.writeframes(chunk)
                    frames_written += len(chunk)
        except Exception as exc:
            self._error = exc
        if frames_written == 0 and proc.stderr is not None:
            try:
                err_text = proc.stderr.read().decode("utf-8", errors="replace").strip()
                if err_text:
                    self._error = RuntimeError(err_text)
            except OSError:
                pass

    def stop(self) -> None:
        """Detiene el proceso de captura y asegura el cierre limpio del archivo WAV."""
        self._stop_event.set()
        proc = self._proc
        if proc is not None:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=1.0)
            if proc.stderr is not None:
                try:
                    err_text = proc.stderr.read().decode("utf-8", errors="replace").strip()
                    if err_text and (not self.output_path.is_file() or self.output_path.stat().st_size <= 44):
                        self._error = RuntimeError(err_text)
                except OSError:
                    pass
            for pipe in (proc.stdout, proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except OSError:
                        pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)


class DualAudioRecorder:
    """Gestiona la grabación simultánea de micrófono y audio de escritorio/apps."""

    def __init__(self) -> None:
        self._recording = False
        self._start_time: float = 0.0
        self._base_name: str = ""
        self._mic_wav: Path | None = None
        self._app_wav: Path | None = None
        self._mic_recorder: _ChannelRecorder | None = None
        self._app_recorder: _ChannelRecorder | None = None
        self._loaded_modules: list[str] = []
        self._moved_streams: list[tuple[str, str]] = []
        self._resolved_app_actor: str | None = None

    @property
    def is_recording(self) -> bool:
        """Indica si hay una grabación en curso."""
        return self._recording

    @property
    def elapsed_seconds(self) -> float:
        """Devuelve los segundos transcurridos desde el inicio de la grabación."""
        if not self._recording:
            return 0.0
        return max(0.0, time.monotonic() - self._start_time)

    def _setup_app_capture(self, settings: AppSettings, default_sink: str | None) -> str | None:
        """Configura la fuente del canal de apps (sistema completo o apps específicas)."""
        self._loaded_modules.clear()
        self._moved_streams.clear()
        self._resolved_app_actor = None

        if settings.audio_capture_mode != "apps" or not settings.audio_target_apps:
            return f"{default_sink}.monitor" if default_sink else None

        sink_name = f"flashnotes_capture_{os.getpid()}"
        null_res = _run_pactl(
            [
                "load-module",
                "module-null-sink",
                f"sink_name={sink_name}",
                "sink_properties=device.description=FlashNotes_Capture",
            ]
        )
        if not null_res or null_res.returncode != 0 or not null_res.stdout.strip():
            return f"{default_sink}.monitor" if default_sink else None

        self._loaded_modules.append(null_res.stdout.strip())

        if default_sink:
            loop_res = _run_pactl(
                [
                    "load-module",
                    "module-loopback",
                    f"source={sink_name}.monitor",
                    f"sink={default_sink}",
                    "latency_msec=100",
                    "adjust_time=1",
                ]
            )
            if loop_res and loop_res.returncode == 0 and loop_res.stdout.strip():
                self._loaded_modules.append(loop_res.stdout.strip())

        matched_names: list[str] = []
        for stream in list_active_app_streams():
            matched_pattern = _stream_matches_targets(stream, settings.audio_target_apps)
            if matched_pattern is None:
                continue
            move_res = _run_pactl(["move-sink-input", stream.index, sink_name])
            if move_res and move_res.returncode == 0 and stream.sink_index:
                self._moved_streams.append((stream.index, stream.sink_index))
                matched_names.append(stream.name)

        # Si hay un override global para la app capturada, se resuelve el nombre del actor
        if len(settings.audio_target_apps) == 1:
            target = settings.audio_target_apps[0]
            self._resolved_app_actor = _lookup_actor_override(
                settings.app_actor_names,
                [target, *matched_names],
            )
        elif matched_names:
            self._resolved_app_actor = _lookup_actor_override(
                settings.app_actor_names,
                matched_names,
            )

        return f"{sink_name}.monitor"

    def _teardown_app_capture(self) -> None:
        """Restaura los flujos de audio movidos y descarga módulos temporales."""
        for stream_index, original_sink in self._moved_streams:
            _run_pactl(["move-sink-input", stream_index, original_sink])
        self._moved_streams.clear()

        for module_id in reversed(self._loaded_modules):
            _run_pactl(["unload-module", module_id])
        self._loaded_modules.clear()

    def start(self, notes_dir: Path, settings: AppSettings) -> str:
        """Inicia la grabación dual en archivos WAV dentro de notes_dir."""
        if self._recording:
            raise RuntimeError("Recording is already active.")
        if shutil.which("pactl") is None or (
            shutil.which("pw-record") is None
            and shutil.which("parec") is None
            and shutil.which("ffmpeg") is None
        ):
            raise RuntimeError("PipeWire/PulseAudio CLI tools (pw-record, parec, or ffmpeg, plus pactl) are required.")

        notes_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        base_name = f"record-{timestamp}"
        mic_wav = notes_dir / f"{base_name}-mic.wav"
        app_wav = notes_dir / f"{base_name}-app.wav"

        mic_source = settings.audio_input_device.strip() or get_default_source()
        default_sink = get_default_sink()
        app_source = self._setup_app_capture(settings, default_sink)

        mic_rate, mic_channels = _get_node_spec(mic_source, is_sink=False)
        app_rate, app_channels = _get_node_spec(app_source, is_sink=True)

        self._mic_recorder = _ChannelRecorder(
            mic_wav,
            mic_source,
            is_monitor=False,
            sample_rate=mic_rate,
            channels=mic_channels,
        )
        self._app_recorder = _ChannelRecorder(
            app_wav,
            app_source,
            is_monitor=True,
            sample_rate=app_rate,
            channels=app_channels,
        )
        try:
            self._mic_recorder.start()
            self._app_recorder.start()
        except Exception:
            self._mic_recorder.stop()
            self._app_recorder.stop()
            self._teardown_app_capture()
            self._mic_recorder = None
            self._app_recorder = None
            raise

        self._base_name = base_name
        self._mic_wav = mic_wav
        self._app_wav = app_wav
        self._start_time = time.monotonic()
        self._recording = True
        return base_name

    def stop(self) -> RecordingResult | None:
        """Detiene ambos canales, cierra los WAV y restaura el enrutamiento de audio."""
        if not self._recording:
            return None

        duration = self.elapsed_seconds
        self._recording = False
        warnings: list[str] = []
        try:
            if self._mic_recorder is not None:
                self._mic_recorder.stop()
                if self._mic_recorder._error is not None:
                    warnings.append(f"Mic error: {self._mic_recorder._error}")
            if self._app_recorder is not None:
                self._app_recorder.stop()
                if self._app_recorder._error is not None:
                    warnings.append(f"App error: {self._app_recorder._error}")
        finally:
            self._teardown_app_capture()

        assert self._mic_wav is not None and self._app_wav is not None
        if not warnings and (not self._mic_wav.is_file() or self._mic_wav.stat().st_size <= 44):
            warnings.append("Mic WAV has 0 audio frames (check input device in Settings)")

        result = RecordingResult(
            base_name=self._base_name,
            mic_wav=self._mic_wav,
            app_wav=self._app_wav,
            duration_seconds=duration,
            resolved_app_actor=self._resolved_app_actor,
            warnings=tuple(warnings),
        )
        self._mic_recorder = None
        self._app_recorder = None
        return result


def _lookup_actor_override(overrides: dict[str, str], candidates: list[str]) -> str | None:
    """Busca un nombre de actor personalizado por app sin distinguir mayúsculas."""
    if not overrides or not candidates:
        return None
    lowered = {k.lower(): v for k, v in overrides.items()}
    for candidate in candidates:
        c = candidate.strip().lower()
        if not c:
            continue
        if c in lowered:
            return lowered[c]
        for key, label in lowered.items():
            if key in c or c in key:
                return label
    return None
