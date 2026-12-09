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


# Kapitsa: official GitHub release, Apple Silicon macOS only (no Windows or Linux builds).
# The release digest is GitHub's; the binary digest was taken from that verified archive.
KAPITSA_VERSION = "0.2.44"
KAPITSA_ASSET = f"kapitsa-{KAPITSA_VERSION}-darwin-arm64.tar.gz"
KAPITSA_URL = f"https://github.com/nace-ai/kapitsa/releases/download/v{KAPITSA_VERSION}/{KAPITSA_ASSET}"
KAPITSA_ASSET_SHA256 = "c476a7b8a1d48955f662d1330fefb9ba199492d2b92d51caf79daee3e25016f1"
KAPITSA_ASSET_SIZE = 6_627_511
KAPITSA_BINARY_SHA256 = "e8583897f3e48c7b9c55a76e2c79ebf15cc08543e17a5ff505915c9052a6a6fa"
KAPITSA_BINARY_SIZE = 11_450_288
KAPITSA_MIN_MACOS = (14, 0)  # LC_BUILD_VERSION minos of the release binary

# Qwen3.5-4B for Kapitsa: MLX affine 4-bit (group 64, KQuant) weights, a different
# quantization from the Q4_K_M GGUF. Pinned to a commit; every file's size and SHA-256
# were checked against the Hub's LFS digests and git blob ids at that revision.
KAPITSA_MODEL_REPO = "nace-ai/Qwen3.5-4B-MLX"
KAPITSA_MODEL_REVISION = "9f7d3278cdab59ea0d8c23c25f89987b36e8cd89"
KAPITSA_MODEL_DIR = "qwen3.5-4b-4bit"  # Kapitsa's own folder name, so existing downloads are reused
KAPITSA_MODEL_FILES: tuple[tuple[str, int, str], ...] = (
    ("README.md", 1_762, "44be8b06019c292873580eb8b99b2bdda52b43a9e5a1516130228d88632f2b3a"),
    ("chat_template.jinja", 7_756, "a4aee8afcf2e0711942cf848899be66016f8d14a889ff9ede07bca099c28f715"),
    ("config.json", 2_864, "7220bc4e513705556f128303892a5e2974b54670e5468080936657fb2c4cb52b"),
    ("model.safetensors", 3_034_301_160, "7918aaa709154deabab9d92cac5012bb96c01ef5d94370dcb4bf58b29655532a"),
    ("model.safetensors.index.json", 97_048, "b6eaa003f69401041bb970160e603b8ec548a31823b155c77d963784625f0e1f"),
    ("preprocessor_config.json", 390, "27225450ac9c6529872ee1924fcb0962ff5634834f817040f444118116f4e516"),
    ("processor_config.json", 991, "45fc17c8dd2474af6b493b52483c26c0584b0082d368c480f9fa611e73070040"),
    ("tokenizer.json", 19_989_325, "06b9509352d2af50381ab2247e083b80d32d5c0aba91c272ca9ff729b6a0e523"),
    ("tokenizer_config.json", 9_187, "fa71760892f5c601d345e626ebd602055825a50beed7ee160709c95fffa475f0"),
    ("video_preprocessor_config.json", 385, "7768af27c1fafa9cc9011c1dc20067e03f8915e03b63504550e11d5066986d13"),
    ("vocab.json", 6_722_759, "ce99b4cb2983d118806ce0a8b777a35b093e2000a503ebde25853284c9dfa003"),
)


def kapitsa_model_url(path: str) -> str:
    return f"https://huggingface.co/{KAPITSA_MODEL_REPO}/resolve/{KAPITSA_MODEL_REVISION}/{path}"
