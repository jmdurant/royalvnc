#if canImport(Security)
import Foundation
import Security

public enum CredentialStore {
    // Profile editors may stage credentials, but only a successful session saves them.
    private struct Endpoint: Hashable {
        let host: String
        let port: UInt16
        let requiresTLS: Bool
    }
    private static var staged: [Endpoint: StoredCredential] = [:]
    private static let lock = NSLock()

    private static func account(host: String, port: UInt16) -> String { "\(host):\(port)" }

    private static func query(host: String, port: UInt16, requiresTLS: Bool) -> [String: Any] {
        if requiresTLS {
            return [kSecClass as String: kSecClassGenericPassword,
                    kSecAttrService as String: "com.royalapps.royalvnc.directTLS",
                    kSecAttrAccount as String: account(host: host, port: port)]
        }
        #if os(iOS)
        // Keep existing iOS keychain addresses so upgrades retain saved passwords.
        return [kSecClass as String: kSecClassGenericPassword,
                kSecAttrService as String: "com.royalapps.royalvnc.ios.\(account(host: host, port: port))"]
        #else
        // tvOS historically used the watch service too; preserve that address.
        return [kSecClass as String: kSecClassGenericPassword,
                kSecAttrService as String: "com.royalapps.royalvnc.watch",
                kSecAttrAccount as String: account(host: host, port: port)]
        #endif
    }

    public static func stage(host: String, port: UInt16, username: String, password: String, requiresTLS: Bool = false) {
        lock.lock()
        defer { lock.unlock() }
        staged[Endpoint(host: host, port: port, requiresTLS: requiresTLS)] = StoredCredential(username: username, password: password)
    }

    public static func save(host: String, port: UInt16, username: String, password: String, requiresTLS: Bool = false) {
        guard let data = try? CredentialCodec.encode(StoredCredential(username: username, password: password)) else { return }
        let key = query(host: host, port: port, requiresTLS: requiresTLS)
        let status = SecItemUpdate(key as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        if status == errSecItemNotFound {
            var insert = key
            insert[kSecValueData as String] = data
            insert[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlocked
            SecItemAdd(insert as CFDictionary, nil)
        }
        lock.lock()
        staged.removeValue(forKey: Endpoint(host: host, port: port, requiresTLS: requiresTLS))
        lock.unlock()
    }

    public static func load(host: String, port: UInt16, requiresTLS: Bool = false) -> StoredCredential? {
        lock.lock()
        let pending = staged[Endpoint(host: host, port: port, requiresTLS: requiresTLS)]
        lock.unlock()
        if let pending { return pending }

        var key = query(host: host, port: port, requiresTLS: requiresTLS)
        key[kSecReturnData as String] = true
        key[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: AnyObject?
        guard SecItemCopyMatching(key as CFDictionary, &result) == errSecSuccess,
              let data = result as? Data else { return nil }
        // Legacy entries are rewritten only after successful authentication.
        return CredentialCodec.decode(data)
    }

    @discardableResult
    public static func delete(host: String, port: UInt16, requiresTLS: Bool = false) -> Bool {
        lock.lock()
        staged.removeValue(forKey: Endpoint(host: host, port: port, requiresTLS: requiresTLS))
        lock.unlock()
        let status = SecItemDelete(query(host: host, port: port, requiresTLS: requiresTLS) as CFDictionary)
        return status == errSecSuccess || status == errSecItemNotFound
    }
}
#endif
