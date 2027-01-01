#!/usr/bin/env python3
"""Unit tests for unified TOML configuration (`soullink.toml`) in PokeSoulLink."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

try:
    from .bridge import parse_args as parse_bridge_args, parse_relay_endpoint
    from .config import (
        CONFIG_ENV_VAR,
        ConfigError,
        DEFAULT_RELAY_HOST,
        DEFAULT_RELAY_PORT,
        load_config,
    )
    from .relay_server import parse_args as parse_relay_args
except ImportError:
    from bridge import parse_args as parse_bridge_args, parse_relay_endpoint  # type: ignore[no-redef]
    from config import (  # type: ignore[no-redef]
        CONFIG_ENV_VAR,
        ConfigError,
        DEFAULT_RELAY_HOST,
        DEFAULT_RELAY_PORT,
        load_config,
    )
    from relay_server import parse_args as parse_relay_args  # type: ignore[no-redef]

EXAMPLE_CONFIG_PATH = Path(__file__).resolve().parent / "soullink.example.toml"


class SoulLinkConfigTest(unittest.TestCase):
    def test_example_config_is_valid(self) -> None:
        cfg = load_config(EXAMPLE_CONFIG_PATH)
        self.assertEqual(cfg.source_path, EXAMPLE_CONFIG_PATH)
        self.assertEqual(cfg.relay.host, "0.0.0.0")
        self.assertEqual(cfg.relay.port, 43383)
        self.assertEqual(cfg.relay.max_room_size, 2)
        self.assertEqual(cfg.relay.write_timeout, 10.0)
        self.assertEqual(cfg.relay.close_timeout, 1.0)
        self.assertEqual(cfg.relay.send_queue_size, 256)
        self.assertEqual(cfg.bridge.relay, "127.0.0.1:43383")
        self.assertEqual(cfg.bridge.room, "johto-duo")
        self.assertEqual(cfg.bridge.backend, "procmem")
        self.assertEqual(cfg.bridge.process, "melonDS,desmume")
        self.assertIsNone(cfg.bridge.state_file)
        self.assertFalse(cfg.rules.linked_encounters)
        self.assertFalse(cfg.rules.delete_extra_route_catches)
        self.assertFalse(cfg.rules.linked_party)

    def test_relay_cli_loads_toml_and_cli_overrides_toml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "soullink.toml"
            cfg_path.write_text(
                """
[relay]
host = "127.0.0.1"
port = 51234
max_room_size = 4
verbose = true

[relay.timeouts]
write = 25.5
close = 2.5
send_queue_size = 512
""".strip(),
                encoding="utf-8",
            )

            args = parse_relay_args(["--config", str(cfg_path)])
            self.assertEqual(args.config, str(cfg_path))
            self.assertEqual(args.host, "127.0.0.1")
            self.assertEqual(args.port, 51234)
            self.assertEqual(args.max_room_size, 4)
            self.assertTrue(args.verbose)
            self.assertEqual(args.write_timeout, 25.5)
            self.assertEqual(args.close_timeout, 2.5)
            self.assertEqual(args.send_queue_size, 512)

            # Explicit CLI flags override TOML values
            overridden = parse_relay_args(
                ["--config", str(cfg_path), "--host", "0.0.0.0", "--port", "40000", "--max-room-size", "3"]
            )
            self.assertEqual(overridden.host, "0.0.0.0")
            self.assertEqual(overridden.port, 40000)
            self.assertEqual(overridden.max_room_size, 3)
            self.assertTrue(overridden.verbose)

    def test_bridge_cli_loads_toml_and_cli_overrides_toml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "soullink.toml"
            cfg_path.write_text(
                """
[bridge]
relay_host = "10.0.0.42"
relay_port = 44444
room = "kanto-run"
backend = "mmap"
poll_interval = 0.05
inspect = true
state_file = "/tmp/custom_state.json"
verbose = true

[bridge.procmem]
process = ["melonDS", "desmume-cli"]
pid = 9999

[bridge.mmap]
file = "/tmp/custom_mb.bin"

