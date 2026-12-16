"""Start the API:  python -m api [--host 0.0.0.0] [--port 8000]   (run from backend/)."""

import argparse
import logging

import uvicorn


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m api", description="Run the Remmi receipt-scanning API.")
    ap.add_argument("--host", default="127.0.0.1",
                    help="127.0.0.1 for the simulator; 0.0.0.0 to accept a physical iPhone on the same Wi-Fi")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    # One worker: the OCR models are loaded once per process and requests are processed one at a time.
    uvicorn.run("api.app:app", host=a.host, port=a.port, workers=1)


if __name__ == "__main__":
    main()
