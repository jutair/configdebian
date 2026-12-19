import os
import re
from pathlib import Path


class ProcessIdentityError(RuntimeError):
    """Raised when process identity cannot be safely validated."""


def _validate_identity(identity):
    if not isinstance(identity, dict):
        raise ProcessIdentityError("Invalid process identity.")

    pid = identity.get("pid")
    start_ticks = identity.get("process_start_ticks")
    boot_id = identity.get("boot_id")

    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        raise ProcessIdentityError("Invalid PID.")

    if (
        isinstance(start_ticks, bool)
        or not isinstance(start_ticks, int)
        or start_ticks < 0
    ):
        raise ProcessIdentityError("Invalid process start ticks.")

    if not isinstance(boot_id, str):
        raise ProcessIdentityError("Invalid boot ID.")

    if not re.fullmatch(
        r"[0-9a-fA-F]{8}-"
        r"[0-9a-fA-F]{4}-"
        r"[0-9a-fA-F]{4}-"
        r"[0-9a-fA-F]{4}-"
        r"[0-9a-fA-F]{12}",
        boot_id,
    ):
        raise ProcessIdentityError("Invalid boot ID.")

    return True


def _get_process_identity(pid=None):
    if pid is None:
        pid = os.getpid()

    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        raise ProcessIdentityError("Invalid PID.")

    try:
        stat_path = Path(f"/proc/{pid}/stat")
        stat_content = stat_path.read_text()

        # The comm field is enclosed in parentheses and may contain spaces
        # or parentheses. Split only after its final closing parenthesis.
        closing_paren = stat_content.rfind(")")

        if closing_paren == -1:
            raise ProcessIdentityError("Invalid /proc stat format.")

        fields = stat_content[closing_paren + 1:].split()

        # After comm, fields[0] is field 3 (state).
        # starttime is field 22, therefore index 19.
        if len(fields) <= 19:
            raise ProcessIdentityError("Incomplete /proc stat data.")

        process_start_ticks = int(fields[19])

        boot_id = Path(
            "/proc/sys/kernel/random/boot_id"
        ).read_text().strip()

        identity = {
            "pid": pid,
            "process_start_ticks": process_start_ticks,
            "boot_id": boot_id,
        }

        _validate_identity(identity)
        return identity

    except ProcessIdentityError:
        raise
    except (OSError, ValueError, IndexError) as exc:
        raise ProcessIdentityError(
            f"Unable to read process identity for PID {pid}."
        ) from exc


def _verify_process_identity(expected, current=None):
    _validate_identity(expected)

    if current is None:
        current = _get_process_identity(expected["pid"])

    _validate_identity(current)

    return (
        expected["pid"] == current["pid"]
        and expected["process_start_ticks"]
        == current["process_start_ticks"]
        and expected["boot_id"].lower()
        == current["boot_id"].lower()
    )
