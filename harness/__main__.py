import os

import uvicorn

from harness.app import create_app
from harness.settings import Settings

uvicorn.run(create_app(Settings.from_env()), host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
