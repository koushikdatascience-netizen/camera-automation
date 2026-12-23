from cloud_portal.feed_store import LatestFeedCache


def test_latest_feed_cache_is_tenant_scoped_and_memory_only():
    cache = LatestFeedCache(stale_after_seconds=12)
    frame = bytes([255, 216]) + b"jpeg" + bytes([255, 217])
    cache.put("tenant-a", "shop-1", "edge-1", "entrance", frame)
    cache.put("tenant-b", "shop-2", "edge-2", "entrance", frame)

    tenant_a = cache.list_feeds("tenant-a")
    assert len(tenant_a) == 1
    assert tenant_a[0]["site_id"] == "shop-1"
    assert tenant_a[0]["online"] is True
    assert cache.get("tenant-a", "shop-1", "entrance")["frame"] == frame
    assert cache.get("tenant-b", "shop-1", "entrance") is None


def test_stale_feed_is_not_returned_as_live_frame():
    cache = LatestFeedCache(stale_after_seconds=-1)
    frame = bytes([255, 216]) + b"jpeg" + bytes([255, 217])
    cache.put("tenant-a", "shop-1", "edge-1", "entrance", frame)
    assert cache.list_feeds("tenant-a")[0]["online"] is False
    assert cache.get("tenant-a", "shop-1", "entrance") is None
