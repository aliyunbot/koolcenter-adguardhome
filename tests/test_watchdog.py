import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / "package/adguardhome"


class WatchdogTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.usb = self.root / "entware/adguardhome"
        self.ram = self.root / "ram"
        self.ks = self.root / "koolshare"
        self.cfg = self.ks / "scripts/adguardhome_config.sh"
        self.runtime = self.ks / "scripts/adguardhome_runtime.sh"
        self.jobs = self.root / "jobs"
        self.env = dict(INSTALL_ROOT=str(self.root), AGH_ROOT=str(self.usb),
                        AGH_RAM_DIR=str(self.ram), AGH_LIVE="1",
                        AGH_LOGFILE=str(self.ram / "service.log"),
                        PATH=str(self.root) + ":/usr/bin:/bin")
        self.mock("dbus", (
            'case "$1" in get) cat "$INSTALL_ROOT/$2" 2>/dev/null || : ;; '
            'set) echo "${2#*=}" > "$INSTALL_ROOT/${2%%=*}" ;; esac'))
        self.mock("cru", (
            '[ "$2" = adguardhome_watchdog ] || exit 2; '
            'case "$1" in a) echo "$3" >> "$INSTALL_ROOT/jobs" ;; '
            'd) : > "$INSTALL_ROOT/jobs" ;; esac'))
        self.call(PACKAGE / "install.sh")
        self.assertFalse(self.jobs.exists())

    def mock(self, name, body):
        path = self.root / name
        path.write_text("#!/bin/sh" + chr(10) + body + chr(10))
        path.chmod(0o755)

    def call(self, script, *args, ok=True):
        result = subprocess.run(["sh", str(script), *args], env=self.env,
                                capture_output=True, text=True, timeout=12)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout

    def test_install_preserves_yaml_and_uninstall_keeps_data(self):
        yaml = self.usb / "conf/AdGuardHome.yaml"
        yaml.write_text("custom: true")
        self.call(PACKAGE / "install.sh")
        self.assertEqual(yaml.read_text(), "custom: true")
        self.call(self.ks / "scripts/uninstall_adguardhome.sh")
        self.assertFalse(self.cfg.exists())
        self.assertEqual(yaml.read_text(), "custom: true")
        self.assertFalse(self.jobs.exists())

    def test_foreign_pid_is_not_signalled(self):
        pidfile = self.usb / "data/AdGuardHome.pid"
        with subprocess.Popen(["sleep", "30"]) as other:
            try:
                self.ram.mkdir()
                (self.ram / "AdGuardHome").symlink_to(shutil.which("sleep"))
                for pid in [other.pid, "0", "-1", "bad"]:
                    pidfile.write_text(str(pid))
                    self.assertIn("running=0", self.call(self.runtime, "status"))
                    self.assertIn("already_stopped", self.call(self.runtime, "stop"))
                    self.assertIsNone(other.poll())
            finally:
                other.terminate()

    @unittest.skipUnless(shutil.which("cc"), "needs a native process for /proc/exe")
    def test_delayed_mount_recovery_and_explicit_stop(self):
        boot = self.ks / "init.d/S98adguardhome.sh"
        shutdown = self.ks / "init.d/T98adguardhome.sh"
        wan = self.ks / "init.d/V98adguardhome.sh"
        self.call(boot)
        self.assertEqual(self.jobs.read_text(), "")
        offline = self.root / "offline"
        self.usb.rename(offline)
        self.call(self.cfg, "start", ok=False)
        self.assertEqual(self.jobs.read_text(), "")
        self.call(self.cfg, "watchdog-on")
        self.call(boot, ok=False)
        self.call(wan, ok=False)
        self.assertFalse(self.usb.exists())
        self.assertEqual(self.jobs.read_text().splitlines(), [
            "*/5 * * * * AGH_LIVE=1 /koolshare/scripts/adguardhome_config.sh watchdog"])
        offline.rename(self.usb)
        binary = self.usb / "bin/AdGuardHome"
        source = ('int main(int n, char **v){for(int i=1;i<n;i++){'
                  'if(!strcmp(v[i],"--check-config")) return 0;'
                  'if(!strcmp(v[i],"--pidfile")){FILE *f=fopen(v[++i],"w");'
                  'fprintf(f,"%d",getpid());fclose(f);pause();}}return 1;}')
        subprocess.run(["cc", "-include", "unistd.h", "-include", "stdio.h",
                        "-include", "string.h", "-x", "c", "-", "-o", str(binary)],
                       input=source, text=True, check=True)
        pin = self.usb / "bin/BINARY_SHA256.txt"
        pin.write_text(hashlib.sha256(binary.read_bytes()).hexdigest())
        self.addCleanup(self.call, self.runtime, "stop")
        self.assertIn("action=start", self.call(self.cfg, "watchdog"))
        self.assertIn("already_running", self.call(self.cfg, "watchdog"))
        self.call(self.runtime, "stop")  # Process loss without changing intent.
        self.call(self.cfg, "watchdog-off")
        self.call(self.cfg, "watchdog")
        self.assertEqual(self.jobs.read_text(), "")
        self.assertIn("running=0", self.call(self.runtime, "status"))
        self.call(self.cfg, "watchdog-on")
        self.assertIn("action=start", self.call(self.cfg, "watchdog"))
        self.call(shutdown)
        self.assertEqual(self.jobs.read_text(), "")
        self.call(self.cfg, "watchdog")
        self.assertIn("running=0", self.call(self.runtime, "status"))
        self.assertIn("action=start", self.call(boot))
        self.call(self.cfg, "stop")
        self.call(wan)
        self.call(self.cfg, "watchdog")
        self.assertEqual(self.jobs.read_text(), "")
        self.assertIn("running=0", self.call(self.runtime, "status"))
