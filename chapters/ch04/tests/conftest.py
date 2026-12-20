import sys
from pathlib import Path

# The chapter's own modules, `web_chat.py` among them, are located in the chapter directory, not in
# a package.
sys.path.insert(0, str(Path(__file__).parent.parent))
