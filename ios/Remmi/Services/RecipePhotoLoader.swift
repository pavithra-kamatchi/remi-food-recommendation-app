import UIKit

/// Downloads recipe photos on demand and keeps them: decoded images in memory, the downloaded files
/// in an on-disk URL cache. A photo seen once still shows offline; one never seen shows the recipe's
/// placeholder art. Nothing is bundled with the app.
actor RecipePhotoLoader {
    static let shared = RecipePhotoLoader()

    private nonisolated let memory = PhotoMemoryCache()
    private let session: URLSession
    private var inFlight: [URL: Task<UIImage?, Never>] = [:]

    init() {
        let directory = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first?
            .appendingPathComponent("RecipePhotos", isDirectory: true)
        let configuration = URLSessionConfiguration.default
        configuration.urlCache = URLCache(
            memoryCapacity: 4 * 1024 * 1024, diskCapacity: 150 * 1024 * 1024, directory: directory
        )
        // Photos do not change: use a stored copy whenever there is one, even an old one.
        configuration.requestCachePolicy = .returnCacheDataElseLoad
        configuration.timeoutIntervalForRequest = 20
        session = URLSession(configuration: configuration)
    }

    /// The photo, if it has already been loaded during this launch.
    nonisolated func cachedImage(for url: URL) -> UIImage? {
        memory.image(for: url)
    }

    /// The photo from memory, the disk cache or the network; nil if it cannot be had (e.g. offline and
    /// never downloaded). Concurrent requests for one URL share a download.
    func image(for url: URL) async -> UIImage? {
        if let image = cachedImage(for: url) { return image }
        if url.isFileURL {  // photos bundled with the app
            let image = UIImage(contentsOfFile: url.path)
            if let image { memory.store(image, for: url) }
            return image
        }
        if let pending = inFlight[url] { return await pending.value }
        let session = session
        let task = Task<UIImage?, Never> {
            guard
                let (data, response) = try? await session.data(from: url),
                (response as? HTTPURLResponse)?.statusCode == 200,
                let image = UIImage(data: data)
            else { return nil }
            return await image.byPreparingForDisplay() ?? image
        }
        inFlight[url] = task
        let image = await task.value
        inFlight[url] = nil
        if let image { memory.store(image, for: url) }
        return image
    }
}

/// Decoded photos for this launch. `NSCache` is thread-safe, so the wrapper may be shared.
private final class PhotoMemoryCache: @unchecked Sendable {
    private let cache: NSCache<NSURL, UIImage> = {
        let cache = NSCache<NSURL, UIImage>()
        cache.countLimit = 300
        return cache
    }()

    func image(for url: URL) -> UIImage? { cache.object(forKey: url as NSURL) }
    func store(_ image: UIImage, for url: URL) { cache.setObject(image, forKey: url as NSURL) }
}
