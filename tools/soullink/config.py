#!/usr/bin/env python3
"""TOML configuration loader for PokeSoulLink (`relay_server.py` and `bridge.py`).

Uses Python 3.11+'s standard library `tomllib` (zero external dependencies).
Supports a unified `soullink.toml` file with `[relay]` and `[bridge]` sections.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import os
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

try:
    import tomllib
except ModuleNotFoundError as exc:  # pragma: no cover - Python < 3.11 fallback
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ModuleNotFoundError:
        tomllib = None  # type: ignore[assignment]
        _TOML_IMPORT_ERROR: Optional[Exception] = exc
else:
    _TOML_IMPORT_ERROR = None

try:
    from .protocol import validate_room_code
except ImportError:
    from protocol import validate_room_code  # type: ignore[no-redef]

DEFAULT_CONFIG_FILENAME = "soullink.toml"
CONFIG_ENV_VAR = "SOULLINK_CONFIG"

# Relay defaults (mirrored by relay_server.py)
DEFAULT_RELAY_HOST = "0.0.0.0"
DEFAULT_RELAY_PORT = 43383
MIN_MAX_ROOM_SIZE = 2
DEFAULT_MAX_ROOM_SIZE = 2
MIN_RELAY_SEND_QUEUE_SIZE = 3
DEFAULT_RELAY_SEND_QUEUE_SIZE = 256
DEFAULT_RELAY_WRITE_TIMEOUT = 10.0
DEFAULT_RELAY_CLOSE_TIMEOUT = 1.0

# Bridge defaults (mirrored by bridge.py)
DEFAULT_BRIDGE_RELAY_HOST = "127.0.0.1"
DEFAULT_BRIDGE_RELAY_PORT = 43383
DEFAULT_BRIDGE_RELAY = f"{DEFAULT_BRIDGE_RELAY_HOST}:{DEFAULT_BRIDGE_RELAY_PORT}"
DEFAULT_BRIDGE_BACKEND = "procmem"
DEFAULT_BRIDGE_PROCESS = "melonDS,desmume"
DEFAULT_BRIDGE_MMAP_FILE = "/tmp/pokesoullink_mailbox.bin"
DEFAULT_BRIDGE_POLL_INTERVAL = 0.02
DEFAULT_BRIDGE_RECONNECT_BASE = 0.25
DEFAULT_BRIDGE_RECONNECT_MAX = 10.0
DEFAULT_BRIDGE_MAX_RX_PENDING = 512
DEFAULT_BRIDGE_RX_STALL_TIMEOUT = 15.0
DEFAULT_BRIDGE_SEND_TIMEOUT = 5.0
DEFAULT_BRIDGE_CLOSE_TIMEOUT = 1.0

VALID_BACKENDS = frozenset({"procmem", "mmap"})


class ConfigError(ValueError):
    """Raised when a SoulLink TOML configuration file is missing or invalid."""


@dataclass
class RelayConfig:
    host: str = DEFAULT_RELAY_HOST
    port: int = DEFAULT_RELAY_PORT
    max_room_size: int = DEFAULT_MAX_ROOM_SIZE
    rooms: frozenset[str] = frozenset()  # empty = any room
    tls_cert: Optional[str] = None  # no certificate = plain TCP
    tls_key: Optional[str] = None
    verbose: bool = False
    write_timeout: float = DEFAULT_RELAY_WRITE_TIMEOUT
    close_timeout: float = DEFAULT_RELAY_CLOSE_TIMEOUT
    send_queue_size: int = DEFAULT_RELAY_SEND_QUEUE_SIZE


@dataclass
class BridgeConfig:
    relay: str = DEFAULT_BRIDGE_RELAY
    room: Optional[str] = None
    backend: str = DEFAULT_BRIDGE_BACKEND
    pid: Optional[int] = None
    process: str = DEFAULT_BRIDGE_PROCESS
    mmap_file: str = DEFAULT_BRIDGE_MMAP_FILE
    poll_interval: float = DEFAULT_BRIDGE_POLL_INTERVAL
    inspect: bool = False
    state_file: Optional[str] = None
    verbose: bool = False
    reconnect_base: float = DEFAULT_BRIDGE_RECONNECT_BASE
    reconnect_max: float = DEFAULT_BRIDGE_RECONNECT_MAX
    max_rx_pending: int = DEFAULT_BRIDGE_MAX_RX_PENDING
    rx_stall_timeout: float = DEFAULT_BRIDGE_RX_STALL_TIMEOUT
    send_timeout: float = DEFAULT_BRIDGE_SEND_TIMEOUT
    close_timeout: float = DEFAULT_BRIDGE_CLOSE_TIMEOUT


@dataclass
class RulesConfig:
    linked_encounters: bool = False
    delete_extra_route_catches: bool = False
    linked_party: bool = False


@dataclass
class RandomizerConfig:
    seed: int = 0
    similar_strength: bool = True
    ban_legendaries: bool = False
    min_catch_rate: bool = True
    ban_early_hazards: bool = False
    sync_seed: bool = True
    randomize_items: bool = True
    configured: bool = False


@dataclass
class SoulLinkConfig:
    relay: RelayConfig = field(default_factory=RelayConfig)
    bridge: BridgeConfig = field(default_factory=BridgeConfig)
    rules: RulesConfig = field(default_factory=RulesConfig)
    randomizer: RandomizerConfig = field(default_factory=RandomizerConfig)
    source_path: Optional[Path] = None


def _require_table(value: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ConfigError(f"Section '{name}' must be a TOML table")
    return value


def _check_allowed_keys(table: Mapping[str, Any], allowed: frozenset[str], section: str) -> None:
    unknown = sorted(set(table.keys()) - allowed)
    if unknown:
        keys = ", ".join(unknown)
        raise ConfigError(f"Unknown key(s) in [{section}]: {keys}")


def _expect_str(value: Any, key: str) -> str:
    if not isinstance(value, str):
        raise ConfigError(f"'{key}' must be a string, got {type(value).__name__}")
    return value


def _expect_bool(value: Any, key: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"'{key}' must be a boolean, got {type(value).__name__}")
    return value


def _expect_int(value: Any, key: str, *, min_value: Optional[int] = None, max_value: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"'{key}' must be an integer, got {type(value).__name__}")
    if min_value is not None and value < min_value:
        raise ConfigError(f"'{key}' must be >= {min_value}, got {value}")
    if max_value is not None and value > max_value:
        raise ConfigError(f"'{key}' must be <= {max_value}, got {value}")
    return value


def _expect_float(value: Any, key: str, *, min_exclusive: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"'{key}' must be a number, got {type(value).__name__}")
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ConfigError(f"'{key}' must be a finite number, got {parsed}")
    if min_exclusive is not None and parsed <= min_exclusive:
        raise ConfigError(f"'{key}' must be > {min_exclusive}, got {parsed}")
    return parsed


def _parse_rooms(value: Any, key: str) -> frozenset[str]:
    if not isinstance(value, list):
        raise ConfigError(f"'{key}' must be a list of room codes")
    rooms = set()
    for item in value:
        try:
            room = validate_room_code(_expect_str(item, key))
        except ConfigError:
            raise
        except ValueError as exc:
            raise ConfigError(f"Invalid '{key}': {exc}") from exc
        if not room:
            raise ConfigError(f"'{key}' cannot contain an empty room code")
        rooms.add(room)
    return frozenset(rooms)


def _parse_relay_section(raw: Mapping[str, Any]) -> RelayConfig:
    _check_allowed_keys(
        raw,
        frozenset(
            {
                "host",
                "port",
                "max_room_size",
                "rooms",
                "tls_cert",
                "tls_key",
                "verbose",
                "write_timeout",
                "close_timeout",
                "send_queue_size",
                "timeouts",
            }
        ),
        "relay",
    )
    cfg = RelayConfig()

    if "host" in raw:
        host = _expect_str(raw["host"], "relay.host").strip()
        if not host:
            raise ConfigError("'relay.host' cannot be empty")
        cfg.host = host
    if "port" in raw:
        cfg.port = _expect_int(raw["port"], "relay.port", min_value=0, max_value=65535)
    if "max_room_size" in raw:
        cfg.max_room_size = _expect_int(
            raw["max_room_size"], "relay.max_room_size", min_value=MIN_MAX_ROOM_SIZE
        )
    if "rooms" in raw:
        cfg.rooms = _parse_rooms(raw["rooms"], "relay.rooms")
    if "tls_cert" in raw:
        cfg.tls_cert = _expect_str(raw["tls_cert"], "relay.tls_cert").strip() or None
    if "tls_key" in raw:
        cfg.tls_key = _expect_str(raw["tls_key"], "relay.tls_key").strip() or None
    if (cfg.tls_cert is None) != (cfg.tls_key is None):
        raise ConfigError("Set both 'relay.tls_cert' and 'relay.tls_key', or neither")
    if "verbose" in raw:
        cfg.verbose = _expect_bool(raw["verbose"], "relay.verbose")
    if "write_timeout" in raw:
        cfg.write_timeout = _expect_float(raw["write_timeout"], "relay.write_timeout", min_exclusive=0.0)
    if "close_timeout" in raw:
        cfg.close_timeout = _expect_float(raw["close_timeout"], "relay.close_timeout", min_exclusive=0.0)
    if "send_queue_size" in raw:
        cfg.send_queue_size = _expect_int(
            raw["send_queue_size"], "relay.send_queue_size", min_value=MIN_RELAY_SEND_QUEUE_SIZE
        )

    if "timeouts" in raw:
        timeouts = _require_table(raw["timeouts"], "relay.timeouts")
        _check_allowed_keys(
            timeouts,
            frozenset({"write", "close", "send_queue_size"}),
            "relay.timeouts",
        )
        if "write" in timeouts:
            cfg.write_timeout = _expect_float(timeouts["write"], "relay.timeouts.write", min_exclusive=0.0)
        if "close" in timeouts:
            cfg.close_timeout = _expect_float(timeouts["close"], "relay.timeouts.close", min_exclusive=0.0)
        if "send_queue_size" in timeouts:
            cfg.send_queue_size = _expect_int(
                timeouts["send_queue_size"],
                "relay.timeouts.send_queue_size",
                min_value=MIN_RELAY_SEND_QUEUE_SIZE,
            )

    return cfg


def _format_relay_endpoint(host: str, port: int) -> str:
    if ":" in host and not host.startswith("["):
        return f"[{host}]:{port}"
    return f"{host}:{port}"


def _parse_bridge_section(raw: Mapping[str, Any]) -> BridgeConfig:
    _check_allowed_keys(
        raw,
        frozenset(
            {
                "relay",
                "relay_host",
                "relay_port",
                "room",
                "backend",
                "pid",
                "process",
                "mmap_file",
                "poll_interval",
                "inspect",
                "state_file",
                "verbose",
                "reconnect_base",
                "reconnect_max",
                "max_rx_pending",
                "rx_stall_timeout",
                "send_timeout",
                "close_timeout",
                "procmem",
                "mmap",
                "timeouts",
            }
        ),
        "bridge",
    )
    cfg = BridgeConfig()

    if "relay" in raw and ("relay_host" in raw or "relay_port" in raw):
        raise ConfigError("Use either 'bridge.relay' or 'bridge.relay_host'/'bridge.relay_port', not both")

    if "relay" in raw:
        relay_val = _expect_str(raw["relay"], "bridge.relay").strip()
        if not relay_val:
            raise ConfigError("'bridge.relay' cannot be empty")
        cfg.relay = relay_val
    elif "relay_host" in raw or "relay_port" in raw:
        host = DEFAULT_BRIDGE_RELAY_HOST
        port = DEFAULT_BRIDGE_RELAY_PORT
        if "relay_host" in raw:
            host = _expect_str(raw["relay_host"], "bridge.relay_host").strip()
            if not host:
                raise ConfigError("'bridge.relay_host' cannot be empty")
            if "://" in host:
                raise ConfigError("'bridge.relay_host' takes a bare host; for TLS use bridge.relay = \"tls://host:port\"")
        if "relay_port" in raw:
            port = _expect_int(raw["relay_port"], "bridge.relay_port", min_value=1, max_value=65535)
        cfg.relay = _format_relay_endpoint(host, port)

    if "room" in raw:
        room_str = _expect_str(raw["room"], "bridge.room").strip()
        if room_str:
            try:
                cfg.room = validate_room_code(room_str)
            except ValueError as exc:
                raise ConfigError(f"Invalid 'bridge.room': {exc}") from exc
        else:
            cfg.room = None

    if "backend" in raw:
        backend = _expect_str(raw["backend"], "bridge.backend").strip().lower()
        if backend not in VALID_BACKENDS:
            raise ConfigError(
                f"'bridge.backend' must be one of {sorted(VALID_BACKENDS)}, got {backend!r}"
            )
        cfg.backend = backend

    if "pid" in raw:
        cfg.pid = _expect_int(raw["pid"], "bridge.pid", min_value=1)

    if "process" in raw:
        cfg.process = _parse_process_list(raw["process"], "bridge.process")

    if "mmap_file" in raw:
        mmap_file = _expect_str(raw["mmap_file"], "bridge.mmap_file").strip()
        if not mmap_file:
            raise ConfigError("'bridge.mmap_file' cannot be empty")
        cfg.mmap_file = mmap_file

    if "poll_interval" in raw:
        cfg.poll_interval = _expect_float(raw["poll_interval"], "bridge.poll_interval", min_exclusive=0.0)
    if "inspect" in raw:
        cfg.inspect = _expect_bool(raw["inspect"], "bridge.inspect")
    if "state_file" in raw:
        state_file = _expect_str(raw["state_file"], "bridge.state_file").strip()
        cfg.state_file = state_file or None
    if "verbose" in raw:
        cfg.verbose = _expect_bool(raw["verbose"], "bridge.verbose")

    if "reconnect_base" in raw:
        cfg.reconnect_base = _expect_float(raw["reconnect_base"], "bridge.reconnect_base", min_exclusive=0.0)
    if "reconnect_max" in raw:
        cfg.reconnect_max = _expect_float(raw["reconnect_max"], "bridge.reconnect_max", min_exclusive=0.0)
    if "max_rx_pending" in raw:
        cfg.max_rx_pending = _expect_int(raw["max_rx_pending"], "bridge.max_rx_pending", min_value=1)
    if "rx_stall_timeout" in raw:
        cfg.rx_stall_timeout = _expect_float(raw["rx_stall_timeout"], "bridge.rx_stall_timeout", min_exclusive=0.0)
    if "send_timeout" in raw:
        cfg.send_timeout = _expect_float(raw["send_timeout"], "bridge.send_timeout", min_exclusive=0.0)
    if "close_timeout" in raw:
        cfg.close_timeout = _expect_float(raw["close_timeout"], "bridge.close_timeout", min_exclusive=0.0)

    if "procmem" in raw:
        procmem = _require_table(raw["procmem"], "bridge.procmem")
        _check_allowed_keys(procmem, frozenset({"pid", "process"}), "bridge.procmem")
        if "pid" in procmem:
            cfg.pid = _expect_int(procmem["pid"], "bridge.procmem.pid", min_value=1)
        if "process" in procmem:
            cfg.process = _parse_process_list(procmem["process"], "bridge.procmem.process")

    if "mmap" in raw:
        mmap_tbl = _require_table(raw["mmap"], "bridge.mmap")
        _check_allowed_keys(mmap_tbl, frozenset({"file"}), "bridge.mmap")
        if "file" in mmap_tbl:
            mmap_file = _expect_str(mmap_tbl["file"], "bridge.mmap.file").strip()
            if not mmap_file:
                raise ConfigError("'bridge.mmap.file' cannot be empty")
            cfg.mmap_file = mmap_file

    if "timeouts" in raw:
        timeouts = _require_table(raw["timeouts"], "bridge.timeouts")
        _check_allowed_keys(
            timeouts,
            frozenset(
                {
                    "reconnect_base",
                    "reconnect_max",
                    "max_rx_pending",
                    "rx_stall",
                    "send",
                    "close",
                }
            ),
            "bridge.timeouts",
        )
        if "reconnect_base" in timeouts:
            cfg.reconnect_base = _expect_float(
                timeouts["reconnect_base"], "bridge.timeouts.reconnect_base", min_exclusive=0.0
            )
        if "reconnect_max" in timeouts:
            cfg.reconnect_max = _expect_float(
                timeouts["reconnect_max"], "bridge.timeouts.reconnect_max", min_exclusive=0.0
            )
        if "max_rx_pending" in timeouts:
            cfg.max_rx_pending = _expect_int(
                timeouts["max_rx_pending"], "bridge.timeouts.max_rx_pending", min_value=1
            )
        if "rx_stall" in timeouts:
            cfg.rx_stall_timeout = _expect_float(
                timeouts["rx_stall"], "bridge.timeouts.rx_stall", min_exclusive=0.0
            )
        if "send" in timeouts:
            cfg.send_timeout = _expect_float(
                timeouts["send"], "bridge.timeouts.send", min_exclusive=0.0
            )
        if "close" in timeouts:
            cfg.close_timeout = _expect_float(
                timeouts["close"], "bridge.timeouts.close", min_exclusive=0.0
            )

    if cfg.reconnect_max < cfg.reconnect_base:
        raise ConfigError(
            f"'bridge.reconnect_max' ({cfg.reconnect_max}) must be >= 'bridge.reconnect_base' ({cfg.reconnect_base})"
        )

    return cfg


def _parse_process_list(value: Any, key: str) -> str:
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            raise ConfigError(f"'{key}' cannot be empty")
        return cleaned
    if isinstance(value, list):
        items: list[str] = []
        for idx, item in enumerate(value):
            if not isinstance(item, str) or not item.strip():
                raise ConfigError(f"'{key}[{idx}]' must be a non-empty string")
            items.append(item.strip())
        if not items:
            raise ConfigError(f"'{key}' cannot be an empty list")
        return ",".join(items)
    raise ConfigError(f"'{key}' must be a string or list of strings, got {type(value).__name__}")


def _parse_rules_section(raw: Mapping[str, Any]) -> RulesConfig:
    _check_allowed_keys(
        raw,
        frozenset(
            {
                "linked_encounters",
                "delete_extra_route_catches",
                "linked_party",
            }
        ),
        "rules",
    )
    cfg = RulesConfig()
    if "linked_encounters" in raw:
        cfg.linked_encounters = _expect_bool(raw["linked_encounters"], "rules.linked_encounters")
    if "delete_extra_route_catches" in raw:
        cfg.delete_extra_route_catches = _expect_bool(
            raw["delete_extra_route_catches"], "rules.delete_extra_route_catches"
        )
    if "linked_party" in raw:
        cfg.linked_party = _expect_bool(raw["linked_party"], "rules.linked_party")
    return cfg


def parse_randomizer_seed(value: Any, key: str = "randomizer.seed") -> int:
    """Parse a 32-bit randomizer seed from an int or string.

    Accepts:
      - `0` or empty string `""` -> `0` (auto / Trainer ID fallback)
      - positive integer in `[0, 0xFFFFFFFF]`
      - numeric string (decimal or `0x...` hex) in `[0, 0xFFFFFFFF]`
      - arbitrary non-empty text string -> deterministic 32-bit FNV-1a hash
        (mapped to `1` if the hash ever evaluates to `0`).
    """
    if isinstance(value, bool):
        raise ConfigError(f"'{key}' must be an integer or string, got bool")
    if isinstance(value, int):
        if value < 0 or value > 0xFFFFFFFF:
            raise ConfigError(f"'{key}' must be between 0 and {0xFFFFFFFF}, got {value}")
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return 0
        parsed: Optional[int] = None
        unsigned = text[1:] if text[0] in ("+", "-") else text
        if unsigned.isdigit():
            parsed = int(text, 10)
        elif unsigned.lower().startswith("0x") and len(unsigned) > 2:
            try:
                parsed = int(text, 16)
            except ValueError:
                parsed = None
        if parsed is not None:
            if parsed < 0 or parsed > 0xFFFFFFFF:
                raise ConfigError(f"'{key}' must be between 0 and {0xFFFFFFFF}, got {parsed}")
            return parsed
        h = 0x811C9DC5
        for b in text.encode("utf-8"):
            h ^= b
            h = (h * 0x01000193) & 0xFFFFFFFF
        return h if h != 0 else 1
    raise ConfigError(f"'{key}' must be an integer or string, got {type(value).__name__}")


def _parse_randomizer_section(raw: Mapping[str, Any]) -> RandomizerConfig:
    _check_allowed_keys(
        raw,
        frozenset(
            {
                "seed",
                "similar_strength",
                "ban_legendaries",
                "min_catch_rate",
                "ban_early_hazards",
                "sync_seed",
                "randomize_items",
            }
        ),
        "randomizer",
    )
    cfg = RandomizerConfig(configured=True)
    if "seed" in raw:
        cfg.seed = parse_randomizer_seed(raw["seed"], "randomizer.seed")
    if "similar_strength" in raw:
        cfg.similar_strength = _expect_bool(raw["similar_strength"], "randomizer.similar_strength")
    if "ban_legendaries" in raw:
        cfg.ban_legendaries = _expect_bool(raw["ban_legendaries"], "randomizer.ban_legendaries")
    if "min_catch_rate" in raw:
        cfg.min_catch_rate = _expect_bool(raw["min_catch_rate"], "randomizer.min_catch_rate")
    if "ban_early_hazards" in raw:
        cfg.ban_early_hazards = _expect_bool(raw["ban_early_hazards"], "randomizer.ban_early_hazards")
    if "sync_seed" in raw:
        cfg.sync_seed = _expect_bool(raw["sync_seed"], "randomizer.sync_seed")
    if "randomize_items" in raw:
        cfg.randomize_items = _expect_bool(raw["randomize_items"], "randomizer.randomize_items")
    return cfg


def parse_config_dict(
    data: Mapping[str, Any],
    *,
    source_path: Optional[Path] = None,
    section: Optional[str] = None,
) -> SoulLinkConfig:
    if section not in (None, "relay", "bridge"):
        raise ValueError(f"Unsupported config section filter: {section!r}")
    if not isinstance(data, Mapping):
        raise ConfigError("TOML root must be a table")
    if section is None:
        _check_allowed_keys(data, frozenset({"relay", "bridge", "rules", "randomizer"}), "root")

    relay_cfg = RelayConfig()
    bridge_cfg = BridgeConfig()
    rules_cfg = RulesConfig()
    randomizer_cfg = RandomizerConfig()

    if section in (None, "relay") and "relay" in data:
        relay_cfg = _parse_relay_section(_require_table(data["relay"], "relay"))
    if section in (None, "bridge") and "bridge" in data:
        bridge_cfg = _parse_bridge_section(_require_table(data["bridge"], "bridge"))
    if section in (None, "bridge") and "rules" in data:
        rules_cfg = _parse_rules_section(_require_table(data["rules"], "rules"))
    if section in (None, "bridge") and "randomizer" in data:
        randomizer_cfg = _parse_randomizer_section(_require_table(data["randomizer"], "randomizer"))

    return SoulLinkConfig(
        relay=relay_cfg,
        bridge=bridge_cfg,
        rules=rules_cfg,
        randomizer=randomizer_cfg,
        source_path=source_path,
    )


def default_config_search_paths() -> list[Path]:
    """Return default candidate paths searched when `--config` is omitted."""
    cwd_candidate = Path.cwd() / DEFAULT_CONFIG_FILENAME
    module_candidate = Path(__file__).resolve().parent / DEFAULT_CONFIG_FILENAME
    paths = [cwd_candidate]
    if module_candidate != cwd_candidate:
        paths.append(module_candidate)
    return paths


def resolve_config_path(
    explicit_path: Optional[str | Path] = None,
    *,
    no_config: bool = False,
    search_paths: Optional[Sequence[Path]] = None,
) -> Optional[Path]:
    """Resolve which TOML config file to load, or `None` if defaults should be used."""
    if no_config:
        return None

    if explicit_path is not None:
        path = Path(explicit_path)
        if not path.is_file():
            raise ConfigError(f"Config file not found: {path}")
        return path

    env_path = os.environ.get(CONFIG_ENV_VAR, "").strip()
    if env_path:
        path = Path(env_path)
        if not path.is_file():
            raise ConfigError(f"Config file from {CONFIG_ENV_VAR} not found: {path}")
        return path

    candidates = default_config_search_paths() if search_paths is None else list(search_paths)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def load_config(
    explicit_path: Optional[str | Path] = None,
    *,
    no_config: bool = False,
    search_paths: Optional[Sequence[Path]] = None,
    section: Optional[str] = None,
) -> SoulLinkConfig:
    """Load and validate a SoulLink TOML configuration file, falling back to defaults."""
    resolved = resolve_config_path(
        explicit_path,
        no_config=no_config,
        search_paths=search_paths,
    )
    if resolved is None:
        return SoulLinkConfig()

    if tomllib is None:  # pragma: no cover - Python < 3.11
        raise ConfigError(
            "Reading TOML files requires Python 3.11+ (stdlib `tomllib`) or the `tomli` package"
        ) from _TOML_IMPORT_ERROR

    try:
        raw_bytes = resolved.read_bytes()
    except OSError as exc:
        raise ConfigError(f"Could not read config file '{resolved}': {exc}") from exc

    try:
        parsed = tomllib.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ConfigError(f"Failed to parse TOML file '{resolved}': {exc}") from exc

    return parse_config_dict(parsed, source_path=resolved, section=section)
