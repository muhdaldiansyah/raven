"""Pinned runtime and default model assets."""
import platform
import sys
from pathlib import Path


LLAMA_TAG = "b13041"  # the base runtime, bin/llama/, on every platform and for every model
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

# Optional DFlash speculative draft for the Default model (Apple Silicon only; see raven/engine/speculative.py).
DRAFT_REPO = "Anbeeld/Qwen3.5-4B-DFlash-GGUF"  # GGUF of z-lab/Qwen3.5-4B-DFlash; Apache-2.0
DRAFT_REVISION = "a79bafa7f383f8627f925250f547fe1ebbc43ff6"
DRAFT_FILE = "qwen35-4b-dflash-Q4_K_M.gguf"
DRAFT_URL = f"https://huggingface.co/{DRAFT_REPO}/resolve/{DRAFT_REVISION}/{DRAFT_FILE}"
DRAFT_SHA256 = "83586a63eab58b4ef9dd1d72de667738fcedb289e97d98d01d8df66f23df610f"
DRAFT_SIZE = 381_456_064
# Outside models/ proper: the selector lists only top-level GGUFs, so the draft is never a chat model.
DRAFT_PATH = Path("models/drafts") / DRAFT_FILE


def _normalize_platform(system: str | None = None, machine: str | None = None) -> tuple[str, str]:
    # Windows platform.uname() can consult WMI. Use the Python build architecture.
    if sys.platform == "win32":
        import sysconfig
        system = system or "windows"
        machine = machine or sysconfig.get_platform().removeprefix("win-")
    sys_name = (system or platform.system()).strip().lower()
    arch_raw = (machine or platform.machine()).strip().lower()
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x86_64", "amd64": "x86_64", "x64": "x86_64"}.get(arch_raw, arch_raw)
    return sys_name, arch


# The optimized runtime, bin/llama-b13368/, used only by the verified Default model on darwin-arm64
# (InferLab EXP-002 qualified b13171 + Flash Attention, optional DFlash; b13368 is stable llama.cpp
# v1.2.0 / ggml v1.3.0 with byte-identical Default replies). Ora and custom models stay on the
# base runtime: Ora's replies changed under b13171. Optional: its absence never blocks inference.
OPTIMIZED_TAG = "b13368"
OPTIMIZED_ASSETS: dict[tuple[str, str], tuple[str, str, int]] = {
    ("darwin", "arm64"): (
        f"llama-{OPTIMIZED_TAG}-bin-macos-arm64.tar.gz",
        "615d610946ca893197d29d6fe4fced29db4a65aafc06c6883617902cdf8b066c",
        17_629_551,
    ),
}


# Kapitsa (nace-ai/kapitsa, Apache-2.0) runs the Default model on Apple Silicon with macOS 14 or later
# (raven/engine/kapitsa.py). `kapitsa pull 4b` fetches its pinned model: nace-ai/Qwen3.5-4B-MLX at 9f7d327,
# the MTP head from Qwen/Qwen3.5-4B at 851bf6e, and the optional z-lab/Qwen3.5-4B-DFlash at 9a1996c.
KAPITSA_VERSION = "0.2.45"
KAPITSA_ASSET = (f"kapitsa-{KAPITSA_VERSION}-darwin-arm64.tar.gz",
                 "ed5dc8906ec430cf79f9710ba1df143581aaa930082365c015ecd543bcfaa836", 6_676_487)
KAPITSA_URL = f"https://github.com/nace-ai/kapitsa/releases/download/v{KAPITSA_VERSION}/{KAPITSA_ASSET[0]}"
KAPITSA_DIR = Path(f"bin/kapitsa-{KAPITSA_VERSION}")
KAPITSA_STORE = Path("models/kapitsa")    # KAPITSA_HOME for `pull`: the weights
KAPITSA_STATE = Path(".raven/kapitsa")    # KAPITSA_HOME for `serve`: calibration, plans and its lock
KAPITSA_MODEL = "4b"
KAPITSA_MODEL_DIR = KAPITSA_STORE / "models" / "qwen3.5-4b-4bit"
KAPITSA_DRAFT_DIR = KAPITSA_MODEL_DIR / "dflash2"
KAPITSA_DRAFT_FILES = {
    "config.json": ("6fa9ca0d10d2c3f5c93043bdd492e35283e284e4eb6a9e0479ba663609117203", 1_220),
    "model.safetensors": ("1eb221d36abb13a5f1b972f8d031a9723fad8cbb7d275abe548b60e77577eb42", 1_268_859_081),
}
KAPITSA_DOWNLOAD_SIZE = 4_571_194_744     # the files below plus the 1.27 GB drafter
KAPITSA_FILES: dict[str, tuple[str, int]] = {  # checked before every launch
    "chat_template.jinja": ("a4aee8afcf2e0711942cf848899be66016f8d14a889ff9ede07bca099c28f715", 7_756),
    "config.json": ("7220bc4e513705556f128303892a5e2974b54670e5468080936657fb2c4cb52b", 2_864),
    "model.safetensors": ("7918aaa709154deabab9d92cac5012bb96c01ef5d94370dcb4bf58b29655532a", 3_034_301_160),
    "model.safetensors.index.json": ("b6eaa003f69401041bb970160e603b8ec548a31823b155c77d963784625f0e1f", 97_048),
    "mtp.safetensors": ("4f491dd27975520ec9c9bfa970ca215cc7f12a0328761d3656ab7b9f388e472a", 241_200_816),
    "preprocessor_config.json": ("27225450ac9c6529872ee1924fcb0962ff5634834f817040f444118116f4e516", 390),
    "processor_config.json": ("45fc17c8dd2474af6b493b52483c26c0584b0082d368c480f9fa611e73070040", 991),
    "README.md": ("44be8b06019c292873580eb8b99b2bdda52b43a9e5a1516130228d88632f2b3a", 1_762),
    "tokenizer_config.json": ("fa71760892f5c601d345e626ebd602055825a50beed7ee160709c95fffa475f0", 9_187),
    "tokenizer.json": ("06b9509352d2af50381ab2247e083b80d32d5c0aba91c272ca9ff729b6a0e523", 19_989_325),
    "video_preprocessor_config.json": ("7768af27c1fafa9cc9011c1dc20067e03f8915e03b63504550e11d5066986d13", 385),
    "vocab.json": ("ce99b4cb2983d118806ce0a8b777a35b093e2000a503ebde25853284c9dfa003", 6_722_759),
}


def release_url(tag: str, asset_name: str) -> str:
    return f"https://github.com/ggml-org/llama.cpp/releases/download/{tag}/{asset_name}"


def optimized_asset(system: str | None = None, machine: str | None = None) -> tuple[str, str, int] | None:
    return OPTIMIZED_ASSETS.get(_normalize_platform(system, machine))


def platform_asset(system: str | None = None, machine: str | None = None) -> tuple[str, str, int, str]:
    key = _normalize_platform(system, machine)
    if key not in LLAMA_ASSETS:
        supported = ", ".join(f"{os_name}/{cpu}" for os_name, cpu in sorted(LLAMA_ASSETS))
        raise RuntimeError(f"Unsupported platform {key[0]}/{key[1]} (supported: {supported})")
    asset_name, sha256, size = LLAMA_ASSETS[key]
    return asset_name, sha256, size, ("llama-server.exe" if key[0] == "windows" else "llama-server")
