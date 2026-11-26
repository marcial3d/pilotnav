// SPDX-License-Identifier: GPL-3.0-or-later
//
// PilotNav's Bluetooth link on macOS: a tiny helper app inside the add-on.
//
// Over Bluetooth the Pilot Pro's analog stick, knobs and buttons arrive only
// as notifications on XPPen's own GATT service (FFE0, characteristic 0003);
// macOS doesn't expose them as HID. Blender can't use Bluetooth itself (its
// Info.plist has no Bluetooth usage description, so macOS would stop it), so
// PilotNav starts this helper, which has its own Bluetooth permission and
// forwards each report to PilotNav over a local UDP socket:
//
//   helper -> PilotNav   "R" + report bytes     a device report
//                        "S" + status text      searching / connected / ...
//   PilotNav -> helper   "P"                    still here (ping)
//                        "Q"                    quit
//
// It quits when PilotNav says so, when PilotNav stops pinging for 15 s, or
// when the Blender process that started it is gone.
//
// Usage: PilotNav --port <udp port> --parent <pid>

import CoreBluetooth
import Foundation

let service = CBUUID(string: "FFE0")
let reports = CBUUID(string: "00000003-0000-1000-8000-00805F9B34FB")
let hid = CBUUID(string: "1812")

func argument(_ name: String) -> Int? {
    let args = CommandLine.arguments
    guard let i = args.firstIndex(of: name), i + 1 < args.count else { return nil }
    return Int(args[i + 1])
}

final class Bridge: NSObject, CBCentralManagerDelegate, CBPeripheralDelegate {
    let sock: Int32
    var dest = sockaddr_in()
    let parent: pid_t
    var central: CBCentralManager!
    var peripheral: CBPeripheral?
    var status = "starting"
    var lastPing = Date()

    init(port: UInt16, parent: pid_t) {
        self.parent = parent
        sock = socket(AF_INET, SOCK_DGRAM, 0)
        _ = fcntl(sock, F_SETFL, O_NONBLOCK)
        dest.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        dest.sin_family = sa_family_t(AF_INET)
        dest.sin_port = port.bigEndian
        dest.sin_addr.s_addr = inet_addr("127.0.0.1")
        super.init()
        central = CBCentralManager(delegate: self, queue: nil)
        Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in self?.tick() }
    }

    func send(_ kind: Character, _ data: [UInt8]) {
        var buf = [kind.asciiValue!] + data
        let size = socklen_t(MemoryLayout<sockaddr_in>.size)
        _ = withUnsafePointer(to: &dest) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                sendto(sock, &buf, buf.count, 0, $0, size)
            }
        }
    }

    func say(_ text: String) {
        status = text
        send("S", Array(text.utf8))
    }

    func tick() {
        var buf = [UInt8](repeating: 0, count: 16)
        while recv(sock, &buf, buf.count, 0) > 0 {
            if buf[0] == Character("Q").asciiValue! { exit(0) }
            lastPing = Date()
        }
        if parent > 0 && kill(parent, 0) != 0 { exit(0) }
        if Date().timeIntervalSince(lastPing) > 15 { exit(0) }
        say(status)  // also tells PilotNav the helper is alive
    }

    // MARK: finding the Pilot Pro

    func centralManagerDidUpdateState(_ c: CBCentralManager) {
        switch c.state {
        case .poweredOn: find()
        case .unauthorized: say("unauthorized")
        case .poweredOff: say("off")
        case .unsupported: say("unsupported")
        default: say("waiting")
        }
    }

    func isPilot(_ p: CBPeripheral) -> Bool {
        (p.name ?? "").localizedCaseInsensitiveContains("Pilot")
    }

    func find() {
        guard central.state == .poweredOn, peripheral == nil else { return }
        // The Pilot Pro is usually already connected to the Mac (it is a
        // Bluetooth keyboard/mouse too), so it doesn't advertise: ask for it.
        let known = central.retrieveConnectedPeripherals(withServices: [service])
            + central.retrieveConnectedPeripherals(withServices: [hid])
        if let p = known.first(where: isPilot) {
            connect(p)
        } else {
            say("searching")
            central.scanForPeripherals(withServices: nil)
            DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [weak self] in
                guard let self, self.peripheral == nil else { return }
                self.central.stopScan()
                self.find()
            }
        }
    }

    func centralManager(_ c: CBCentralManager, didDiscover p: CBPeripheral,
                        advertisementData: [String: Any], rssi: NSNumber) {
        if isPilot(p) {
            c.stopScan()
            connect(p)
        }
    }

    func connect(_ p: CBPeripheral) {
        peripheral = p
        p.delegate = self
        say("connecting")
        central.connect(p)
    }

    func retry() {
        peripheral = nil
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in self?.find() }
    }

    func centralManager(_ c: CBCentralManager, didConnect p: CBPeripheral) {
        p.discoverServices([service])
    }

    func centralManager(_ c: CBCentralManager, didFailToConnect p: CBPeripheral, error: Error?) {
        say("searching")
        retry()
    }

    func centralManager(_ c: CBCentralManager, didDisconnectPeripheral p: CBPeripheral, error: Error?) {
        say("lost")
        retry()
    }

    // MARK: subscribing to the reports

    func peripheral(_ p: CBPeripheral, didDiscoverServices error: Error?) {
        guard let s = p.services?.first(where: { $0.uuid == service }) else {
            say("no XPPen service")
            return
        }
        p.discoverCharacteristics([reports], for: s)
    }

    func peripheral(_ p: CBPeripheral, didDiscoverCharacteristicsFor s: CBService, error: Error?) {
        guard let ch = s.characteristics?.first(where: { $0.uuid == reports }) else {
            say("no report characteristic")
            return
        }
        p.setNotifyValue(true, for: ch)
    }

    func peripheral(_ p: CBPeripheral, didUpdateNotificationStateFor ch: CBCharacteristic, error: Error?) {
        say(error == nil && ch.isNotifying ? "connected" : "subscribe failed")
    }

    func peripheral(_ p: CBPeripheral, didUpdateValueFor ch: CBCharacteristic, error: Error?) {
        if let value = ch.value { send("R", [UInt8](value)) }
    }
}

guard let port = argument("--port"), port > 0, port < 65536 else {
    FileHandle.standardError.write("usage: PilotNav --port <udp port> --parent <pid>\n".data(using: .utf8)!)
    exit(2)
}
let bridge = Bridge(port: UInt16(port), parent: pid_t(argument("--parent") ?? 0))
RunLoop.main.run()
