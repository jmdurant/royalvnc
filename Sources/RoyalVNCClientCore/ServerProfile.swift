import Foundation
import RoyalVNCKit

public extension VNCTransport {
    var label: String {
        switch self {
        case .plain: return "Unencrypted VNC"
        case .directTLS: return "Direct TLS"
        case .veNCrypt: return "VeNCrypt"
        }
    }
}

public struct SessionOptions: Codable, Hashable {
    public var transport: VNCTransport = .plain
    public var viewOnly = false
    public var clipboard = false
    public init() {}

    public var allowsClipboard: Bool { clipboard && !viewOnly }
    public var transportLabel: String { transport.label }

    private enum CodingKeys: CodingKey { case transport, viewOnly, clipboard }
    private enum LegacyKeys: CodingKey { case requiresTLS }

    public init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        if values.contains(.transport) {
            transport = try values.decode(VNCTransport.self, forKey: .transport)
        } else {
            let old = try decoder.container(keyedBy: LegacyKeys.self)
            transport = try old.decode(Bool.self, forKey: .requiresTLS) ? .directTLS : .plain
        }
        viewOnly = try values.decode(Bool.self, forKey: .viewOnly)
        clipboard = try values.decode(Bool.self, forKey: .clipboard)
    }
}

public struct ServerProfile: Identifiable, Codable, Hashable {
    public var id: String
    public var name: String
    public var hostname: String
    public var port: UInt16
    public var isFavorite = false
    public var options = SessionOptions()

    public init(name: String, hostname: String, port: UInt16) {
        #if os(iOS)
        self.id = "\(hostname):\(port)"
        #else
        self.id = UUID().uuidString
        #endif
        self.name = name
        self.hostname = hostname
        self.port = port
    }

    private enum CodingKeys: String, CodingKey { case id, name, hostname, port, isFavorite, options }

    public init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        options = try values.decodeIfPresent(SessionOptions.self, forKey: .options) ?? SessionOptions()
        isFavorite = try values.decodeIfPresent(Bool.self, forKey: .isFavorite) ?? false
        name = try values.decode(String.self, forKey: .name)
        hostname = try values.decode(String.self, forKey: .hostname)
        port = try values.decode(UInt16.self, forKey: .port)
        // Original iOS profiles omitted the computed endpoint identity; watch/tv
        // profiles stored UUID strings. Both formats remain readable.
        id = try values.decodeIfPresent(String.self, forKey: .id) ?? "\(hostname):\(port)"
    }
}

public enum ProfileStore {
    private static var key: String {
        #if os(iOS)
        "saved_profiles_ios"
        #else
        "com.royalapps.royalvnc.watch.profiles"
        #endif
    }

    public static func loadAll() -> [ServerProfile] {
        guard let data = UserDefaults.standard.data(forKey: key),
              let profiles = try? JSONDecoder().decode([ServerProfile].self, from: data) else { return [] }
        return profiles
    }

    public static func saveAll(_ profiles: [ServerProfile]) {
        guard let data = try? JSONEncoder().encode(profiles) else { return }
        UserDefaults.standard.set(data, forKey: key)
    }

    public static func replacing(_ original: ServerProfile?, with profile: ServerProfile,
                                 in profiles: [ServerProfile]) -> [ServerProfile]? {
        var updated = profiles
        guard !profiles.contains(where: {
            $0.id != original?.id && $0.port == profile.port &&
            $0.hostname.caseInsensitiveCompare(profile.hostname) == .orderedSame
        }) else { return nil }
        if let original {
            guard let index = profiles.firstIndex(where: { $0.id == original.id }) else { return nil }
            updated[index] = profile
        } else {
            updated.append(profile)
        }
        return updated
    }

    public static func add(_ profile: ServerProfile) {
        var profiles = loadAll()
        #if os(iOS)
        profiles.removeAll { $0.id == profile.id }
        #endif
        profiles.append(profile)
        saveAll(profiles)
    }

    public static func delete(_ profile: ServerProfile) {
        saveAll(loadAll().filter { $0.id != profile.id })
        #if canImport(Security)
        CredentialStore.delete(host: profile.hostname, port: profile.port, transport: profile.options.transport)
        #endif
    }

    public static func update(_ profile: ServerProfile) {
        var profiles = loadAll()
        if let index = profiles.firstIndex(where: { $0.id == profile.id }) { profiles[index] = profile }
        saveAll(profiles)
    }
}
