from pathlib import Path
import subprocess
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
GENERATED_DIR = PROJECT_ROOT / "app" / "generated"
PROTO_FILE = PROJECT_ROOT / "stt.proto"


def ensure_generated_proto() -> None:
    pb2_file = GENERATED_DIR / "stt_pb2.py"
    grpc_file = GENERATED_DIR / "stt_pb2_grpc.py"
    if pb2_file.exists() and grpc_file.exists():
        if str(GENERATED_DIR) not in sys.path:
            sys.path.insert(0, str(GENERATED_DIR))
        return

    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "grpc_tools.protoc",
            f"--proto_path={PROJECT_ROOT}",
            f"--python_out={GENERATED_DIR}",
            f"--grpc_python_out={GENERATED_DIR}",
            str(PROTO_FILE),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "Failed to generate gRPC Python files from stt.proto. "
            f"stderr={result.stderr.strip()}"
        )
    if str(GENERATED_DIR) not in sys.path:
        sys.path.insert(0, str(GENERATED_DIR))
