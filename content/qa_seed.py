"""Approved, repository-bundled frontend paths for test-only seed publication.

These files remain served by the frontend deployment. They are never represented
as scanned uploads. Production still requires independently verified Media.
"""
QA_STATIC_ASSETS=frozenset({
    "/media/cut-colamo.webp", "/media/cut-limona.webp", "/media/cut-menta.webp",
    "/media/cut-original.webp", "/media/cut-vitavan.webp",
    "/media/film-collection-mobile.mp4", "/media/film-collection-mobile.webp",
    "/media/film-collection.mp4", "/media/film-collection.webp",
    "/media/film-story-mobile.mp4", "/media/film-story-mobile.webp",
    "/media/film-story.mp4", "/media/film-story.webp",
    "/media/film-trade-mobile.mp4", "/media/film-trade-mobile.webp",
    "/media/film-trade.mp4", "/media/film-trade.webp",
    "/media/mivan-citrus-editorial.webp", "/media/mivan-crest.webp",
    "/media/mivan-original-editorial.webp",
})
QA_PAGE_PATHS=frozenset({
    "", "drinks", "drinks/malt", "drinks/sparkling", "drinks/malt/original-malt",
    "drinks/sparkling/limona", "drinks/sparkling/menta", "drinks/sparkling/colamo",
    "drinks/sparkling/vitavan", "story", "trade", "trade/distribution", "trade/export",
    "trade/thank-you", "contact", "experience", "production", "quality",
    "catalogs", "gallery", "articles", "articles/malt-and-sparkling-drinks",
    "articles/serving-sparkling-drinks", "articles/beverage-range-for-distributors",
    "privacy", "terms", "cookies", "sitemap",
})
# Legal route shells are preserved for navigation, never substantive legal content.
QA_BLOCKED_SECTION_PATHS=frozenset({"privacy","terms","cookies"})
QA_PRODUCTS=frozenset({"original-malt","limona","menta","colamo","vitavan"})
QA_VIDEOS=frozenset({"story","collection","trade"})
