"""Pinned runtime and default model assets."""
import platform


LLAMA_TAG = "b13041"
LLAMA_BASE_URL = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_TAG}"
LLAMA_ASSETS: dict[tuple[str, str], tuple[str, str, int]] = {
    ("darwin", "arm64"): (
        f"llama-{LLAMA_TAG}-bin-macos-arm64.tar.gz",
        "83ffec2854024e57601771881029bc06d730ae6f2b3de6b990ada24823472c64",
        17_195_556,
    ),
    ("darwin", "x86_64"): (
        f"llama-{LLAMA_TAG}-bin-macos-x64.tar.gz",
        "f9af8801395ae03c74682f5046142d4e82c08f5586c0478ac40d7a8e2276bbc4",
        12_803_107,
    ),
    ("linux", "x86_64"): (
        f"llama-{LLAMA_TAG}-bin-ubuntu-x64.tar.gz",
        "dd5996d2b31493e9de650e9751aaaed3d4fc019b7c92073f9c3024b7cf61ed9a",
        23_819_012,
    ),
    ("linux", "arm64"): (
        f"llama-{LLAMA_TAG}-bin-ubuntu-arm64.tar.gz",
        "3ffe6acc7078816c6297aeb56a7469f3df6389a552d1572e634bfd4a28915a17",
        19_359_041,
    ),
    ("windows", "x86_64"): (
        f"llama-{LLAMA_TAG}-bin-win-cpu-x64.zip",
        "014e9f29c16027b371c8bb6e73feb77b55a34db41a809ed0feba23d9c8699282",
        25_631_494,
    ),
    ("windows", "arm64"): (
        f"llama-{LLAMA_TAG}-bin-win-cpu-arm64.zip",
        "11fc88dcd75c5e7d720b2bdf80dc698df711796bdd544177a9d8f1a6058982de",
        13_560_673,
    ),
}

MODEL_REPO = "ggml-org/Qwen3.5-4B-GGUF"
MODEL_REVISION = "8d43d974efc48399cb58957ad49c8b26bf5a109c"
MODEL_FILE = "Qwen3.5-4B-Q4_K_M.gguf"
MODEL_URL = f"https://huggingface.co/{MODEL_REPO}/resolve/{MODEL_REVISION}/{MODEL_FILE}"
MODEL_SHA256 = "217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14"
MODEL_SIZE = 3_032_091_584


def _normalize_platform(system: str | None = None, machine: str | None = None) -> tuple[str, str]:
    sys_name = (system or platform.system()).strip().lower()
    arch_raw = (machine or platform.machine()).strip().lower()
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x86_64", "amd64": "x86_64", "x64": "x86_64"}.get(arch_raw, arch_raw)
    return sys_name, arch


def platform_asset(system: str | None = None, machine: str | None = None) -> tuple[str, str, int, str]:
    key = _normalize_platform(system, machine)
    if key not in LLAMA_ASSETS:
        supported = ", ".join(f"{os_name}/{cpu}" for os_name, cpu in sorted(LLAMA_ASSETS))
        raise RuntimeError(f"Unsupported platform {key[0]}/{key[1]} (supported: {supported})")
    asset_name, sha256, size = LLAMA_ASSETS[key]
    return asset_name, sha256, size, ("llama-server.exe" if key[0] == "windows" else "llama-server")
