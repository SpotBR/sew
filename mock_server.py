#!/usr/bin/env python3
from __future__ import annotations
import argparse
import json
import logging
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

LOG = logging.getLogger("mock-server")

DEFAULT_AUTH_RESPONSE = {
    "balance": 10000,
    "token": "demo-token",
    "currency": "USD",
    "currencyDecimals": 2,
    "currencySymbol": "$",
    "sessionData": {},
    "jurisdiction": "demo",
    "playerId": "demo-player",
    "nickname": "Demo",
    "popups": [],
}

DEFAULT_GAME_INFO_RESPONSE = json.loads(Path("mock_data/game_info.json").read_text())

DEFAULT_REELS_RESPONSE = json.loads(Path("mock_data/reels.json").read_text())


class GameRequestHandler(SimpleHTTPRequestHandler):
    server_version = "GameMock/0.1"

    def __init__(self, *args: Any, directory: str | None = None, **kwargs: Any) -> None:
        if directory is None:
            directory = str(Path.cwd())
        super().__init__(*args, directory=directory, **kwargs)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        clean_path = unquote(parsed.path)

        if clean_path == "/campaigns" or clean_path.startswith("/campaigns/"):
            self._handle_campaigns_get()
        elif clean_path == "/reels.json":
            self._handle_reels()
        elif clean_path.startswith("/assets-") and clean_path.endswith(".json"):
            self._handle_asset_json(clean_path)
        else:
            super().do_GET()

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        if self.path == "/authenticate":
            self._handle_authenticate()
        elif self.path == "/game/info":
            self._handle_game_info()
        elif self.path == "/game/recover":
            self._handle_game_recover()
        elif self.path == "/game/play":
            self._handle_game_play()
        elif self.path == "/game/complete":
            self._handle_game_complete()
        elif self.path == "/campaigns":
            self._handle_campaigns()
        else:
            LOG.warning("Unhandled POST %s", self.path)
            self.send_error(404, "File not found")

    # Helpers -----------------------------------------------------------------
    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        payload = self.rfile.read(length) if length else b""
        if not payload:
            return {}
        try:
            return json.loads(payload.decode("utf-8"))
        except json.JSONDecodeError:
            LOG.warning("Failed to decode JSON body: %s", payload)
            return {}

    def _write_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle_authenticate(self) -> None:
        request_data = self._read_json_body()
        LOG.info("/authenticate called with %s", request_data)
        response = DEFAULT_AUTH_RESPONSE.copy()
        self._write_json(response)

    def _handle_game_info(self) -> None:
        request_data = self._read_json_body()
        LOG.info("/game/info called with %s", request_data)
        response = DEFAULT_GAME_INFO_RESPONSE.copy()
        self._write_json(response)

    def _handle_campaigns(self) -> None:
        request_data = self._read_json_body()
        LOG.info("/campaigns called with %s", request_data)
        self._write_json(self._campaigns_payload())

    def _handle_reels(self) -> None:
        LOG.info("GET /reels.json")
        self._write_json(DEFAULT_REELS_RESPONSE)

    def _handle_game_recover(self) -> None:
        request_data = self._read_json_body()
        LOG.info("/game/recover called with %s", request_data)
        self._write_json({"rounds": []})

    def _handle_game_play(self) -> None:
        request_data = self._read_json_body()
        LOG.info("/game/play called with %s", request_data)
        time.sleep(5.0)
        payload = json.loads(Path("mock_data/play_response.json").read_text())
        wager = payload.setdefault("wager", {})

        bet = request_data.get("bet", wager.get("bet", 1))
        action = request_data.get("action") or wager.get("action") or "main"
        round_id = request_data.get("roundId") or payload.get("roundId")
        if not round_id:
            from uuid import uuid4
            round_id = f"mock-round-{uuid4()}"

        win = request_data.get("win", wager.get("win", 0))

        wager["bet"] = bet
        wager["action"] = action
        wager["win"] = win
        wager["roundId"] = round_id
        wager["id"] = round_id
        wager.setdefault("state", {})

        payload["roundId"] = round_id
        if wager.get("data"):
            for spin_data in wager["data"]:
                spin_data["moneyWon"] = win
                spin_data["accumulatedWin"] = win
                spin_data["totAccumulatedWin"] = win

        payload["balance"] = DEFAULT_AUTH_RESPONSE["balance"] - bet + win
        self._write_json(payload)

    def _handle_game_complete(self) -> None:
        request_data = self._read_json_body()
        LOG.info("/game/complete called with %s", request_data)
        final_win = request_data.get("finalWin", 0)
        balance = request_data.get("balance", DEFAULT_AUTH_RESPONSE["balance"])
        self._write_json({"finalWin": final_win, "balance": balance})

    def _handle_asset_json(self, clean_path: str) -> None:
        relative_path = clean_path.lstrip("/")
        candidates = [
            Path(relative_path),
            Path("mock_data") / relative_path,
        ]

        for candidate in candidates:
            if candidate.exists() and candidate.is_file():
                try:
                    payload = json.loads(candidate.read_text())
                except json.JSONDecodeError:
                    LOG.error("Failed to decode JSON asset %s", candidate)
                    self.send_error(500, "Invalid JSON")
                    return
                LOG.info("Serving JSON asset %s", candidate)
                self._write_json(payload)
                return

        LOG.warning("JSON asset not found: %s", clean_path)
        self.send_error(404, "JSON asset not found")

    def _handle_campaigns_get(self) -> None:
        LOG.info("GET %s", self.path)
        if self.path == "/campaigns" or self.path == "/campaigns/":
            payload = self._campaigns_payload()
        else:
            parts = self.path.split("/", 2)
            campaign_id = parts[2] if len(parts) > 2 else "default"
            payload = self._campaign_detail_payload(campaign_id)
        self._write_json(payload)

    @staticmethod
    def _campaigns_payload() -> dict[str, Any]:
        default_campaign = {
            "id": "default",
            "type": "default",
            "available": [],
            "active": [],
        }
        return {"campaigns": [default_campaign]}

    def _campaign_detail_payload(self, campaign_id: str) -> dict[str, Any]:
        return {
            "campaign": {
                "id": campaign_id,
                "type": campaign_id or "default",
                "available": [],
                "active": [],
            }
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Static file + mock API server")
    parser.add_argument("--port", type=int, default=8000, help="Port to bind")
    parser.add_argument("--directory", default=str(Path.cwd()), help="Root directory to serve")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    handler = lambda *handler_args, **handler_kwargs: GameRequestHandler(*handler_args, directory=args.directory, **handler_kwargs)  # noqa: E731
    with ThreadingHTTPServer(("0.0.0.0", args.port), handler) as httpd:
        LOG.info("Serving %s on port %s", args.directory, args.port)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            LOG.info("Shutting down")


if __name__ == "__main__":
    main()
