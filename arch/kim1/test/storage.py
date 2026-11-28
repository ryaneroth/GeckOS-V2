"""Drive b: for the emulator tests: an SD card image (sdcard6502 adapter on
the 6530's port A), or with a .imd file a disk on the memory card's floppy
controller (kim1emu/k1013.py) - which needs a ROM built with STORAGE=fdc."""
from pathlib import Path

HERE = Path(__file__).resolve().parent


def is_disk(path):
    return str(path).lower().endswith(".imd")


def attach(emu, path, sd_card_type=None):
    built = (HERE.parent / "storage.stamp")
    built = built.read_text().strip() if built.exists() else "sd"
    want = "fdc" if is_disk(path) else "sd"
    if built != want:
        raise SystemExit(f"{path}: rom.bin is built for STORAGE={built}; "
                         f"run make STORAGE={want}")
    if is_disk(path):
        from kim1emu.k1013 import K1013
        fdc = K1013(emu.bus)
        fdc.mount(0, path)
        emu.bus.devices.append(fdc)
        return fdc
    emu.set_sd_interface("sdcard6502")
    if sd_card_type:
        emu.bus.io.sd.card_type = sd_card_type
    emu.load_sd_image(path)
    return None


def save(emu, path):
    if not is_disk(path):            # (a disk image is written as it goes)
        emu.save_sd_image(path)
