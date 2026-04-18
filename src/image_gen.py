"""
image_gen.py — fal.ai image generation + Pillow compositing.

Generates images for social media posts when no image URL is provided.
compose_image() adds a headline overlay and optional logo on top of the generated image.
"""

import os
from io import BytesIO

import fal_client
import requests


def generate_image(style_prompt: str, aspect_ratio: str = "1:1") -> str:
    """
    Generate an image using fal.ai and return its public URL.

    Args:
        style_prompt: Visual scene description (contextually generated per post).
        aspect_ratio:  "1:1" | "4:5" | "16:9" etc.

    Returns:
        Public URL string of the generated image.

    Raises:
        RuntimeError: if FAL_API_KEY is missing or the API call fails.
    """
    if not os.environ.get("FAL_API_KEY"):
        raise RuntimeError("FAL_API_KEY environment variable is not set")

    os.environ["FAL_KEY"] = os.environ["FAL_API_KEY"]  # fal_client reads FAL_KEY

    result = fal_client.run(
        "fal-ai/flux/dev",
        arguments={
            "prompt": style_prompt,
            "image_size": _aspect_to_size(aspect_ratio),
            "num_inference_steps": 28,
            "num_images": 1,
            "enable_safety_checker": True,
        },
    )

    images = result.get("images", [])
    if not images:
        raise RuntimeError("fal.ai returned no images")

    return images[0]["url"]


def compose_image(base_url: str, logo_path: str) -> bytes:
    """
    Download base image from fal.ai URL and composite with logo.

    Args:
        base_url: Public URL of the generated base image.
        logo_path: File path to logo PNG. Step is skipped if file doesn't exist.

    Returns:
        Composited image as PNG bytes.
    """
    from PIL import Image, ImageDraw

    # Download and open base image
    resp = requests.get(base_url, timeout=60)
    resp.raise_for_status()
    img = Image.open(BytesIO(resp.content)).convert("RGBA")
    width, height = img.size

    draw = ImageDraw.Draw(img)  # noqa: F841 — kept for potential future overlays
    padding = int(width * 0.03)

    # --- Logo (bottom-left, skip if missing) ---
    if logo_path and os.path.exists(logo_path):
        try:
            logo = Image.open(logo_path).convert("RGBA")
            logo_width = int(width * 0.15)
            logo_ratio = logo_width / logo.width
            logo_height = int(logo.height * logo_ratio)
            logo = logo.resize((logo_width, logo_height), Image.LANCZOS)
            logo_x = padding
            logo_y = height - logo_height - padding
            img.paste(logo, (logo_x, logo_y), logo)
        except Exception as exc:
            print(f"[image_gen] Warning: could not compose logo: {exc}")

    # Convert back to RGB for JPEG/PNG output
    final = img.convert("RGB")
    out = BytesIO()
    final.save(out, format="PNG")
    return out.getvalue()


def _aspect_to_size(aspect_ratio: str) -> str:
    """Map common aspect ratio strings to fal.ai size presets."""
    mapping = {
        "1:1": "square",
        "4:5": "portrait_4_3",
        "9:16": "portrait_16_9",
        "16:9": "landscape_16_9",
    }
    return mapping.get(aspect_ratio, "square")
