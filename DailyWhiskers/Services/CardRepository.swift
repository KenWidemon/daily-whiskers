import Foundation
import SQLite3

enum CardStorageError: Error, LocalizedError {
    case unavailable, unsupportedSchema, database(Int32)
    var errorDescription: String? {
        switch self {
        case .unavailable: "This saved card is unavailable. Its original content could not be verified. Try again; no replacement artwork will be used."
        case .unsupportedSchema: "Saved Cards needs a newer version of Daily Whiskers. Your collection has not been changed."
        case .database: "Saved Cards could not be read or updated. Check available device storage and try again."
        }
    }
}

struct FavoriteRecord: Identifiable, Sendable {
    let id: String
    let quote: String
    let sequence: Int64
}

/// All durable content and references commit in one SQLite transaction, on one actor.
/// No identity, ownership, or lifecycle dependency on the authentication session.
actor CardRepository {
    static let shared: CardRepository = {
#if DEBUG && CI_SMOKE_TESTING
        if let url = CISmokeMode.bonusFixtureURL { return CardRepository(url: url) }
        if let url = CISmokeMode.mischiefFixtureURL { return CardRepository(url: url) }
        if let url = CISmokeMode.savedCardsFixtureURL { return CardRepository(url: url) }
#endif
        return CardRepository(url: FileManager.default.urls(for: .applicationSupportDirectory,
            in: .userDomainMask)[0].appendingPathComponent("SavedCards/cards.sqlite"))
    }()
    let url: URL
    private var database: OpaquePointer?
    private let beforeCommit: (@Sendable () throws -> Void)?
    // Monotonic samples remain in memory, never in a backup or export.
    private var mischiefObservation: MischiefClock?
    private var activeShares: [UUID: String] = [:]

    init(url: URL, clock: MischiefClock = .now(), beforeCommit: (@Sendable () throws -> Void)? = nil) {
        self.url = url
        self.beforeCommit = beforeCommit
        self.mischiefObservation = clock
    }
    deinit { if let database { sqlite3_close(database) } }

    private func open() throws {
        guard database == nil else { return }
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        var directory = url.deletingLastPathComponent()
        var backup = URLResourceValues()
        backup.isExcludedFromBackup = false
        try directory.setResourceValues(backup)
        var connection: OpaquePointer?
        let result = sqlite3_open_v2(url.path, &connection, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE | SQLITE_OPEN_FULLMUTEX, nil)
        guard result == SQLITE_OK else {
            if let connection { sqlite3_close(connection) }
            throw CardStorageError.database(result)
        }
        database = connection
        do {
            sqlite3_busy_timeout(connection, 3000)
            try execute("PRAGMA foreign_keys=ON")
            let version = try scalar("PRAGMA user_version")
            guard version <= 2 else { throw CardStorageError.unsupportedSchema }
            // Rollback journal keeps a closed backup self-contained, with FULL durability.
            try execute("PRAGMA journal_mode=DELETE")
            try execute("PRAGMA synchronous=FULL")
            if version == 0 {
                // Never interpret an unknown populated database as an empty installation.
                guard try scalar("SELECT count(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'") == 0
                else { throw CardStorageError.unsupportedSchema }
                try transaction {
                    try execute("CREATE TABLE artwork(checksum TEXT PRIMARY KEY, bytes BLOB NOT NULL)")
                    try execute("CREATE TABLE snapshot(id TEXT PRIMARY KEY, metadata BLOB NOT NULL, artwork_checksum TEXT NOT NULL REFERENCES artwork(checksum))")
                    try execute("CREATE TABLE favorite(sequence INTEGER PRIMARY KEY AUTOINCREMENT, snapshot_id TEXT NOT NULL UNIQUE REFERENCES snapshot(id), quote TEXT NOT NULL)")
                    // Permanent local-date references preserve bonus allowance and exact content.
                    try execute("CREATE TABLE day_selection(local_date TEXT NOT NULL, slot TEXT NOT NULL, snapshot_id TEXT NOT NULL REFERENCES snapshot(id), time_zone TEXT NOT NULL, PRIMARY KEY(local_date,slot))")
                    try execute("PRAGMA user_version=1")
                }
            }
            if version < 2 {
                try transaction {
                    try execute("CREATE TABLE mischief_state(id INTEGER PRIMARY KEY CHECK(id=1), state BLOB NOT NULL)")
                    var initial = MischiefState()
#if DEBUG && CI_SMOKE_TESTING
                    if let seed = CISmokeMode.mischiefFixtureSeed { initial.seed = seed }
#endif
                    try execute("INSERT INTO mischief_state VALUES(1,?)", [.data(try JSONEncoder().encode(initial))])
                    try execute("PRAGMA user_version=2")
                }
            }
        } catch {
            sqlite3_close(connection)
            database = nil
            throw error
        }
    }

    func mischiefState() throws -> MischiefState {
        try open()
        let statement = try prepare("SELECT state FROM mischief_state WHERE id=1")
        defer { sqlite3_finalize(statement) }
        guard try step(statement) == SQLITE_ROW else { throw CardStorageError.unavailable }
        let state = try JSONDecoder().decode(MischiefState.self, from: data(statement, 0))
        try state.validate()
        return state
    }

    private func writeMischief(_ state: MischiefState) throws {
        try state.validate()
        try execute("UPDATE mischief_state SET state=? WHERE id=1", [.data(try JSONEncoder().encode(state))])
    }

    /// The existing foreground/day-change checks keep a clock observation even
    /// when the user is revisiting a retained Bonus. This never changes lastReveal.
    func observeMischiefClock(_ clock: MischiefClock = .now()) throws {
        // A queued lifecycle observation can arrive after a newer Bonus request.
        guard mischiefObservation.map({ clock.elapsed >= $0.elapsed }) ?? true else { return }
        try open()
        try transaction {
            var state = try mischiefState()
            try state.observe(clock, previous: mischiefObservation)
            try writeMischief(state)
        }
        mischiefObservation = clock
    }

    func setMischiefEnabled(_ enabled: Bool, clock: MischiefClock = .now()) throws {
#if DEBUG && CI_SMOKE_TESTING
        CISmokeMode.recordSwitchTrace("repository.begin requested=\(enabled)")
#endif
        try open()
        try transaction {
            var state = try mischiefState()
            try state.observe(clock, previous: mischiefObservation)
            state.enabled = enabled
            try writeMischief(state)
        }
#if DEBUG && CI_SMOKE_TESTING
        CISmokeMode.recordSwitchTrace("repository.commit enabled=\(enabled)")
#endif
        mischiefObservation = clock
    }

    func favorites() throws -> [FavoriteRecord] {
        try open()
        let statement = try prepare("SELECT snapshot_id,quote,sequence FROM favorite ORDER BY sequence DESC")
        defer { sqlite3_finalize(statement) }
        var records: [FavoriteRecord] = []
        while try step(statement) == SQLITE_ROW {
            records.append(FavoriteRecord(id: string(statement, 0), quote: string(statement, 1), sequence: sqlite3_column_int64(statement, 2)))
        }
        return records
    }

    func save(_ card: RetainedCard) throws {
        try open()
        try card.snapshot.validate(artwork: card.artwork)
        try transaction {
            try retain(card)
            try execute("INSERT OR IGNORE INTO favorite(snapshot_id,quote) VALUES(?,?)", [.text(card.snapshot.id), .text(card.snapshot.quote)])
        }
    }

    private func retain(_ card: RetainedCard) throws {
        // Same pixels/text with a different lossless encoding retain the first exact bytes.
        if try exists(card.snapshot.id) {
            _ = try load(card.snapshot.id)
        } else {
            try execute("INSERT OR IGNORE INTO artwork VALUES(?,?)", [.text(card.snapshot.artworkChecksum), .data(card.artwork)])
            let storedArtwork = try prepare("SELECT bytes FROM artwork WHERE checksum=?", [.text(card.snapshot.artworkChecksum)])
            defer { sqlite3_finalize(storedArtwork) }
            guard try step(storedArtwork) == SQLITE_ROW,
              ArtworkIdentity.checksum(data(storedArtwork, 0)) == card.snapshot.artworkChecksum
            else { throw CardStorageError.unavailable }
            try execute("INSERT INTO snapshot VALUES(?,?,?)", [.text(card.snapshot.id),
            .data(try JSONEncoder().encode(card.snapshot)), .text(card.snapshot.artworkChecksum)])
        }
    }

    /// Existing selections do not depend on the current content pack or Today's capture.
    /// An unreadable selection throws instead of granting another selection for that date.
    func retainedBonus(on day: BonusDay) throws -> RetainedCard? {
        try open()
        let existing = try prepare("SELECT snapshot_id FROM day_selection WHERE local_date=? AND slot='bonus'", [.text(day.key)])
        defer { sqlite3_finalize(existing) }
        guard try step(existing) == SQLITE_ROW else { return nil }
        return try load(string(existing, 0))
    }

    /// The ledger and immutable content commit together, including across repository instances.
    func bonus(on day: BonusDay, today: RetainedCard, candidates: [DailyCard],
               clock suppliedClock: MischiefClock? = nil,
               shadow: () throws -> RetainedCard = { try ShadowLordCard.capture() },
               artwork: (DailyCard) throws -> Data = { try BundledCardArtwork.bytes(for: $0) }) throws -> RetainedCard {
        try open()
        // Production samples inside the actor, after any queued lifecycle writes.
        // Injected samples older in continuous time use the latest observation;
        // a real wall-clock rollback still has a newer continuous timestamp.
        let sample = suppliedClock ?? .now()
        let clock = mischiefObservation.flatMap { $0.elapsed > sample.elapsed ? $0 : nil } ?? sample
        var result: RetainedCard?
        var observedClock = false
        try transaction {
            if let existing = try retainedBonus(on: day) {
                result = existing
                return
            }
            try today.snapshot.validate(artwork: today.artwork)
            var mischief = try mischiefState()
            try mischief.observe(clock, previous: mischiefObservation)
            observedClock = true
            let reveal = mischief.eligible(on: day, at: clock) && MischiefState.selected(seed: mischief.seed, day: day.key)
            if reveal {
                // Fail closed if the selected rare content cannot be retained. Do not
                // swap content or consume cooldown on a failed transaction.
                let selected = try shadow()
                try selected.snapshot.validate(artwork: selected.artwork)
                guard selected.snapshot.cardID == ShadowLordCard.card.id,
                      selected.snapshot.cardID != today.snapshot.cardID,
                      selected.snapshot.quote != today.snapshot.quote,
                      selected.snapshot.artworkPixelDigest != today.snapshot.artworkPixelDigest
                else { throw BonusCardError.noDistinctContent }
                result = selected
            }
            let recent = try prepare("SELECT s.metadata FROM day_selection d JOIN snapshot s ON s.id=d.snapshot_id WHERE d.slot='bonus' ORDER BY d.rowid DESC LIMIT 7")
            defer { sqlite3_finalize(recent) }
            var history: [CardSnapshot] = []
            while try step(recent) == SQLITE_ROW {
                // Recency is a best-effort preference. A damaged historical record
                // remains unavailable on its date, but cannot block later dates.
                if let snapshot = try? JSONDecoder().decode(CardSnapshot.self, from: data(recent, 0)) {
                    history.append(snapshot)
                }
            }
            // Prefer unseen identities before decoding artwork. A final pixel check also
            // catches duplicate images with different filenames or stable IDs.
            let ordered = candidates.sorted { left, right in
                let leftSeen = history.contains { $0.cardID == left.id || $0.quote == left.quote }
                let rightSeen = history.contains { $0.cardID == right.id || $0.quote == right.quote }
                if leftSeen != rightSeen { return !leftSeen }
                return ArtworkIdentity.checksum(Data((day.key + ":" + left.id).utf8)) <
                    ArtworkIdentity.checksum(Data((day.key + ":" + right.id).utf8))
            }
            var fallback: RetainedCard?
            for candidate in ordered where result == nil {
                guard candidate.id != ShadowLordCard.card.id, !candidate.id.isEmpty, !candidate.archetype.isEmpty,
                      !candidate.quote.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                      candidate.id != today.snapshot.cardID,
                      candidate.quote != today.snapshot.quote,
                      let captured = try? CardSnapshot.capture(card: candidate, artwork: artwork(candidate)),
                      captured.snapshot.artworkPixelDigest != today.snapshot.artworkPixelDigest else { continue }
                // Do not select a version whose retained bytes/metadata are damaged.
                // Other valid candidates can still satisfy this new date.
                if try exists(captured.snapshot.id), (try? load(captured.snapshot.id)) == nil { continue }
                let seen = history.contains {
                    $0.cardID == captured.snapshot.cardID || $0.quote == captured.snapshot.quote ||
                    $0.artworkPixelDigest == captured.snapshot.artworkPixelDigest
                }
                if !seen { result = captured; break }
                if fallback == nil { fallback = captured }
            }
            result = result ?? fallback
            guard let selected = result else { throw BonusCardError.noDistinctContent }
            try retain(selected)
            try execute("INSERT INTO day_selection(local_date,slot,snapshot_id,time_zone) VALUES(?,'bonus',?,?)",
                        [.text(day.key), .text(selected.snapshot.id), .text(day.timeZone)])
            mischief.latestDay = max(mischief.latestDay ?? "", day.key)
            if reveal { mischief.lastReveal = clock.date }
            try writeMischief(mischief)
            // Return the repository's first exact encoding if this version was saved before.
            result = try load(selected.snapshot.id)
        }
        guard let result else { throw BonusCardError.noDistinctContent }
        if observedClock { mischiefObservation = clock }
        return result
    }

    func capture(_ card: DailyCard) throws -> RetainedCard {
        try CardSnapshot.capture(card: card, artwork: BundledCardArtwork.bytes(for: card))
    }

    func load(_ id: String) throws -> RetainedCard {
        try open()
        let statement = try prepare("SELECT s.metadata,a.bytes,s.artwork_checksum FROM snapshot s JOIN artwork a ON a.checksum=s.artwork_checksum WHERE s.id=?", [.text(id)])
        defer { sqlite3_finalize(statement) }
        guard try step(statement) == SQLITE_ROW else { throw CardStorageError.unavailable }
        let snapshot = try JSONDecoder().decode(CardSnapshot.self, from: data(statement, 0))
        let bytes = data(statement, 1)
        guard snapshot.id == id, snapshot.artworkChecksum == string(statement, 2) else { throw CardStorageError.unavailable }
        try snapshot.validate(artwork: bytes)
        return RetainedCard(snapshot: snapshot, artwork: bytes)
    }

    func remove(_ id: String) throws {
        try open()
        try transaction {
            try execute("DELETE FROM favorite WHERE snapshot_id=?", [.text(id)])
            try collectUnreferenced()
        }
    }

    func clearFavorites() throws {
        try open()
        try transaction {
            try execute("DELETE FROM favorite")
            try collectUnreferenced()
        }
    }

    // A share lease prevents future callers from deleting disk content while exporting.
    // Current UI also owns a complete in-memory RetainedCard through cancellation/retry.
    func beginShare(_ id: String) throws -> (UUID, RetainedCard) {
        let card = try load(id)
        let token = UUID()
        activeShares[token] = id
        return (token, card)
    }
    func endShare(_ token: UUID) throws {
        activeShares.removeValue(forKey: token)
        try open()
        try transaction { try collectUnreferenced() }
    }

    /// Consistent SQLite backup includes snapshots, artwork and the future date ledger.
    func backup(to destination: URL) throws {
        try open()
        guard !FileManager.default.fileExists(atPath: destination.path) else { throw CardStorageError.unavailable }
        var target: OpaquePointer?
        let result = sqlite3_open(destination.path, &target)
        guard result == SQLITE_OK else { if let target { sqlite3_close(target) }; throw CardStorageError.database(result) }
        defer { sqlite3_close(target) }
        guard let backup = sqlite3_backup_init(target, "main", database, "main") else { throw CardStorageError.database(sqlite3_errcode(target)) }
        let copied = sqlite3_backup_step(backup, -1)
        let finished = sqlite3_backup_finish(backup)
        guard copied == SQLITE_DONE, finished == SQLITE_OK else { throw CardStorageError.database(finished == SQLITE_OK ? copied : finished) }
    }

    private func collectUnreferenced() throws {
        let pins = Array(Set(activeShares.values))
        let placeholders = pins.map { _ in "?" }.joined(separator: ",")
        try execute("DELETE FROM snapshot WHERE id NOT IN (SELECT snapshot_id FROM favorite) AND id NOT IN (SELECT snapshot_id FROM day_selection) AND id NOT IN (\(placeholders))", pins.map { .text($0) })
        try execute("DELETE FROM artwork WHERE checksum NOT IN (SELECT artwork_checksum FROM snapshot)")
    }
    private func exists(_ id: String) throws -> Bool {
        let statement = try prepare("SELECT 1 FROM snapshot WHERE id=?", [.text(id)])
        defer { sqlite3_finalize(statement) }
        return try step(statement) == SQLITE_ROW
    }
    private func transaction(_ body: () throws -> Void) throws {
        try execute("BEGIN IMMEDIATE")
        do {
            try body()
            try beforeCommit?()
            try execute("COMMIT")
        } catch {
            try? execute("ROLLBACK")
            throw error
        }
    }
    private enum Value { case text(String), data(Data) }
    private func prepare(_ sql: String, _ values: [Value] = []) throws -> OpaquePointer {
        var statement: OpaquePointer?
        let result = sqlite3_prepare_v2(database, sql, -1, &statement, nil)
        guard result == SQLITE_OK, let statement else { throw CardStorageError.database(result) }
        let transient = unsafeBitCast(-1, to: sqlite3_destructor_type.self)
        for (index, value) in values.enumerated() {
            let code: Int32
            switch value {
            case .text(let text): code = text.withCString { sqlite3_bind_text(statement, Int32(index + 1), $0, Int32(text.utf8.count), transient) }
            case .data(let data): code = data.withUnsafeBytes { sqlite3_bind_blob(statement, Int32(index + 1), $0.baseAddress, Int32(data.count), transient) }
            }
            guard code == SQLITE_OK else { sqlite3_finalize(statement); throw CardStorageError.database(code) }
        }
        return statement
    }
    private func step(_ statement: OpaquePointer) throws -> Int32 {
        let result = sqlite3_step(statement)
        guard result == SQLITE_ROW || result == SQLITE_DONE else { throw CardStorageError.database(result) }
        return result
    }
    private func execute(_ sql: String, _ values: [Value] = []) throws {
        let statement = try prepare(sql, values)
        defer { sqlite3_finalize(statement) }
        _ = try step(statement)
    }
    private func scalar(_ sql: String) throws -> Int64 {
        let statement = try prepare(sql)
        defer { sqlite3_finalize(statement) }
        guard try step(statement) == SQLITE_ROW else { throw CardStorageError.unavailable }
        return sqlite3_column_int64(statement, 0)
    }
    private func string(_ statement: OpaquePointer, _ index: Int32) -> String {
        String(decoding: UnsafeBufferPointer(start: sqlite3_column_text(statement, index), count: Int(sqlite3_column_bytes(statement, index))), as: UTF8.self)
    }
    private func data(_ statement: OpaquePointer, _ index: Int32) -> Data {
        guard let bytes = sqlite3_column_blob(statement, index) else { return Data() }
        return Data(bytes: bytes, count: Int(sqlite3_column_bytes(statement, index)))
    }
}
