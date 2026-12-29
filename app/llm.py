"""Model adapter for the landing-zone assistant. The factory itself needs no model: it is a workflow.

OfflineModel returns the matched handbook excerpt unchanged (deterministic). BedrockModel rewrites the
excerpt as a short answer with Bedrock Converse when FACTORY_MODEL_PROVIDER=bedrock. Not used in tests.
"""

from __future__ import annotations

from typing import Protocol

from app.config import Settings


class AnswerModel(Protocol):
    name: str

    def answer(self, question: str, excerpt: str) -> str: ...


class OfflineModel:
    name = "offline-excerpt-v1"

    def answer(self, question: str, excerpt: str) -> str:
        return excerpt


class BedrockModel:
    name = "bedrock"

    def __init__(self, settings: Settings) -> None:
        import boto3

        self._client = boto3.client("bedrock-runtime", region_name=settings.aws_region)
        self._model_id = settings.bedrock_model_id

    def answer(self, question: str, excerpt: str) -> str:
        prompt = f"Answer in one sentence using only this landing-zone note.\nNote: {excerpt}\nQuestion: {question}"
        resp = self._client.converse(modelId=self._model_id, messages=[{"role": "user", "content": [{"text": prompt}]}],
                                     inferenceConfig={"maxTokens": 120, "temperature": 0})
        return resp["output"]["message"]["content"][0]["text"].strip()


def build_model(settings: Settings) -> AnswerModel:
    return BedrockModel(settings) if settings.model_provider == "bedrock" else OfflineModel()
