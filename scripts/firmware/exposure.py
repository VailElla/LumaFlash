"""Only the reviewed output layout is admissible in new releases."""
from pathlib import Path
import sys

sys.path.append(str(Path(__file__).resolve().parents[2] / "keypatch"))
from identity_output import check_output as check_image
