"""Speech recognition through an OpenAI-compatible /audio/transcriptions endpoint."""

from pathlib import Path

import httpx

from modules.llm.catalog.local.engines.audiocpp.audio_folder.installed_recognisers import (
    InstalledRecogniser,
)
from modules.llm.catalog.local.engines.audiocpp.manifest_fields import (
    TranscriptionDefaults,
)
from modules.llm.connections.key_headers import key_headers
from modules.llm.providers.protocols import TranscriptionUnavailableError

TRANSCRIBE_TIMEOUT = httpx.Timeout(120.0, connect=10.0)

REMOTE_TRANSCRIPTION_DEFAULTS = TranscriptionDefaults(
    origin="remote",
    sample_rate=16000,
    peak_mb=1,
    window_s=30,
    detects_language=True,
    languages=["zh", "en", "ja", "ko", "fr", "de", "es", "ru", "pt", "ar"],
)


def remote_recogniser(model_id: str) -> InstalledRecogniser:
    return InstalledRecogniser(
        model_id=model_id,
        entry=model_id,
        family="openai_compatible",
        path=Path(model_id),
        transcription=REMOTE_TRANSCRIPTION_DEFAULTS,
    )


class RemoteTranscriber:
    """Calls POST {base_url}/audio/transcriptions with 16 kHz mono WAV."""

    def __init__(
        self,
        base_url: str,
        api_key: str | None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._transport = transport

    async def is_loaded(self, model: str) -> bool:
        return True

    async def unload(self, model: str) -> None:
        return None

    async def transcribe(self, model: str, wav: bytes, language: str | None) -> str:
        data: dict[str, str] = {"model": model}
        if language:
            # Normalize BCP-47 tags (e.g. zh-CN -> zh) for Whisper-compatible servers.
            data["language"] = language.split("-")[0]
        try:
            async with httpx.AsyncClient(
                timeout=TRANSCRIBE_TIMEOUT,
                headers=key_headers(self._base_url, self._api_key),
                transport=self._transport,
            ) as client:
                reply = await client.post(
                    f"{self._base_url}/audio/transcriptions",
                    data=data,
                    files={"file": ("audio.wav", wav, "audio/wav")},
                )
        except httpx.HTTPError as error:
            raise TranscriptionUnavailableError(
                f"the speech server could not be reached: {error}"
            ) from error

        if reply.is_error:
            try:
                detail = str(reply.json()["error"]["message"])
            except (ValueError, KeyError, TypeError):
                detail = reply.text[:200] or f"HTTP {reply.status_code}"
            raise TranscriptionUnavailableError(detail)

        content_type = reply.headers.get("content-type", "")
        if "application/json" in content_type:
            return str(reply.json().get("text", ""))
        try:
            return str(reply.json().get("text", ""))
        except ValueError:
            return reply.text
