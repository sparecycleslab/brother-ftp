# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Spare Cycles Lab <sparecycleslab@gmail.com>
# Author: Spare Cycles Lab <sparecycleslab@gmail.com>
"""Unprivileged tests for brother-ftp (stdlib unittest). Run:  python3 -m unittest -v tests/test_brother_ftp.py

Set VSFTPD_BIN=/path/to/vsftpd to additionally let the real vsftpd binary parse
the rendered vsftpd.conf (it stops at "must be started as root" if all options are valid).
"""
import contextlib
import difflib
import fcntl
import getpass
import grp
import io
import importlib.machinery
import importlib.util
import ipaddress
import json
import os
import pwd
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
_loader = importlib.machinery.SourceFileLoader("brother_ftp", os.path.join(ROOT, "brother-ftp"))
_spec = importlib.util.spec_from_loader("brother_ftp", _loader)
bf = importlib.util.module_from_spec(_spec)
_loader.exec_module(bf)

# The shipped example, and the fixture most tests use: the example with its
# placeholders and "auto" values filled in (a test LAN, not anybody's real one).
with open(os.path.join(ROOT, "config.example.toml")) as fh:
    SHIPPED = fh.read()
TEST_MAC = "02:00:00:00:00:01"
EXAMPLE = SHIPPED
for _sec, _key, _val in (("scanner", "mac", TEST_MAC), ("scanner", "ip", "192.0.2.20"),
                         ("server", "interface", "eth0"), ("server", "ip", "192.0.2.10"),
                         ("delivery", "owner", "alice")):
    EXAMPLE = bf.set_toml_value(EXAMPLE, _sec, _key, _val)
EXAMPLE = EXAMPLE.replace("cert_names = []", 'cert_names = ["pc.example.invalid", "pc.local"]')


def cfg_from(text, **over):
    raw = tomllib.loads(text)
    for dotted, val in over.items():
        sec, key = dotted.split("__")
        raw.setdefault(sec, {})[key] = val
    return bf.Cfg(bf.validate(raw), "test.toml")


ME = getpass.getuser()

# All option names accepted by Ubuntu's vsftpd 3.0.5-0ubuntu3.x (parseconf.c of the
# Ubuntu source package; cross-checked against the binary). E.g. reverse_lookup_enable
# (Fedora-only) and ssl_tlsv1_2 (man-page spelling) are NOT accepted.
VSFTPD_305_OPTIONS = {
    "accept_timeout", "allow_anon_ssl", "allow_writeable_chroot", "anon_max_rate",
    "anon_mkdir_write_enable", "anon_other_write_enable", "anon_root", "anon_umask",
    "anon_upload_enable", "anon_world_readable_only", "anonymous_enable", "ascii_download_enable",
    "ascii_upload_enable", "async_abor_enable", "background", "banned_email_file", "banner_file",
    "ca_certs_file", "check_shell", "chmod_enable", "chown_upload_mode", "chown_uploads",
    "chown_username", "chroot_list_enable", "chroot_list_file", "chroot_local_user",
    "cmds_allowed", "cmds_denied", "connect_from_port_20", "connect_timeout",
    "data_connection_timeout", "debug_ssl", "delay_failed_login", "delay_successful_login",
    "delete_failed_uploads", "deny_email_enable", "deny_file", "dirlist_enable",
    "dirmessage_enable", "download_enable", "dsa_cert_file", "dsa_private_key_file",
    "dual_log_enable", "email_password_file", "file_open_mode", "force_anon_data_ssl",
    "force_anon_logins_ssl", "force_dot_files", "force_local_data_ssl", "force_local_logins_ssl",
    "ftp_data_port", "ftp_enable", "ftp_username", "ftpd_banner", "guest_enable", "guest_username",
    "hide_file", "hide_ids", "http_enable", "idle_session_timeout", "implicit_ssl", "isolate",
    "isolate_network", "listen", "listen_address", "listen_address6", "listen_ipv6", "listen_port",
    "local_enable", "local_max_rate", "local_root", "local_umask", "lock_upload_files",
    "log_ftp_protocol", "ls_recurse_enable", "max_clients", "max_login_fails", "max_per_ip",
    "mdtm_write", "message_file", "no_anon_password", "no_log_lock", "nopriv_user",
    "one_process_model", "pam_service_name", "passwd_chroot_enable", "pasv_addr_resolve",
    "pasv_address", "pasv_enable", "pasv_max_port", "pasv_min_port", "pasv_promiscuous",
    "port_enable", "port_promiscuous", "ptrace_sandbox", "require_cert", "require_ssl_reuse",
    "rsa_cert_file", "rsa_private_key_file", "run_as_launching_user", "seccomp_sandbox",
    "secure_chroot_dir", "secure_email_list_enable", "session_support", "setproctitle_enable",
    "ssl_ciphers", "ssl_enable", "ssl_request_cert", "ssl_sni_hostname", "ssl_sslv2", "ssl_sslv3",
    "ssl_tlsv1", "ssl_tlsv11", "ssl_tlsv12", "ssl_tlsv13", "strict_ssl_read_eof",
    "strict_ssl_write_shutdown", "syslog_enable", "tcp_wrappers", "text_userdb_names",
    "tilde_user_enable", "trans_chunk_size", "use_localtime", "use_sendfile", "user_config_dir",
    "user_sub_token", "userlist_deny", "userlist_enable", "userlist_file", "validate_cert",
    "virtual_use_local_privs", "vsftpd_log_file", "write_enable", "xferlog_enable", "xferlog_file",
    "xferlog_std_format",
}


