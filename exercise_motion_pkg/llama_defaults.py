import os
from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parents[1]
_MODEL_DIR = _REPO_ROOT / "models" / "Qwen3.5-9B-Q6_K"
_QWEN4_DIR = _REPO_ROOT / "models" / "Qwen4-35B-A3B-UD-IQ4_XS"
_QWEN4_MODEL_PATH = _QWEN4_DIR / "Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf"
_QWEN4_MMPROJ_PATH = _QWEN4_DIR / "mmproj-BF16.gguf"
_USE_QWEN4_DEFAULT = os.name != "nt" and _QWEN4_MODEL_PATH.is_file()
LLAMA_CPP_DIR_ENV_VAR = "EXERCISE_MOTION_LLAMA_CPP_DIR"
_PROJECT_LLAMA_CPP_DIR = Path(__file__).resolve().parents[1] / "tools" / "llama.cpp"


def _resolve_linux_llama_cpp_dir() -> tuple[Path, bool]:
    """Linux runtime directory and whether it is the project's CUDA 12.8 build.

    ``EXERCISE_MOTION_LLAMA_CPP_DIR`` wins, then the project-local ``tools/llama.cpp/b13435``
    (CUDA 12.8 so the Tesla P40 keeps working; the binary finds its libraries via RUNPATH
    $ORIGIN), then the older project-local ``tools/llama.cpp`` (b1b770d) fallback. Nothing is
    read from outside the project unless the environment variable says so.
    """
    candidates = []
    explicit = os.environ.get(LLAMA_CPP_DIR_ENV_VAR, "").strip()
    if explicit:
        candidates.append(Path(explicit).expanduser())
    candidates.append(_PROJECT_LLAMA_CPP_DIR / "b13435")
    for candidate in candidates:
        if (candidate / "llama-server").is_file():
            return candidate, True
    return _PROJECT_LLAMA_CPP_DIR, False


if os.name == "nt":
    DEFAULT_LLAMA_CPP_BIN_DIR = r"C:\llama.cpp\current"
    LLAMA_CPP_USES_SHARED_BUILD = False
else:
    _linux_dir, LLAMA_CPP_USES_SHARED_BUILD = _resolve_linux_llama_cpp_dir()
    DEFAULT_LLAMA_CPP_BIN_DIR = str(_linux_dir)
