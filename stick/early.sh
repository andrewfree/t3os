#!/bin/sh
# Picks the disk for t3os and writes it into /autoinstall.yaml, which the installer
# reads again after this script. Until then that file names a disk that does not
# exist, so a failure here cannot erase anything.
# Only the explicit ERASE menu entry may overwrite a disk with data.
# Do not mount existing filesystems or activate their volume groups.
set -eu

draw() { sh /cdrom/t3os/screen.sh "$@" || true; }
stop() { # <code> <title> <what is wrong> [<what to do>]...
  echo "t3os: $1: $3 Nothing was erased." >&2
  draw stop "$@"
  shift 3
  [ $# -eq 0 ] || printf '%s\n' "$@" | sed 's/^/t3os: /' >&2
  exit 1
}
describe() { echo "/dev/$1 ($(lsblk -dno SIZE,MODEL "/dev/$1" | awk '{ $1 = $1; print }'))"; }

profile=generic nvram=true vars=/sys/firmware/efi/efivars
case "$#:${1-}" in
  0:) ;;
  1:intel-mac) profile=intel-mac ;;
  *) stop UNKNOWN-PROFILE "UNKNOWN INSTALLER PROFILE" "Use the installer without extra arguments, or its intel-mac profile." ;;
esac

draw step 1
if [ "$profile" = intel-mac ]; then
  [ "$(uname -m)" = x86_64 ] || stop NOT-INTEL-MAC "THIS IS NOT AN INTEL MAC" "The intel-mac profile requires an x86-64 Apple Mac."
  vendor=$(cat /sys/class/dmi/id/sys_vendor 2>/dev/null) || vendor=unknown
  case "$vendor" in
    'Apple Inc.'|'Apple Computer, Inc.') ;;
    *) stop NOT-INTEL-MAC "THIS IS NOT AN INTEL MAC" "The firmware does not identify this computer as an Apple Mac." ;;
  esac
  model=$(cat /sys/class/dmi/id/product_name 2>/dev/null) || model=unknown
  case "$model" in
    MacBook8,1|MacBook9,1|MacBook10,1|MacBookAir[567],[12]|\
    MacBookPro9,[12]|MacBookPro10,[12]|MacBookPro11,[12345]|MacBookPro12,1|MacBookPro1[34],[123]|\
    Macmini6,[12]|Macmini7,1|iMac13,[123]|iMac14,[1234]|iMac15,1|iMac16,[12]|iMac17,1|iMac18,[123]|\
    MacPro5,1|MacPro6,1) ;;
    *) stop UNSUPPORTED-MAC "THIS MAC MODEL IS NOT SUPPORTED" "This profile supports only its listed pre-T2 Intel Mac models." ;;
  esac
  [ -d /sys/firmware/efi ] && [ "$(cat /sys/firmware/efi/fw_platform_size 2>/dev/null)" = 64 ] || \
    stop MAC-EFI "64-BIT EFI IS REQUIRED" "Restart a supported Intel Mac using the EFI Boot entry. Legacy and 32-bit EFI boot are not supported."
  [ -d "$vars" ] && [ -r "$vars" ] && [ -x "$vars" ] && mountpoint -q "$vars" || \
    stop SECUREBOOT-UNKNOWN "SECURE BOOT STATE IS UNKNOWN" "EFI variables are not mounted and readable. The installer cannot check Secure Boot safely."
  secure="$vars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c"
  # Older Apple EFI has no SecureBoot variable. A present variable must be valid and disabled.
  if [ -e "$secure" ] || [ -L "$secure" ]; then
    state=$(od -An -v -tx1 "$secure") || stop SECUREBOOT-UNKNOWN "SECURE BOOT STATE IS UNKNOWN" "The SecureBoot variable cannot be read."
    state=$(printf '%s' "$state" | tr -d ' \n')
    case "$state" in
      0600000000|0700000000) ;;
      0600000001|0700000001) stop SECUREBOOT-ENABLED "SECURE BOOT IS ENABLED" "This Intel Mac profile requires Secure Boot to be disabled. The installer will not change it." ;;
      *) stop SECUREBOOT-UNKNOWN "SECURE BOOT STATE IS UNKNOWN" "The SecureBoot variable has an invalid value. The installer will not change it." ;;
    esac
  fi
  mount -o remount,ro "$vars" || stop NO-BOOT-ENTRY "EFI VARIABLES CANNOT BE PROTECTED" \
    "This Intel Mac install requires read-only EFI variables. Nothing will be installed until they can be protected."
  nvram=false
