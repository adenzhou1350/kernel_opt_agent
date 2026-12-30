#!/usr/bin/env python3
"""Tests for the exact runtime import-closure preflight."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import venv
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from runtime_import_preflight import evaluate  # noqa: E402


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_package(
    tmp_path: Path, *, eager_backend: bool = False, stdout_noise: bool = False
) -> tuple[Path, Path]:
    package = tmp_path / "sample_model"
    package.mkdir()
    (package / "quant_config.py").write_text(
        "class QuantConfig:\n    pass\n", encoding="utf-8"
    )
    (package / "backend.py").write_text("LOADED = True\n", encoding="utf-8")
    eager = "from . import backend\n" if eager_backend else ""
    entrypoint = package / "__init__.py"
    entrypoint.write_text(
        ("print('framework import notice')\n" if stdout_noise else "")
        + eager
        + "from .quant_config import QuantConfig\n",
        encoding="utf-8",
    )
    return package, entrypoint


def write_request(
    tmp_path: Path,
    module_file: Path,
    *,
    expected_hash: str | None = None,
    forbidden: list[str] | None = None,
    module: str = "sample_model",
    attribute: str | None = "QuantConfig",
) -> Path:
    request = {
        "schema_version": "runtime-import-preflight-request-v1",
        "candidate_id": "candidate-a",
        "interpreter": {"path": sys.executable, "sha256": digest(Path(sys.executable))},
        "working_directory": str(tmp_path),
        "python_paths": [str(tmp_path)],
        "environment_overrides": {
            "CUDA_VISIBLE_DEVICES": "",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
        },
        "timeout_seconds": 10,
        "imports": [
            {
                "import_id": "quant-config-only",
                "module": module,
                "attribute": attribute,
                "expected_module_file": {
                    "path": str(module_file),
                    "sha256": expected_hash or digest(module_file),
                },
                "expected_attribute_module": (
                    "sample_model.quant_config" if attribute is not None else None
                ),
                "forbidden_loaded_module_prefixes": forbidden or [],
            }
        ],
    }
    path = tmp_path / "request.json"
    path.write_text(json.dumps(request), encoding="utf-8")
    return path


def run_evaluate(request_path: Path) -> dict:
    return evaluate(
        json.loads(request_path.read_text(encoding="utf-8")),
        request_path,
        {},
    )


def test_exact_lazy_import_closure_passes(tmp_path: Path) -> None:
    _, entrypoint = make_package(tmp_path, stdout_noise=True)
    result = run_evaluate(
        write_request(
            tmp_path,
            entrypoint,
            forbidden=["sample_model.backend"],
        )
    )
    assert result["decision"] == "READY_FOR_NEXT_PREFLIGHT"
    assert result["blockers"] == []
    observation = result["imports"][0]
    assert observation["status"] == "PASS"
    assert observation["module_file"] == entrypoint.resolve().as_posix()
    assert observation["attribute_module"] == "sample_model.quant_config"
    assert observation["forbidden_loaded_modules"] == []


@pytest.mark.parametrize("visibility_override", [None, "GPU-requested-device"])
def test_cpu_import_hides_inherited_and_requested_cuda_devices(
    tmp_path: Path, visibility_override: str | None
) -> None:
    _, entrypoint = make_package(tmp_path)
    entrypoint.write_text(
        "import os\n"
        "if os.environ.get('CUDA_VISIBLE_DEVICES') != '':\n"
        "    raise RuntimeError('CPU import still sees configured CUDA devices')\n"
        + entrypoint.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    request_path = write_request(tmp_path, entrypoint)
    request = json.loads(request_path.read_text(encoding="utf-8"))
    if visibility_override is None:
        request["environment_overrides"].pop("CUDA_VISIBLE_DEVICES")
    else:
        request["environment_overrides"]["CUDA_VISIBLE_DEVICES"] = visibility_override
    request_path.write_text(json.dumps(request), encoding="utf-8")
    inherited = {"CUDA_VISIBLE_DEVICES": "GPU-inherited-device"}

    result = evaluate(request, request_path, inherited)

    assert result["decision"] == "READY_FOR_NEXT_PREFLIGHT"
    assert result["imports"][0]["status"] == "PASS"
    assert inherited == {"CUDA_VISIBLE_DEVICES": "GPU-inherited-device"}
    assert request == json.loads(request_path.read_text(encoding="utf-8"))


def test_eager_optional_backend_import_fails_closed(tmp_path: Path) -> None:
    _, entrypoint = make_package(tmp_path, eager_backend=True)
    result = run_evaluate(
        write_request(
            tmp_path,
            entrypoint,
            forbidden=["sample_model.backend"],
        )
    )
    assert result["decision"] == "BLOCKED_RUNTIME_IMPORT"
    assert result["blockers"] == ["quant-config-only:FORBIDDEN_TRANSITIVE_IMPORT"]
    assert result["imports"][0]["forbidden_loaded_modules"] == ["sample_model.backend"]


@pytest.mark.parametrize(
    ("expected_path", "expected_hash", "expected_blocker"),
    [
        ("other.py", None, "MODULE_FILE_MISMATCH"),
        (None, "0" * 64, "MODULE_SHA256_MISMATCH"),
    ],
)
def test_module_path_and_bytes_are_both_bound(
    tmp_path: Path,
    expected_path: str | None,
    expected_hash: str | None,
    expected_blocker: str,
) -> None:
    _, entrypoint = make_package(tmp_path)
    target = entrypoint
    if expected_path is not None:
        target = tmp_path / expected_path
        target.write_text(entrypoint.read_text(encoding="utf-8"), encoding="utf-8")
    request = write_request(
        tmp_path,
        target,
        expected_hash=expected_hash or digest(target),
    )
    result = run_evaluate(request)
    assert result["decision"] == "BLOCKED_RUNTIME_IMPORT"
    assert expected_blocker in result["imports"][0]["blockers"]


def test_missing_generated_module_and_public_cli_fail_closed(tmp_path: Path) -> None:
    _, entrypoint = make_package(tmp_path)
    request = write_request(
        tmp_path,
        entrypoint,
        module="sample_model.generated_interface",
        attribute=None,
    )
    result = run_evaluate(request)
    assert result["decision"] == "BLOCKED_RUNTIME_IMPORT"
    assert result["imports"][0]["blockers"] == ["IMPORT_FAILED"]
    assert result["imports"][0]["error_type"] == "ModuleNotFoundError"

    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "kernel_opt.py"),
            "runtime-import-preflight",
            "--request",
            str(request),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 2
    assert json.loads(completed.stdout)["decision"] == "BLOCKED_RUNTIME_IMPORT"


def test_interpreter_drift_and_unknown_fields_fail_closed(tmp_path: Path) -> None:
    _, entrypoint = make_package(tmp_path)
    request_path = write_request(tmp_path, entrypoint)
    request = json.loads(request_path.read_text(encoding="utf-8"))
    request["interpreter"]["sha256"] = "0" * 64
    request_path.write_text(json.dumps(request), encoding="utf-8")
    result = run_evaluate(request_path)
    assert result["decision"] == "BLOCKED_RUNTIME_IMPORT"
    assert result["blockers"] == ["INTERPRETER_SHA256_MISMATCH"]
    assert result["imports"] == []

    request["hidden"] = True
    request_path.write_text(json.dumps(request), encoding="utf-8")
    with pytest.raises(ValueError, match="additional property"):
        run_evaluate(request_path)


@pytest.mark.skipif(os.name == "nt", reason="POSIX venv executable symlinks")
@pytest.mark.parametrize("hash_drift", [False, True])
def test_symlinked_venv_keeps_its_import_environment(
    tmp_path: Path, hash_drift: bool
) -> None:
    env_root = tmp_path / "venv"
    venv.EnvBuilder(with_pip=False, symlinks=True).create(env_root)
    interpreter = env_root / "bin/python"
    assert interpreter.is_symlink()
    site = Path(
        subprocess.check_output(
            [
                str(interpreter),
                "-c",
                "import sysconfig; print(sysconfig.get_path('purelib'))",
            ],
            text=True,
        ).strip()
    )
    _, entrypoint = make_package(site)
    request_path = write_request(tmp_path, entrypoint)
    request = json.loads(request_path.read_text(encoding="utf-8"))
    request["interpreter"] = {
        "path": str(interpreter),
        "sha256": "0" * 64 if hash_drift else digest(interpreter),
    }
    request_path.write_text(json.dumps(request), encoding="utf-8")
    result = run_evaluate(request_path)
    assert result["interpreter"]["path"] == interpreter.as_posix()
    if hash_drift:
        assert result["blockers"] == ["INTERPRETER_SHA256_MISMATCH"]
        assert result["imports"] == []
    else:
        assert result["decision"] == "READY_FOR_NEXT_PREFLIGHT"
        assert result["imports"][0]["module_file"] == entrypoint.resolve().as_posix()
