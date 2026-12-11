"""Telehealth permission errors — consent gates fail closed before capture or transcription."""


class RecordingConsentError(PermissionError):
    pass