class ConfigTests(unittest.TestCase):
    def test_example_is_valid(self):
        c = cfg_from(EXAMPLE)
        self.assertEqual(c.scanner["mac"], TEST_MAC)
        self.assertEqual(c.delivery["dest"], "~/Downloads")

    def test_shipped_example(self):
        """config.example.toml is valid, generic, and install refuses its placeholders."""
        c = cfg_from(SHIPPED)
        self.assertEqual((c.scanner["ip"], c.server["ip"], c.server["interface"]), ("auto", "auto", "auto"))
        self.assertEqual(c.server["cert_names"], [])
        self.assertEqual(sorted(bf.example_values_left(c)), ["delivery.owner", "scanner.mac"])
        self.assertEqual(bf.example_values_left(cfg_from(EXAMPLE)), [])
        self.assertEqual(c.scanner["hostname"], "")
        self.assertIsNone(re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", SHIPPED))      # no site-specific IPs
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stderr(buf), \
                mock.patch.object(bf, "need_root"), mock.patch.object(bf, "DEFAULT_CONFIG", d + "/none.toml"), \
                mock.patch.object(bf, "detect", side_effect=AssertionError("must refuse before detecting")):
            with self.assertRaises(SystemExit):
                bf.cmd_install(mock.Mock(config=os.path.join(ROOT, "config.example.toml"),
                                         replace_config=False, rotate_password=False))
        self.assertIn("example values", buf.getvalue())

    def bad(self, **over):
        with self.assertRaises(bf.ConfigError):
            cfg_from(EXAMPLE, **over)

    def test_rejects(self):
        self.bad(scanner__ip="8.8.8.8")                    # public
        self.bad(scanner__ip="192.0.2.300")
        self.bad(scanner__ip="192.0.2.10")              # == server
        self.bad(scanner__mac="02:00:00:00:00")
        self.bad(server__interface="eth0; rm")
        self.bad(ftp__extra_commands=["RETR"])             # would allow reading
        self.bad(ftp__extra_commands=["DELE"])
        self.bad(ftp__extra_commands=["APPE"])
        self.bad(ftp__pasv_min=50000, ftp__pasv_max=50200)
        self.bad(ftp__port=50005)                          # inside passive range
        self.bad(delivery__dest="~/../etc")
        self.bad(delivery__dest="~/a;rm")
        self.bad(delivery__owner="root")
        self.bad(server__cert_names=["evil name"])
        self.bad(delivery__mover_trigger="cron")
        self.bad(delivery__reject_max_mb=-1)
        self.bad(ftp__require_ssl_reuse="yes")             # wrong type
        with self.assertRaises(bf.ConfigError):
            bf.validate(tomllib.loads(EXAMPLE + "\n[ftp2]\nx=1\n"))
        with self.assertRaises(bf.ConfigError):
            bf.validate(tomllib.loads(EXAMPLE.replace("port       = 21", "port       = 21\nprot = 1")))

    def test_inbox_vs_file_size(self):
        self.bad(ftp__inbox_size="100M")                   # < max_file_mb (200)
        self.bad(ftp__inbox_size="8M")
        self.bad(ftp__inbox_size="1T")
        cfg_from(EXAMPLE, ftp__inbox_size="200M")          # exactly one max-size file fits
        self.assertEqual(bf.size_bytes("512M"), 512 * 1024 * 1024)
        self.assertEqual(bf.size_bytes("1g"), 1024 ** 3)
        self.assertEqual(bf.size_bytes("300000k"), 300000 * 1024)
        self.assertEqual(bf.vsftpd_memory_max(cfg_from(EXAMPLE)), 512 + 64)
        self.assertEqual(bf.vsftpd_memory_max(cfg_from(EXAMPLE, ftp__inbox_size="1G")), 1024 + 64)

    def test_rotate_cert_notice(self):
        off = cfg_from(EXAMPLE)
        on = cfg_from(EXAMPLE, tls__keep_ca_key=True)
        self.assertIsNone(bf.rotate_cert_notice(off, True, False))      # --new-ca: user asked for it
        self.assertIsNone(bf.rotate_cert_notice(on, False, True))       # key there: CA reused
        self.assertIn("keep_ca_key = false", bf.rotate_cert_notice(off, False, False))
        msg = bf.rotate_cert_notice(on, False, False)
        self.assertIn("missing", msg)
        self.assertNotIn("keep_ca_key = false", msg)

    def test_inbox_size_vs_ram(self):
        orig = bf.mem_total_bytes
        try:
            bf.mem_total_bytes = lambda: 1024 * bf.MIB          # 1 GiB machine
            self.bad(ftp__inbox_size="512M")                     # 512+64 > 512
            cfg_from(EXAMPLE, ftp__inbox_size="448M")             # 448+64 = 512: fits exactly
            bf.mem_total_bytes = lambda: None                    # unknown: no RAM check
            cfg_from(EXAMPLE, ftp__inbox_size="8G", delivery__max_file_mb=200)
        finally:
            bf.mem_total_bytes = orig
        self.assertGreater(bf.mem_total_bytes(), 0)

    def test_set_toml_value_keeps_comments(self):
        new = bf.set_toml_value(EXAMPLE, "scanner", "ip", "192.0.2.42")
        new = bf.set_toml_value(new, "server", "ip", "192.0.2.77")
        self.assertEqual(tomllib.loads(new)["scanner"]["ip"], "192.0.2.42")
        self.assertEqual(tomllib.loads(new)["server"]["ip"], "192.0.2.77")
        # only the two ip lines differ
        diff = [(a, b) for a, b in zip(EXAMPLE.splitlines(), new.splitlines()) if a != b]
        self.assertEqual(len(diff), 2)
        self.assertTrue(all("#" in b for a, b in diff if "#" in a))
        self.assertEqual(len(EXAMPLE.splitlines()), len(new.splitlines()))


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.cfg = cfg_from(EXAMPLE, delivery__owner=ME)

    def test_render_complete(self):
        files = bf.render_all(self.cfg, 998, 998)
        for path, (content, mode) in files.items():
            self.assertNotRegex(content, r"@[A-Z0-9_]+@", path)
        conf = files[bf.ETC + "/vsftpd.conf"][0]
        kv = dict(l.split("=", 1) for l in conf.splitlines() if l and not l.startswith("#"))
        self.assertEqual(kv["listen_address"], "192.0.2.10")
        self.assertEqual(kv["download_enable"], "NO")
        self.assertEqual(kv["dirlist_enable"], "NO")
        # every option must exist in Ubuntu's vsftpd 3.0.5 (unknown ones make it refuse to start)
        unknown = sorted(set(kv) - VSFTPD_305_OPTIONS)
        self.assertEqual(unknown, [], f"options unknown to vsftpd 3.0.5: {unknown}")
        self.assertEqual(kv["force_local_logins_ssl"], "YES")
        # vsftpd's seccomp sandbox kills the TLS handshake with SIGSYS under OpenSSL 3 (Ubuntu
        # 24.04); it must stay off, and the systemd syscall filter must stay on instead.
        self.assertEqual(kv["seccomp_sandbox"], "NO")
        self.assertNotIn("RETR", kv["cmds_allowed"].split(","))
        for line in conf.splitlines():   # vsftpd has no inline comments / spaces around '='
            if line and not line.startswith("#"):
                self.assertRegex(line, r"^[a-z0-9_]+=\S*$")
        # only persistent config files; no systemd unit file anywhere
        self.assertEqual(sorted(files), sorted([bf.ETC + "/vsftpd.conf", bf.ETC + "/user_list",
                                                "/etc/pam.d/brother-scan-ftp", bf.SSHD_SNIPPET]))
        self.assertFalse(any("systemd" in p for p in files))

    def plan(self, cfg=None):
        return bf.start_plan(cfg or self.cfg, 998, 997)

    @staticmethod
    def props(argv):
        return [a[len("--property="):] for a in argv if a.startswith("--property=")]

    def test_start_plan_vsftpd(self):
        plan = self.plan()
        ftp_props = next(self.props(a) for a in plan if a[0] == "systemd-run" and any("vsftpd" in x for x in a))
        self.assertIn("SystemCallFilter=@system-service chroot", ftp_props)
        self.assertIn("SystemCallErrorNumber=EPERM", ftp_props)
        self.assertEqual([a[0] for a in plan], ["install", "install", "mount", "systemd-run", "systemd-run"])
        mount = plan[2]
        self.assertEqual(mount[-1], bf.INBOX)
        opts = mount[mount.index("-o") + 1].split(",")
        for o in ("nosuid", "nodev", "noexec", "mode=2770", "uid=998", "gid=997", "size=512M", "nr_inodes=1024"):
            self.assertIn(o, opts)
        ftp = plan[4]
        self.assertIn("--unit=brother-scan-ftp.service", ftp)
        self.assertEqual(ftp[-3:], ["--", "/usr/sbin/vsftpd", bf.ETC + "/vsftpd.conf"])
        p = self.props(ftp)
        self.assertEqual([x for x in p if x.startswith("IPAddressAllow=")], ["IPAddressAllow=192.0.2.20"])
        for want in ("IPAddressDeny=any", "ProtectSystem=strict", "ProtectHome=yes", "NoNewPrivileges=yes",
                     "ReadWritePaths=" + bf.INBOX, "RequiresMountsFor=" + bf.INBOX,
                     "CapabilityBoundingSet=CAP_NET_BIND_SERVICE CAP_SETUID CAP_SETGID CAP_SYS_CHROOT",
                     "RestrictAddressFamilies=AF_INET AF_UNIX", "SystemCallFilter=@system-service chroot",
                     "MemoryDenyWriteExecute=yes", "TasksMax=64", "MemoryMax=576M"):
            self.assertIn(want, p)
        self.assertFalse(any(x.startswith(("WantedBy", "Install", "Alias")) for x in p))

    def test_start_plan_mover_path(self):
        mover = self.plan()[3]
        self.assertIn("--path-property=DirectoryNotEmpty=" + bf.INBOX, mover)
        self.assertIn("--property=Type=oneshot", mover)
        p = self.props(mover)
        home = os.path.expanduser("~" + ME)
        self.assertIn("BindPaths=" + home + "/Downloads", p)
        self.assertIn("ProtectHome=tmpfs", p)
        self.assertIn("PrivateNetwork=yes", p)
        self.assertIn("Environment=REJECT_MAX_KB=524288", p)
        self.assertIn("CapabilityBoundingSet=", p)
        self.assertIn("User=" + ME, p)
        self.assertIn("SupplementaryGroups=scanftp", p)
        self.assertEqual(mover[-2:], ["--", bf.LIBDIR + "/libexec/mover"])

    def test_start_plan_mover_poll(self):
        mover = self.plan(cfg_from(EXAMPLE, delivery__owner=ME, delivery__mover_trigger="poll"))[3]
        self.assertFalse(any(a.startswith("--path-property") for a in mover))
        self.assertIn("--property=Environment=WATCH=1", mover)
        self.assertIn("--property=Type=simple", mover)

    def test_park_plan(self):
        """`stop` parks leftovers by running the sandboxed mover as the owner (PARK=1), not as root."""
        park = bf.park_plan(self.cfg, 998, 997)
        self.assertEqual(park[:4], ["systemd-run", "--quiet", "--wait", "--collect"])
        self.assertIn("--unit=" + bf.PARK_UNIT, park)
        self.assertEqual(park[-2:], ["--", bf.LIBDIR + "/libexec/mover"])
        p = self.props(park)
        for want in ("Environment=PARK=1", "Type=oneshot", "User=" + ME, "SupplementaryGroups=scanftp",
                     "Environment=REJECT_MAX_KB=524288", "Environment=REJECT_MAX_FILES=1000",
                     "ProtectSystem=strict", "PrivateNetwork=yes", "CapabilityBoundingSet=",
                     "ReadWritePaths=" + bf.INBOX + " " + bf.REJECT):
            self.assertIn(want, p)
        # same sandbox as the normal mover, apart from its own description/timeout
        mover = [x for x in self.props(self.plan()[3]) if not x.startswith(("Description=", "TimeoutStartSec="))]
        self.assertEqual([x for x in p if x in mover], mover)
        self.assertEqual(sum(x.startswith("TimeoutStartSec=") for x in p), 1)
        self.assertIn(bf.PARK_UNIT, bf.all_runtime_units())

    def test_min_free_mb(self):
        self.assertIn("Environment=MIN_FREE_KB=2097152", self.props(self.plan()[3]))
        c = cfg_from(EXAMPLE, delivery__owner=ME, delivery__min_free_mb=0)
        self.assertIn("Environment=MIN_FREE_KB=0", self.props(self.plan(c)[3]))
        for bad in (-1, 10_000_001):
            with self.assertRaises(bf.ConfigError):
                cfg_from(EXAMPLE, delivery__owner=ME, delivery__min_free_mb=bad)

    def test_reject_max_files(self):
        self.assertEqual(self.cfg.delivery["reject_max_files"], 1000)
        c = cfg_from(EXAMPLE, delivery__owner=ME, delivery__reject_max_files=7)
        self.assertIn("Environment=REJECT_MAX_FILES=7", self.props(self.plan(c)[3]))
        for bad in (-1, 100001, "5"):
            with self.assertRaises(bf.ConfigError):
                cfg_from(EXAMPLE, delivery__owner=ME, delivery__reject_max_files=bad)

    def test_render_command(self):
        with tempfile.TemporaryDirectory() as d:
            conf = os.path.join(d, "config.toml")
            with open(conf, "w") as fh:
                fh.write(bf.set_toml_value(EXAMPLE, "delivery", "owner", ME))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bf.main(["render", "-c", conf, "--out", d + "/out"]), 0)
            with open(d + "/out/start-plan.sh") as fh:
                plan = fh.read()
            self.assertIn("systemd-run", plan)
            self.assertIn("/usr/sbin/vsftpd", plan)
            for rel in ("etc/brother-scan-ftp/vsftpd.conf", "etc/brother-scan-ftp/user_list",
                        "etc/pam.d/brother-scan-ftp"):
                self.assertTrue(os.path.isfile(os.path.join(d, "out", rel)), rel)

    def test_props_are_wellformed(self):
        subs = bf.substitutions(self.cfg, 998, 997)
        for name in ("brother-scan-ftp.props.in", "brother-scan-mover.props.in"):
            for line in bf.read_props(name, subs):
                self.assertRegex(line, r"^[A-Z][A-Za-z]+=")
                self.assertNotRegex(line, r"@[A-Z0-9_]+@")

    def test_extra_commands(self):
        f = bf.render_all(cfg_from(EXAMPLE, delivery__owner=ME, ftp__extra_commands=["size"]))
        self.assertIn(",SIZE", f[bf.ETC + "/vsftpd.conf"][0])

    @unittest.skipUnless(os.environ.get("VSFTPD_BIN"), "VSFTPD_BIN not set")
    def test_real_vsftpd_parses(self):
        conf = bf.render_all(self.cfg)[bf.ETC + "/vsftpd.conf"][0]
        with tempfile.TemporaryDirectory() as d:
            p, out = os.path.join(d, "v.conf"), os.path.join(d, "out")
            with open(p, "w") as fh:
                fh.write(conf)
            open(out, "w").close()
            with open(out, "r+") as fh:
                subprocess.run([os.environ["VSFTPD_BIN"], p], stdin=fh, timeout=5)
            with open(out) as fh:
                msg = fh.read()
        self.assertIn("must be started as root", msg, msg)


