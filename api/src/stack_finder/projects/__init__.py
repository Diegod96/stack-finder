"""Works out what a project needs. Owner: worker D. Other folders import only from here."""

from ..shapes import Project, ProjectSource


class ProjectNotReadable(Exception):
    """The link is private, missing, blocked or not allowed. The message is safe to show."""


async def read_project(source: ProjectSource) -> Project:
    """Read a GitHub link, a site or a description. Never clones or runs the project."""
    raise NotImplementedError


async def check_public_url(url: str) -> str:
    """Return the link if it is http(s) and every address it points to is public.

    Raises ProjectNotReadable otherwise. Use it for every link a person enters.
    """
    raise NotImplementedError
