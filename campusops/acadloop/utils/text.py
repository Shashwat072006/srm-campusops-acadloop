"""
Text utilities shared across AcadLoop services.
"""
import re


class TextUtils:
    @staticmethod
    def clean(text: str) -> str:
        """Strip whitespace, remove extra spaces, and normalize text."""
        if not text:
            return ""
        text = re.sub(r'\s+', ' ', text)
        return text.strip()
