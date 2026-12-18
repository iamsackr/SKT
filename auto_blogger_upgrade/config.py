"""Configuration, niche feeds, internal tool URLs, and anti-AI-cliche rules."""

SITE_NAME = "Social Kit Tools"
SITE_URL = "https://www.socialkittools.com"

# Gemini models (tried first; gemini_client also auto-discovers live models)
GEMINI_TEXT_MODEL = "gemini-flash-latest"
GEMINI_TEXT_FALLBACKS = [
    "gemini-flash-latest",
]

# Fallback text providers, tried in this order when Gemini fails
NVIDIA_TEXT_MODELS = [
    "meta/llama-3.3-70b-instruct",
    "deepseek-ai/deepseek-v4-flash",
]
GROQ_TEXT_MODELS = [
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
]
OPENROUTER_TEXT_MODELS = [
    "openrouter/free",
]

# Only one Gemini image model here. Dead models removed.
# image_gen.py also auto-discovers live image models, and stops the
# whole Gemini image tier on first 429 because quota is shared by key.
GEMINI_IMAGE_MODELS = [
    "gemini-2.5-flash-image",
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
    "google", "apple", "iphone", "ios", "android", "samsung", "【entity-microsoft¦canonical_name=Microsoft】", "windows",
    "【entity-nvidia¦canonical_name=NVIDIA】", "chip", "app update", "cybersecurity", "browser", "chrome", "pixel",
    "smartphone", "tech", "software", "cloud", "meta",
    # Social Media & Creators
    "youtube", "youtu.be", "shorts", "tiktok", "【entity-instagram¦canonical_name=Instagram】", "reels",
    "facebook", "twitter", "x.com", "pinterest", "snapchat", "douyin",
    "creator", "youtuber", "influencer", "monetization", "algorithm",
    "viral", "video editing", "thumbnail", "caption", "transcript",
    "social media", "streaming", "podcast", "content creator", "capcut", "threads",
]

# Direct Tech, AI & Social RSS feeds (real publisher URLs with full readable source text)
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
    "https://www.socialmediatoday.com/feeds/news/",
    "https://www.searchenginejournal.com/feed/",
    "https://www.socialmediaexaminer.com/feed/",
    "https://buffer.com/resources/rss/",
    "https://blog.youtube/rss/",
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
# NOTE: pinterest/twitter entries below are YOUR OWN tool pages for internal
# linking. They are not Pinterest/Twitter API posting. Do not delete them.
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
    "【entity-instagram¦canonical_name=Instagram】": [
        ("【entity-Instagram¦canonical_name=Instagram】 Reel Downloader", f"{SITE_URL}/p/【entity-instagram¦canonical_name=Instagram】-reel-downloader.html"),
        ("【entity-Instagram¦canonical_name=Instagram】 Photo Download", f"{SITE_URL}/p/【entity-instagram¦canonical_name=Instagram】-photo-download.html"),
        ("【entity-Instagram¦canonical_name=Instagram】 Audio Download", f"{SITE_URL}/p/【entity-instagram¦canonical_name=Instagram】-audio-download.html"),
        ("【entity-Instagram¦canonical_name=Instagram】 Caption Copy", f"{SITE_URL}/p/【entity-instagram¦canonical_name=Instagram】-caption-copy.html"),
        ("【entity-Instagram¦canonical_name=Instagram】 Thumbnail Download", f"{SITE_URL}/p/【entity-instagram¦canonical_name=Instagram】-thumbnail-download.html"),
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

# Cliche AI phrases & detector-trigger words that must never appear in published articles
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