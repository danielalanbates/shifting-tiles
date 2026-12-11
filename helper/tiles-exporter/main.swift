// Copyright (c) 2026 Daniel Bates / Bates LLC. All rights reserved. See LICENSE.
// tiles-exporter: PhotoKit helper for Shifting Tiles.
//
//   tiles-exporter export --album "Example" [--album "Other"] --count 500 --out DIR
//                         [--min-free-gb 8] [--live] [--seed N]
//
// Picks random still photos from the named albums (iCloud shared albums included),
// copies each original still into DIR and, with --live, the paired motion clip of
// Live Photos (<stem>.mov). DIR/manifest.json is rewritten after every item, so an
// interrupted run still leaves a usable set. READ-ONLY with respect to the Photos
// library: nothing is edited, deleted or added there.
//
// Exit codes: 0 done, 2 usage, 3 Photos access denied, 4 no album matched,
//             5 stopped at the free-space floor (partial set kept), 6 nothing exported.

import Foundation
import Photos

func say(_ s: String) {
    FileHandle.standardError.write((s + "\n").data(using: .utf8)!)
}

struct Options {
    var albums: [String] = []
    var count = 500
    var out = ""
    var minFreeGB = 8.0
    var live = false
    var seed: UInt64? = nil
}

func parse(_ argv: [String]) -> Options? {
    guard argv.count >= 2, argv[1] == "export" else { return nil }
    var o = Options()
    var i = 2
    while i < argv.count {
        let a = argv[i]
        i += 1
        switch a {
        case "--album":
            guard i < argv.count else { return nil }
            o.albums.append(argv[i]); i += 1
        case "--count":
            guard i < argv.count, let n = Int(argv[i]), n > 0 else { return nil }
            o.count = n; i += 1
        case "--out":
            guard i < argv.count else { return nil }
            o.out = argv[i]; i += 1
        case "--min-free-gb":
            guard i < argv.count, let g = Double(argv[i]) else { return nil }
            o.minFreeGB = g; i += 1
        case "--seed":
            guard i < argv.count, let s = UInt64(argv[i]) else { return nil }
            o.seed = s; i += 1
        case "--live":
            o.live = true
        default:
            return nil
        }
    }
    guard !o.albums.isEmpty, !o.out.isEmpty else { return nil }
    return o
}

struct SplitMix64: RandomNumberGenerator {
    var state: UInt64
    mutating func next() -> UInt64 {
        state &+= 0x9E3779B97F4A7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58476D1CE4E5B9
        z = (z ^ (z >> 27)) &* 0x94D049BB133111EB
        return z ^ (z >> 31)
    }
}

func freeGB(_ path: String) -> Double {
    let url = URL(fileURLWithPath: path)
    let v = try? url.resourceValues(forKeys: [.volumeAvailableCapacityKey])
    return Double(v?.volumeAvailableCapacity ?? 0) / 1_000_000_000
}

func authorize() -> Bool {
    let current = PHPhotoLibrary.authorizationStatus(for: .readWrite)
    if current == .authorized || current == .limited { return true }
    if current != .notDetermined { return false }
    let sem = DispatchSemaphore(value: 0)
    var granted = false
    PHPhotoLibrary.requestAuthorization(for: .readWrite) { status in
        granted = (status == .authorized || status == .limited)
        sem.signal()
    }
    sem.wait()
    return granted
}

struct Item: Codable {
    let id: String
    let image: String
    let video: String?
    let live: Bool
}

struct Manifest: Codable {
    let generated_at: Double
    let complete: Bool
    let albums: [String]
    let requested: Int
    let items: [Item]
}

func writeManifest(_ m: Manifest, to dir: URL) {
    let enc = JSONEncoder()
    enc.outputFormatting = [.prettyPrinted, .sortedKeys]
    guard let data = try? enc.encode(m) else { return }
    try? data.write(to: dir.appendingPathComponent("manifest.json"), options: .atomic)
}

// Writes one PhotoKit resource (original bytes) to a file. Returns false on any failure.
func writeResource(_ res: PHAssetResource, to url: URL) -> Bool {
    FileManager.default.createFile(atPath: url.path, contents: nil)
    guard let fh = try? FileHandle(forWritingTo: url) else { return false }
    let opts = PHAssetResourceRequestOptions()
    opts.isNetworkAccessAllowed = true
    let sem = DispatchSemaphore(value: 0)
    var ok = false
    PHAssetResourceManager.default().requestData(for: res, options: opts, dataReceivedHandler: { data in
        try? fh.write(contentsOf: data)
    }, completionHandler: { error in
        ok = (error == nil)
        sem.signal()
    })
    let waited = sem.wait(timeout: .now() + 900)
    try? fh.close()
    if waited == .timedOut || !ok {
        try? FileManager.default.removeItem(at: url)
        return false
    }
    return true
}