DEFAULT_LLAMA_CPP_SERVER_COMMAND = os.environ.get(
    "EXERCISE_MOTION_LLAMA_CPP_SERVER_COMMAND",
    str(Path(DEFAULT_LLAMA_CPP_BIN_DIR) / ("llama-server.exe" if os.name == "nt" else "llama-server")),
)
DEFAULT_LLAMA_CPP_MODEL = (
    os.environ.get("EXERCISE_MOTION_LLAMA_CPP_MODEL", "").strip()
    or str(_QWEN4_MODEL_PATH if _USE_QWEN4_DEFAULT else (_MODEL_DIR / "Qwen3.5-9B-Q6_K.gguf"))
)
DEFAULT_LLAMA_CPP_MMPROJ = (
    os.environ.get("EXERCISE_MOTION_LLAMA_CPP_MMPROJ", "").strip()
    or str(_QWEN4_MMPROJ_PATH if (_USE_QWEN4_DEFAULT and _QWEN4_MMPROJ_PATH.is_file()) else (_MODEL_DIR / "mmproj-BF16.gguf"))
)
DEFAULT_LLAMA_CPP_MTP_MODEL = None
DEFAULT_LLAMA_CPP_SPEC_DRAFT_N_MAX = 3
# N-gram speculative decoding is off: measured 2026-11-14 on b12380 + UD-Q4_K_XL,
# identical vision payload, only this flag differing -> 56.64 t/s decode without it vs
# 47.78 t/s with it (draft acceptance 19.9%, too low to pay for verification). Left
# env-overridable so the pure-JSON contract prompts can be re-measured on their own.
# Windows b12380: n-gram speculation was off. On the Linux shared build (b13435) the short
# ngram-mod profile below measured +12% aggregate throughput on the real vision workload
# (placement b: 35.9 s -> 30.4 s for 16 requests; tools/llama.cpp/README-LINUX.md), so it is the
# default there only. Env-overridable; an empty value disables it.
_SPEC_TYPE_ENV = os.environ.get("EXERCISE_MOTION_LLAMA_CPP_SPEC_TYPE")
DEFAULT_LLAMA_CPP_SPEC_TYPE = (
    (_SPEC_TYPE_ENV or None) if _SPEC_TYPE_ENV is not None
    else ("ngram-mod" if LLAMA_CPP_USES_SHARED_BUILD else None)
)
DEFAULT_LLAMA_CPP_NGRAM_MOD_ARGS = (
    "--spec-ngram-mod-n-match", "12", "--spec-ngram-mod-n-min", "8", "--spec-ngram-mod-n-max", "32",
)
# On Linux prefer the first GPU, which is the faster RTX card on this host.
# Windows retains the second-GPU setting used for overlapping vision and decode.
DEFAULT_LLAMA_CPP_MMPROJ_DEVICE = os.environ.get(
    "EXERCISE_MOTION_LLAMA_CPP_MMPROJ_DEVICE", "CUDA1" if os.name == "nt" else "CUDA0"
)
MMPROJ_DEVICE_ENV_VAR = "EXERCISE_MOTION_LLAMA_CPP_MMPROJ_DEVICE"
# Linux two-GPU host (RTX 4070 SUPER 12 GB = CUDA0, Tesla P40 24 GB = CUDA1): measured
# 2026-12-18 on real contact sheets, 4 concurrent requests, with another 5.4 GB server
# resident on the RTX: LLM on the P40 + projector on the RTX gave 48 t/s / 8.7 s mean
# latency, while LLM on the RTX could not fit (partial CPU offload) and ran at 10.7 t/s /
# 38 s. It also leaves the RTX free for concurrent GVHMR (see tools/llama.cpp/README-LINUX.md).
DEFAULT_LLAMA_CPP_MODEL_DEVICE = os.environ.get(
    "EXERCISE_MOTION_LLAMA_CPP_MODEL_DEVICE",
    None if os.name == "nt" else ("CUDA0,CUDA1" if _USE_QWEN4_DEFAULT else "CUDA1"),
)
MODEL_DEVICE_ENV_VAR = "EXERCISE_MOTION_LLAMA_CPP_MODEL_DEVICE"
DEFAULT_LLAMA_CPP_SPLIT_MODE = (
    os.environ.get("EXERCISE_MOTION_LLAMA_CPP_SPLIT_MODE", "").strip()
    or ("layer" if _USE_QWEN4_DEFAULT else None)
)
SPLIT_MODE_ENV_VAR = "EXERCISE_MOTION_LLAMA_CPP_SPLIT_MODE"
DEFAULT_LLAMA_CPP_TENSOR_SPLIT = (
    os.environ.get("EXERCISE_MOTION_LLAMA_CPP_TENSOR_SPLIT", "").strip()
    or ("11,23" if _USE_QWEN4_DEFAULT else None)
)
TENSOR_SPLIT_ENV_VAR = "EXERCISE_MOTION_LLAMA_CPP_TENSOR_SPLIT"
DEFAULT_LLAMA_CPP_N_CPU_MOE = os.environ.get("EXERCISE_MOTION_LLAMA_CPP_N_CPU_MOE", "").strip() or None
N_CPU_MOE_ENV_VAR = "EXERCISE_MOTION_LLAMA_CPP_N_CPU_MOE"
DEFAULT_LLAMA_CPP_OVERRIDE_TENSOR = (
    os.environ.get("EXERCISE_MOTION_LLAMA_CPP_OVERRIDE_TENSOR", "").strip() or None
)
OVERRIDE_TENSOR_ENV_VAR = "EXERCISE_MOTION_LLAMA_CPP_OVERRIDE_TENSOR"
DEFAULT_TEXT_LLAMA_CPP_MODEL = DEFAULT_LLAMA_CPP_MODEL
DEFAULT_TEXT_LLAMA_CPP_MMPROJ = None
DEFAULT_EXERCISE_CONTRACT_LLAMA_CPP_MODEL = DEFAULT_LLAMA_CPP_MODEL
DEFAULT_EXERCISE_CONTRACT_LLAMA_CPP_MMPROJ = DEFAULT_TEXT_LLAMA_CPP_MMPROJ
# Motion discovery and validation are structured classification tasks. Greedy
# decoding removes run-to-run candidate drift and avoids stochastic expansions
# that can multiply the number of reviewed chunks.
DEFAULT_LLAMA_CPP_TEMPERATURE = 0.0
DEFAULT_LLAMA_CPP_TOP_P = 1.0
DEFAULT_LLAMA_CPP_TOP_K = 0
DEFAULT_LLAMA_CPP_REASONING_BUDGET = 64
DEFAULT_LLAMA_CPP_REASONING_BUDGET_MESSAGE = "Now stop thinking and return the JSON object."
# Source reviews exceed 10K tokens; keep 16K per slot. Measured 2026-11-14 on b12380 +
# UD-Q4_K_XL with mmproj on the second GPU: aggregate decode scaled 48.5 -> 79.9 -> 102.4
# t/s at 1/2/4 concurrent requests. Beyond 4 does not fit: 4 slots at 64K peaked at
# 11569 of 12282 MiB. This also matches the 4 vision review workers.
DEFAULT_LLAMA_CPP_PARALLEL = 4
DEFAULT_LLAMA_CPP_CTX_SIZE = 16384 * DEFAULT_LLAMA_CPP_PARALLEL
DEFAULT_LLAMA_CPP_BATCH_SIZE = 1024
DEFAULT_LLAMA_CPP_UBATCH_SIZE = 512
DEFAULT_LLAMA_CPP_FLASH_ATTN = "on"
DEFAULT_LLAMA_CPP_CACHE_TYPE_K = "q8_0"
DEFAULT_LLAMA_CPP_CACHE_TYPE_V = "q8_0"
DEFAULT_LLAMA_CPP_FIT = "on"
DEFAULT_LLAMA_CPP_FIT_CTX = DEFAULT_LLAMA_CPP_CTX_SIZE
DEFAULT_LLAMA_CPP_FIT_TARGET = 1024 if _USE_QWEN4_DEFAULT else 2048
DEFAULT_LLAMA_CPP_MMAP = True
DEFAULT_LLAMA_CPP_MLOCK = False
DEFAULT_LLAMA_CPP_IMAGE_MIN_TOKENS = 1024
DEFAULT_LLAMA_CPP_IMAGE_MAX_TOKENS = 2048
# Must be >= IMAGE_MIN_TOKENS or each image is split across extra encoder passes;
# llama.cpp b12380 defaults this to 1024.
DEFAULT_LLAMA_CPP_MTMD_BATCH_MAX_TOKENS = 1024


