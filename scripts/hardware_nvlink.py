"""Passive, UUID-bound NVLink status; reported rates are not transfer measurements.

nvidia-smi's text formats vary by driver. Unsupported output stays unknown, with
the original output retained. Only help, version, identity, status and remote PCI
queries are allowed here; no counters, controls, CUDA context or workload.
"""

from __future__ import annotations

import csv
import math
import re
import shutil
import subprocess

from hardware_topology import ANSI_SGR, UNSUPPORTED_CONTROL, _identities


UUID = re.compile(r"GPU-[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\Z")
LINK = re.compile(r"Link (0|[1-9][0-9]*):\s*(.+)\Z")
RATE = re.compile(r"([0-9]+(?:\.[0-9]+)?) (GB/s|MB/s)\Z")
PCI = re.compile(
    r"(?:[0-9A-Fa-f]{4}|[0-9A-Fa-f]{8}):[0-9A-Fa-f]{2}:[01][0-9A-Fa-f]\.[0-7]\Z"
)


def _rows(raw, index, uuid):
    clean = ANSI_SGR.sub("", raw).replace("\r\n", "\n")
    if UNSUPPORTED_CONTROL.search(clean):
        raise ValueError("Unsupported control character in NVLink output")
    lines = [line.strip() for line in clean.splitlines() if line.strip()]
    header = rf"GPU {index}: .+ \(UUID: {re.escape(uuid)}\)"
    if not lines or not re.fullmatch(header, lines[0]):
        raise ValueError("NVLink header does not match the selected index and UUID")
    if lines[1:] == ["Device does not have or support Nvlink"]:
        raise ValueError(
            "Installed tool reports that this device does not have or support NVLink"
        )
    result = {}
    for line in lines[1:]:
        match = LINK.fullmatch(line)
        if (
            match is None
            or int(match[1]) >= 128
            or int(match[1]) in result
            or len(result) >= 128
        ):
            raise ValueError("Unsupported, duplicate or excessive NVLink rows")
        result[int(match[1])] = match[2]
    if not result:
        raise ValueError("No NVLink rows reported; absence is not proof of no NVLink")
    return result


def parse_status(raw, index, uuid):
    links = []
    for link, value in _rows(raw, index, uuid).items():
        rate = RATE.fullmatch(value)
        reported = None
        if rate:
            number = float(rate[1])
            if not math.isfinite(number) or number <= 0:
                raise ValueError("Invalid reported NVLink rate")
            state = "ACTIVE"
            reported = {"value": number, "unit": rate[2]}
        elif value in ("Inactive", "Sleep"):
            state = value.upper()
        else:
            raise ValueError("Unsupported NVLink state or rate")
        links.append(
            {
                "index": link,
                "state": state,
                "reported_rate": reported,
                "remote_pci_bus_id": None,
            }
        )
    return sorted(links, key=lambda row: row["index"])


def parse_remote_pci(raw, index, uuid):
    result = {}
    for link, value in _rows(raw, index, uuid).items():
        placeholder = value.upper() in ("FFFFFFFF:FF:FF.0", "FFFF:FF:FF.0")
        if not placeholder and not PCI.fullmatch(value):
            raise ValueError("Unsupported NVLink remote PCI address")
        # NVSwitch/container output may expose this sentinel for every link.
        # Even a real PCI address does not identify a GPU peer or direct wiring.
        result[link] = None if placeholder else value.upper()
    return result


