from __future__ import annotations

import uvicorn
from sts_shared import Settings


def main() -> None:
    settings = Settings()
    host = "127.0.0.1"
    port = settings.snippet_api_port
    uvicorn.run("snippet_api.app:app", host=host, port=port, reload=False, log_level="info")


if __name__ == "__main__":
    main()