class StartGateTests(unittest.TestCase):
    """ip_gate(): what `start` does with the detection result."""

    def gate(self, det, **kw):
        cfg = cfg_from(EXAMPLE, delivery__owner=ME)
        calls = []
        saved = (bf.detect, bf.apply_ip_changes)
        bf.detect = lambda c: dict({"notes": [], "errors": []}, **det)
        bf.apply_ip_changes = lambda c, ch, d: calls.append(ch) or "UPDATED"
        try:
            return bf.ip_gate(cfg, **kw), calls
        finally:
            bf.detect, bf.apply_ip_changes = saved

    def test_ok(self):
        r, calls = self.gate({"server_ip": "192.0.2.10", "scanner_ip": "192.0.2.20"})
        self.assertEqual(r.scanner["ip"], "192.0.2.20")
        self.assertEqual(calls, [])

    def test_change_refuses(self):
        with self.assertRaises(SystemExit) as e:
            self.gate({"server_ip": "192.0.2.10", "scanner_ip": "192.0.2.50"})
        self.assertEqual(e.exception.code, bf.EXIT_CHANGED)
        with self.assertRaises(SystemExit):
            self.gate({"server_ip": "192.0.2.99", "scanner_ip": "192.0.2.20"})

    def test_change_with_flag_applies(self):
        r, calls = self.gate({"server_ip": "192.0.2.10", "scanner_ip": "192.0.2.50"}, update_ip=True)
        self.assertEqual(r, "UPDATED")
        self.assertEqual(calls, [{("scanner", "ip"): "192.0.2.50"}])

    def test_unverified_scanner(self):
        det = {"server_ip": "192.0.2.10", "scanner_ip": None, "errors": ["no answer"]}
        with self.assertRaises(SystemExit):
            self.gate(det)
        r, calls = self.gate(det, skip_scanner_check=True)
        self.assertEqual((r.scanner["ip"], calls), ("192.0.2.20", []))
        with self.assertRaises(SystemExit):     # the flag never excuses a server change
            self.gate(dict(det, server_ip="192.0.2.99"), skip_scanner_check=True)

    def test_no_server(self):
        with self.assertRaises(SystemExit):
            self.gate({"server_ip": None, "scanner_ip": "192.0.2.20", "errors": ["no ip"]},
                      update_ip=True, skip_scanner_check=True)


