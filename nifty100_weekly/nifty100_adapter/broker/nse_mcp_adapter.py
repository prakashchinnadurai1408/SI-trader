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
from uuid import uuid4
from typing import Any, Dict, List, Optional

from ._init_ import (
    BrokerConfig, OrderRequest, OrderResponse, OrderType,
    ProductType, OrderStatus, BrokerAdapter, Position,
    Exchange, AssetClass, Order, Trade,
)

logger = logging.getLogger(__name__)

MCP_PROTOCOL_VERSION = "2025-03-26"
NSE_MCP_URL = "https://mcp.nseindia.in/cmmkt/mcp"


class NSEMCAdapterError(Exception):
    """Raised when the NSE MCP adapter encounters an error."""
    pass


class NSEMCAdapter(BrokerAdapter):
    """NSE Market Data MCP adapter.

    Connects to https://mcp.nseindia.in/cmmkt/mcp and exposes NSE market data
    through the BrokerAdapter interface. Read-only: order placement is not
    supported through this adapter. Use the paper broker adapter for order
    simulation.
    """

    def __init__(self, config: BrokerConfig):
        super().__init__(config)
        if config.base_url and not isinstance(config.base_url, str):
            raise ValueError("Provide an HTTPS NSE MCP URL.")
        self.base_url = (config.base_url or "https://mcp.nseindia.in/cmmkt/mcp").rstrip("/")
        if self.base_url != NSE_MCP_URL:
            raise ValueError("Use the official NSE MCP endpoint: " + NSE_MCP_URL)
        self._session_id: Optional[str] = None
        self.last_error = ""
        self._available_tools: List[str] = []
        self._tool_map: Dict[str, Dict[str, Any]] = {}

    def _mcp_request(self, method: str, params: Optional[Dict[str, Any]] = None,
                     notification: bool = False) -> Optional[Dict[str, Any]]:
        """Send a JSON-RPC 2.0 request to the MCP server."""
        payload: Dict[str, Any] = {
            "jsonrpc": "2.0",
            "method": method,
        }
        if not notification:
            payload["id"] = uuid4().hex
        if params is not None:
            payload["params"] = params

        headers: Dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        headers["MCP-Protocol-Version"] = MCP_PROTOCOL_VERSION

        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base_url, data=body, headers=headers, method="POST"
        )

        try:
            with urllib.request.urlopen(req, timeout=self.config.api_timeout) as resp:
                session_id = resp.headers.get("Mcp-Session-Id")
                if session_id and not self._session_id:
                    self._session_id = session_id
                    logger.debug("MCP session established: %s", session_id)

                if notification and resp.status == 202:
                    return None
                if resp.headers.get("Content-Type", "").split(";", 1)[0] == "text/event-stream":
                    data = None
                    event = []
                    consumed = 0
                    for line in resp:
                        consumed += len(line)
                        if consumed > 2_000_000:
                            raise NSEMCAdapterError("NSE MCP response exceeded the size limit")
                        line = line.decode("utf-8").rstrip("\r\n")
                        if line.startswith("data:"):
                            event.append(line[5:].lstrip(" "))
                        if not line and event:
                            message = json.loads("\n".join(event)); event = []
                            if isinstance(message, dict) and message.get("id") == payload.get("id"):
                                data = message
                                break
                    if data is None:
                        raise NSEMCAdapterError("NSE MCP stream ended without a matching response")
                else:
                    raw = resp.read(2_000_001)
                    if len(raw) > 2_000_000:
                        raise NSEMCAdapterError("NSE MCP response exceeded the size limit")
                    data = json.loads(raw)
            if not isinstance(data, dict) or data.get("id") != payload.get("id"):
                raise NSEMCAdapterError("NSE MCP returned an invalid response ID")

            if "error" in data:
                err = data["error"]
                if not isinstance(err, dict):
                    raise NSEMCAdapterError("NSE MCP returned an invalid error response")
                raise NSEMCAdapterError(
                    f"MCP error {err.get('code', '?')}: {str(err.get('message', 'unknown error'))[:200]}"
                )

            result = data.get("result")
            if not isinstance(result, dict):
                raise NSEMCAdapterError("NSE MCP returned no structured result")
            if result.get("isError"):
                raise NSEMCAdapterError("The NSE MCP tool reported a failure")
            return result

        except urllib.error.HTTPError as exc:
            exc.close()
            raise NSEMCAdapterError(f"NSE MCP returned HTTP {exc.code}. Check service availability and access requirements.") from None
        except (urllib.error.URLError, OSError) as exc:
            logger.error("MCP connection error: %s", exc)
            raise NSEMCAdapterError(f"Could not reach NSE MCP server: {exc}") from exc
        except (json.JSONDecodeError, KeyError, TypeError, UnicodeError) as exc:
            logger.error("MCP response parse error: %s", exc)
            raise NSEMCAdapterError(f"MCP response parse error: {exc}") from exc

    def _initialize(self) -> None:
        """Initialize the MCP session and discover available tools."""
        result = self._mcp_request("initialize", {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "si-trader", "version": "1.0.0"},
        })

        self._mcp_request("notifications/initialized", notification=True)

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
            self.disconnect()
            self.last_error = ""
            self._initialize()
            self._connected = True
            self.account_id = "NSE_MCP"
            logger.info("NSE MCP adapter connected to %s", self.base_url)
            return True
        except Exception as exc:
            logger.error("NSE MCP connection error: %s", exc)
            self.disconnect()
            self.last_error = str(exc)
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
            name = "cm_get_stock_quote" if "cm_get_stock_quote" in self._tool_map else "quote"
            result = self.call_tool(name, {"symbol": symbol})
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
            raise

    def get_historical_data(self, symbol: str, interval: str = "day",
                            from_date: str = "", to_date: str = "") -> List[Dict[str, Any]]:
        """Get historical data via the MCP 'historical' tool if available."""
        if not self._connected:
            return []
        if "historical" not in self._tool_map:
            raise ValueError("This NSE MCP service does not advertise a historical data tool. Use a configured historical-data connector.")
        try:
            result = self.call_tool("historical", {
                    "symbol": symbol,
                    "interval": interval,
                    "from_date": from_date,
                    "to_date": to_date,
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
            raise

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
        if name not in self._tool_map:
            raise ValueError("Choose a tool returned by NSE MCP tools/list.")
        return self._mcp_request("tools/call", {"name": name, "arguments": arguments})


__all__ = ["NSEMCAdapter", "NSEMCAdapterError"]
