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