class DetectTests(unittest.TestCase):
    """detect() with the system lookups replaced by fakes."""
    MAC = TEST_MAC

    def run_detect(self, neigh, mdns, alive, cfg_over=None, addrs=("192.0.2.10/24",)):
        cfg = cfg_from(EXAMPLE, **(cfg_over or {}))
        saved = (bf.iface_ipv4, bf.neighbours, bf.mdns_lookup, bf.tcp_probe)
        bf.iface_ipv4 = lambda i: [ipaddress.IPv4Interface(a) for a in addrs] if i == "eth0" else []
        bf.neighbours = lambda i: dict(neigh)
        bf.mdns_lookup = lambda h: mdns
        bf.tcp_probe = lambda ip, ports, timeout=2.0: 631 if ip in alive else None
        try:
            return bf.detect(cfg)
        finally:
            bf.iface_ipv4, bf.neighbours, bf.mdns_lookup, bf.tcp_probe = saved

    def test_unchanged(self):
        d = self.run_detect({"192.0.2.20": self.MAC}, "192.0.2.20", {"192.0.2.20"})
        self.assertEqual((d["scanner_ip"], d["server_ip"], d["errors"]), ("192.0.2.20", "192.0.2.10", []))

    def test_scanner_moved(self):
        d = self.run_detect({"192.0.2.20": self.MAC, "192.0.2.66": self.MAC}, "192.0.2.66", {"192.0.2.66"})
        self.assertEqual(d["scanner_ip"], "192.0.2.66")

    def test_old_ip_taken_by_other_device(self):
        # someone else now answers on .20 (different MAC) -> must not be accepted
        d = self.run_detect({"192.0.2.20": "aa:bb:cc:dd:ee:ff", "192.0.2.66": self.MAC},
                            None, {"192.0.2.20", "192.0.2.66"})
        self.assertEqual(d["scanner_ip"], "192.0.2.66")

    def test_mdns_spoof_rejected(self):
        d = self.run_detect({"192.0.2.99": "aa:bb:cc:dd:ee:ff"}, "192.0.2.99", {"192.0.2.99"})
        self.assertIsNone(d["scanner_ip"])
        self.assertTrue(d["errors"])

    def test_stale_arp_but_no_answer(self):
        d = self.run_detect({"192.0.2.20": self.MAC}, None, set())
        self.assertIsNone(d["scanner_ip"])

    def test_ambiguous(self):
        d = self.run_detect({"192.0.2.20": self.MAC, "192.0.2.66": self.MAC}, None,
                            {"192.0.2.20", "192.0.2.66"})
        self.assertIsNone(d["scanner_ip"])
        self.assertIn("several", d["errors"][0])

    def test_outside_subnet_ignored(self):
        d = self.run_detect({"198.51.100.5": self.MAC}, "198.51.100.5", {"198.51.100.5"})
        self.assertIsNone(d["scanner_ip"])

    def test_own_address_ignored(self):
        # an mDNS answer pointing at this PC itself is never taken as the scanner
        d = self.run_detect({"192.0.2.10": self.MAC}, "192.0.2.10", {"192.0.2.10"})
        self.assertIsNone(d["scanner_ip"])
        self.assertTrue(any("this PC's own address" in n for n in d["notes"]), d["notes"])

    def test_server_moved(self):
        d = self.run_detect({"192.0.2.20": self.MAC}, None, {"192.0.2.20"}, addrs=("192.0.2.150/24",))
        self.assertEqual(d["server_ip"], "192.0.2.150")

    def test_interface_auto(self):
        """interface = "auto" takes the (single) IPv4 default-route interface."""
        with mock.patch.object(bf, "_cmd_json", return_value=[{"dst": "default", "dev": "eth0"}]):
            d = self.run_detect({"192.0.2.20": self.MAC}, None, {"192.0.2.20"},
                                cfg_over={"server__interface": "auto"})
        self.assertEqual((d["iface"], d["server_ip"], d["scanner_ip"]), ("eth0", "192.0.2.10", "192.0.2.20"))
        two = [{"dst": "default", "dev": "eth0"}, {"dst": "default", "dev": "wlan0"}]
        for routes in ([], two):
            with mock.patch.object(bf, "_cmd_json", return_value=routes):
                d = self.run_detect({}, None, set(), cfg_over={"server__interface": "auto"})
            self.assertIsNone(d["server_ip"])
            self.assertIn("default route", d["errors"][0])

    def test_server_ambiguous(self):
        d = self.run_detect({}, None, set(), addrs=("192.0.2.150/24", "192.0.2.151/24"))
        self.assertIsNone(d["server_ip"])