[bridge.timeouts]
reconnect_base = 0.5
reconnect_max = 15.0
max_rx_pending = 256
rx_stall = 20.0
send = 8.0
close = 2.0
""".strip(),
                encoding="utf-8",
            )

            args = parse_bridge_args(["--config", str(cfg_path)])
            self.assertEqual(args.config, str(cfg_path))
            self.assertEqual(args.relay, "10.0.0.42:44444")
            self.assertEqual(args.room, "kanto-run")
            self.assertEqual(args.backend, "mmap")
            self.assertEqual(args.pid, 9999)
            self.assertEqual(args.process, "melonDS,desmume-cli")
            self.assertEqual(args.mmap_file, "/tmp/custom_mb.bin")
            self.assertEqual(args.poll_interval, 0.05)
            self.assertTrue(args.inspect)
            self.assertEqual(args.state_file, "/tmp/custom_state.json")
            self.assertTrue(args.verbose)
            self.assertEqual(args.reconnect_base, 0.5)
            self.assertEqual(args.reconnect_max, 15.0)
            self.assertEqual(args.max_rx_pending, 256)
            self.assertEqual(args.rx_stall_timeout, 20.0)
            self.assertEqual(args.send_timeout, 8.0)
            self.assertEqual(args.close_timeout, 2.0)

            overridden = parse_bridge_args(
                [
                    "--config",
                    str(cfg_path),
                    "--relay",
                    "127.0.0.1:43383",
                    "--room",
                    "override",
                    "--backend",
                    "procmem",
                    "--pid",
                    "1234",
                ]
            )
            self.assertEqual(overridden.relay, "127.0.0.1:43383")
            self.assertEqual(overridden.room, "override")
            self.assertEqual(overridden.backend, "procmem")
            self.assertEqual(overridden.pid, 1234)
            self.assertTrue(overridden.inspect)

    def test_ipv6_relay_host_and_port_formatting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "soullink.toml"
            cfg_path.write_text(
                """
