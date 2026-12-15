#!/usr/bin/env python3
"""Offline unit & regression tests for tools/linux/r3hd_docker_linux.py (G6-P207 / D-434).

Runs with zero Docker daemon required: verifies pinned Noble Dockerfile, runtime Dockerfile,
resource/network isolation defaults, ABI ceiling parser (including GLIBC_PRIVATE & over-ceiling
refusals), and CLI subcommand surface.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_docker_linux as D


class TestDockerLinuxTooling(unittest.TestCase):
    def test_dockerfiles_present_and_pinned(self):
        df = (D.DOCKER_DIR / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("ubuntu@sha256:78d4744ead1f5b19b04d0df558ab182a5300903900755e515b2ca4d10eb2044d", df)
        self.assertIn("clang-19", df)
        self.assertIn("g++-13", df)
        self.assertIn("--gcc-install-dir=/usr/lib/gcc/x86_64-linux-gnu/13", df)
        rt = (D.DOCKER_DIR / "Dockerfile.runtime").read_text(encoding="utf-8")
        self.assertIn("FROM r3hd-noble:24.04", rt)
        self.assertIn("xvfb", rt)
        self.assertIn("mesa-vulkan-drivers", rt)

    def test_docker_run_caps_and_network_isolation(self):
        cmd = D.build_docker_run_cmd("echo hi")
        self.assertIn("--network=none", cmd)
        self.assertIn("--cpus=4", cmd)
        self.assertIn("--memory=12g", cmd)
        self.assertIn("r3hd-noble-work:/work", cmd)

    def test_abi_ceilings_pass_and_refuse(self):
        good = (
            "0x0000: Name: GLIBC_2.38\n"
            "0x0010: Name: GLIBCXX_3.4.32\n"
            " 0x0000000000000001 (NEEDED) Shared library: [libc.so.6]\n"
        )
        row = D.parse_abi_ceilings(good)
        self.assertEqual(row["GLIBC"], "2.38")
        self.assertEqual(row["GLIBCXX"], "3.4.32")
        self.assertEqual(row["needed"], ["libc.so.6"])

        with self.assertRaises(RuntimeError):
            D.parse_abi_ceilings("Name: GLIBC_2.40\n")
        with self.assertRaises(RuntimeError):
            D.parse_abi_ceilings("Name: GLIBCXX_3.4.34\n")
        with self.assertRaises(RuntimeError):
            D.parse_abi_ceilings("Name: GLIBC_PRIVATE\n")

    def test_cli_subcommands(self):
        p = D.build_parser()
        for sub in ("doctor", "image", "sync", "sdk", "game", "test", "lgpl", "abi", "package", "export", "runtime-smoke", "prune", "all"):
            ns = p.parse_args([sub])
            self.assertEqual(ns.cmd, sub)
            self.assertEqual(ns.cpus, "4")
            self.assertEqual(ns.memory, "12g")


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestDockerLinuxTooling)
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    if res.wasSuccessful():
        print(f"R3HD_DOCKER_LINUX_TEST PASS checks={res.testsRun}")
        raise SystemExit(0)
    raise SystemExit(1)
