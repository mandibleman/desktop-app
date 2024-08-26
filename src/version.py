import logging

from src.assets import resource_path

logger = logging.getLogger(__name__)


def git_release() -> str:
    version = "0.0.0"
    try:
        git_release = open(resource_path("git_release.txt")).read().strip()
    except Exception as e:
        try:
            git_release = open(resource_path("../build/git_release.txt")).read().strip()
        except Exception as e:
            logger.error(f"Error capturing git version: {e}")
            return version

    try:
        logger.debug(f"Git release: {git_release}")
        version = git_release.split("-")[0].split("v")[1]
        logger.debug(f"Version: {version}")
    except Exception as e:
        logger.error(f"Error capturing git version: {e}")
    return version


def compare_versions(version1: str, version2: str) -> int:
    """Compare two semantic versions"""
    version1_parts = version1.split(".")
    version2_parts = version2.split(".")
    return 1 if version1_parts < version2_parts else -1 if version1_parts > version2_parts else 0
