#!/usr/bin/env python3
"""
Refresh the album cache for Shifting Tiles.
Run this whenever you want to update your album list.
Must be run from Terminal (which has Photos access).

Categories match Apple Photos sidebar:
  - Library: Recents, Favorites
  - Media Types: Videos, Selfies, Live Photos, Portrait, etc.
  - My Albums: User-created albums
  - Shared Albums: iCloud shared albums
"""

import json
from pathlib import Path
import Photos

CACHE_PATH = Path.home() / "Library" / "Application Support" / "ShiftingTiles" / "albums_cache.json"
CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)

# Smart album subtypes mapped to Apple's categories
LIBRARY_SUBTYPES = {
    209: "Recents",       # SmartAlbumUserLibrary (All Photos)
    203: "Favorites",     # SmartAlbumFavorites
}

MEDIA_TYPE_SUBTYPES = {
    202: "Videos",        # SmartAlbumVideos
    210: "Selfies",       # SmartAlbumSelfPortraits
    213: "Live Photos",   # SmartAlbumLivePhotos
    212: "Portrait",      # SmartAlbumDepthEffect
    201: "Panoramas",     # SmartAlbumPanoramas
    204: "Time-lapse",    # SmartAlbumTimelapses
    208: "Slo-mo",        # SmartAlbumSlomoVideos
    207: "Bursts",        # SmartAlbumBursts
    211: "Screenshots",   # SmartAlbumScreenshots
    214: "Animated",      # SmartAlbumAnimated
    215: "Long Exposure",  # SmartAlbumLongExposures
    217: "RAW",           # SmartAlbumRAW
    218: "Cinematic",     # SmartAlbumCinematic
    206: "Recently Added", # SmartAlbumRecentlyAdded
}


def fetch_smart_albums(subtypes: dict, category: str) -> list[dict]:
    """Fetch smart albums for given subtypes."""
    albums = []
    for subtype, name in subtypes.items():
        results = Photos.PHAssetCollection.fetchAssetCollectionsWithType_subtype_options_(
            2, subtype, None  # type 2 = SmartAlbum
        )
        for i in range(results.count()):
            a = results.objectAtIndex_(i)
            title = a.localizedTitle() or name
            count = Photos.PHAsset.fetchAssetsInAssetCollection_options_(a, None).count()
            if count > 0:
                albums.append({
                    "title": title,
                    "id": a.localIdentifier(),
                    "count": count,
                    "category": category,
                })
    return albums


def fetch_albums() -> list[dict]:
    albums = []

    # Library (Recents, Favorites)
    print("  Scanning Library...")
    albums.extend(fetch_smart_albums(LIBRARY_SUBTYPES, "library"))

    # Media Types
    print("  Scanning Media Types...")
    albums.extend(fetch_smart_albums(MEDIA_TYPE_SUBTYPES, "media_types"))

    # My Albums (user-created, subtype 2 = AlbumRegular)
    print("  Scanning My Albums...")
    regular = Photos.PHAssetCollection.fetchAssetCollectionsWithType_subtype_options_(
        1, 2, None  # type 1 = Album, subtype 2 = Regular
    )
    for i in range(regular.count()):
        a = regular.objectAtIndex_(i)
        t = a.localizedTitle()
        c = Photos.PHAsset.fetchAssetsInAssetCollection_options_(a, None).count()
        if t and c > 0:
            albums.append({
                "title": t,
                "id": a.localIdentifier(),
                "count": c,
                "category": "my_albums",
            })

    # Shared Albums (iCloud shared, subtype 101 = AlbumCloudShared)
    print("  Scanning Shared Albums...")
    shared = Photos.PHAssetCollection.fetchAssetCollectionsWithType_subtype_options_(
        1, 101, None  # type 1 = Album, subtype 101 = CloudShared
    )
    for i in range(shared.count()):
        a = shared.objectAtIndex_(i)
        t = a.localizedTitle()
        c = Photos.PHAsset.fetchAssetsInAssetCollection_options_(a, None).count()
        if t and c > 0:
            albums.append({
                "title": t,
                "id": a.localIdentifier(),
                "count": c,
                "category": "shared",
            })

    # My Photo Stream (subtype 100)
    stream = Photos.PHAssetCollection.fetchAssetCollectionsWithType_subtype_options_(
        1, 100, None
    )
    for i in range(stream.count()):
        a = stream.objectAtIndex_(i)
        t = a.localizedTitle()
        c = Photos.PHAsset.fetchAssetsInAssetCollection_options_(a, None).count()
        if t and c > 0:
            albums.append({
                "title": t,
                "id": a.localIdentifier(),
                "count": c,
                "category": "shared",
            })

    return albums


def main():
    print("Fetching albums from Photos library...\n")
    albums = fetch_albums()

    # Print by category
    categories = {
        "library": "Library",
        "media_types": "Media Types",
        "my_albums": "My Albums",
        "shared": "Shared Albums",
    }
    for cat_key, cat_name in categories.items():
        cat_albums = [a for a in albums if a["category"] == cat_key]
        if cat_albums:
            print(f"\n  {cat_name}:")
            for a in cat_albums:
                print(f"    {a['title']} ({a['count']} photos)")

    total = sum(a["count"] for a in albums)
    print(f"\nTotal: {len(albums)} albums, {total:,} photos")

    with open(CACHE_PATH, "w") as f:
        json.dump(albums, f, indent=2)
    print(f"Saved to {CACHE_PATH}")
    print("The Shifting Tiles app will pick up the changes automatically.")


if __name__ == "__main__":
    main()
