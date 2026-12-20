"""Configuration, niche feeds, internal tool URLs, and anti-AI-cliché rules."""

SITE_NAME = "Social Kit Tools"
SITE_URL = "https://www.socialkittools.com"

# Gemini models (tried in order; gemini_client also auto-discovers available models on 404)
GEMINI_TEXT_MODEL = "gemini-3.8-flash"
GEMINI_TEXT_FALLBACKS = [
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
    "gemini-flash-latest",
    "gemini-2.5-flash",
]
GEMINI_IMAGE_MODELS = [
    "gemini-2.5-flash-image",
    "gemini-3.1-flash-image",
]

# Full HD 16:9 Google Discover image dimensions (1920x1080)
DISCOVER_IMAGE_WIDTH = 1920
DISCOVER_IMAGE_HEIGHT = 1080

# Exact Blogger menu categories (every post gets "Blog" + one primary category)
MENU_CATEGORIES = [
    "AI Models",
    "AI Tools",
    "Latest Tech",
    "Social Media",
    "Creator Tips",
]

# Niche keywords used to filter Google Trends & score news items
NICHE_KEYWORDS = [
    # AI Models & AI Tools
    "ai", "artificial intelligence", "gemini", "openai", "chatgpt", "gpt-", "claude",
    "anthropic", "llama", "grok", "deepseek", "mistral", "sora", "veo", "midjourney",
    "llm", "ai model", "ai agent", "ai video", "ai image", "copilot", "perplexity",
    # Latest Tech
    "google", "apple", "iphone", "ios", "android", "samsung", "microsoft", "windows",
    "nvidia", "chip", "app update", "cybersecurity", "browser", "chrome", "pixel",
    "smartphone", "tech", "software", "cloud", "meta",
    # Social Media & Creators
    "youtube", "youtu.be", "shorts", "tiktok", "instagram", "reels",
    "facebook", "twitter", "x.com", "pinterest", "snapchat", "douyin",
    "creator", "youtuber", "influencer", "monetization", "algorithm",
    "viral", "video editing", "thumbnail", "caption", "transcript",
    "social media", "streaming", "podcast", "content creator", "capcut", "threads",
]

# Direct Tech & AI RSS feeds (fast-moving breaking news, 1h-2h window)
DIRECT_TECH_RSS_FEEDS = [
    "https://www.theverge.com/rss/index.xml",
    "https://techcrunch.com/feed/",
    "https://feeds.arstechnica.com/arstechnica/index",
    "https://www.wired.com/feed/tag/ai/latest/rss",
    "https://9to5google.com/feed/",
    "https://www.androidauthority.com/feed/",
    "https://www.engadget.com/rss.xml",
    "https://9to5mac.com/feed/",
    "https://www.zdnet.com/news/rss.xml",
    "https://mashable.com/feeds/rss/all",
]

# Direct Social Media & Creator Economy RSS feeds (publish daily/weekly, 24h-48h window)
CREATOR_SOCIAL_RSS_FEEDS = [
    "https://www.socialmediatoday.com/feeds/news/",
    "https://www.searchenginejournal.com/feed/",
    "https://www.socialmediaexaminer.com/feed/",
    "https://buffer.com/resources/rss/",
    "https://blog.youtube/rss/",
    "https://www.tubefilter.com/feed/",
    "https://sproutsocial.com/insights/feed/",
]

# Targeted Google News RSS feeds (1h-2h fresh window) prioritizing social platforms, creator tips & latest tech
GOOGLE_NEWS_RSS_FEEDS = [
    "https://news.google.com/rss/search?q=YouTube+OR+Shorts+OR+Instagram+OR+Reels+OR+Facebook+OR+%22X+update%22+when:2h&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=%22content+creator%22+OR+monetization+OR+algorithm+OR+YouTuber+OR+TikTok+when:2h&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=Google+OR+Apple+OR+Android+OR+Nvidia+OR+Microsoft+OR+Cloudflare+tech+when:1h&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=%22AI+model%22+OR+Gemini+OR+ChatGPT+OR+Claude+OR+OpenAI+when:2h&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=%22AI+tools%22+OR+%22AI+agent%22+OR+Copilot+OR+Perplexity+when:2h&hl=en-US&gl=US&ceid=US:en",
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

# Cliché AI phrases & detector-trigger words that must never appear in published articles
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
    "in summary,",
    "revolutionize the way",
    "elevate your",
    "take your .* to the next level",
    "buckle up",
    "without further ado",
    "dive right in",
    "moreover,",
    "furthermore,",
    "additionally,",
]