[bridge]
relay_host = "::1"
relay_port = 43399
""".strip(),
                encoding="utf-8",
            )
            cfg = load_config(cfg_path)
            self.assertEqual(cfg.bridge.relay, "[::1]:43399")
            self.assertEqual(parse_relay_endpoint(cfg.bridge.relay), ("::1", 43399))

    def test_auto_discovery_env_var_and_no_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "soullink.toml"
            cfg_path.write_text("[relay]\nport = 45555\n", encoding="utf-8")

            # Auto-discovery from search_paths (isolated from developer SOULLINK_CONFIG)
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop(CONFIG_ENV_VAR, None)
                auto_cfg = load_config(search_paths=[cfg_path])
            self.assertEqual(auto_cfg.relay.port, 45555)
            self.assertEqual(auto_cfg.source_path, cfg_path)

            # Env var discovery
            with mock.patch.dict(os.environ, {CONFIG_ENV_VAR: str(cfg_path)}):
                env_args = parse_relay_args([])
                self.assertEqual(env_args.port, 45555)

                # --no-config bypasses env var and local files
                ignored = parse_relay_args(["--no-config"])
                self.assertIsNone(ignored.config)
                self.assertEqual(ignored.host, DEFAULT_RELAY_HOST)
                self.assertEqual(ignored.port, DEFAULT_RELAY_PORT)

    def test_validation_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does_not_exist.toml"
            with self.assertRaises(ConfigError):
                load_config(missing)

            cases = [
                ("unknown_root", "[unknown]\nfoo = 1\n"),
                ("unknown_relay_key", "[relay]\nunknown_opt = 1\n"),
                ("bad_port_type", "[relay]\nport = true\n"),
                ("bad_max_room_size", "[relay]\nmax_room_size = 1\n"),
                ("rooms_not_a_list", '[relay]\nrooms = "johto-duo"\n'),
                ("rooms_empty_code", '[relay]\nrooms = [" "]\n'),
                ("rooms_code_too_long", '[relay]\nrooms = ["0123456789abcdef"]\n'),
                ("tls_cert_without_key", '[relay]\ntls_cert = "cert.pem"\n'),
                ("tls_key_without_cert", '[relay]\ntls_key = "key.pem"\n'),
                ("bad_send_queue_size_top", "[relay]\nsend_queue_size = 2\n"),
                ("bad_send_queue_size_nested", "[relay.timeouts]\nsend_queue_size = 2\n"),
                ("inf_rx_stall_timeout", "[bridge.timeouts]\nrx_stall = inf\n"),
                ("nan_write_timeout", "[relay.timeouts]\nwrite = nan\n"),
                ("neg_inf_poll_interval", "[bridge]\npoll_interval = -inf\n"),
                ("both_relay_and_host", '[bridge]\nrelay = "127.0.0.1:43383"\nrelay_host = "127.0.0.1"\n'),
                ("tls_in_relay_host", '[bridge]\nrelay_host = "tls://example.com"\n'),
                ("bad_backend", '[bridge]\nbackend = "tcp"\n'),
                ("bad_room", '[bridge]\nroom = "0123456789abcdef"\n'),
                ("bad_reconnect_order", "[bridge.timeouts]\nreconnect_base = 5.0\nreconnect_max = 1.0\n"),
                ("invalid_toml", "[relay\nport = 1234\n"),
            ]
            for name, content in cases:
                with self.subTest(case=name):
                    path = Path(tmp) / f"{name}.toml"
                    path.write_text(content, encoding="utf-8")
                    with self.assertRaises(ConfigError):
                        load_config(path)

    def test_send_queue_size_minimum_three_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "min_queue.toml"
            cfg_path.write_text("[relay.timeouts]\nsend_queue_size = 3\n", encoding="utf-8")
            cfg = load_config(cfg_path)
            self.assertEqual(cfg.relay.send_queue_size, 3)

    def test_relay_rooms_allowlist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "rooms.toml"
            cfg_path.write_text('[relay]\nrooms = ["johto-duo", "kanto"]\n', encoding="utf-8")
            args = parse_relay_args(["--config", str(cfg_path)])
            self.assertEqual(args.rooms, {"johto-duo", "kanto"})
        self.assertEqual(parse_relay_args(["--no-config"]).rooms, frozenset())

    def test_relay_tls_is_optional_and_unreadable_certificate_is_rejected(self) -> None:
        self.assertIsNone(parse_relay_args(["--config", str(EXAMPLE_CONFIG_PATH)]).ssl_context)
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "tls.toml"
            cfg_path.write_text(
                '[relay]\ntls_cert = "/nonexistent/cert.pem"\ntls_key = "/nonexistent/key.pem"\n',
                encoding="utf-8",
            )
            with self.assertRaises(SystemExit):
                parse_relay_args(["--config", str(cfg_path)])

    def test_section_isolation_between_relay_and_bridge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_bridge = Path(tmp) / "bad_bridge.toml"
            bad_bridge.write_text(
                '[relay]\nport = 44445\n[bridge]\nroom = "0123456789abcdef"\nunknown = 1\n',
                encoding="utf-8",
            )
            relay_args = parse_relay_args(["--config", str(bad_bridge)])
            self.assertEqual(relay_args.port, 44445)

            bad_relay = Path(tmp) / "bad_relay.toml"
            bad_relay.write_text(
                '[relay]\nmax_room_size = 1\nunknown = 1\n[bridge]\nroom = "johto-duo"\n',
                encoding="utf-8",
            )
            bridge_args = parse_bridge_args(["--config", str(bad_relay)])
            self.assertEqual(bridge_args.room, "johto-duo")

    def test_cli_rejects_config_combined_with_no_config(self) -> None:
        with self.assertRaises(SystemExit):
            parse_relay_args(["--config", str(EXAMPLE_CONFIG_PATH), "--no-config"])
        with self.assertRaises(SystemExit):
            parse_bridge_args(["--config", str(EXAMPLE_CONFIG_PATH), "--no-config"])

    def test_rules_section_toml_cli_override_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "rules.toml"
            cfg_path.write_text(
                """
[bridge]
room = "rules-room"

