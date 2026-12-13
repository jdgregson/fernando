from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from steering_storage import migrate_steering

if __name__ == '__main__':
    print(migrate_steering())