def inspect_nvlink(devices, device_uuid):
    if not isinstance(device_uuid, str) or not UUID.fullmatch(device_uuid):
        raise ValueError("NVLink query requires one full GPU UUID")
    result = {
        "status": "UNAVAILABLE",
        "device_uuid": device_uuid,
        "links": [],
        "evidence": {"commands": []},
        "unknowns": [
            "Reported link rates are management metadata, not measured application bandwidth; direction, FEC/encoding overhead and aggregate fabric capacity remain unqualified.",
            "A remote PCI address is not a resolved GPU peer. Placeholder endpoints remain unknown; no direct GPU wiring is inferred.",
            "Before/after UUID checks are not atomic; this snapshot grants no execution permission.",
        ],
    }
    try:
        expected = _identities([[row.get("index"), row.get("uuid")] for row in devices])
    except (TypeError, AttributeError, ValueError) as error:
        result["unknowns"].append(f"Management inventory unavailable: {error}")
        return result
    if device_uuid not in expected.values():
        result["unknowns"].append(
            "Selected UUID is absent from the management inventory"
        )
        return result
    index = next(key for key, value in expected.items() if value == device_uuid)
    smi = shutil.which("nvidia-smi")
    if not smi:
        result["unknowns"].append("nvidia-smi is not available on PATH")
        return result

    def query(arguments, timeout=10):
        record = {
            "argv": [smi, *arguments],
            "timeout_seconds": timeout,
            "returncode": None,
            "stdout": "",
            "stderr": "",
        }
        result["evidence"]["commands"].append(record)
        try:
            done = subprocess.run(
                record["argv"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
            record.update(
                returncode=done.returncode, stdout=done.stdout, stderr=done.stderr
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            record["error"] = f"{type(error).__name__}: {error}"
            for key in ("stdout", "stderr"):
                value = getattr(error, key, None)
                if value:
                    record[key] = (
                        value.decode("utf-8", errors="replace")
                        if isinstance(value, bytes)
                        else value
                    )
        return record

    def identity():
        record = query(["--query-gpu=index,uuid", "--format=csv,noheader,nounits"], 2)
        if record["returncode"] != 0:
            return None
        try:
            rows = csv.reader(
                record["stdout"].splitlines(), skipinitialspace=True, strict=True
            )
            return _identities(
                [[value.strip() for value in row] for row in rows if row]
            )
        except (csv.Error, ValueError):
            return None

    before = identity()
    if before != expected:
        result["status"] = "IDENTITY_CHANGED" if before is not None else "UNAVAILABLE"
        result["unknowns"].append("Pre-query inventory could not be matched")
        return result
    query(["--version"], 2)
    help_record = query(["nvlink", "--help"])
    if help_record["returncode"] != 0 or "--status" not in help_record["stdout"]:
        result["unknowns"].append(
            "Installed NVLink help does not advertise status queries"
        )
        return result
    status = query(["nvlink", "--status", "--id", device_uuid])
    peer, links, parse_error = None, None, None
    if status["returncode"] == 0:
        try:
            links = parse_status(status["stdout"], index, device_uuid)
        except ValueError as error:
            parse_error = str(error)
    if links is not None and "--pcibusid" in help_record["stdout"]:
        peer = query(["nvlink", "--pcibusid", "--id", device_uuid])
    after = identity()
    if after != expected:
        result["status"] = "IDENTITY_CHANGED" if after is not None else "UNAVAILABLE"
        result["unknowns"].append(
            "Post-query inventory could not be matched; no links attached"
        )
        return result
    if status["returncode"] != 0:
        result["unknowns"].append(
            "NVLink status query failed; see captured command output"
        )
        return result
    if links is None:
        result["unknowns"].append(f"NVLink status parsing unavailable: {parse_error}")
        return result
    result.update(status="OBSERVED", links=links)
    if peer and peer["returncode"] == 0:
        try:
            addresses = parse_remote_pci(peer["stdout"], index, device_uuid)
            if set(addresses) != {link["index"] for link in links}:
                raise ValueError("Status and remote PCI link sets differ")
            for link in links:
                link["remote_pci_bus_id"] = addresses[link["index"]]
        except ValueError as error:
            result["unknowns"].append(f"Remote PCI parsing unavailable: {error}")
    else:
        result["unknowns"].append(
            "Remote PCI query unavailable; endpoints remain unknown"
        )
    return result
