"""Configuration, niche feeds, internal tool URLs, and anti-AI-cliché rules."""

SITE_NAME = "Social Kit Tools"
SITE_URL = "https://www.socialkittools.com"

# Gemini models (tried in order; gemini_client also auto-discovers available models on 404)
GEMINI_TEXT_MODEL = "gemini-2.5-flash"
GEMINI_TEXT_FALLBACKS = [
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
    "gemini-1.5-flash-latest",
    "gemini-1.5-flash",
]
GEMINI_IMAGE_MODELS = [
    "imagen-3.0-generate-002",
    "gemini-2.0-flash-exp-image-generation",
]

# Google Discover image dimensions (minimum 1200px wide, 16:9 ratio)
DISCOVER_IMAGE_WIDTH = 1200
DISCOVER_IMAGE_HEIGHT = 675

# Niche keywords used to filter Google Trends & score news items
NICHE_KEYWORDS = [
    "youtube", "youtu.be", "shorts", "tiktok", "instagram", "reels",
    "facebook", "twitter", "x.com", "pinterest", "snapchat", "douyin",
    "creator", "youtuber", "influencer", "monetization", "algorithm",
    "viral", "video editing", "thumbnail", "caption", "transcript",
    "social media", "streaming", "podcast", "content creator", "ai video",
    "capcut", "threads", "whatsapp channel", "telegram",
]

# Targeted Google News RSS feeds for fresh, trending social media & creator news
GOOGLE_NEWS_RSS_FEEDS = [
    "https://news.google.com/rss/search?q=YouTube+OR+%22YouTube+Shorts%22+update+when:2d&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=TikTok+OR+Instagram+Reels+feature+update+when:2d&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=social+media+creator+monetization+algorithm+when:3d&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=Pinterest+OR+Snapchat+OR+%22X+video%22+feature+when:3d&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=AI+video+caption+thumbnail+creator+tools+when:3d&hl=en-US&gl=US&ceid=US:en",
]

# Google Trends daily RSS feeds (filtered by NICHE_KEYWORDS)
GOOGLE_TRENDS_RSS_FEEDS = [
    "https://trends.google.com/trending/rss?geo=US",
    "https://trends.google.com/trending/rss?geo=IN",
    "https://trends.google.com/trending/rss?geo=GB",
]

# Reddit hot/rising JSON feeds for creator pain points & trending discussions
REDDIT_JSON_FEEDS = [
    "https://www.reddit.com/r/youtubers/hot.json?limit=15",
    "https://www.reddit.com/r/NewTubers/hot.json?limit=15",
    "https://www.reddit.com/r/SocialMediaMarketing/hot.json?limit=15",
    "https://www.reddit.com/r/TikTok/hot.json?limit=15",
]

# Verified tool URLs on socialkittools.com for natural internal linking
SOCIAL_KIT_TOOLS = {
    "youtube": [
        ("YouTube Video Downloader", f"{SITE_URL}/p/youtube-video-downloader.html"),
        ("YouTube Shorts Downloader", f"{SITE_URL}/p/youtube-shorts-downloader.html"),
        ("YouTube Thumbnail Downloader", f"{SITE_URL}/p/youtube-thumbnail-downloader.html"),
        ("YouTube Caption Extractor", f"{SITE_URL}/p/youtube-caption-extractor.html"),
        ("YouTube Title & Description Copy", f"{SITE_URL}/p/youtube-title-and-description-copy.html"),
        ("YouTube Audio Downloader", f"{SITE_URL}/p/youtube-audio-downloader.html"),
        ("YouTube Video Trimmer", f"{SITE_URL}/p/youtube-video-trimmer.html"),
    ],
    "tiktok": [
        ("TikTok Video Downloader", f"{SITE_URL}/p/tiktok-video-downloader.html"),
        ("TikTok Audio Downloader", f"{SITE_URL}/p/tiktok-audio-downloader.html"),
        ("TikTok Caption Copy", f"{SITE_URL}/p/tiktok-caption-copy.html"),
        ("TikTok Thumbnail Downloader", f"{SITE_URL}/p/tiktok-thumbnail-downloader.html"),
    ],
    "instagram": [
        ("Instagram Reel Downloader", f"{SITE_URL}/p/instagram-reel-downloader.html"),
        ("Instagram Photo Download", f"{SITE_URL}/p/instagram-photo-download.html"),
        ("Instagram Audio Download", f"{SITE_URL}/p/instagram-audio-download.html"),
        ("Instagram Caption Copy", f"{SITE_URL}/p/instagram-caption-copy.html"),
        ("Instagram Thumbnail Download", f"{SITE_URL}/p/instagram-thumbnail-download.html"),
    ],
    "facebook": [
        ("Facebook Video & Reel Downloader", f"{SITE_URL}/p/facebook-video-reel-downloader.html"),
        ("Facebook Audio Downloader", f"{SITE_URL}/p/facebook-audio-downloader.html"),
        ("Facebook Caption Copy", f"{SITE_URL}/p/facebook-caption-copy.html"),
    ],
    "twitter": [
        ("Twitter Video Downloader", f"{SITE_URL}/p/twitter-video-downloader.html"),
        ("Twitter GIF Downloader", f"{SITE_URL}/p/twitter-gif-downloader.html"),
        ("Twitter Viewer", f"{SITE_URL}/p/twitter-viewer.html"),
    ],
    "pinterest": [
        ("Pinterest Video Downloader", f"{SITE_URL}/p/pinterest-video-downloader.html"),
        ("Pinterest Image Downloader", f"{SITE_URL}/p/pinterest-image-downloader.html"),
        ("Pinterest GIF Downloader", f"{SITE_URL}/p/pinterest-gif-downloader.html"),
    ],
    "snapchat": [
        ("Snapchat Video Downloader", f"{SITE_URL}/p/snapchat-video-downloader.html"),
        ("Snapchat DP Download", f"{SITE_URL}/p/snapchat-dp-download.html"),
    ],
    "douyin": [
        ("Douyin Video Downloader", f"{SITE_URL}/p/douyin-video-downloader.html"),
        ("Douyin Audio Downloader", f"{SITE_URL}/p/douyin-audio-downloader.html"),
    ],
}

# Cliché AI phrases that must never appear in published articles
BANNED_AI_PHRASES = [
    "in today's fast-paced",
    "in today's digital",
    "in the ever-evolving",
    "delve into",
    "let's delve",
    "a testament to",
    "tapestry of",
    "game-changer",
    "game changer",
    "unlock the power",
    "unleash the power",
    "navigating the landscape",
    "whether you're a seasoned",
    "at the end of the day",
    "it's worth noting that",
    "it is worth noting",
    "in conclusion,",
    "to sum up,",
    "revolutionize the way",
    "elevate your",
    "take your .* to the next level",
    "buckle up",
    "without further ado",
    "dive right in",
]
