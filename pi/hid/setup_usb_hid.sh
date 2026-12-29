#!/usr/bin/env bash
# BUDDY AirKeys Phase 4 — Configure Raspberry Pi 4 (USB-C OTG port) as a USB HID Keyboard (/dev/hidg0)
# Run ONCE on Raspberry Pi OS as root: sudo bash setup_usb_hid.sh
# After reboot, run hid_key_server.py with SKYDIVE_AUTH_TOKEN set in environment.
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run as root: sudo bash $0"
  exit 1
fi

BOOT_CFG="/boot/firmware/config.txt"
[[ -f "$BOOT_CFG" ]] || BOOT_CFG="/boot/config.txt"

BOOT_CMD="/boot/firmware/cmdline.txt"
[[ -f "$BOOT_CMD" ]] || BOOT_CMD="/boot/cmdline.txt"

echo "[1/3] Enabling dtoverlay=dwc2 in ${BOOT_CFG}..."
if ! grep -q "^dtoverlay=dwc2$" "$BOOT_CFG"; then
  echo "dtoverlay=dwc2" >> "$BOOT_CFG"
fi

echo "[2/3] Ensuring dwc2 & libcomposite load at boot..."
for mod in dwc2 libcomposite; do
  grep -q "^${mod}$" /etc/modules || echo "$mod" >> /etc/modules
done

if ! grep -q "modules-load=dwc2" "$BOOT_CMD"; then
  sed -i 's/rootwait/rootwait modules-load=dwc2/' "$BOOT_CMD"
fi

echo "[3/3] Creating /usr/local/bin/buddy-hid-gadget.sh..."
cat >/usr/local/bin/buddy-hid-gadget.sh <<'GADGET'
#!/usr/bin/env bash
set -euo pipefail
G="/sys/kernel/config/usb_gadget/buddy_kbd"
modprobe libcomposite
[[ -d "$G" ]] && exit 0

mkdir -p "$G"
cd "$G"
echo 0x1d6b > idVendor   # Linux Foundation
echo 0x0104 > idProduct  # Multifunction Composite Gadget
echo 0x0100 > bcdDevice
echo 0x0200 > bcdUSB

mkdir -p strings/0x409
echo "buddy-airkeys-001" > strings/0x409/serialnumber
echo "HackLab" > strings/0x409/manufacturer
echo "BUDDY AirKeys Keyboard" > strings/0x409/product

mkdir -p configs/c.1/strings/0x409
echo "HID Keyboard" > configs/c.1/strings/0x409/configuration
echo 120 > configs/c.1/MaxPower

mkdir -p functions/hid.usb0
echo 1 > functions/hid.usb0/protocol     # Keyboard
echo 1 > functions/hid.usb0/subclass     # Boot interface
echo 8 > functions/hid.usb0/report_length
# Standard 63-byte USB HID Boot Keyboard Report Descriptor
python3 - <<'PY' > functions/hid.usb0/report_desc
import sys
desc = bytes([
    0x05, 0x01, 0x09, 0x06, 0xA1, 0x01, 0x05, 0x07,
    0x19, 0xE0, 0x29, 0xE7, 0x15, 0x00, 0x25, 0x01,
    0x75, 0x01, 0x95, 0x08, 0x81, 0x02, 0x95, 0x01,
    0x75, 0x08, 0x81, 0x03, 0x95, 0x05, 0x75, 0x01,
    0x05, 0x08, 0x19, 0x01, 0x29, 0x05, 0x91, 0x02,
    0x95, 0x01, 0x75, 0x03, 0x91, 0x03, 0x95, 0x06,
    0x75, 0x08, 0x15, 0x00, 0x25, 0x65, 0x05, 0x07,
    0x19, 0x00, 0x29, 0x65, 0x81, 0x00, 0xC0,
])
sys.stdout.buffer.write(desc)
PY

ln -sf functions/hid.usb0 configs/c.1/
ls /sys/class/udc | head -n 1 > UDC
chmod 660 /dev/hidg0 || true
GADGET
chmod +x /usr/local/bin/buddy-hid-gadget.sh

cat >/etc/systemd/system/buddy-hid-gadget.service <<'UNIT'
[Unit]
Description=BUDDY AirKeys USB HID Keyboard Gadget
After=local-fs.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/buddy-hid-gadget.sh
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable buddy-hid-gadget.service
echo "Done! Reboot the Pi and connect its USB-C power/data port to the host PC."
echo "Then start: SKYDIVE_AUTH_TOKEN=<shared-token> python3 hid_key_server.py"
