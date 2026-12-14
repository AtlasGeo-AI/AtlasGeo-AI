"""Confirmacion de acciones destructivas por elicitation MCP (con respaldo `confirm=True` explicito)."""

import logging
from mcp.server.fastmcp import Context


logger = logging.getLogger(__name__)


async def confirm_destructive(ctx: Context, message: str, confirm: bool = False) -> bool:
    """Ask the user to confirm a destructive operation via MCP elicitation.

    Falla CERRADO: si el cliente no soporta elicitation (p. ej. Claude Code) la operacion solo procede si el
    llamador paso `confirm=True` de forma explicita (el LLM debe haberlo pedido antes al usuario).

    Args:
        ctx:     FastMCP request context, used to send an interactive prompt.
        message: Human-readable description of the operation to confirm.
        confirm: Confirmacion explicita del llamador (solo cuenta si no hay elicitation).

    Returns:
        ``True`` si el usuario acepto (o, sin elicitation, `confirm=True`); ``False`` en otro caso.
    """
    try:
        response = await ctx.elicit(
            message=message,
            schema={
                "type": "object",
                "properties": {
                    "confirm": {
                        "type": "boolean",
                        "description": "Confirm this operation",
                    },
                },
                "required": ["confirm"],
            },
        )
        return response.action == "accept" and bool((response.data or {}).get("confirm"))
    except Exception:  # noqa: BLE001 - un cliente sin elicitation falla de formas distintas
        logger.info("Elicitation no disponible en el cliente: se exige confirm=True explicito")
        return confirm is True
