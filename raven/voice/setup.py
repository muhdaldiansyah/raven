"""Speech models in models/voice/ and audio packages in .raven/voice-env/, installed only after a yes."""
from contextlib import suppress
import hashlib
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryFile
import time

from raven.errors import RavenError
from raven.paths import local_path, write_local_state
from raven.setup.download import _download, _format_bytes, _sha256_file
from .speech import Speech

ENVIRONMENT = Path(".raven/voice-env")
STAMP = ENVIRONMENT / "raven-requirements.sha256"  # written last: a partial installation has none
MODELS = Path("models/voice")
REQUIREMENTS = Path(__file__).with_name("requirements.txt")
PACKAGE_BYTES = 219_000_000
INTERPRETERS = ("python3.14", "python3.13", "python3.12")  # onnxruntime has no wheels for 3.15 yet

_ASR = ("https://huggingface.co/mlx-community/Qwen3-ASR-1.7B-8bit/resolve/a8379a2e2f9e313c9292cdf1af4055ab56d50d55/")
_PIPER = ("https://huggingface.co/rhasspy/piper-voices/resolve/97f2183611472245675bc257b5849a85ad0e853e/"
          "id/id_ID/news_tts/medium/")
_SILERO = ("https://raw.githubusercontent.com/snakers4/silero-vad/7e30209a3e901f9842f81b225f3e93d8199902b1/"
           "src/silero_vad/data/")
FILES: dict[str, tuple[str, str, int]] = {  # path under models/voice: base URL, SHA-256, size
    "silero_vad.onnx": (
        _SILERO, "1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3", 2_327_524),
    "id_ID-news_tts-medium.onnx": (
        _PIPER, "8c57c071ceef15308b56d7a6860b096d4c85d18195ad62fb118bfa7e7e48163f", 63_221_984),
    "id_ID-news_tts-medium.onnx.json": (
        _PIPER, "aaf5db003f2cfcd478340b52abe7cdea2f68dbdfe503c677f03470fa4f90b8fd", 6_141),
    "Qwen3-ASR-1.7B-8bit/README.md": (
        _ASR, "b356d4bdfbe7287b06b9b5ad084d9557a24ca98ca277a839beb2e682037b08f6", 1_008),
    "Qwen3-ASR-1.7B-8bit/chat_template.json": (
        _ASR, "75a8cfca24f00de72d796fbfed6858fc9614ef3dabd8696684cc3bc03a9c58ff", 1_161),
    "Qwen3-ASR-1.7B-8bit/config.json": (
        _ASR, "1b76b3b6c655fc54595da025f7a96474ad9fa86363303fbdd61a7d8483ccfaf7", 7_188),
    "Qwen3-ASR-1.7B-8bit/generation_config.json": (
        _ASR, "1da527824d81e07118facff437e03f2e24a23311e3bdeb2368973fe77e5f275c", 142),
    "Qwen3-ASR-1.7B-8bit/merges.txt": (
        _ASR, "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5", 1_671_853),
    "Qwen3-ASR-1.7B-8bit/model.safetensors.index.json": (
        _ASR, "0a5d0ec11188602242ff81a9969883d0fdeb98cd5d85cd1413089d897c201af5", 78_968),
    "Qwen3-ASR-1.7B-8bit/preprocessor_config.json": (
        _ASR, "45e120a4eda2c20c5d7f2ea9354e63536bf35e27aa573fb7cdf78017b378770d", 330),
    "Qwen3-ASR-1.7B-8bit/tokenizer_config.json": (
        _ASR, "4942d005604266809309cabc9f4e9cb89ce855d59b14681fdc0e1cc62ea26c4c", 12_487),
    "Qwen3-ASR-1.7B-8bit/vocab.json": (
        _ASR, "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910", 2_776_833),
    "Qwen3-ASR-1.7B-8bit/model.safetensors": (
        _ASR, "bf304b009cc7eca79283056f787b44c952d24ac22cec787b39732bba3c23c13c", 2_463_307_541),
}


def supported(system: str, machine: str, macos: str) -> bool:
    return system == "darwin" and machine == "arm64" and int(macos.split(".")[0] or 0) >= 15  # MLX wheels


def python() -> Path:
    # Do not resolve the link: the interpreter finds its environment from this path.
    return local_path(ENVIRONMENT) / "bin" / "python"


def models() -> Path:
    return local_path(MODELS)


def _file(name: str) -> Path:
    return local_path(MODELS / name)  # refuses links that leave the Raven folder


def _fingerprint() -> bytes:
    return hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest().encode()


def _packages_ready() -> bool:
    stamp = local_path(STAMP)
    return python().is_file() and stamp.is_file() and stamp.read_bytes() == _fingerprint()


def _missing(cancel=None) -> list[str]:
    """Absent or changed files. Hashing 2.5 GB at each /voice matches the checks on Raven's chat model."""
    return [name for name, (_, digest, size) in FILES.items()
            if not (path := _file(name)).is_file() or path.stat().st_size != size
            or _sha256_file(path, cancel_event=cancel) != digest]


