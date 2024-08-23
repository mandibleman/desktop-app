import logging
import subprocess

from src.assets import resource_path

logger = logging.getLogger(__name__)

_git_sha = None
_git_release = None

APP_VERSION = "0.9.0"


def git_sha():
    """Return the git sha as a string"""
    global _git_sha
    if _git_sha is not None:
        return _git_sha

    try:
        with open(resource_path("git_sha.txt"), "r") as f:
            _git_sha = f.read().strip()
    except FileNotFoundError:
        try:
            _git_sha = (
                subprocess.check_output(["git", "rev-parse", "--short", "HEAD"]).decode("utf-8").strip()
            )
        except Exception as e:
            _git_sha = "unknown"
    return _git_sha


def git_release():
    """Return the git tag as a string"""
    global _git_release
    if _git_release is not None:
        return _git_release

    try:
        with open(resource_path("git_release.txt"), "r") as f:
            _git_release = f.read().strip()
    except FileNotFoundError:
        try:
            _git_release = (
                subprocess.check_output(["git", "describe", "--tags", "--match", "release/v*", "--dirty"])
                .decode("utf-8")
                .strip()
            )
        except Exception as e:
            logger.error(f"Error getting git release: {e}")
            _git_release = "unknown"

    return _git_release
