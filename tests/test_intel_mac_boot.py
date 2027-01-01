"""Exercise the opt-in Intel Mac boot helper without mounting or changing a host."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


STICK = Path(__file__).resolve().parents[1] / "stick"
HELPER = STICK / "intel-mac-boot.sh"
ESP_TYPE = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"


class IntelMacBootTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.root = self.base / "target"
        self.esp = self.root / "boot/efi"
        self.ubuntu = self.esp / "EFI/ubuntu"
        self.boot = self.esp / "EFI/BOOT"
        self.ubuntu.mkdir(parents=True)
        self.boot.mkdir()
        (self.root / "etc").mkdir()
        self.device = self.base / "esp-device"
        self.device.touch()
        (self.base / "other-device").touch()
        (self.root / "etc/fstab").write_text("UUID=fixture-esp /boot/efi vfat defaults 0 1\n")
        (self.ubuntu / "grubx64.efi").write_bytes(b"distro grub EFI version one")
        (self.ubuntu / "grub.cfg").write_text("search.fs_uuid fixture-root root\nconfigfile /boot/grub/grub.cfg\n")
        (self.boot / "BOOTX64.EFI").write_bytes(b"previous fallback")
        (self.boot / "grub.cfg").write_text("previous redirect\n")
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ["PATH"],
                        EXPECTED_DEVICE=str(self.device), MOUNT_SOURCE=str(self.device),
                        MOUNT_FSTYPE="vfat", MOUNT_OPTIONS="rw,relatime", MOUNTED="1",
                        PARTTYPE=ESP_TYPE, TARGET=str(self.root), CALLS=str(self.base / "calls"))
        self.stub("findmnt", 'test "$1 $2 $3 $5 $6" = "--noheadings --raw --mountpoint --output SOURCE,FSTYPE,OPTIONS" || exit 2\n'
                  'test "$4" = "$TARGET/boot/efi" || exit 2\n'
                  'test "$MOUNTED" = 1 || exit 1\n'
                  'printf "%s %s %s\\n" "$MOUNT_SOURCE" "$MOUNT_FSTYPE" "$MOUNT_OPTIONS"')
        self.stub("findfs", 'test "$1" = UUID=fixture-esp || exit 1\nprintf "%s\\n" "$EXPECTED_DEVICE"')
        self.stub("lsblk", 'test "$1 $2" = "-dnro PARTTYPE" && test "$3" = "$EXPECTED_DEVICE" || exit 2\n'
                  'printf "%s\\n" "$PARTTYPE"')
        self.stub("sync", ":")
        self.stub("curtin", 'printf "%s\\n" "$*" >>"$CALLS"\n'
                  'test "$*" = "in-target --target $TARGET -- debconf-set-selections /etc/t3os/intel-mac-grub.seed" || exit 2\n'
                  'cat "$TARGET/etc/t3os/intel-mac-grub.seed" >"$TARGET/debconf-input"')

    def stub(self, name, script):
        command = self.bin / name
        command.write_text("#!/bin/sh\nset -eu\n" + script + "\n")
        command.chmod(0o755)

    def run_helper(self, mode="refresh", **env):
        return subprocess.run(["sh", str(HELPER), mode, str(self.root)],
                              env=dict(self.env, **env), text=True, capture_output=True, timeout=10)

    def assert_fallback_unchanged(self):
        self.assertEqual((self.boot / "BOOTX64.EFI").read_bytes(), b"previous fallback")
        self.assertEqual((self.boot / "grub.cfg").read_text(), "previous redirect\n")

    def test_refresh_copies_distro_grub_and_redirect_only_to_expected_esp(self):
        other = self.base / "other-esp/EFI/BOOT"
        other.mkdir(parents=True)
        (other / "BOOTX64.EFI").write_bytes(b"leave this disk alone")
        result = self.run_helper()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.boot / "BOOTX64.EFI").read_bytes(), (self.ubuntu / "grubx64.efi").read_bytes())
        self.assertEqual((self.boot / "grub.cfg").read_bytes(), (self.ubuntu / "grub.cfg").read_bytes())
        self.assertEqual((other / "BOOTX64.EFI").read_bytes(), b"leave this disk alone")

    def test_repeated_refresh_is_unchanged_and_later_package_files_are_refreshed(self):
        self.assertEqual(self.run_helper().returncode, 0)
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.boot.iterdir()}
        self.assertEqual(self.run_helper().returncode, 0)
        after = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.boot.iterdir()}
        self.assertEqual(after, before)
        (self.ubuntu / "grubx64.efi").write_bytes(b"distro grub EFI version two")
        self.assertEqual(self.run_helper().returncode, 0)
        self.assertEqual((self.boot / "BOOTX64.EFI").read_bytes(), b"distro grub EFI version two")

    def test_unmounted_or_wrong_esp_is_never_written(self):
        for override in ({"MOUNTED": "0"}, {"MOUNT_SOURCE": str(self.base / "other-device")},
                         {"MOUNT_FSTYPE": "ext4"}, {"MOUNT_OPTIONS": "ro,relatime"},
                         {"PARTTYPE": "0fc63daf-8483-4772-8e79-3d69d8477de4"}):
            with self.subTest(override=override):
                result = self.run_helper(**override)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assert_fallback_unchanged()

    def test_missing_or_ambiguous_fstab_esp_is_never_written(self):
        for text in ("", "UUID=fixture-esp /boot/efi ext4 defaults 0 1\n",
                     "UUID=unknown /boot/efi vfat defaults 0 1\n",
                     "UUID=fixture-esp /boot/efi vfat defaults 0 1\n" * 2):
            with self.subTest(fstab=text):
                (self.root / "etc/fstab").write_text(text)
                result = self.run_helper()
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assert_fallback_unchanged()

    def test_absent_package_files_do_not_replace_a_working_fallback(self):
        for name in ("grubx64.efi", "grub.cfg"):
            with self.subTest(missing=name):
                source = self.ubuntu / name
                data = source.read_bytes()
                source.unlink()
                result = self.run_helper()
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assert_fallback_unchanged()
                source.write_bytes(data)

    def test_failed_staging_write_preserves_both_old_files_and_cleans_temporary_files(self):
        real_cp = shutil.which("cp")
        for name in ("grubx64.efi", "grub.cfg"):
            with self.subTest(failed_copy=name):
                self.stub("cp", 'case "$1" in\n*' + name + ') printf partial >"$2"; exit 28 ;;\nesac\n'
                          'exec "' + real_cp + '" "$@"')
                result = self.run_helper()
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assert_fallback_unchanged()
                self.assertEqual({p.name for p in self.boot.iterdir()}, {"BOOTX64.EFI", "grub.cfg"})

    def test_failed_atomic_replace_is_reported_and_can_be_retried(self):
        self.stub("mv", "exit 28")
        result = self.run_helper()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assert_fallback_unchanged()
        (self.bin / "mv").unlink()
        result = self.run_helper()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.boot / "BOOTX64.EFI").read_bytes(), (self.ubuntu / "grubx64.efi").read_bytes())

    def test_interrupted_executable_replace_preserves_old_binary_and_retry_converges(self):
        real_mv = shutil.which("mv")
        self.stub("mv", 'case "$3" in *BOOTX64.EFI) exit 28 ;; esac\nexec "' + real_mv + '" "$@"')
        result = self.run_helper()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual((self.boot / "BOOTX64.EFI").read_bytes(), b"previous fallback")
        self.assertEqual((self.boot / "grub.cfg").read_bytes(), (self.ubuntu / "grub.cfg").read_bytes())
        self.assertEqual({p.name for p in self.boot.iterdir()}, {"BOOTX64.EFI", "grub.cfg"})
        (self.bin / "mv").unlink()
        result = self.run_helper()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.boot / "BOOTX64.EFI").read_bytes(), (self.ubuntu / "grubx64.efi").read_bytes())

    def test_a_symlink_cannot_redirect_the_fallback_write(self):
        outside = self.base / "outside"
        outside.mkdir()
        shutil.rmtree(self.boot)
        self.boot.symlink_to(outside, target_is_directory=True)
        result = self.run_helper()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(list(outside.iterdir()), [])

    def test_destination_directories_and_symlinks_cannot_redirect_a_file_write(self):
        destination = self.boot / "BOOTX64.EFI"
        destination.unlink()
        destination.mkdir()
        result = self.run_helper()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(list(destination.iterdir()), [])
        destination.rmdir()
        outside = self.base / "outside-efi"
        outside.write_bytes(b"do not touch")
        destination.symlink_to(outside)
        result = self.run_helper()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(outside.read_bytes(), b"do not touch")

    def test_an_esp_unmounted_during_staging_is_not_published(self):
        self.stub("findmnt", 'if test -e "$TARGET/checked"; then exit 1; fi\n'
                  'touch "$TARGET/checked"\n'
                  'printf "%s vfat rw\\n" "$MOUNT_SOURCE"')
        result = self.run_helper()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assert_fallback_unchanged()
        self.assertEqual({p.name for p in self.boot.iterdir()}, {"BOOTX64.EFI", "grub.cfg"})

    def test_install_is_target_only_and_persists_settings_and_update_hook(self):
        result = self.run_helper("install")
        self.assertEqual(result.returncode, 0, result.stderr)
        installed = self.root / "usr/local/sbin/t3os-intel-mac-boot"
        self.assertEqual(installed.read_bytes(), HELPER.read_bytes())
        self.assertTrue(installed.stat().st_mode & 0o111)
        self.assert_fallback_unchanged()
        defaults = self.root / "etc/default/grub.d/99-t3os-intel-mac.cfg"
        shell = 'GRUB_CMDLINE_LINUX="quiet"; . "$1"; . "$1"; printf "%s\\n%s\\n" "$GRUB_CMDLINE_LINUX" "$GRUB_TERMINAL"'
        result = subprocess.run(["sh", "-c", shell, "sh", str(defaults)], text=True, capture_output=True)
        self.assertEqual((result.returncode, result.stdout), (0, "quiet nomodeset\nconsole\n"), result.stderr)
        hook = (self.root / "etc/apt/apt.conf.d/99-t3os-intel-mac-boot").read_text()
        self.assertIn('DPkg::Post-Invoke { "/usr/local/sbin/t3os-intel-mac-boot refresh"; };', hook)
        self.assertEqual((self.root / "debconf-input").read_text().splitlines(), [
            "grub-efi-amd64 grub2/update_nvram boolean false",
            "grub-efi-amd64 grub2/force_efi_extra_removable boolean false",
            "grub-efi-amd64 grub2/no_efi_extra_removable boolean true"])
        self.assertEqual((self.base / "calls").read_text(),
                         "in-target --target " + str(self.root) +
                         " -- debconf-set-selections /etc/t3os/intel-mac-grub.seed\n")

    def test_install_refuses_an_unmounted_esp_before_writing_target_configuration(self):
        result = self.run_helper("install", MOUNTED="0")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertFalse((self.root / "usr/local/sbin/t3os-intel-mac-boot").exists())
        self.assertFalse((self.root / "etc/apt").exists())

    def test_late_install_is_opt_in_and_refreshes_after_the_final_update_grub(self):
        source = self.base / "source"
        (source / "debs").mkdir(parents=True)
        (source / "screen.sh").write_text("exit 0\n")
        (source / "intel-mac-boot.sh").write_text('printf "boot-helper %s %s\\n" "$1" "$2" >>"$CALLS"\n')
        for folder in ("etc/sudoers.d", "etc/netplan", "etc/default/grub.d", "boot/grub"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        (self.root / "etc/default/grub").write_text('GRUB_CMDLINE_LINUX="console=tty9"\n')
        (self.root / "etc/default/grub.d/fixture.cfg").touch()
        (self.root / "boot/grub/grub.cfg").touch()
        for command in ("install", "chmod", "cp"):
            self.stub(command, ":")
        self.stub("curtin", 'printf "curtin %s\\n" "$*" >>"$CALLS"')
        script = (STICK / "late.sh").read_text().replace("src=/cdrom/t3os", 'src="$SOURCE"') \
            .replace("t=/target", 't="$TARGET"')
        for profile in (None, "0", "1"):
            with self.subTest(profile=profile):
                (source / "settings").write_text("T3OS_USER=fixture\n" +
                                                 ("T3OS_INTEL_MAC=" + profile + "\n" if profile else ""))
                (self.base / "calls").write_text("")
                env = dict(self.env, SOURCE=str(source))
                env.pop("T3OS_INTEL_MAC", None)
                result = subprocess.run(["sh", "-c", script], env=env, text=True, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = (self.base / "calls").read_text().splitlines()
                helper_calls = [call for call in calls if call.startswith("boot-helper ")]
                if profile != "1":
                    self.assertEqual(helper_calls, [])
                    self.assertEqual(calls.count("curtin in-target -- update-grub"), 1)
                    continue
                self.assertEqual(helper_calls, ["boot-helper install " + str(self.root),
                                                "boot-helper refresh " + str(self.root)])
                dpkg = next(index for index, call in enumerate(calls) if "dpkg -i" in call)
                last_grub = max(index for index, call in enumerate(calls) if call == "curtin in-target -- update-grub")
                self.assertLess(calls.index(helper_calls[0]), dpkg)
                self.assertLess(last_grub, calls.index(helper_calls[1]))


if __name__ == "__main__":
    unittest.main()
