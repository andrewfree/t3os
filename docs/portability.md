# Porting t3os

This independent fork is a place to adapt the installer and installed system
to other environments. It starts with the Ubuntu 26.04 Server installer for
x86-64. There is no separate fork release yet. The download, update and
feedback destinations in the upstream code still point to upstream services.

## Where a port starts

| What changes | Start here | What to check |
| --- | --- | --- |
| Build computer | [Image builder](../stick/build.sh) | The host can build an image without changing the OS installed on the target. |
| Target OS | [Autoinstall](../stick/autoinstall.yaml), [late install](../stick/late.sh), [packages](../stick/root/usr/local/lib/t3os/packages.sh) | The installer, package manager, service manager and first boot work together. |
| Boot media and disks | [GRUB menu](../stick/grub.cfg), [disk selection](../stick/early.sh) | The installer identifies its own media and refuses ambiguous or unsafe disk choices. |

For example, a machine with only a USB drive and an SD card has no eligible
internal disk. The current installer stops with `NO-DISK`. Selecting **ERASE**
does not make either device eligible. Starting a kernel from removable media
and installing an OS on that media are separate capabilities.

## Intel Mac installer

Use this experimental profile for an older Intel Mac that hangs in Ubuntu's
first EFI loader or during graphics initialization. It still installs Ubuntu
26.04 Server on an internal disk. The default build keeps Ubuntu's boot path.
There is no support here for a diskless install, T2 Macs, 32-bit EFI or Apple
Silicon. A model match means the installer can proceed to its disk checks.
It does not establish that someone tested that model.

### Before building

1. Use a spare Mac. Back up its data and disconnect other drives, including
   Thunderbolt storage. An external PCIe drive can look like an internal one.
   **Installation erases the selected disk.** The unattended entry requires
   empty disks. The explicit **ERASE** entry requires a single eligible disk.
2. Check the model identifier against the list in [early.sh](../stick/early.sh).
   The profile includes MacBookPro9,1 and selected pre-T2 MacBook, MacBook Air,
   MacBook Pro, Mac mini, iMac and Mac Pro models. It requires 64-bit EFI and
   local SATA, ATA or NVMe storage. A machine with only USB or SD media will stop.
3. Use wired Ethernet for first boot. Basic graphics (`nomodeset`) can limit
   resolution and acceleration. This profile does not install Wi-Fi or GPU
   drivers specific to Apple hardware.
4. Use this fork's source checkout. The upstream release download does not
   contain this profile. Follow the [builder settings](../stick/README.md#settings)
   and install **mtools** in addition to xorriso. The builder needs
   `mcopy`, `mren` and an xorriso version with `-extract_boot_images`.

Set `T3OS_INTEL_MAC=1` in your build settings or pass it to the builder.
From the checkout root, with `T3OS_CONFIG` pointing at your private settings,
run this command to **build the image only**.

```sh
T3OS_INTEL_MAC=1 T3OS_CONFIG="${T3OS_CONFIG:?}" stick/build.sh
```

The default output name ends in `-intel-mac.iso`. Keep it private. It contains
the machine's SSH host key and any credentials you included. Follow the
[USB instructions](setup-by-hand.md) only after confirming the device and
your backup. Hold Option at startup and select the USB **EFI Boot** entry.
Once installation finishes, remove the USB drive and start from the internal
EFI volume. If it does not start automatically, use Option to select it.

### What the profile changes

The builder uses the GRUB binary already in the Ubuntu image. It places
GRUB directly at the fallback boot path in the ISO filesystem and the
appended EFI partition, then checks the finished image before publishing it.
The small FAT image reuses GRUB's existing space and keeps shim under a
separate name. The profile does not turn off Secure Boot. The installer
refuses an enabled or malformed Secure Boot state. Older supported firmware
can omit the variable entirely.

The installer protects EFI variables with a read-only mount and tells
Ubuntu to skip NVRAM updates. On the installed disk, it uses the EFI
partition mounted at `/boot/efi` and checks the device against `fstab`.
It copies Ubuntu's GRUB and configuration redirect to `EFI/BOOT` and keeps
the distribution's signed packages installed. APT refreshes the fallback
after package operations. A missing, read-only or mismatched EFI mount
causes the refresh to fail. Check the mount before retrying an update.

### Testing scope

The media tests use small generated images. The target tests simulate disk
inventory, firmware state and EFI mounts. To test a full installation on a
disposable Linux KVM host, the [VM test](../tests/vm-install.sh) accepts
`T3OS_INTEL_MAC=1`. It sets a MacBookPro9,1 model identifier and checks
the fallback and kernel arguments after first boot. The test temporarily
changes firewall rules for its user. Use an isolated test host.
OVMF tests cannot reproduce every Apple firmware or GPU problem.

## Evidence for a new target

Start with the [simulated disk tests](../tests/test_installer.py). Cover
empty disks, disks with data, removable media and failed probes. Keep the
existing safety checks on the default path.

Before describing an installer as working, test it in a disposable VM from
image creation through first boot and a second unattended restart. Record
the distribution, version, architecture, firmware mode and storage layout.
Report hardware tests separately from VM results.

Use synthetic settings in examples. Keep generated images, keys, device
identifiers and machine-specific network configuration out of the repository.
The [upstream license](../LICENSE) applies.