class DetectWritesConfigTests(unittest.TestCase):
    """`detect` writes verified values into the local config.toml, and only there."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.conf = os.path.join(self.d, "config.toml")
        text = bf.set_toml_value(SHIPPED, "scanner", "mac", TEST_MAC)    # owner stays a placeholder
        with open(self.conf, "w") as fh:
            fh.write(text)
        os.chmod(self.conf, 0o644)
        self.original = text
        self.saved = bf.detect, bf.DEFAULT_CONFIG, bf.DRY
        bf.DEFAULT_CONFIG = os.path.join(self.d, "etc-config.toml")
        bf.detect = lambda cfg: {"iface": "eth0", "server_ip": "192.0.2.10", "server_net": "192.0.2.0/24",
                                 "scanner_ip": "192.0.2.20", "notes": [], "errors": []}

    def tearDown(self):
        bf.detect, bf.DEFAULT_CONFIG, bf.DRY = self.saved
        subprocess.run(["rm", "-rf", self.d])

    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = bf.main(list(args))
        return rc, out.getvalue() + err.getvalue()

    def read(self, path=None):
        with open(path or self.conf) as fh:
            return fh.read()

    def test_writes_ips_and_owner(self):
        rc, out = self.main("detect", "-c", self.conf)
        self.assertEqual(rc, 0, out)
        new = tomllib.loads(self.read())
        self.assertEqual((new["scanner"]["ip"], new["server"]["ip"]), ("192.0.2.20", "192.0.2.10"))
        self.assertEqual(new["delivery"]["owner"], bf.login_user())
        self.assertEqual(new["scanner"]["mac"], TEST_MAC)
        self.assertEqual(new["server"]["interface"], "auto")            # "auto" stays a setting
        self.assertEqual(stat_mode(self.conf), 0o600)
        self.assertEqual(self.read(self.conf + ".bak"), self.original)
        self.assertEqual(stat_mode(self.conf + ".bak"), 0o600)
        self.assertIn('+ip       = "192.0.2.20"', out)                     # the diff is shown
        # comments survive: only the changed lines differ
        changed = [l for l in difflib.ndiff(self.original.splitlines(), self.read().splitlines()) if l[:1] in "+-"]
        self.assertEqual(len(changed), 6, changed)
        rc, out = self.main("detect", "-c", self.conf)                   # second run: nothing to do
        self.assertIn("up to date", out)

    def test_no_write_and_dry_run(self):
        self.main("detect", "-c", self.conf, "--no-write")
        self.main("detect", "-c", self.conf, "--dry-run")
        self.assertEqual(self.read(), self.original)
        self.assertFalse(os.path.exists(self.conf + ".bak"))

    def test_partial_detection_writes_only_verified(self):
        bf.detect = lambda cfg: {"iface": "eth0", "server_ip": "192.0.2.10", "server_net": "192.0.2.0/24",
                                 "scanner_ip": None, "notes": [], "errors": ["scanner not found"]}
        rc, _ = self.main("detect", "-c", self.conf)
        self.assertEqual(rc, 1)
        new = tomllib.loads(self.read())
        self.assertEqual((new["scanner"]["ip"], new["server"]["ip"]), ("auto", "192.0.2.10"))

    def test_never_writes_example_or_installed_config(self):
        for name in ("config.example.toml", "etc-config.toml"):
            path = os.path.join(self.d, name)
            with open(path, "w") as fh:
                fh.write(self.original)
            rc, out = self.main("detect", "-c", path)
            self.assertEqual(self.read(path), self.original, name)
            self.assertIn("not changed", out)
            with self.assertRaises(bf.ConfigError):
                bf.write_local_config(path, {("server", "ip"): "192.0.2.10"})

    def test_refuses_symlink_and_invalid_value(self):
        link = os.path.join(self.d, "link.toml")
        os.symlink(self.conf, link)
        with self.assertRaises(bf.ConfigError):
            bf.write_local_config(link, {("server", "ip"): "192.0.2.10"})
        with self.assertRaises(bf.ConfigError):
            bf.write_local_config(self.conf, {("server", "ip"): "8.8.8.8"})   # not a LAN address
        self.assertEqual(self.read(), self.original)


def stat_mode(path):
    """Permission bits of path."""
    return os.stat(path).st_mode & 0o777


class CertTests(unittest.TestCase):
    def test_wanted_sans(self):
        c = cfg_from(EXAMPLE)
        self.assertEqual(bf.wanted_sans(c), {"IP:192.0.2.10", "DNS:pc.example.invalid", "DNS:pc.local"})


class CertIssueTests(unittest.TestCase):
    """Real openssl, files in a temp dir instead of /etc (ownership changes stubbed out)."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.saved = (bf.TLS, bf.CA_DIR, bf.write_file, bf.ensure_dir)
        bf.TLS, bf.CA_DIR = self.d + "/tls", self.d + "/tls/ca"

        def wf(path, content, mode=0o644, owner="root", group="root"):
            data = content.encode() if isinstance(content, str) else content
            with open(path, "wb") as fh:
                fh.write(data)
            os.chmod(path, mode)
            return True

        def ed(path, mode, owner="root", group="root"):
            os.makedirs(path, exist_ok=True)
            os.chmod(path, mode)
        bf.write_file, bf.ensure_dir = wf, ed

    def tearDown(self):
        bf.TLS, bf.CA_DIR, bf.write_file, bf.ensure_dir = self.saved
        subprocess.run(["rm", "-rf", self.d])

    def verify(self, ip):
        return subprocess.run(["openssl", "verify", "-CAfile", bf.TLS + "/brother-import-ca.crt", "-verify_ip", ip,
                               "-purpose", "sslserver", bf.TLS + "/server.crt"], capture_output=True).returncode == 0

    def test_ip_change_keeps_ca(self):
        c1 = cfg_from(EXAMPLE, tls__key_bits=2048, tls__keep_ca_key=True)
        self.assertEqual(bf.ensure_cert(c1), "ca")
        fp1 = bf.ca_fingerprint()
        self.assertTrue(os.path.exists(bf.CA_DIR + "/ca.key"))
        self.assertEqual(bf.ensure_cert(c1), "none")                 # idempotent
        c2 = cfg_from(EXAMPLE, tls__key_bits=2048, tls__keep_ca_key=True, server__ip="192.0.2.150")
        self.assertEqual(bf.ensure_cert(c2), "server")               # same CA, new server cert
        self.assertEqual(bf.ca_fingerprint(), fp1)
        self.assertTrue(self.verify("192.0.2.150"))
        self.assertFalse(self.verify("192.0.2.10"))
        self.assertEqual(bf.cert_sans(bf.TLS + "/server.crt"), bf.wanted_sans(c2))
        self.assertEqual(os.listdir(bf.CA_DIR), ["ca.key"])          # no work dirs left behind
        self.assertEqual(os.stat(bf.TLS + "/server.key").st_mode & 0o777, 0o600)

    def test_throwaway_ca(self):
        c1 = cfg_from(EXAMPLE, tls__key_bits=2048, tls__keep_ca_key=False)
        self.assertEqual(bf.ensure_cert(c1), "ca")
        fp1 = bf.ca_fingerprint()
        self.assertEqual(os.listdir(bf.CA_DIR), [])                  # CA key gone
        c2 = cfg_from(EXAMPLE, tls__key_bits=2048, tls__keep_ca_key=False, server__ip="192.0.2.150")
        self.assertEqual(bf.ensure_cert(c2), "ca")                   # needs a new CA -> re-import
        self.assertNotEqual(bf.ca_fingerprint(), fp1)
        self.assertTrue(self.verify("192.0.2.150"))


