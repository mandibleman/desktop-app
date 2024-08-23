import logging

logger = logging.getLogger(__name__)


APP_VERSION = "0.8.99"


def compare_versions(version1: str, version2: str) -> int:
    """Compare two semantic versions"""
    version1_parts = version1.split(".")
    version2_parts = version2.split(".")
    return 1 if version1_parts < version2_parts else -1 if version1_parts > version2_parts else 0
