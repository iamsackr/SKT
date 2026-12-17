"""Configuration, niche feeds, internal tool URLs, and anti-AI-cliché rules."""

SITE_NAME = "Social Kit Tools"
SITE_URL = "https://www.socialkittools.com"

# Gemini models (tried in order; gemini_client also auto-discovers available models on 404)
GEMINI_TEXT_MODEL = "gemini-flash-latest"
GEMINI_TEXT_FALLBACKS = [
    "gemini-flash-latest",
    "gemini-2.5-flash",
    "gemini-2.0-flash",
]
GEMINI_IMAGE_MODELS = [
    "gemini-2.5-flash-image",
    "gemini-2.0-flash-exp-image-generation",
    "imagen-3.0-generate-002",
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

# Targeted Google News RSS feeds prioritizing social platforms, creator tips & latest tech
GOOGLE_NEWS_RSS_FEEDS = [
    "https://news.google.com/rss/search?q=YouTube+OR+Shorts+OR+Instagram+OR+Reels+OR+Facebook+OR+%22X+update%22+when:12h&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=%22content+creator%22+OR+monetization+OR+algorithm+OR+YouTuber+OR+TikTok+when:24h&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=Google+OR+Apple+OR+Android+OR+Nvidia+OR+Microsoft+OR+Cloudflare+tech+when:2h&hl=en-US&gl=US&ceid=US:en",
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

# Verified AdSense-safe client-side creator tool URLs on socialkittools.com
SOCIAL_KIT_TOOLS = {
    "youtube": [
        ("YouTube Title & Hook Analyzer", f"{SITE_URL}/p/youtube-title-generator.html"),
        ("YouTube Description & Timestamp Formatter", f"{SITE_URL}/p/youtube-description-formatter.html"),
        ("YouTube Tag & Keyword Formatter", f"{SITE_URL}/p/youtube-tag-formatter.html"),
        ("YouTube AdSense & RPM Calculator", f"{SITE_URL}/p/youtube-revenue-calculator.html"),
        ("YouTube Thumbnail Previewer", f"{SITE_URL}/p/youtube-thumbnail-previewer.html"),
    ],
    "tiktok": [
        ("TikTok Caption & Line-Break Formatter", f"{SITE_URL}/p/tiktok-caption-formatter.html"),
        ("TikTok Niche Hashtag Generator", f"{SITE_URL}/p/tiktok-hashtag-generator.html"),
        ("TikTok Engagement Rate Calculator", f"{SITE_URL}/p/tiktok-engagement-calculator.html"),
        ("TikTok 9:16 Safe Zone Previewer", f"{SITE_URL}/p/tiktok-safe-zone-preview.html"),
    ],
    "instagram": [
        ("Instagram Caption Copy", f"{SITE_URL}/p/instagram-caption-copy.html"),
        ("Instagram Caption Line-Break Formatter", f"{SITE_URL}/p/instagram-caption-formatter.html"),
        ("Instagram Bio & Font Styler", f"{SITE_URL}/p/instagram-bio-generator.html"),
        ("Instagram Engagement Calculator", f"{SITE_URL}/p/instagram-engagement-calculator.html"),
        ("Instagram Grid & Carousel Splitter", f"{SITE_URL}/p/instagram-grid-splitter.html"),
    ],
    "facebook": [
        ("Facebook Caption Copy", f"{SITE_URL}/p/facebook-caption-copy.html"),
        ("Facebook Post & Text Formatter", f"{SITE_URL}/p/facebook-post-formatter.html"),
        ("Facebook Engagement Calculator", f"{SITE_URL}/p/facebook-engagement-calculator.html"),
        ("Facebook UTM Link Builder", f"{SITE_URL}/p/facebook-utm-builder.html"),
    ],
    "twitter": [
        ("X / Twitter Thread Splitter", f"{SITE_URL}/p/twitter-thread-splitter.html"),
        ("X / Twitter Character Counter", f"{SITE_URL}/p/twitter-character-counter.html"),
        ("X / Twitter Engagement Calculator", f"{SITE_URL}/p/twitter-engagement-calculator.html"),
    ],
    "pinterest": [
        ("Pinterest Pin SEO Checker", f"{SITE_URL}/p/pinterest-pin-title-formatter.html"),
        ("Pinterest 2:3 Pin Image Resizer", f"{SITE_URL}/p/pinterest-aspect-ratio-resizer.html"),
    ],
    "snapchat": [
        ("Snapchat Spotlight Caption Counter", f"{SITE_URL}/p/snapchat-caption-counter.html"),
        ("Snapchat 9:16 Safe Zone Previewer", f"{SITE_URL}/p/snapchat-safe-zone-preview.html"),
    ],
    "creator": [
        ("Caption & Transcript Cleaner (SRT/VTT)", f"{SITE_URL}/p/caption-transcript-cleaner.html"),
        ("UTM Link & QR Code Generator", f"{SITE_URL}/p/utm-qr-code-generator.html"),
        ("Creator Image Resizer & Converter", f"{SITE_URL}/p/image-compressor-resizer.html"),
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
