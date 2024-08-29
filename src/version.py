import logging
import os

from src.assets import resource_path

logger = logging.getLogger(__name__)


def find_git_release_file(start_path: str) -> str:
    current_path = start_path
    while True:
        # Check in the current directory
        file_path = os.path.join(current_path, "git_release.txt")
        if os.path.exists(file_path):
            return file_path

        # Check in the build/ subdirectory
        build_file_path = os.path.join(current_path, "build", "git_release.txt")
        if os.path.exists(build_file_path):
            return build_file_path

        # Move to the parent directory
        parent_path = os.path.dirname(current_path)
        if parent_path == current_path:  # Reached root directory
            return ""
        current_path = parent_path


def git_release() -> str:
    version = "0.0.0"
    try:
        initial_path = resource_path("git_release.txt")
        git_release_path = find_git_release_file(os.path.dirname(initial_path))
        if not git_release_path:
            raise FileNotFoundError("git_release.txt not found in any parent directory")

        with open(git_release_path, "r") as f:
            git_release = f.read().strip()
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
