import CryptoKit
import Foundation
import Security

/// This Finder extension keeps its own non-synchronizing acquisition key in the macOS login keychain.
enum CustodySigningKey {
    static func load(service: String) throws -> Curve25519.Signing.PrivateKey {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: "verified-copy-ed25519-v1",
        ]
        func existing() throws -> Curve25519.Signing.PrivateKey? {
            var value: CFTypeRef?
            var lookup = query
            lookup[kSecReturnData as String] = true
            let code = SecItemCopyMatching(lookup as CFDictionary, &value)
            if code == errSecItemNotFound { return nil }
            guard code == errSecSuccess, let bytes = value as? Data else { throw keychainError(code) }
            return try Curve25519.Signing.PrivateKey(rawRepresentation: bytes)
        }
        if let key = try existing() { return key }
        let fresh = Curve25519.Signing.PrivateKey()
        var entry = query
        entry[kSecValueData as String] = fresh.rawRepresentation
        let code = SecItemAdd(entry as CFDictionary, nil)
        if code == errSecSuccess { return fresh }
        if code == errSecDuplicateItem, let key = try existing() { return key }
        throw keychainError(code)
    }

    private static func keychainError(_ code: OSStatus) -> NSError {
        NSError(domain: NSOSStatusErrorDomain, code: Int(code), userInfo: [
            NSLocalizedDescriptionKey: "The local custody signing key is unavailable (Keychain error \(code)).",
        ])
    }
}
