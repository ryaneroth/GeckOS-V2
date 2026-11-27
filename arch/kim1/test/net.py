#!/usr/bin/env python3
"""Network test: GeckOS's slipd on the memory card's KIMNET port (ser2),
with Python as the rest of the network.

Boots GeckOS in kim1emu with a model of the port (kim1emu/kimnet.py),
starts slipd in the background, then pings the KIM-1 and opens a TCP
connection to slipd's echo service (port 7), checking the replies.

usage: net.py CARD.img [SLIPD]     (SLIPD defaults to slipd)
"""
import os
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[3]
sys.path.insert(0, str(WORKSPACE))
from kim1emu.kim1 import KIM1Emulator  # noqa: E402
from kim1emu.kimnet import KimNet  # noqa: E402

KIM = bytes(int(x) for x in os.environ.get("KIM_IP", "192.168.0.134").split("."))
PC = bytes([192, 168, 0, 10])

card = sys.argv[1]
daemon = sys.argv[2] if len(sys.argv) > 2 else "slipd"
emu = KIM1Emulator(rom_002=(WORKSPACE / "kim1emu/6530-002.bin").read_bytes(),
                   rom_003=(WORKSPACE / "kim1emu/6530-003.bin").read_bytes())
emu.io_bridge_mode = "none"
io = emu.bus.io
io.serial_rx_baud = 9600
io.serial_xonxoff = True              # the terminal honours XON/XOFF
io.set_timer_irq("irq")
io.riot_002.input_a &= 0xFE
emu.set_sd_interface("sdcard6502")
emu.load_sd_image(card)
net = KimNet()
emu.bus.devices.append(net)
emu.reset()
emu.load_binary(HERE.parent / "rom.bin", 0xA000)
cycles = [0]
tick = emu.bus.tick


def counting_tick(n=1):
    cycles[0] += n
    tick(n)


emu.bus.tick = counting_tick
out = []
io.serial_tx_callback = lambda ch: out.append(chr(ch))


def text():
    return "".join(out).replace("\x00", "")


def run(seconds, until=None):
    end = cycles[0] + int(seconds * 1e6)
    while cycles[0] < end:
        emu.run(max_steps=1000)
        if until and until():
            return True
    return False


def type_line(line):
    for ch in line + "\r":
        emu.push_input(ch)
        run(0.1)


# --- packets --------------------------------------------------------------

