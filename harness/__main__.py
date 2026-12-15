import logging
import os

import uvicorn

from harness.app import create_app
from harness.settings import Settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
uvicorn.run(create_app(Settings.from_env()), host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
