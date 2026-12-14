#!/usr/bin/env bash
# Flash EarShot over USB: bootloader, partition table, recovery loader (factory) and main app (ota_0).
# Do not use `idf.py flash`: it writes the main app at the factory offset, over the recovery loader.
# Usage: ./flash_all.sh /dev/serial/by-id/usb-Espressif_USB_JTAG_serial_debug_unit_<MAC>-if00
set -euo pipefail

PORT="${1:?usage: $0 <serial port, e.g. /dev/serial/by-id/usb-Espressif_...-if00>}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if ! command -v esptool.py >/dev/null 2>&1; then
    # shellcheck disable=SC1091
    source "${IDF_PATH:-$HOME/git/esp-idf}/export.sh" >/dev/null 2>&1
fi

for f in build/bootloader/bootloader.bin build/partition_table/partition-table.bin \
         recovery/build/earshot-recovery.bin build/earshot.bin; do
    [[ -f $f ]] || { echo "missing $f: run 'idf.py build' here and in recovery/" >&2; exit 1; }
done

echo "Flashing bootloader, partition table, factory (recovery) and ota_0 (main app) to $PORT..."
python -m esptool --chip esp32c6 -p "$PORT" -b 460800 \
    --before default_reset --after no_reset write_flash \
    --flash_mode dio --flash_size 4MB --flash_freq 80m \
    0x0      build/bootloader/bootloader.bin \
    0x8000   build/partition_table/partition-table.bin \
    0x10000  recovery/build/earshot-recovery.bin \
    0xF0000  build/earshot.bin

echo "Switching the boot slot to ota_0..."
python "$IDF_PATH/components/app_update/otatool.py" --port "$PORT" switch_ota_partition --slot 0

echo "Done: EarShot boots the main app from ota_0."
