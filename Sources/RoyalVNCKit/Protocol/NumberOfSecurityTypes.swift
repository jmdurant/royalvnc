#if canImport(FoundationEssentials)
import FoundationEssentials
#else
import Foundation
#endif

extension VNCProtocol {
	struct NumberOfSecurityTypes {
		let number: UInt8

		fileprivate init(number: UInt8) {
			self.number = number
		}
	}
}

extension VNCProtocol.NumberOfSecurityTypes {
	static func receive(connection: NetworkConnectionReading) async throws -> Self {
		let number = try await connection.readUInt8()
		let inst = Self(number: number)

		return inst
	}

	static func receiveFailureReason(connection: NetworkConnectionReading) async throws -> String {
        let length = try await connection.readUInt32()
        guard length <= 65536 else { throw VNCError.protocol(.invalidData) }
        return try await connection.readString(encoding: .utf8, length: Int(length))
	}
}