class LockTests(unittest.TestCase):
    """Root commands take an exclusive flock; a second concurrent one must refuse."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.path = self.d + "/lock"
        self.saved = bf._LOCK_FD
        bf._LOCK_FD = None

    def tearDown(self):
        if bf._LOCK_FD is not None:
            os.close(bf._LOCK_FD)
        bf._LOCK_FD = self.saved
        subprocess.run(["rm", "-rf", self.d])

    def test_second_holder_refused(self):
        # another process holds the lock
        holder = subprocess.Popen([sys.executable, "-c", "import fcntl,os,sys,time\n"
                                   "fd=os.open(sys.argv[1],os.O_RDWR|os.O_CREAT,0o600)\n"
                                   "fcntl.flock(fd,fcntl.LOCK_EX); print('held',flush=True); time.sleep(30)",
                                   self.path], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            with self.assertRaises(SystemExit):
                bf.take_lock(self.path)
            self.assertIsNone(bf._LOCK_FD)
        finally:
            holder.kill()
            holder.wait()
            holder.stdout.close()
        bf.take_lock(self.path)                      # free again -> taken
        self.assertIsNotNone(bf._LOCK_FD)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_symlink_refused(self):
        os.symlink(self.d + "/elsewhere", self.path)
        with self.assertRaises(OSError):
            bf.take_lock(self.path)
        self.assertFalse(os.path.exists(self.d + "/elsewhere"))

    def test_need_root_takes_lock(self):
        orig_euid, orig_lock, orig_dry = os.geteuid, bf.LOCK_FILE, bf.DRY
        os.geteuid, bf.LOCK_FILE, bf.DRY = (lambda: 0), self.path, False
        try:
            bf.need_root()
            self.assertIsNotNone(bf._LOCK_FD)
            fd = os.open(self.path, os.O_RDWR)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(fd)
        finally:
            os.geteuid, bf.LOCK_FILE, bf.DRY = orig_euid, orig_lock, orig_dry


FAKE_UFW = r"""#!/usr/bin/env python3
import json, os, sys
st_path = os.environ["FAKE_UFW_STATE"]
st = json.load(open(st_path))
a = sys.argv[1:]
st["log"].append(a)
def norm(a):     # `allow proto tcp from S to D port P comment C` -> show-added order
    d = dict(zip(a[1::2], a[2::2]))
    return [a[0], "from", d["from"], "to", d["to"], "port", d["port"], "proto", d["proto"]] + (
        ["comment", d["comment"]] if "comment" in d else [])
if a == ["status"]:
    print("Status: active" if st["active"] else "Status: inactive")
elif a == ["show", "added"]:
    print("Added user rules (see 'ufw status' for running firewall):")
    for r in st["rules"]:
        print("ufw " + " ".join(r[:-1]) + " '" + r[-1] + "'" if "comment" in r else "ufw " + " ".join(r))
    if not st["rules"]:
        print("(None)")
elif a and a[0] == "delete":
    spec = a[1:]
    st["rules"] = [r for r in st["rules"] if r != spec and r[:len(spec)] != spec]
elif a and a[0] == "allow":
    st["rules"].append(norm(a))
