"""Local LAN control for the Teckin 4-outlet + USB strip."""

from .socket_control import is_configured, set_switch, status

__all__ = ["is_configured", "status", "set_switch"]
