#!/bin/sh
# The Intel Mac profile uses direct GRUB at the firmware's fallback path.
set -eu
umask 022

fail() { printf 't3os: Intel Mac boot: %s\n' "$*" >&2; exit 1; }
[ "$#" -ge 1 ] && [ "$#" -le 2 ] || fail "use install TARGET or refresh [TARGET]"
mode=$1
case "$mode" in install|refresh) ;; *) fail "unknown action $mode" ;; esac
root=${2:-/}
case "$root" in /*) ;; *) fail "the target must be an absolute directory" ;; esac
root=$(CDPATH='' cd "$root" && pwd -P) || fail "the target directory is missing"
root=${root%/}
[ "$mode" != install ] || [ -n "$root" ] || fail "install needs a separate target root"
esp=$root/boot/efi
ubuntu=$esp/EFI/ubuntu
boot=$esp/EFI/BOOT

validate_esp() {
  for dir in "$root/boot" "$esp" "$esp/EFI" "$ubuntu" "$boot"; do
    [ ! -L "$dir" ] || fail "a boot directory is a symlink"
  done
  entry=$(awk '$1 !~ /^#/ && $2 == "/boot/efi" { n++; entry=$1 " " $3 }
    END { if (n == 1) print entry; else exit 1 }' "$root/etc/fstab") ||
    fail "fstab must declare exactly one /boot/efi filesystem"
  IFS=' ' read -r source fs <<EOF
$entry
EOF
  [ "$fs" = vfat ] || fail "fstab does not declare a FAT ESP"
  case "$source" in
    UUID=*|LABEL=*|PARTUUID=*|PARTLABEL=*) device=$(findfs "$source") || fail "the fstab ESP cannot be resolved" ;;
    /dev/*) device=$source ;;
    *) fail "fstab does not name a block device" ;;
  esac
  device=$(readlink -f "$device") || fail "the fstab ESP cannot be resolved"
  mounted=$(findmnt --noheadings --raw --mountpoint "$esp" --output SOURCE,FSTYPE,OPTIONS) ||
    fail "/boot/efi is not a mountpoint"
  case "$mounted" in *'
'*) fail "/boot/efi has more than one mount" ;; esac
  IFS=' ' read -r mounted_device mounted_fs mounted_options <<EOF
$mounted
EOF
  [ "$mounted_fs" = vfat ] || fail "the mounted ESP is not FAT"
  case ",$mounted_options," in *,rw,*) ;; *) fail "the ESP is not writable" ;; esac
  mounted_device=$(readlink -f "$mounted_device") || fail "the mounted ESP cannot be resolved"
  [ "$device" = "$mounted_device" ] || fail "the mounted ESP does not match fstab"
  parttype=$(lsblk -dnro PARTTYPE "$device" | tr '[:upper:]' '[:lower:]')
  [ "$parttype" = c12a7328-f81f-11d2-ba4b-00a0c93ec93b ] || fail "the fstab device is not an EFI System Partition"
}

validate_esp
if [ "$mode" = install ]; then
  mkdir -p "$root/usr/local/sbin" "$root/etc/default/grub.d" "$root/etc/apt/apt.conf.d" "$root/etc/t3os"
  cp "$0" "$root/usr/local/sbin/t3os-intel-mac-boot"
  chmod 755 "$root/usr/local/sbin/t3os-intel-mac-boot"
  cat >"$root/etc/default/grub.d/99-t3os-intel-mac.cfg" <<'EOF'
case " ${GRUB_CMDLINE_LINUX:-} " in
  *" nomodeset "*) ;;
  *) GRUB_CMDLINE_LINUX="${GRUB_CMDLINE_LINUX:+$GRUB_CMDLINE_LINUX }nomodeset" ;;
esac
GRUB_TERMINAL=console
EOF
  cat >"$root/etc/apt/apt.conf.d/99-t3os-intel-mac-boot" <<'EOF'
DPkg::Post-Invoke { "/usr/local/sbin/t3os-intel-mac-boot refresh"; };
EOF
  cat >"$root/etc/t3os/intel-mac-grub.seed" <<'EOF'
grub-efi-amd64 grub2/update_nvram boolean false
grub-efi-amd64 grub2/force_efi_extra_removable boolean false
grub-efi-amd64 grub2/no_efi_extra_removable boolean true
EOF
  curtin in-target --target "$root" -- debconf-set-selections /etc/t3os/intel-mac-grub.seed
  exit 0
fi

for file in "$ubuntu/grubx64.efi" "$ubuntu/grub.cfg"; do
  [ -f "$file" ] && [ -s "$file" ] && [ ! -L "$file" ] || fail "the distro GRUB files are missing"
done
for file in "$boot/BOOTX64.EFI" "$boot/grub.cfg"; do
  [ ! -L "$file" ] && { [ ! -e "$file" ] || [ -f "$file" ]; } || fail "a fallback file is not a regular file"
done
if cmp -s "$ubuntu/grubx64.efi" "$boot/BOOTX64.EFI" && cmp -s "$ubuntu/grub.cfg" "$boot/grub.cfg"; then
  exit 0
fi

mkdir -p "$boot"
tmp_efi='' tmp_cfg=''
cleanup() {
  [ -z "$tmp_efi" ] || rm -f "$tmp_efi"
  [ -z "$tmp_cfg" ] || rm -f "$tmp_cfg"
}
trap cleanup 0
trap 'exit 1' HUP INT TERM
tmp_efi=$(mktemp "$boot/.t3os-efi.XXXXXX")
tmp_cfg=$(mktemp "$boot/.t3os-cfg.XXXXXX")
cp "$ubuntu/grubx64.efi" "$tmp_efi"
cp "$ubuntu/grub.cfg" "$tmp_cfg"
sync -f "$tmp_efi" "$tmp_cfg"
validate_esp
# Publish the redirect before the executable, after both copies succeeded.
mv -f "$tmp_cfg" "$boot/grub.cfg"
mv -f "$tmp_efi" "$boot/BOOTX64.EFI"
sync -f "$boot"
