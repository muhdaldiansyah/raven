"""Safe runtime archive extraction and rollback."""
from contextlib import suppress
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import tarfile
import tempfile
import zipfile

from .download import _CHUNK_BYTES


def _safe_extract_tar(archive: Path, dest: Path) -> None:
    try:
        with tarfile.open(archive, "r:*") as tf:
            tf.extractall(dest.resolve(), filter="data")
    except (tarfile.TarError, OSError) as error:
        raise RuntimeError(f"Refusing unsafe or invalid tar archive ({archive.name}): {error}") from error


def _safe_extract_zip(archive: Path, dest: Path) -> None:
    root = dest.resolve()
    try:
        with zipfile.ZipFile(archive, "r") as zf:
            for info in zf.infolist():
                if stat.S_ISLNK((info.external_attr >> 16) & 0o170000):
                    raise RuntimeError(f"Refusing symlink inside zip archive: {info.filename}")
                rel = PurePosixPath(info.filename.replace("\\", "/"))
                if rel.is_absolute() or ".." in rel.parts or (rel.parts and ":" in rel.parts[0]):
                    raise RuntimeError(f"Refusing unsafe zip entry: {info.filename}")
                target = (root / Path(*rel.parts)).resolve()
                if not target.is_relative_to(root):
                    raise RuntimeError(f"Refusing escaping zip entry: {info.filename}")
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst, _CHUNK_BYTES)
    except (zipfile.BadZipFile, OSError) as error:
        raise RuntimeError(f"Refusing unsafe or invalid zip archive ({archive.name}): {error}") from error


def _extract_llama(archive: Path, target_dir: Path, exe_name: str, stamp: dict) -> Path:
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target_dir.parent, prefix=".llama-extract-") as tmp:
        stage = Path(tmp) / "content"
        stage.mkdir()
        (_safe_extract_zip if archive.name.endswith(".zip") else _safe_extract_tar)(archive, stage)

        matches = [path for path in stage.rglob(exe_name) if path.is_file()]
        if not matches:
            raise RuntimeError(f"Archive {archive.name} did not contain {exe_name}")
        source_dir = matches[0].parent
        if os.name != "nt":
            matches[0].chmod(matches[0].stat().st_mode | 0o755)
        (source_dir / ".installed.json").write_text(json.dumps(stamp, indent=2) + "\n", encoding="utf-8")

        backup = target_dir.parent / f".{target_dir.name}.old-{os.getpid()}"
        if backup.exists():
            shutil.rmtree(backup)
        moved_old = False
        try:
            if target_dir.exists():
                target_dir.rename(backup)
                moved_old = True
            shutil.move(str(source_dir), str(target_dir))
        except BaseException:
            if moved_old and backup.exists() and not target_dir.exists():
                with suppress(OSError):
                    backup.rename(target_dir)
            raise
        if moved_old and backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
    return target_dir / exe_name


def _llama_installed(llama_dir: Path, exe_name: str, expected_stamp: dict) -> bool:
    stamp_path = llama_dir / ".installed.json"
    if not (llama_dir / exe_name).is_file() or not stamp_path.is_file():
        return False
    try:
        return json.loads(stamp_path.read_text(encoding="utf-8")) == expected_stamp
    except (OSError, ValueError):
        return False
