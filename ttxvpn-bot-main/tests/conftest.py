import os
import pathlib
import sys

os.environ["INTERNAL_API_KEY"] = "test-only-internal-api-key"
os.environ["BOT_TOKEN"] = "123456789:" + "T" * 35
os.environ["BOT_USERNAME"] = "ExampleTestBot"
os.environ["WEB_APP_URL"] = "https://cabinet.example.invalid/login?next=/support"

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