fi
udevadm settle -t 30 || [ "$profile" != intel-mac ] ||
  stop DISK-INVENTORY "DISK DISCOVERY DID NOT FINISH" "The Mac is still discovering devices. Check its storage and retry."
# The drive that the installer runs from. /cdrom can be a partition of it, or a device on
# top of it: with Ventoy it is /dev/mapper/ventoy, which lsblk does not find. So ask sysfs.
media=$(readlink -f "/sys/dev/block/$(findmnt -no MAJ:MIN /cdrom | tr -d ' ' | sort -u)") || media=unknown
while set -- "$media"/slaves/* && [ -e "$1" ]; do media=$(readlink -f "$1"); done
[ ! -e "$media/partition" ] || media=$(dirname "$media")
media=$(basename "$media")
# Without this drive, the list below could offer the drive that the installer runs from.
[ -e "/sys/block/$media" ] || stop BOOT-DRIVE-UNKNOWN "THE INSTALLER CANNOT FIND ITS OWN USB DRIVE" \
  "It cannot tell which drive it runs from, so it cannot be sure that it leaves that drive alone." \
  "Write the installer to a whole USB drive with stick/flash.sh, and start the PC from that one."

# Internal disks: not the installer, no USB drives and no SD cards. Under 100 MB,
# it is a floppy drive, an empty card reader or a boot area of eMMC. The best one
# comes first: the largest SSD of 60 GB or more, because a smaller one can be a
# cache, and then the largest disk.
# Check lsblk separately. Sorting a partial list can hide its failure and
# make a second internal disk disappear from the ERASE check.
inventory=$(lsblk -dbnro NAME,TYPE,SIZE,ROTA,TRAN) || [ "$profile" != intel-mac ] ||
  stop DISK-INVENTORY "DISK DISCOVERY FAILED" "The installer cannot confirm the complete list of disks."
disks=$(printf '%s\n' "$inventory" | while read -r disk type size rota tran; do
  [ "$type" = disk ] && [ "$disk" != "$media" ] && [ "$tran" != usb ] && [ "$size" -ge 100000000 ] || continue
  [ "$(cat "/sys/block/$disk/device/type" 2>/dev/null)" != SD ] || continue
  if [ "$profile" = intel-mac ]; then
    device=$(readlink -f "/sys/block/$disk") || device=unknown
    case "$tran:$device" in (iscsi:*|fc:*|fcoe:*|nbd:*|*:*/usb[0-9]*/*|*:*/session[0-9]*/*|*:*/rport-*/*) continue ;; esac
    removable=$(cat "/sys/block/$disk/removable" 2>/dev/null) || removable=unknown
    [ "$removable" != 1 ] || continue
    # Keep an unidentified disk in the inventory so ERASE cannot mistake two internal disks for one.
    case "$tran:$removable:$device" in
      (sata:0:/sys/devices/pci*/*|ata:0:/sys/devices/pci*/*|nvme:0:/sys/devices/pci*/*) : ;;
      (*) echo "0 $size $disk"; continue ;;
    esac
  fi
  [ "$rota" = 0 ] && [ "$size" -ge 60000000000 ] && rank=1 || rank=2
  echo "$rank $size $disk"
done | sort -k1,1n -k2,2nr)
case "$disks" in
  "0 "*) stop UNSUPPORTED-DISK "A DISK CANNOT BE IDENTIFIED SAFELY" \
    "The installer cannot confirm that every potential internal disk is local SATA or NVMe storage." \
    "Turn the Mac off and disconnect disks you want to keep. If this still happens, use a supported storage configuration." ;;
