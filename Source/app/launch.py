"""Entry script started by StoryExplainerStudio.exe (and usable directly in development)."""
import os
import sys

if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    from storyexplainer.main import main

    sys.exit(main())
