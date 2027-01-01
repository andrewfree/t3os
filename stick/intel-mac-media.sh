#!/usr/bin/env bash
# Called by build.sh with a private staging directory. Only the extracted
# FAT copy is writable. Both the USB and optical boot paths must use it.
set -euo pipefail
export LC_ALL=C
action=$1 iso=$2 stage=$3
case $action in
  prepare) visible=grubx64.efi ;;
  verify) visible=bootx64.efi ;;
  *) exit 2 ;;
esac
work=$(mktemp -d "$stage/mac-efi.XXXXXXXX")
trap 'rm -rf "$work"' EXIT

layout=$(xorriso -indev "$iso" -report_el_torito cmd)
if ! grep -Eq "^-boot_image any efi_path='?--interval:appended_partition_2(_start_[0-9]+s_size_[0-9]+d)?:all::'?$" <<<"$layout"; then
  echo "build: expected Ubuntu's EFI boot image in GPT partition 2" >&2
  exit 1
fi
xorriso -osirrox on -indev "$iso" -extract_boot_images "$work/images" \
  -extract "/EFI/boot/$visible" "$work/visible.efi"
esp=$work/images/gpt_part2_efi.img
catalog=("$work"/images/eltorito_img*_uefi.img)
if [[ ${#catalog[@]} != 1 || ! -s $esp || ! -s $work/visible.efi ]] || ! cmp -s "$esp" "${catalog[0]}"; then
  echo "build: expected one matching USB and El Torito EFI image" >&2
  exit 1
fi

if [[ $action == prepare ]]; then
  mcopy -i "$esp" ::/EFI/BOOT/GRUBX64.EFI "$work/grub.efi"
  if ! cmp -s "$work/grub.efi" "$work/visible.efi"; then
    echo "build: EFI partition and ISO contain different GRUB loaders" >&2
    exit 1
  fi
  # There is not enough free space for a second GRUB on Ubuntu's FAT12 ESP.
  chmod u+w "$esp"
  mren -i "$esp" ::/EFI/BOOT/BOOTX64.EFI ::/EFI/BOOT/SHIMX64.EFI </dev/null
  mren -i "$esp" ::/EFI/BOOT/GRUBX64.EFI ::/EFI/BOOT/BOOTX64.EFI </dev/null
  mv "$work/grub.efi" "$stage/mac-grub.efi"
  mv "$esp" "$stage/mac-esp.img"
else
  cmp "$esp" "$stage/mac-esp.img"
  cmp "$work/visible.efi" "$stage/mac-grub.efi"
  mcopy -i "$esp" ::/EFI/BOOT/BOOTX64.EFI "$work/fallback.efi"
  cmp "$work/fallback.efi" "$stage/mac-grub.efi"
fi
