import logging

logger = logging.getLogger(__name__)


def git_release() -> str:
    version = "0.0.0"
    try:
        git_release = open("build/git_release.txt").read().strip()
        print(f"Git release: {git_release}")
        version = git_release.split("-")[0].split("v")[1]
        print(f"Version: {version}")
    except Exception as e:
        print(f"Error capturing git version: {e}")
    return version


def compare_versions(version1: str, version2: str) -> int:
    """Compare two semantic versions"""
    version1_parts = version1.split(".")
    version2_parts = version2.split(".")
    return 1 if version1_parts < version2_parts else -1 if version1_parts > version2_parts else 0
