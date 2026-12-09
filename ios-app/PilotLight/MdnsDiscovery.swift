import Foundation
import Network

final class MdnsDiscovery {
    private var browser: NWBrowser?
    private var connections: [NWConnection] = []

    func start(onFound: @escaping (DiscoveredDevice) -> Void) {
        stop()
        let params = NWParameters.tcp
        let descriptor = NWBrowser.Descriptor.bonjour(type: "_earshot._tcp", domain: "local.")
        let browser = NWBrowser(for: descriptor, using: params)
        browser.browseResultsChangedHandler = { [weak self] results, _ in
            for result in results {
                if case .service(let name, _, _, _) = result.endpoint {
                    self?.resolve(endpoint: result.endpoint, name: name, onFound: onFound)
                }
            }
        }
        browser.start(queue: .main)
        self.browser = browser
    }

    private func resolve(endpoint: NWEndpoint, name: String, onFound: @escaping (DiscoveredDevice) -> Void) {
        let conn = NWConnection(to: endpoint, using: .tcp)
        connections.append(conn)
        conn.stateUpdateHandler = { state in
            if case .ready = state,
               let remote = conn.currentPath?.remoteEndpoint,
               case .hostPort(let host, let port) = remote {
                let hostStr = "\(host)".split(separator: "%").first.map(String.init) ?? "\(host)"
                DispatchQueue.main.async {
                    onFound(DiscoveredDevice(name: name, host: hostStr, port: Int(port.rawValue)))
                }
                conn.cancel()
            }
        }
        conn.start(queue: .main)
    }

    func stop() {
        browser?.cancel()
        browser = nil
        connections.forEach { $0.cancel() }
        connections.removeAll()
    }
}
