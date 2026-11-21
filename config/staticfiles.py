
from django.contrib.staticfiles.finders import FileSystemFinder


class DeCodeStaticFilesFinder(FileSystemFinder):
    """
    Exclude Tailwind source files from Django's static
    discovery and production static collection.

    Compiled CSS in static/css/ remains available.
    """

    EXCLUDED_PREFIXES = ("src/",)

    def find(self, path, find_all=False, **kwargs):
        normalized = str(path).replace("\\", "/")

        if normalized.startswith(self.EXCLUDED_PREFIXES):
            return []

        return super().find(
            path,
            find_all=find_all,
            **kwargs,
        )

    def list(self, ignore_patterns):
        patterns = list(ignore_patterns) + [
            "src",
            "src/*",
        ]

        yield from super().list(patterns)
