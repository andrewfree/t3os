"""Exercise the builder with small real EFI images and no network or hardware."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ("xorriso", "mformat", "mmd", "mcopy", "mren", "ssh-keygen")


class IntelMacMediaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for name in ("bin", "docs", "README.md", "UPDATING.md"):
            (self.root / name).symlink_to(ROOT / name)
        (self.root / "VERSION").write_text(f"version=1.0.0\nstage=alpha\ncommit={'b' * 40}\n")
        shutil.copytree(ROOT / "stick", self.root / "stick", ignore=shutil.ignore_patterns(".cache"))
        self.stage = self.root / "stick/.cache/stage"
        self.iso = self.root / "result.iso"
        self.base = self.root / "base.iso"
        (self.root / "id.pub").write_text("ssh-ed25519 AAAA test\n")
        (self.root / "layer").write_bytes(b"test layer")
        self.env = dict(PATH=os.environ["PATH"], HOME=str(self.root), T3OS_USER="tester",
                        T3OS_TIMEZONE="UTC", SSH_KEYS_FILE=str(self.root / "id.pub"),
                        T3OS_LAYER=str(self.root / "layer"), BASE_ISO=str(self.base),
                        OUT_ISO=str(self.iso), T3OS_INSTALL_PING="0", LC_ALL="C")

    def build(self, **settings):
        return subprocess.run(["bash", "stick/build.sh"], env={**self.env, **settings},
                              cwd=self.root, text=True, capture_output=True, timeout=40)

    def test_reject_unknown_profile_even_before_fetch(self):
        result = self.build(T3OS_INTEL_MAC="yes")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("T3OS_INTEL_MAC", result.stderr)
        self.assertFalse(self.stage.exists())

    def test_profile_cannot_put_erase_in_the_default_menu_entry(self):
        result = self.build(T3OS_INTEL_MAC="1", EXTRA_CMDLINE="console=tty0 t3os.erase")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ERASE", result.stderr)
        self.assertFalse(self.stage.exists())

    def command(self, *args):
        return subprocess.run(args, cwd=self.root, env=self.env, check=True, capture_output=True).stdout

    def make_base(self, *, mismatched=False):
        if not all(map(shutil.which, TOOLS)):
            self.skipTest("needs xorriso, mtools and ssh-keygen")
        src = self.root / "source"
        efi = src / "EFI/boot"
        efi.mkdir(parents=True)
        (src / "casper").mkdir()
        (src / "casper/install-sources.yaml").write_text(
            "path: ubuntu-server-minimal.ubuntu-server.squashfs\n")
        self.command("mformat", "-i", "esp.img", "-C", "-f", "1440", "::")
        self.command("mmd", "-i", "esp.img", "::/EFI", "::/EFI/BOOT")
        for name, data in (("bootx64.efi", b"shim"), ("grubx64.efi", b"grub"), ("mmx64.efi", b"mm")):
            (efi / name).write_bytes(data)
            self.command("mcopy", "-i", "esp.img", efi / name, "::/EFI/BOOT/")
        if mismatched:
            (efi / "grubx64.efi").write_bytes(b"other")
        self.command("xorriso", "-as", "mkisofs", "-o", self.base,
                     "-append_partition", "2", "0xef", "esp.img", "-appended_part_as_gpt",
                     "-e", "--interval:appended_partition_2:all::", "-no-emul-boot", src)

    def loaders(self):
        self.command("xorriso", "-osirrox", "on", "-indev", self.iso, "-extract_boot_images", "readback",
                     "-extract", "/EFI/boot/bootx64.efi", "visible.efi")
        directory = self.root / "readback"
        esp = directory / "gpt_part2_efi.img"
        [catalog] = directory.glob("eltorito_img*_uefi.img")
        self.assertEqual(esp.read_bytes(), catalog.read_bytes())
        return ((self.root / "visible.efi").read_bytes(),
                self.command("mcopy", "-i", esp, "::/EFI/BOOT/BOOTX64.EFI", "-"))

    def test_profile_selects_grub_in_both_boot_paths(self):
        self.make_base()
        original = self.base.read_bytes()
        config = self.root / "settings"
        config.write_text("T3OS_INTEL_MAC=1\n")
        result = self.build(T3OS_CONFIG=str(config), EXTRA_CMDLINE="console=ttyS0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.loaders(), (b"grub", b"grub"))
        self.assertEqual(self.base.read_bytes(), original)
        self.assertIn("T3OS_INTEL_MAC=1\n", (self.stage / "t3os/settings").read_text())
        self.assertTrue((self.stage / "t3os/intel-mac-boot.sh").is_file())
        self.assertIn("sh /cdrom/t3os/early.sh intel-mac\n", (self.stage / "autoinstall.yaml").read_text())
        menu = (self.stage / "grub.cfg").read_text()
        self.assertIn("terminal_output console", menu)
        entries = [line.split() for line in menu.splitlines() if "/casper/vmlinuz" in line]
        self.assertEqual(len(entries), 2)
        for i, entry in enumerate(entries):
            self.assertEqual("t3os.erase" in entry, i == 1)
            self.assertEqual("t3os.auto" in entry, i == 0)
            self.assertIn("nomodeset", entry[:entry.index("---")])
            self.assertIn("console=ttyS0", entry)

    def test_default_keeps_ubuntu_boot_and_disk_guard(self):
        self.make_base()
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.loaders(), (b"shim", b"shim"))
        self.assertNotIn("nomodeset", (self.stage / "grub.cfg").read_text())
        self.assertNotIn("intel-mac", (self.stage / "autoinstall.yaml").read_text())
        self.assertFalse((self.stage / "t3os/intel-mac-boot.sh").exists())
        self.assertNotIn("T3OS_INTEL_MAC", (self.stage / "t3os/settings").read_text())

    def test_profile_refuses_inconsistent_grub_images(self):
        self.make_base(mismatched=True)
        result = self.build(T3OS_INTEL_MAC="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.iso.exists())
        self.assertFalse(self.iso.with_suffix(".iso.part").exists())

    def test_replay_cannot_silently_restore_shim(self):
        self.make_base()
        tools = self.root / "wrappers"
        tools.mkdir()
        wrapper = tools / "xorriso"
        wrapper.write_text(
            '#!/bin/sh\nset -eu\n'
            'if [ "$1" = -indev ] && [ "$3" = -outdev ]; then\n'
            '  cp "$2" "$4"\n'
            'else\n'
            '  exec "$REAL_XORRISO" "$@"\n'
            'fi\n')
        wrapper.chmod(0o755)
        result = self.build(T3OS_INTEL_MAC="1", REAL_XORRISO=shutil.which("xorriso"),
                            PATH=str(tools) + os.pathsep + self.env["PATH"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("verification failed", result.stderr)
        self.assertFalse(self.iso.exists())
        self.assertFalse(self.iso.with_suffix(".iso.part").exists())


if __name__ == "__main__":
    unittest.main()