func run(_ o: Options) -> Int32 {
    guard authorize() else {
        say("Photos access not granted to tiles-exporter.")
        return 3
    }

    // Collect every album whose title matches (shared albums are type .album).
    var matched: [PHAssetCollection] = []
    let cols = PHAssetCollection.fetchAssetCollections(with: .album, subtype: .any, options: nil)
    cols.enumerateObjects { c, _, _ in
        if let t = c.localizedTitle, o.albums.contains(t) { matched.append(c) }
    }
    if matched.isEmpty {
        say("No album matched: \(o.albums.joined(separator: ", "))")
        return 4
    }

    // Union of still photos across matched albums, de-duplicated by asset id.
    var seen = Set<String>()
    var assets: [PHAsset] = []
    for c in matched {
        PHAsset.fetchAssets(in: c, options: nil).enumerateObjects { a, _, _ in
            if a.mediaType == .image && !seen.contains(a.localIdentifier) {
                seen.insert(a.localIdentifier)
                assets.append(a)
            }
        }
    }
    say("Albums matched: \(matched.count); still photos available: \(assets.count)")
    assets.sort { $0.localIdentifier < $1.localIdentifier }
    if let s = o.seed {
        var g = SplitMix64(state: s)
        assets.shuffle(using: &g)
    } else {
        assets.shuffle()
    }

    let outDir = URL(fileURLWithPath: o.out, isDirectory: true)
    try? FileManager.default.createDirectory(at: outDir, withIntermediateDirectories: true)
    let generated = Date().timeIntervalSince1970
    var items: [Item] = []
    writeManifest(Manifest(generated_at: generated, complete: false, albums: o.albums, requested: o.count, items: items), to: outDir)

    var stoppedForDisk = false
    for a in assets {
        if items.count >= o.count { break }
        if freeGB(o.out) < o.minFreeGB {
            stoppedForDisk = true
            say("Free space below \(o.minFreeGB) GB; stopping with \(items.count) photos.")
            break
        }
        let resources = PHAssetResource.assetResources(for: a)
        guard let still = resources.first(where: { $0.type == .photo }) ?? resources.first(where: { $0.type == .fullSizePhoto }) else {
            continue
        }
        let index = items.count + 1
        let uuid = a.localIdentifier.components(separatedBy: "/").first ?? "asset"
        let safe = String(uuid.filter { $0.isLetter || $0.isNumber || $0 == "-" })
        let stillExt = ((still.filename ?? "") as NSString).pathExtension.lowercased()
        let stem = String(format: "%04d_%@", index, safe)
        let stillName = "\(stem).\(stillExt.isEmpty ? "jpg" : stillExt)"
        guard writeResource(still, to: outDir.appendingPathComponent(stillName)) else {
            say("skip \(uuid): still could not be written")
            continue
        }
        var videoName: String? = nil
        let isLive = a.mediaSubtypes.contains(.photoLive)
        if o.live && isLive, let motion = resources.first(where: { $0.type == .pairedVideo }) {
            let name = "\(stem).mov"
            if writeResource(motion, to: outDir.appendingPathComponent(name)) {
                videoName = name
            } else {
                say("note \(uuid): motion clip unavailable, still only")
            }
        }
        items.append(Item(id: uuid, image: stillName, video: videoName, live: videoName != nil))
        writeManifest(Manifest(generated_at: generated, complete: false, albums: o.albums, requested: o.count, items: items), to: outDir)
        say("[\(items.count)/\(o.count)] \(stillName)\(videoName == nil ? "" : " + " + videoName!)")
    }

    writeManifest(Manifest(generated_at: generated, complete: true, albums: o.albums, requested: o.count, items: items), to: outDir)
    if items.isEmpty { return 6 }
    return stoppedForDisk ? 5 : 0
}

// Main: keep the main run loop alive so PhotoKit callbacks can be delivered.
guard let options = parse(CommandLine.arguments) else {
    say("usage: tiles-exporter export --album NAME [--album NAME ...] --count N --out DIR [--min-free-gb 8] [--live] [--seed N]")
    exit(2)
}
Thread.detachNewThread {
    exit(run(options))
}
dispatchMain()
