#if canImport(Network)
import XCTest
@testable import RoyalVNCKit

final class VeNCryptTests: XCTestCase {
    private let banner = Array("RFB 003.008\n".utf8)
    private var exchange: [([UInt8], [UInt8])] {
        [(banner, banner), ([3], []), ([1, 19, 2], [19]), ([0, 2], [0, 2]),
         ([0], []), ([2], []), ([0, 0, 1, 2, 0, 0, 1, 5], [0, 0, 1, 5]), ([1], [])]
    }

    func testSelectsOnlyX509VncAndWaitsForFinalAck() throws {
        var negotiation = VeNCryptNegotiation()
        for (input, response) in exchange {
            XCTAssertNotEqual(negotiation.step, .upgrade)
            XCTAssertEqual(negotiation.length, input.count)
            XCTAssertEqual(try negotiation.consume(input), response)
        }
        XCTAssertEqual(negotiation.step, .upgrade)
    }

    func testRejectsDowngradesAndInvalidReplies() throws {
        let invalid: [[UInt8]] = [Array("RFB 003.007\n".utf8), [0], [1, 2, 18], [0, 1],
                                  [1], [0], [0, 0, 0, 1, 5, 0, 1, 2], [0]]
        for (index, bad) in invalid.enumerated() {
            var negotiation = VeNCryptNegotiation()
            for (input, _) in exchange.prefix(index) { _ = try negotiation.consume(input) }
            XCTAssertThrowsError(try negotiation.consume(bad))
            XCTAssertNotEqual(negotiation.step, .upgrade)
        }
    }
}
#endif
