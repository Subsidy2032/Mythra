"""Central registry of filesystem paths used by the server.

Every path the server needs should be defined here and imported from here,
so moving a file or directory only requires changing this one place.
Only add paths that code actually reads; Python modules are reached by import.
"""

from pathlib import Path

# Root of the server package (the directory containing this file).
SERVER_DIR = Path(__file__).resolve().parent

# Directories
CLIENTS_DIR = SERVER_DIR / "clients"
PROJECTS_DIR = SERVER_DIR / "data" / "projects"
