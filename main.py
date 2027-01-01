import sys

from fastpick.app import main

# Changing this on main makes GitHub Actions build a draft release with the same tag
current_ver = "3.5"

if __name__ == "__main__":
    sys.exit(main(current_ver))
