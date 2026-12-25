"""Works out what a project needs. Owner: worker D. Other folders import only from here."""

from ..shapes import Project, ProjectSource
from .describe import read_description, read_site
from .github import FOUND_IN_CODE, read_github
from .net import ProjectNotReadable, check

__all__ = ["FOUND_IN_CODE", "ProjectNotReadable", "check_public_url", "read_project"]


async def read_project(source: ProjectSource) -> Project:
    """Read a GitHub link, a site or a description. Never clones or runs the project."""
    if source.kind == "github":
        return await read_github(source)
    if source.kind == "site":
        return await read_site(source)
    return read_description(source)


async def check_public_url(url: str) -> str:
    """Return the link if it is http(s) and every address it points to is public.

    Raises ProjectNotReadable otherwise. Use it for every link a person enters.
    """
    parsed, _ = await check(url)
    return str(parsed)
