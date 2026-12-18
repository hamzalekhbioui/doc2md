"""Converters: one module per extraction backend, selected through the registry."""

from doc2md.converters.base import Converter, ConverterOutput
from doc2md.converters.registry import get_converter

__all__ = ["Converter", "ConverterOutput", "get_converter"]
