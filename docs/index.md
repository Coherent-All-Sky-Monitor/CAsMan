# CAsMan Documentation

Welcome to the CAsMan (CASM Assembly Manager) documentation.

## Getting Started

- [Overview and Quick Start](main.md) - Start here for an introduction to CAsMan

- [Development Guide](development.md) - Comprehensive guide for developers

## Core Documentation

- [Database Documentation](database.md) - Complete database guide: schema, backup/sync, and maintenance

- [Antenna Module](antenna.md) - Antenna array management, baselines, and kernel mapping

- [Grid Coordinates](grid_coordinates.md) - Geographic coordinate management system

## Auto-Generated API Documentation

The following documentation is automatically generated from the source code:

- [Auto-Generated API Reference](auto-generated/api_reference.md) - Complete API reference from code analysis

- [Auto-Generated CLI Documentation](auto-generated/cli.md) - CLI commands extracted from code

- [Auto-Generated Assembly Package](auto-generated/assembly.md) - Assembly package API from source

- [Auto-Generated CLI Package](auto-generated/cli.md) - CLI package API from source  

- [Auto-Generated Config Package](auto-generated/config.md) - Config package API from source

- [Auto-Generated Database Package](auto-generated/database.md) - Database package API from source

- [Auto-Generated Parts Package](auto-generated/parts.md) - Parts package API from source

- [Auto-Generated Antenna Package](auto-generated/antenna.md) - Antenna package API from source

- [Auto-Generated Web Package](auto-generated/web.md) - Scanner and visualization pages from source

- [Auto-Generated Barcode Package](auto-generated/barcode.md) - Barcode package API from source

- [Auto-Generated Visualization Package](auto-generated/visualization.md) - Text chain viewer from source

*Note: Auto-generated docs are built from the Python docstrings by `docs/generate_docs.py`. The pre-commit hook rebuilds them on every commit that changes Python source (install it once per clone: `cp .github/hooks/pre-commit .git/hooks/pre-commit`).*
