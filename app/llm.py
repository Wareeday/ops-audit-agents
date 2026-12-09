"""LLM access. Works with vLLM, Ollama or anything OpenAI-compatible.

Local 8B/14B models are unreliable at native JSON/structured-output modes, so
`structured()` prompts for JSON, validates with Pydantic and retries with the
validation error fed back to the model.
"""
import json
import re
from typing import TypeVar

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ValidationError

from app.config import get_settings

T = TypeVar("T", bound=BaseModel)


def get_llm() -> ChatOpenAI:
    s = get_settings()
    return ChatOpenAI(
        base_url=s.llm_base_url,
        api_key=s.llm_api_key,
        model=s.llm_model,
        temperature=s.llm_temperature,
        timeout=180,
        max_retries=2,
    )


def _extract_json(text: str) -> str:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.S)
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if start != -1 and end > start else text


async def structured(llm, schema: type[T], system: str, user: str, retries: int = 2) -> T:
    schema_json = json.dumps(schema.model_json_schema())
    msgs = [
        SystemMessage(
            content=f"{system}\n\nReply with ONLY one JSON object that validates against this "
            f"JSON Schema. No prose, no markdown fences.\n{schema_json}"
        ),
        HumanMessage(content=user),
    ]
    last: Exception | None = None
    for _ in range(retries + 1):
        resp = await llm.ainvoke(msgs)
        try:
            return schema.model_validate_json(_extract_json(str(resp.content)))
        except (ValidationError, ValueError) as e:
            last = e
            msgs += [resp, HumanMessage(content=f"That was invalid: {e}\nReturn corrected JSON only.")]
    raise RuntimeError(f"LLM failed to produce valid {schema.__name__}: {last}")
