from types import MappingProxyType

CHAT = "CHAT"
COMMUNITY = "COMMUNITY"

MAX_CHAT_FILE_BYTES = 5_000_000
MAX_COMMUNITY_FILE_BYTES = 5_000_000
MAX_COMMUNITY_PHOTOS = 4

MAX_IMAGE_PIXELS = 16_000_000
MAX_IMAGE_DIMENSION = 4096

MAX_TOTAL_STORAGE_BYTES = 8_000_000_000

SIGNED_URL_TTL_SECONDS = 60

IMAGE_TYPES = MappingProxyType({
    ".jpg": ("JPEG", "image/jpeg"),
    ".jpeg": ("JPEG", "image/jpeg"),
    ".png": ("PNG", "image/png"),
    ".webp": ("WEBP", "image/webp"),
    ".gif": ("GIF", "image/gif"),
})

DOCUMENT_TYPES = MappingProxyType({
    ".pdf": "application/pdf",
    ".txt": "text/plain",
})

DOWNLOAD_WARNING = (
    "This attachment has not been scanned by DeCode's "
    "Centralized Malware Detection System. Basic file "
    "validation does not guarantee that a file is free "
    "from malware. Only download files from trusted "
    "users and scan them with your device's antivirus "
    "software before opening."
)
