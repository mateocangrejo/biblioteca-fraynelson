#!/usr/bin/env python3
"""Daily/weekly sync entry point.

If YOUTUBE_API_KEY is set, pulls the uploads delta from YouTube Data API v3.
Otherwise refreshes the public yt-dlp slice used by the static prototype.
Cloud deploys should prefer .github/workflows/weekly-ingest.yml.
"""

import os

if os.getenv("YOUTUBE_API_KEY"):
    from ingest_youtube_api import main
else:
    from ingest import main

if __name__ == "__main__":
    main()
