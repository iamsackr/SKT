# Auto Blogger editorial upgrade

This package contains an editorial-pipeline upgrade for the supplied Auto Blogger project.

## Changes
- Replaced the generic writer instruction with a stricter source-grounded newsroom standard.
- Expanded the article format library from 5 to 11 formats.
- Replaced weighted random format selection with topic-intent selection based on the topic, source headline, editorial angle and primary keyword.
- Rebuilt the draft prompt around truthful curiosity-led headlines, topic-specific article structure, useful explanations and story-specific hero-image prompts.
- Added a separate headline/search-description review pass that selects a stronger headline only when it remains supported by the source and article.
- Integrated `article_humanizer.py` into the writer pipeline.
- Fixed the humanizer so it receives and preserves the HTML body rather than being passed stripped plain text.
- Added a second source-grounded fact-check after humanization.
- Relaxed the quality gate's visible `Source:` requirement when source URL/title provenance is present in article metadata, avoiding false failures for aggregator-only source URLs.
- Removed several overbroad single-word style bans that could force unnatural wording.

## Important
- No prompt guarantees 100% human authorship, factual perfection or Google Discover distribution.
- The humanizer is an editorial line-edit, not an AI-detector bypass.
- The pipeline still depends on the quality and freshness of retrieved source material.
- The additional headline review, humanizer and post-humanization fact-check add Gemini API calls, so generation may take longer and use more tokens.
- Run with `--dry-run` first and manually inspect several previews before enabling automatic publishing.
- The uploaded `published_history.json` is preserved. Generated `__pycache__` files are excluded.
