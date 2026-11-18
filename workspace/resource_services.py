"""
Backward-compatible imports for workspace resource services.

The implementation lives in workspace.services.resources.
"""

from .services.resources import (
    create_file_resource,
    create_link_resource,
    delete_project_resource,
    get_project_resource,
    get_project_resources,
)