json.dump(st, open(st_path, "w"))
"""


class UfwTests(unittest.TestCase):
    """ufw rule sync against a fake `ufw` that keeps rules while inactive (like the real one)."""
    OURS = ["allow", "from", "192.0.2.20", "to", "192.0.2.10", "port", "21,50000:50009", "proto", "tcp",
            "comment", "brother-scan-ftp"]
    OTHER = ["allow", "from", "198.51.100.0/24", "to", "any", "port", "22", "proto", "tcp"]

    def setUp(self):
        self.d = tempfile.mkdtemp()
        with open(self.d + "/ufw", "w") as fh:
            fh.write(FAKE_UFW)
        os.chmod(self.d + "/ufw", 0o755)
        self.state = self.d + "/state.json"
        self.env = {k: os.environ.get(k) for k in ("PATH", "FAKE_UFW_STATE")}
        os.environ["PATH"] = self.d + os.pathsep + os.environ["PATH"]
        os.environ["FAKE_UFW_STATE"] = self.state
        self.dry, bf.DRY = bf.DRY, False
        self.cfg = cfg_from(EXAMPLE, delivery__owner=ME)

    def tearDown(self):
        bf.DRY = self.dry
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        subprocess.run(["rm", "-rf", self.d])

    def put(self, active, rules):
        with open(self.state, "w") as fh:
            json.dump({"active": active, "rules": rules, "log": []}, fh)

    def get(self):
        with open(self.state) as fh:
            return json.load(fh)

    def stale(self):
        r = list(self.OURS)
        r[2] = "192.0.2.99"
        return r

    def test_parse_show_added(self):
        self.put(False, [self.OURS, self.OTHER])
        self.assertEqual(bf.ufw_ours(), [self.OURS])

    def test_identical_active_untouched(self):
        self.put(True, [self.OTHER, self.OURS])
        self.assertFalse(bf.ufw_sync(self.cfg))
        self.assertFalse(any(x[0] in ("delete", "allow") for x in self.get()["log"]))

    def test_changed_active_replaced(self):
        self.put(True, [self.stale(), self.OTHER])
        self.assertTrue(bf.ufw_sync(self.cfg))
        self.assertEqual(self.get()["rules"], [self.OTHER, self.OURS])

    def test_inactive_stale_rule_removed(self):
        self.put(False, [self.stale(), self.OTHER])
        self.assertTrue(bf.ufw_sync(self.cfg))
        self.assertEqual(self.get()["rules"], [self.OTHER])       # nothing dormant, nothing added

    def test_ufw_false_removes_ours(self):
        self.put(True, [self.OURS, self.OTHER])
        cfg = cfg_from(EXAMPLE, delivery__owner=ME, firewall__ufw=False)
        self.assertTrue(bf.ufw_sync(cfg))
        self.assertEqual(self.get()["rules"], [self.OTHER])
        self.assertFalse(bf.ufw_sync(cfg))                         # idempotent

    def test_dry_run_prints_rule(self):
        """--dry-run as a normal user: prints the one rule it would add, runs no ufw command."""
        self.put(True, [])
        bf.DRY = True
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.object(bf.os, "geteuid", return_value=1000):
            self.assertTrue(bf.ufw_sync(self.cfg))
        self.assertIn("[dry-run] ufw allow proto tcp from 192.0.2.20 to 192.0.2.10 "
                      "port 21,50000:50009 comment brother-scan-ftp", buf.getvalue())
        self.assertEqual(self.get()["log"], [])

    def test_remove_ours_inactive(self):
        """uninstall path: removes stored rules although ufw is inactive."""
        self.put(False, [self.OURS, self.stale(), self.OTHER])
        self.assertEqual(bf.ufw_remove_ours(), 2)
        self.assertEqual(self.get()["rules"], [self.OTHER])


@unittest.skipIf(os.geteuid() == 0, "permission checks need a non-root user")
class DestTests(unittest.TestCase):
    """A dest the owner cannot create or write must fail at install/apply with a clear message."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.pw = pwd.getpwnam(ME)
        self.dry, bf.DRY = bf.DRY, False

    def tearDown(self):
        bf.DRY = self.dry
        subprocess.run(["chmod", "-R", "u+rwx", self.d])
        subprocess.run(["rm", "-rf", self.d])

    def err(self, fn, *args):
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf), self.assertRaises(SystemExit):
            fn(*args)
        return buf.getvalue()

    def test_parent_not_writable(self):
        os.mkdir(self.d + "/ro", 0o555)
        msg = self.err(bf.make_dir_as_owner, self.d + "/ro/sub/Scans", self.pw)
        self.assertIn("cannot create the destination", msg)
        self.assertIn(f"needs write access to {self.d}/ro", msg)

    def test_create_ok(self):
        bf.make_dir_as_owner(self.d + "/a/b", self.pw)
        self.assertTrue(os.path.isdir(self.d + "/a/b"))
        self.assertEqual(os.stat(self.d + "/a/b").st_mode & 0o777, 0o700)
        bf.check_dest_writable(self.d + "/a/b", self.pw)

    def test_existing_not_writable(self):
        os.mkdir(self.d + "/ro", 0o555)
        msg = self.err(bf.check_dest_writable, self.d + "/ro", self.pw)
        self.assertIn("cannot write to the destination", msg)
        self.assertIn("ERROR", msg)


class AccountTests(unittest.TestCase):
    """ensure_accounts() must not rewrite /etc/passwd (usermod) when nothing differs."""

    def pw(self, shell):
        return pwd.struct_passwd(("scanftp", "x", 998, 997, "", bf.CHROOT, shell))

    def gr(self, name, mem):
        return grp.struct_group((name, "x", 1000, mem))

    def args(self, shell, groups):
        with mock.patch.object(bf.pwd, "getpwnam", return_value=self.pw(shell)), \
             mock.patch.object(bf.grp, "getgrall", return_value=groups):
            return bf.usermod_args("scanftp")

    def test_nothing_to_do(self):
        self.assertEqual(self.args("/usr/sbin/nologin", [self.gr("users", ["alice"])]), [])

    def test_shell_and_groups(self):
        self.assertEqual(self.args("/bin/bash", []), ["--shell", "/usr/sbin/nologin"])
        self.assertEqual(self.args("/usr/sbin/nologin", [self.gr("audio", ["alice", "scanftp"])]), ["--groups", ""])

    def test_ensure_accounts_skips_usermod(self):
        calls = []
        with mock.patch.object(bf, "run", side_effect=lambda argv, **kw: calls.append(argv)), \
             mock.patch.object(bf.grp, "getgrnam"), \
             mock.patch.object(bf.pwd, "getpwnam", return_value=self.pw("/usr/sbin/nologin")), \
             mock.patch.object(bf.grp, "getgrall", return_value=[]):
            bf.ensure_accounts(cfg_from(EXAMPLE))
        self.assertEqual(calls, [])
        with mock.patch.object(bf, "run", side_effect=lambda argv, **kw: calls.append(argv)), \
             mock.patch.object(bf.grp, "getgrnam"), \
             mock.patch.object(bf.pwd, "getpwnam", return_value=self.pw("/bin/sh")), \
             mock.patch.object(bf.grp, "getgrall", return_value=[]):
            bf.ensure_accounts(cfg_from(EXAMPLE))
        self.assertEqual(calls, [["usermod", "--shell", "/usr/sbin/nologin", "scanftp"]])