def csum(data):
    if len(data) % 2:
        data += b"\0"
    s = sum(struct.unpack("!%dH" % (len(data) // 2), data))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return ~s & 0xFFFF


def ip_packet(proto, payload, src=PC, dst=KIM, ident=1):
    hdr = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(payload), ident, 0, 64, proto, 0, src, dst)
    hdr = hdr[:10] + struct.pack("!H", csum(hdr)) + hdr[12:]
    return hdr + payload


def parse_ip(p):
    vhl, _, total, _, _, _, proto, _, src, dst = struct.unpack("!BBHHHBBH4s4s", p[:20])
    hl = (vhl & 15) * 4
    ok = csum(p[:hl]) == 0
    return proto, src, dst, p[hl:total], ok


def tcp_segment(sport, dport, seq, ack, flags, data=b"", src=PC, dst=KIM):
    hdr = struct.pack("!HHIIBBHHH", sport, dport, seq, ack, 5 << 4, flags, 2048, 0, 0)
    pseudo = struct.pack("!4s4sBBH", src, dst, 0, 6, len(hdr) + len(data))
    c = csum(pseudo + hdr + data)
    return hdr[:16] + struct.pack("!H", c) + hdr[18:] + data


def parse_tcp(seg, src, dst):
    sport, dport, seq, ack, off, flags = struct.unpack("!HHIIBB", seg[:14])
    pseudo = struct.pack("!4s4sBBH", src, dst, 0, 6, len(seg))
    return sport, dport, seq, ack, flags, seg[(off >> 4) * 4:], csum(pseudo + seg) == 0


SYN, ACK, PSH, FIN, RST = 0x02, 0x10, 0x08, 0x01, 0x04


def wait_packets(seconds):
    got = []
    run(seconds, lambda: bool(got.extend(net.received()) or got))
    return got


# --- boot -------------------------------------------------------------------

run(0.05)
type_line("")
for ch in "A000 G":
    emu.push_input(ch)
    run(0.06)
run(30, lambda: '"b:lsh -d b:":' in text())
run(30, lambda: text().split('"b:lsh -d b:":')[-1].rstrip().endswith("ok!"))
run(1)
start = len(text())
# (with NO_IP=1, no -i: the daemon learns its address from the first packet)
opt = "" if os.environ.get("NO_IP") else f"-i {'.'.join(map(str, KIM))} "
type_line(f"{daemon} {opt}a:ser2 &")
run(25)
console = text()[start:].replace("\r", "").strip()
print("--- console after starting", daemon)
print(console)
has_echo = "Echo" in console          # slipd's test services
has_telnet = "port 23" in console

ok = True

# --- ping -------------------------------------------------------------------

data = bytes(range(32))
icmp = struct.pack("!BBHHH", 8, 0, 0, 0x1234, 1) + data
icmp = icmp[:2] + struct.pack("!H", csum(icmp)) + icmp[4:]
net.send_packet(ip_packet(1, icmp))
replies = wait_packets(5)
good = False
for p in replies:
    proto, src, dst, payload, hok = parse_ip(p)
    if proto == 1 and src == KIM and dst == PC and payload[0] == 0:
        good = hok and csum(payload) == 0 and payload[4:8] == icmp[4:8] and payload[8:] == data
print("ping:", "reply ok" if good else f"FAILED ({len(replies)} packets: {[p[:24].hex() for p in replies]})")
ok &= good

# --- TCP ------------------------------------------------------------------------

class Tcp:
    """A minimal TCP client over the port model."""
    next_port = 40001

    def __init__(self, port):
        self.sport, self.dport = Tcp.next_port, port
        Tcp.next_port += 1
        self.seq, self.ack, self.ident = 1000, 0, 10
        self.data = b""
        self.closed = False

    def send(self, flags, data=b""):
        if os.environ.get("DEBUG"):
            print(f"   -> {self.sport}->{self.dport} seq={self.seq} ack={self.ack} "
                  f"flags={flags:02x} len={len(data)}")
        self.ident += 1
        net.send_packet(ip_packet(6, tcp_segment(self.sport, self.dport, self.seq, self.ack,
                                                 flags, data), ident=self.ident))
        self.seq += len(data) + (1 if flags & (SYN | FIN) else 0)

    def pump(self, seconds):
        """Take segments for us for a while, acknowledging data."""
        for p in wait_packets(seconds):
            proto, src, dst, seg, hok = parse_ip(p)
            if proto != 6:
                continue
            sport, dport, seq, ack, flags, data, tok = parse_tcp(seg, src, dst)
            if os.environ.get("DEBUG"):
                print(f"   <- {sport}->{dport} seq={seq} ack={ack} flags={flags:02x} "
                      f"len={len(data)} ok={hok and tok}")
            if dport != self.sport or not (hok and tok):
                continue
            if flags & SYN:
                self.ack = seq + 1
                self.send(ACK)
                continue
            if data and seq == self.ack:
                self.data += data
                self.ack += len(data)
            if flags & FIN:
                self.ack += 1
                self.closed = True
            if data or flags & FIN:
                self.send(ACK)

    def connect(self, seconds=10):
        self.send(SYN)
        for _ in range(int(seconds / 0.5)):
            self.pump(0.5)
            if self.ack:
                return True
        return False

    def read_until(self, want, seconds=10):
        for _ in range(int(seconds / 0.5)):
            if want in self.data:
                return True
            self.pump(0.5)
        return want in self.data

    def close(self):
        self.send(ACK | FIN)
        self.pump(2)


# echo service (port 7)
c = Tcp(7)
good = has_echo and c.connect()
if has_echo:
    print("tcp connect:", "ok" if good else "FAILED")
    ok &= good
if good:
    msg = b"hello from the network\r\n"
    c.send(ACK | PSH, msg)
    good = c.read_until(msg, 10)
    print("tcp echo:", "ok" if good else f"FAILED (got {c.data!r})")
    ok &= good
    c.close()

# telnet: log in (tlogin's default user c64, password guest) and run ls
if has_telnet:
    t = Tcp(23)
    good = t.connect()
    print("telnet connect:", "ok" if good else "FAILED")
    ok &= good
    if good:
        # (with the full slipd loaded there is no room left to run
        # another program in the session, so only the built-in echo)
        steps = [(b"ogin", b"c64\r"), (b"assword", b"guest\r"), (b"#", b"echo hi\r")]
        steps += [(b"hi", b"")] if daemon == "slipd" else [(b"hi", b"ls b:\r"), (b"lsmem", b"")]
        for want, reply in steps:
            got = t.read_until(want, 40)
            print(f"telnet: waiting for {want!r}:", "ok" if got else "FAILED")
            if not got:
                print("   received:", t.data.decode("latin-1", "replace")[-300:])
                ok = False
                break
            if reply:
                t.send(ACK | PSH, reply)
        print("--- telnet session")
        print(t.data.decode("latin-1", "replace").replace("\r", ""))
        t.close()

print("all passed" if ok else "FAILED")
sys.exit(0 if ok else 1)