esac
if [ -z "$disks" ] && [ "$profile" = intel-mac ]; then
  stop NO-DISK "NO SUPPORTED INTERNAL MAC DISK FOUND" "No internal SATA or NVMe disk was found. USB drives, SD cards and remote disks cannot be installation targets." \
    "Turn the Mac off and check its internal storage. Restart using the EFI Boot entry."
fi
[ -n "$disks" ] || stop NO-DISK "NO INTERNAL DISK FOUND" \
  "The installer sees no disk in this PC that it can use. USB drives and SD cards do not count." \
  "Open the firmware setup of the PC, and set the storage mode to AHCI, not RAID or RST." \
  "Restart and try again."
size=$(echo "$disks" | head -n 1 | cut -d' ' -f2)
target=$(echo "$disks" | head -n 1 | cut -d' ' -f3)
[ "$size" -ge 30000000000 ] || stop DISK-TOO-SMALL "THE DISK IS TOO SMALL" \
  "$(describe "$target") is too small. t3os needs a disk of 30 GB or more." "Use a PC with a larger disk."
# ERASE cannot ask which disk to take, so it works only when there is one.
names=$(echo "$disks" | cut -d' ' -f3)
several() { # <code> <title>
  stop "$1" "$2" "ERASE works only when the PC has one internal disk. This one has:
$(for disk in $names; do describe "$disk"; done)" \
    "Turn the PC off, and disconnect each disk that you want to keep. Or turn it off in the firmware setup." \
    "Start the installer again. Press the down arrow within 5 seconds, and pick ERASE."
}

if ! grep -Eq '(^| )t3os\.erase( |$)' /proc/cmdline; then
  # A whole-disk filesystem can have no partitions. Check both the device
  # tree and the signatures. A failed probe must stop the unattended install.
  for disk in $names; do
    children=$(lsblk -nro NAME "/dev/$disk")
    signatures=$(wipefs --no-act --noheadings --output TYPE "/dev/$disk") || signatures=unreadable
    [ "$children" != "$disk" ] || [ -n "$signatures" ] || continue
    [ "$names" = "$target" ] || several DISKS-NOT-EMPTY "THIS PC HAS SEVERAL DISKS, AND ONE HAS DATA ON IT"
    stop DISK-NOT-EMPTY "THIS PC ALREADY HAS DATA ON ITS DISK" "$(describe "$disk") is not empty." \
      "If t3os just finished installing: remove the USB drive, and press Ctrl+Alt+Del." \
      "If you want to delete everything on this disk and install t3os: press Ctrl+Alt+Del. At the menu, press the down arrow within 5 seconds, and pick ERASE."
  done
elif [ "$names" != "$target" ]; then
  several SEVERAL-DISKS "THIS PC HAS MORE THAN ONE INTERNAL DISK"
fi

# Without room in the firmware for a boot entry, GRUB stops the install, and by then the disk is
# erased. An entry needs less than 1 KB. With less than 4 KB, make the variables read-only: GRUB
# then only warns, and the PC starts from its copy in EFI/BOOT, which adds the entry later. Then
# the installer must not change other entries either. Firmware that does not say how much is free
# has a total of 0. Do not try it with a write: some firmware frees that space only at a restart.
room=$(stat -f -c '%b %a' "$vars" 2>/dev/null) || room="0 0"
if [ "$nvram" = true ] && mountpoint -q "$vars" && [ "${room% *}" -gt 0 ] && [ "${room#* }" -lt 4096 ]; then
  nvram=false
  echo "t3os: the firmware has only ${room#* } bytes for a boot entry. GRUB goes only into EFI/BOOT."
  mount -o remount,ro "$vars" || stop NO-BOOT-ENTRY "THE PC CANNOT STORE A BOOT ENTRY" \
    "Its firmware has no room for one." "Open the firmware setup of the PC, load the default settings, and try again."
fi

echo "t3os: installing on $(describe "$target"). Other disks stay as they are."
config=$(sed "s|@DISK@|/dev/$target|; s|update_nvram: true|update_nvram: $nvram|" /autoinstall.yaml)
printf '%s\n' "$config" >/autoinstall.yaml
describe "$target" >/run/t3os/disk || true
draw step 2
