from io import BytesIO, UnsupportedOperation

from django.core.files.uploadedfile import UploadedFile


class ReadOnlyUploadStream(BytesIO):
    def __init__(self, content):
        if not isinstance(content, bytes):
            raise TypeError("Immutable bytes required.")

        if getattr(self, "_initialized", False):
            raise UnsupportedOperation("Reinitialization prohibited.")

        super().__init__(content)
        self._initialized = True

    def writable(self):
        return False

    def write(self, data):
        raise UnsupportedOperation("Verified content is read-only.")

    def writelines(self, lines):
        raise UnsupportedOperation("Verified content is read-only.")

    def truncate(self, size=None):
        raise UnsupportedOperation("Verified content is read-only.")

    def getbuffer(self):
        return memoryview(self.getvalue())

    def __setstate__(self, state):
        raise UnsupportedOperation("State replacement prohibited.")


class VerifiedUploadedFile(UploadedFile):
    def __init__(
        self,
        *,
        content,
        name,
        content_type=None,
        charset=None,
    ):
        super().__init__(
            file=ReadOnlyUploadStream(content),
            name=name,
            content_type=content_type,
            size=len(content),
            charset=charset,
        )

    def open(self, mode=None):
        if mode not in (None, "r", "rb"):
            raise UnsupportedOperation("Read-only access required.")

        return super().open(mode=mode)
