"""Image generation through OpenRouter's Image API (default model: meta/muse-image-2)."""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass

import httpx

from bloggy.core.secrets import get_key

OPENROUTER_IMAGES_URL = "https://openrouter.ai/api/v1/images"
DEFAULT_IMAGE_MODEL = "meta/muse-image-2"


class ImageError(RuntimeError):
    pass


@dataclass
class ImageResult:
    data: bytes
    media_type: str
    cost_usd: float
    model: str

    @property
    def extension(self) -> str:
        return {"image/jpeg": "jpg", "image/webp": "webp"}.get(self.media_type, "png")


class OpenRouterImageClient:
    """Text-to-image through OpenRouter. One request, one image, returned inline."""

    def __init__(
        self,
        api_key: str,
        *,
        client: httpx.Client | None = None,
        timeout: float = 180.0,
    ) -> None:
        self.api_key = api_key
        self._client = client
        self.timeout = timeout

    def generate(
        self,
        prompt: str,
        *,
        model: str = DEFAULT_IMAGE_MODEL,
        aspect_ratio: str = "16:9",
        resolution: str = "1K",
    ) -> ImageResult:
        prompt = (prompt or "").strip()
        if not prompt:
            raise ImageError("An image needs a prompt describing what to draw.")
        body = {
            "model": model,
            "prompt": prompt,
            "aspect_ratio": aspect_ratio,
            "resolution": resolution,
            "output_format": "png",
            "n": 1,
            "response_format": "b64_json",
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            # Generic client identity only; nothing about the user goes to OpenRouter.
            "X-Title": "Bloggy",
        }
        try:
            if self._client is not None:
                response = self._client.post(
                    OPENROUTER_IMAGES_URL, json=body, headers=headers, timeout=self.timeout
                )
            else:
                response = httpx.post(
                    OPENROUTER_IMAGES_URL, json=body, headers=headers, timeout=self.timeout
                )
        except httpx.HTTPError as exc:
            raise ImageError(f"Could not reach OpenRouter: {exc}") from exc
        if response.status_code >= 400:
            raise ImageError(_error_message(response))
        try:
            payload = response.json()
        except ValueError as exc:
            raise ImageError("OpenRouter returned something that is not JSON.") from exc
        items = payload.get("data") or []
        if not items:
            raise ImageError("OpenRouter returned no image for this prompt.")
        first = items[0] or {}
        encoded = first.get("b64_json") or ""
        if not encoded:
            url = first.get("url") or ""
            if not url:
                raise ImageError("OpenRouter returned an image without data.")
            data = self._download(url)
        else:
            if encoded.startswith("data:") and "," in encoded:
                encoded = encoded.split(",", 1)[1]
            try:
                data = base64.b64decode(encoded, validate=False)
            except (binascii.Error, ValueError) as exc:
                raise ImageError("OpenRouter returned image data that could not be read.") from exc
        if not data:
            raise ImageError("OpenRouter returned an empty image.")
        usage = payload.get("usage") or {}
        try:
            cost = float(usage.get("cost") or 0.0)
        except (TypeError, ValueError):
            cost = 0.0
        return ImageResult(
            data=data,
            media_type=str(first.get("media_type") or "image/png"),
            cost_usd=cost,
            model=model,
        )

    def _download(self, url: str) -> bytes:
        try:
            if self._client is not None:
                response = self._client.get(url, timeout=self.timeout)
            else:
                response = httpx.get(url, timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise ImageError(f"Could not download the generated image: {exc}") from exc
        if response.status_code >= 400:
            raise ImageError(f"Could not download the generated image ({response.status_code}).")
        return response.content


def _error_message(response: httpx.Response) -> str:
    detail = ""
    try:
        payload = response.json()
        error = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(error, dict):
            detail = str(error.get("message") or "")
        elif isinstance(error, str):
            detail = error
    except ValueError:
        detail = response.text[:300]
    if response.status_code == 401:
        return "OpenRouter rejected the API key. Check OPENROUTER_API_KEY in Connectors."
    if response.status_code == 402:
        return "OpenRouter says the account is out of credits for image generation."
    return f"OpenRouter image generation failed ({response.status_code}): {detail or 'no detail'}"


def get_image_client() -> OpenRouterImageClient:
    key = get_key("openrouter")
    if not key:
        raise ImageError(
            "Image generation needs an OpenRouter API key. Add OPENROUTER_API_KEY in "
            "Connectors or run `bloggy init --openrouter-api-key <key>`."
        )
    return OpenRouterImageClient(key)
