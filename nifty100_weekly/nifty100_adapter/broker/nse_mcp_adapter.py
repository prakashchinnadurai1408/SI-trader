"""NSE MCP Broker Adapter for SI-Trader.

Connects to the NSE Market Data MCP server at
https://mcp.nseindia.in/cmmkt/mcp using the Model Context Protocol
(Streamable HTTP transport).

The adapter speaks MCP JSON-RPC 2.0 over HTTP:
- initialize  -> establish session, receive Mcp-Session-Id
- tools/list  -> discover available NSE data tools
- tools/call  -> invoke a specific NSE data tool (quotes, historical, etc.)

No broker credentials are required; the NSE MCP server provides public market
data. Order placement is not supported through this adapter (read-only market
data). Use the paper broker adapter for order simulation.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from ._init_ import (
    BrokerConfig, OrderRequest, OrderResponse, OrderType,
    ProductType, OrderStatus, BrokerAdapter, Position,
    Exchange, AssetClass,
)

logger = logging.getLogger(__name__)

MCP_PROTOCOL_VERSION = "2024-11-05"


class NSEMCAdapterError(Exception):
    """Raised when the NSE MCP adapter encounters an error."""
    pass


class NSEMCAdapter(BrokerAdapter):
    """NSE Market Data MCP adapter.

    Connects to https://mcp.nseindia.in/cmmkt/mcp and exposes NSE market data
    through the BrokerAdapter interface. Read-only: order placement is not
    supported through this adapter (read-only market data). Use the paper
    broker adapter for order simulation.
    """

    def __init__(self, config: BrokerConfig):
        super().__init__(config)
        self.base_url = (config.base_url or "https://mcp.nseindia.in/cmmkt/mcp").rstrip("/")
        self._session_id: Optional[str] = None
        self._available_tools: List[str] = []
        self._tool_map: Dict[str, Dict[str, Any]] = {}

    def _mcp_request(self, method: str, params: Optional[Dict[str, Any]] = None,
                     notification: bool = False) -> Optional[Dict[str, Any]]:
        """Send a JSON-RPC 2.0 request to the MCP server."""
        payload: Dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": None if notification else 1,
            "method": method,
        }
        if params is not None:
            payload["params"] = params

        headers: Dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id

        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base_url, data=body, headers=headers, method="POST"
        )

        try:
            with urllib.request.urlopen(req, timeout=self.config.api_timeout) as resp:
                # Capture session ID from response headers
                session_id = resp.headers.get("Mcp-Session-Id")
                if session_id and not self._session_id:
                    self._session_id = session_id
                    logger.debug("MCP session established: %s", session_id)

                raw = resp.read().decode("utf-8")

            # Parse SSE or plain JSON response
            if raw.startswith("data: "):
                raw = raw.split("data: ", 1)[1].strip()

            data = json.loads(raw)

            if "error" in data:
                err = data["error"]
                raise NSEMCAdapterError(
                    f"MCP error {err.get('code', '?')}: {err.get('message', 'unknown error')}"
                )

            return data.get("result")

        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            logger.error("MCP HTTP %s: %s", exc.code, body)
            raise NSEMCAdapterError(f"MCP HTTP {exc.code}: {body}") from exc
        except (urllib.error.URLError, OSError) as exc:
            logger.error("MCP connection error: %s", exc)
            raise NSEMCAdapterError(f"Could not reach NSE MCP server: {exc}") from exc
        except (json.JSONDecodeError, KeyError) as exc:
            logger.error("MCP response parse error: %s", exc)
            raise NSEMCAdapterError(f"MCP response parse error: {exc}") from exc

    def _initialize(self) -> None:
        """Initialize the MCP session and discover available tools."""
        result = self._mcp_request("initialize", {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "si-trader", "version": "1.0.0"},
        })

        # Send initialized notification
        self._mcp_request("notifications/initialized", notification=True)

        # Discover tools
        tools_result = self._mcp_request("tools/list")
        if tools_result and "tools" in tools_result:
            for tool in tools_result["tools"]:
                name = tool.get("name", "")
                self._available_tools.append(name)
                self._tool_map[name] = tool
            logger.info("Discovered %d MCP tools: %s",
                        len(self._available_tools), ", ".join(self._available_tools))

    def connect(self) -> bool:
        """Connect to the NSE MCP server."""
        try:
            self._initialize()
            self._connected = True
            self.account_id = "NSE_MCP"
            logger.info("NSE MCP adapter connected to %s", self.base_url)
            return True
        except Exception as exc:
            logger.error("NSE MCP connection error: %s", exc)
            self._connected = False
            return False

    def disconnect(self) -> None:
        """Disconnect from the MCP server."""
        self._connected = False
        self._session_id = None
        self._available_tools = []
        self._tool_map = {}
        self.account_id = None

    def is_connected(self) -> bool:
        return self._connected

    def place_order(self, order: OrderRequest) -> Optional[OrderResponse]:
        """NSE MCP is read-only market data; order placement is not supported."""
        logger.warning("NSE MCP adapter does not support order placement")
        return OrderResponse(
            order_id="", algo_id="", status=OrderStatus.REJECTED,
            error_message="NSE MCP adapter is read-only (market data only)",
        )

    def cancel_order(self, order_id: str) -> bool:
        """Order cancellation not supported (read-only)."""
        logger.warning("NSE MCP adapter does not support order cancellation")
        return False

    def get_positions(self) -> List[Position]:
        """Position tracking not supported (read-only market data)."""
        logger.warning("NSE MCP adapter does not provide position tracking")
        return []

    def get_quote(self, symbol: str) -> Dict[str, Any]:
        """Get a quote for a symbol via the MCP 'quote' tool if available."""
        if not self._connected:
            return {}
        try:
            result = self._mcp_request("tools/call", {
                "name": "quote",
                "arguments": {"symbol": symbol},
            })
            if result and "content" in result:
                content = result["content"]
                if isinstance(content, list) and len(content) > 0:
                    first = content[0]
                    if isinstance(first, dict) and "text" in first:
                        try:
                            return json.loads(first["text"])
                        except json.JSONDecodeError:
                            return {"raw": first["text"]}
            return {"result": result} if result else {}
        except NSEMCAdapterError as exc:
            logger.error("NSE MCP quote error for %s: %s", symbol, exc)
            return {"error": str(exc)}

    def get_historical_data(self, symbol: str, interval: str = "day",
                            from_date: str = "", to_date: str = "") -> List[Dict[str, Any]]:
        """Get historical data via the MCP 'historical' tool if available."""
        if not self._connected:
            return []
        try:
            result = self._mcp_request("tools/call", {
                "name": "historical",
                "arguments": {
                    "symbol": symbol,
                    "interval": interval,
                    "from_date": from_date,
                    "to_date": to_date,
                },
            })
            if result and "content" in result:
                content = result["content"]
                if isinstance(content, list) and len(content) > 0:
                    first = content[0]
                    if isinstance(first, dict) and "text" in first:
                        try:
                            data = json.loads(first["text"])
                            if isinstance(data, list):
                                return data
                            return [data] if isinstance(data, dict) else []
                        except json.JSONDecodeError:
                            return [{"raw": first["text"]}]
            return [{"result": result}] if result else []
        except NSEMCAdapterError as exc:
            logger.error("NSE MCP historical error for %s: %s", symbol, exc)
            return [{"error": str(exc)}]

    def get_margins(self) -> Optional[Dict[str, Any]]:
        """Margin data not available via MCP market data."""
        logger.warning("NSE MCP adapter does not provide margin data")
        return None

    def get_orders(self) -> List[Order]:
        """Order book not available (read-only)."""
        logger.warning("NSE MCP adapter does not provide order book data")
        return []

    def get_trades(self) -> List[Trade]:
        """Trade fills not available (read-only)."""
        logger.warning("NSE MCP adapter does not provide trade fill data")
        return []

    def list_tools(self) -> List[Dict[str, Any]]:
        """Return the list of discovered MCP tool definitions."""
        return list(self._tool_map.values())

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Call an arbitrary MCP tool by name."""
        if not self._connected:
            raise NSEMCAdapterError("MCP adapter not connected")
        return self._mcp_request("tools/call", {"name": name, "arguments": arguments})


__all__ = ["NSEMCAdapter", "NSEMCAdapterError"]
