"""Hosted audio adapters. Every adapter uses official provider endpoints."""

from app.audio.providers.gemini import GeminiAudioProvider
from app.audio.providers.groq import GroqAudioProvider
from app.audio.providers.huggingface import HuggingFaceAudioProvider
from app.audio.providers.xai import XAIAudioProvider

__all__ = [
    "GeminiAudioProvider",
    "GroqAudioProvider",
    "HuggingFaceAudioProvider",
    "XAIAudioProvider",
]
