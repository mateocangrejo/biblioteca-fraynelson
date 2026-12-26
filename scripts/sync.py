#!/usr/bin/env python3
"""Daily sync entry point.

Prototype: refreshes the public slice and rebuilds the classified catalog.
Scale-up path (documented in README): YouTube Data API v3 pagination over the
uploads playlist, optional transcript extraction, and LLM batch labels.
"""

from ingest import main

if __name__ == "__main__":
    main()
