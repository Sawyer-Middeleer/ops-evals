"""Pluggable tool-surface adapters (InterfacePack) and stdlib stdio MCP replicas."""

from .base import InterfaceBundle, InterfacePack
from .crm.pack import CrmPack
from .drive.pack import DrivePack
from .email.pack import EmailPack
from .local_files import LocalFilesPack

__all__ = ["CrmPack", "DrivePack", "EmailPack", "InterfaceBundle", "InterfacePack", "LocalFilesPack"]