def _interpreter() -> str:
    if (3, 12) <= sys.version_info[:2] <= (3, 14):
        return sys.executable
    found = next(filter(None, map(shutil.which, INTERPRETERS)), None)
    if found is None:
        raise RavenError("The audio packages need Python 3.12, 3.13 or 3.14 on this computer. Raven itself can stay "
                         f"on {sys.version_info.major}.{sys.version_info.minor}. Install one and try again.")
    return found


ON = ("Voice on. Press Enter on an empty line and speak once. Raven answers aloud. /listen keeps listening after "
      "each reply. Ctrl+C stops it. /voice turns voice off.")
LISTENING = ("Speak after each reply. Raven answers aloud, then listens again. Ctrl+C returns to the prompt, "
             "/listen continues, /voice turns voice off.")
DUPLEX = ("The microphone stays open. Speak at any time, also while Raven is talking. \"Stop\" ends the answer, "
          "\"tunggu\" holds it and \"lanjut\" continues it. Esc silences Raven, and Esc again closes the microphone.")


def toggle(ui, command: str):
    """/voice, /listen and /duplex. Dialog steps like /model setup: each yield asks for an answer."""
    duplex, listen = command == "/duplex", command == "/listen"
    if command != "/voice" and ui.talking:
        return "Raven listens only in your own conversation. Use /leave first."
    if duplex and ui.on_speech is None:
        return "/duplex needs the full-screen terminal (python3 run.py --setup). Use /listen here."
    if ui.voice and command == "/voice":
        ui.close_voice()
        return "Voice off."
    if ui.voice and ui.voice.duplex == duplex:
        ui.voice.looping = listen
        return DUPLEX if duplex else LISTENING
    ui.close_voice()  # the other mode needs its own audio streams
    if not supported(sys.platform, platform.machine(), platform.mac_ver()[0]):
        return "Voice needs Apple Silicon with macOS 15 or later."
    if ui.manager and ui.manager.profile.needs_normal_pressure:
        return "Voice does not fit in memory beside this model. Choose another with /model."
    ui.progress("Checking speech files…")
    missing, interpreter = _missing(ui.cancel), None if _packages_ready() else _interpreter()
    if missing or interpreter:
        lines = ["Voice needs these downloads in the Raven folder:"]
        if missing:
            lines.append(f"  Speech models in {MODELS}: {_format_bytes(sum(FILES[n][2] for n in missing))}")
        if interpreter:
            lines.append(f"  Audio packages in {ENVIRONMENT}: about {_format_bytes(PACKAGE_BYTES)}")
        lines.append("The Indonesian voice was trained on data licensed for noncommercial use (CC BY-NC-SA 4.0).")
        answer = yield "\n".join([*lines, "Download and verify them now? [y/N]"])
        if answer.strip().casefold() not in ("y", "yes"):
            return "Nothing was downloaded."
        if interpreter:
            _install_packages(interpreter, ui.cancel, ui.progress)
        for name in missing:
            url, digest, size = FILES[name]
            _download(url + Path(name).name, _file(name), digest, size, label=Path(name).name,
                      cancel_event=ui.cancel, progress=ui.progress, quiet=True)
    ui.progress("Loading speech…")
    speech = Speech(python(), models(), on_speech=ui.on_speech if duplex else None)
    try:
        speech.ready(ui.cancel)
    except BaseException:
        speech.close()
        raise
    speech.looping = listen
    ui.voice = speech
    return DUPLEX if duplex else LISTENING if listen else ON


def _run(command: list[str], seconds: float, cancel) -> None:
    """Terminals cannot show installer output. Keep only its last line for the error."""
    deadline = time.monotonic() + seconds
    with TemporaryFile() as log, subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log,
                                                  stderr=subprocess.STDOUT) as process:
        try:
            while process.poll() is None:
                if cancel is not None and cancel.is_set():
                    raise KeyboardInterrupt
                if time.monotonic() > deadline:
                    raise RavenError("Installing the audio packages timed out. Check the connection and try /voice.")
                with suppress(subprocess.TimeoutExpired):
                    process.wait(0.2)
        finally:
            if process.poll() is None:
                process.kill()
        if process.returncode:
            log.seek(0)
            detail = (log.read().decode("utf-8", "replace").strip().splitlines() or [""])[-1]
            raise RavenError(f"Could not install the audio packages. {detail} Try /voice again.")


def _install_packages(interpreter: str, cancel, progress) -> None:
    target = local_path(ENVIRONMENT)
    if target != local_path(Path(".")) / ENVIRONMENT:
        raise RavenError(f"{ENVIRONMENT} is a link to another folder. Remove the link and try again.")
    if target.exists():
        shutil.rmtree(target)
    progress("Installing audio packages. This can take a few minutes…")
    _run([interpreter, "-I", "-m", "venv", str(target)], 120, cancel)
    _run([str(python()), "-I", "-m", "pip", "--isolated", "install", "--quiet", "--no-input",
          "--disable-pip-version-check", "--only-binary=:all:", "--require-hashes", "--no-deps",
          "--index-url", "https://pypi.org/simple", "-r", str(REQUIREMENTS)], 1800, cancel)
    write_local_state(STAMP, _fingerprint())