[rules]
linked_encounters = true
delete_extra_route_catches = true
linked_party = true
""".strip(),
                encoding="utf-8",
            )
            cfg = load_config(cfg_path)
            self.assertTrue(cfg.rules.linked_encounters)
            self.assertTrue(cfg.rules.delete_extra_route_catches)
            self.assertTrue(cfg.rules.linked_party)

            args = parse_bridge_args(["--config", str(cfg_path)])
            self.assertTrue(args.linked_encounters)
            self.assertTrue(args.delete_extra_route_catches)
            self.assertTrue(args.linked_party)

            overridden = parse_bridge_args(
                [
                    "--config",
                    str(cfg_path),
                    "--no-linked-encounters",
                    "--no-delete-extra-route-catches",
                    "--no-linked-party",
                ]
            )
            self.assertFalse(overridden.linked_encounters)
            self.assertFalse(overridden.delete_extra_route_catches)
            self.assertFalse(overridden.linked_party)

            bad_rules = Path(tmp) / "bad_rules.toml"
            bad_rules.write_text("[rules]\nlinked_party = 1\n", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(bad_rules)

            unknown_rule = Path(tmp) / "unknown_rule.toml"
            unknown_rule.write_text("[rules]\nfoo = true\n", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(unknown_rule)

    def test_randomizer_section_and_cli_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "soullink.toml"
            cfg_path.write_text(
                """
[randomizer]
seed = "johto-2026"
sync_seed = false
similar_strength = true
min_catch_rate = false
ban_legendaries = true
ban_early_hazards = true
randomize_items = false
""",
                encoding="utf-8",
            )
            loaded = load_config(cfg_path)
            self.assertTrue(loaded.randomizer.configured)
            self.assertNotEqual(loaded.randomizer.seed, 0)
            self.assertFalse(loaded.randomizer.sync_seed)
            self.assertTrue(loaded.randomizer.similar_strength)
            self.assertFalse(loaded.randomizer.min_catch_rate)
            self.assertTrue(loaded.randomizer.ban_legendaries)
            self.assertTrue(loaded.randomizer.ban_early_hazards)
            self.assertFalse(loaded.randomizer.randomize_items)

            # Same string seed must always hash deterministically to the same u32
            loaded_again = load_config(cfg_path)
            self.assertEqual(loaded.randomizer.seed, loaded_again.randomizer.seed)

            # CLI overrides TOML values
            args = parse_bridge_args(
                [
                    "--config",
                    str(cfg_path),
                    "--randomizer-seed",
                    "0x1234ABCD",
                    "--randomizer-sync-seed",
                    "--no-randomizer-ban-legendaries",
                    "--randomizer-items",
                ]
            )
            self.assertTrue(args.randomizer_configured)
            self.assertEqual(args.randomizer_seed, 0x1234ABCD)
            self.assertTrue(args.randomizer_sync_seed)
            self.assertFalse(args.randomizer_ban_legendaries)
            self.assertTrue(args.randomizer_ban_early_hazards)
            self.assertTrue(args.randomizer_items)

            # Without [randomizer] or CLI flags, randomizer_configured stays False with defaults
            plain_args = parse_bridge_args(["--no-config"])
            self.assertFalse(plain_args.randomizer_configured)
            self.assertEqual(plain_args.randomizer_seed, 0)
            self.assertTrue(plain_args.randomizer_similar_strength)
            self.assertTrue(plain_args.randomizer_min_catch_rate)
            self.assertTrue(plain_args.randomizer_sync_seed)
            self.assertFalse(plain_args.randomizer_ban_legendaries)
            self.assertFalse(plain_args.randomizer_ban_early_hazards)
            self.assertTrue(plain_args.randomizer_items)

            # Zero-padded decimal strings parse as base-10 integers matching decimal/hex equivalents
            dec_args = parse_bridge_args(["--no-config", "--randomizer-seed", "0123"])
            hex_args = parse_bridge_args(["--no-config", "--randomizer-seed", "0x7b"])
            self.assertEqual(dec_args.randomizer_seed, 123)
            self.assertEqual(hex_args.randomizer_seed, 123)

            bad_rand = Path(tmp) / "bad_rand.toml"
            bad_rand.write_text("[randomizer]\nseed = -1\n", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(bad_rand)

            unknown_rand = Path(tmp) / "unknown_rand.toml"
            unknown_rand.write_text("[randomizer]\nfoo = true\n", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(unknown_rand)


if __name__ == "__main__":
    unittest.main()