class CodeVersionTests(unittest.TestCase):
    """Running root commands from a checkout that differs from the installed LIBDIR copy."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.src, self.lib = self.d + "/src", self.d + "/lib"
        for base in (self.src, self.lib):
            os.makedirs(base + "/libexec")
            os.makedirs(base + "/templates")
            for rel in ("brother-ftp", "libexec/mover", "templates/a.in"):
                with open(os.path.join(base, rel), "w") as fh:
                    fh.write("same " + rel)
        self.saved = bf.SRC_DIR, bf.LIBDIR, bf.DRY
        bf.SRC_DIR, bf.LIBDIR, bf.DRY = self.src, self.lib, False

    def tearDown(self):
        bf.SRC_DIR, bf.LIBDIR, bf.DRY = self.saved
        subprocess.run(["rm", "-rf", self.d])

    def test_identical_and_not_installed(self):
        self.assertEqual(bf.code_drift(), [])
        bf.guard_code_version("start")
        bf.LIBDIR = self.d + "/none"
        self.assertEqual(bf.code_drift(), [])
        bf.LIBDIR = self.src                                   # we are the installed copy
        self.assertEqual(bf.code_drift(), [])

    def test_drift_refused_or_warned(self):
        with open(self.src + "/libexec/mover", "a") as fh:
            fh.write("changed")
        with open(self.lib + "/templates/old.in", "w") as fh:
            fh.write("stale")
        self.assertEqual(bf.code_drift(), ["libexec/mover", "templates/old.in"])
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            for cmd in ("start", "apply", "update-ip", "rotate-cert", "rotate-password"):
                with self.assertRaises(SystemExit):
                    bf.guard_code_version(cmd)
            bf.guard_code_version("stop")                        # warns only
            bf.guard_code_version("install")                     # installs this copy
            bf.guard_code_version("apply", update_code=True)
        self.assertIn("apply --update-code", buf.getvalue())
        self.assertEqual(buf.getvalue().count("WARNING"), 1)


class LicenseTests(unittest.TestCase):
    """Every source, script, template and config file carries the MIT/SPDX header."""
    HEADER = [
        "# SPDX-License-Identifier: MIT",
        "# Copyright (c) 2026 Spare Cycles Lab <sparecycleslab@gmail.com>",
        "# Author: Spare Cycles Lab <sparecycleslab@gmail.com>",
    ]
    FILES = ["brother-ftp", "libexec/mover", "tests/test_brother_ftp.py", "tests/test_mover.sh",
             "templates/vsftpd.conf.in", "templates/pam.brother-scan-ftp.in",
             "templates/brother-scan-ftp.props.in", "templates/brother-scan-mover.props.in",
             "config.example.toml", ".gitignore"]

    def test_headers(self):
        self.assertEqual(sorted(os.listdir(os.path.join(ROOT, "templates"))),
                         sorted(f[len("templates/"):] for f in self.FILES if f.startswith("templates/")))
        for rel in self.FILES:
            with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
                lines = fh.read().splitlines()
            start = 1 if lines and lines[0].startswith("#!") else 0
            self.assertEqual(lines[start:start + 3], self.HEADER, rel)
        with open(os.path.join(ROOT, "LICENSE"), encoding="utf-8") as fh:
            lic = fh.read()
        self.assertTrue(lic.startswith("MIT License\n\nCopyright (c) 2026 Spare Cycles Lab <sparecycleslab@gmail.com>\n"))

    def test_metadata_and_version(self):
        self.assertEqual(bf.__license__, "MIT")
        self.assertEqual(bf.__author__, "Spare Cycles Lab <sparecycleslab@gmail.com>")
        out = subprocess.run([sys.executable, os.path.join(ROOT, "brother-ftp"), "--version"],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "brother-ftp " + bf.__version__)


class VersionTests(unittest.TestCase):
    """One release number for the tool, the mover and the generated files."""

    def test_format(self):
        self.assertRegex(bf.__version__, r"^\d+\.\d+\.\d+$")

    def test_mover_has_same_version(self):
        out = subprocess.run(["sh", os.path.join(ROOT, "libexec/mover"), "--version"],
                             capture_output=True, text=True, env={"PATH": os.environ["PATH"]})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "brother-ftp mover " + bf.__version__)

    def test_vsftpd_conf_records_version(self):
        conf = bf.render_all(cfg_from(EXAMPLE, delivery__owner=ME), 998, 998)[bf.ETC + "/vsftpd.conf"][0]
        self.assertIn(f"GENERATED by brother-ftp {bf.__version__} ", conf)

    def test_installed_version(self):
        saved = bf.LIBDIR
        with tempfile.TemporaryDirectory() as d:
            try:
                bf.LIBDIR = d
                self.assertIsNone(bf.installed_version())
                with open(os.path.join(d, "brother-ftp"), "w") as fh:
                    fh.write("#!/usr/bin/python3\n")
                self.assertEqual(bf.installed_version(), "unknown")
                with open(os.path.join(d, "brother-ftp"), "w") as fh:
                    fh.write('#!/usr/bin/python3\n__version__ = "9.8.7"\n')
                self.assertEqual(bf.installed_version(), "9.8.7")
            finally:
                bf.LIBDIR = saved


class DocsTests(unittest.TestCase):
    """README/PATHS.md must not drift from the code."""

    def read(self, name):
        with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
            return fh.read()

    def test_readme_test_count(self):
        n = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__]).countTestCases()
        m = re.search(r"\*\*Unit tests \((\d+)", self.read("README.md"))
        self.assertIsNotNone(m)
        self.assertEqual(int(m.group(1)), n)

    def test_readme_version(self):
        readme = self.read("README.md")
        self.assertIn(f"Version {bf.__version__}.", readme)
        self.assertIn(f"This is brother-ftp {bf.__version__},", readme)

    def test_paths_lists_runtime_state(self):
        paths = self.read("PATHS.md")
        for u in bf.all_runtime_units():
            self.assertIn(u.replace(".service", "") if u.startswith(bf.MOVER_UNIT) else u, paths)
        for p in (bf.LOCK_FILE, ".incoming.", "/etc/passwd-"):
            self.assertIn(p, paths)


if __name__ == "__main__":
    unittest.main()