def resolve_llama_cpp_mmproj_device() -> str | None:
    """Vision-encoder device for llama-server, or None to omit the flag.

    An explicit ``EXERCISE_MOTION_LLAMA_CPP_MMPROJ_DEVICE`` override is always
    honored (empty value disables the explicit device selection). When unset,
    an explicit default is used only when two GPUs are visible; otherwise the
    server selects its default device. This avoids passing a nonexistent CUDA1
    to the Windows configuration on single-GPU machines.
    """
    explicit = os.environ.get(MMPROJ_DEVICE_ENV_VAR)
    if explicit is not None:
        return explicit.strip() or None
    from exercise_motion_pkg.gpu_lock import visible_gpu_count

    count = visible_gpu_count()
    if count is None or count < 2:
        return None
    return DEFAULT_LLAMA_CPP_MMPROJ_DEVICE


def resolve_llama_cpp_model_device() -> str | None:
    """Language-model device for llama-server (``--device``), or None to omit it.

    An explicit ``EXERCISE_MOTION_LLAMA_CPP_MODEL_DEVICE`` is always honored
    (empty disables). The Linux default applies only when two GPUs are visible.
    """
    explicit = os.environ.get(MODEL_DEVICE_ENV_VAR)
    if explicit is not None:
        return explicit.strip() or None
    if DEFAULT_LLAMA_CPP_MODEL_DEVICE is None:
        return None
    from exercise_motion_pkg.gpu_lock import visible_gpu_count

    count = visible_gpu_count()
    if count is None or count < 2:
        return None
    return DEFAULT_LLAMA_CPP_MODEL_DEVICE
