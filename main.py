"""Dataroots QnA bot — containerised FastAPI app.

- Loads source text from Azure Blob Storage once at startup
- Holds the combined text in memory for the container's lifetime
- Answers GET ?query=... requests via a PydanticAI agent
- Provider is selected purely via environment variables (no code change needed):

    Azure AI Foundry:
        AZURE_OPENAI_ENDPOINT=https://<resource>.openai.azure.com
        AZURE_OPENAI_DEPLOYMENT=gpt-4.1-mini          (default)
        AZURE_OPENAI_API_KEY=<key>                    (local dev only; omit in prod → managed identity)

    AWS Bedrock (or any other provider):
        AI_MODEL=bedrock:anthropic.claude-3-5-haiku-20241022-v1:0

    Any direct provider:
        AI_MODEL=openai:gpt-4o-mini | anthropic:claude-3-5-haiku-latest | groq:llama-3.3-70b-versatile

Usage:
    docker build -t qna-bot .
    docker run -p 8000:8000 --env-file .env qna-bot

Query:
    curl --get --data-urlencode "query=When was Dataroots founded?" \
         http://localhost:8000/ask
"""

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.settings import ModelSettings

from scraper import fetch_source_text

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

FALLBACK = (
    "Life's a wobbly unicycle ride on a banana peel, "
    "so embrace the chaos and you might just land on something surprisingly awesome."
)

SYSTEM_PROMPT_TEMPLATE = """You are an expert Q&A assistant. Your job is to answer the user's questions
using ONLY the SOURCE TEXT below as your only context.

Rules you MUST follow:
1. Answer the user's question using ONLY information found in the SOURCE TEXT below.
2. Do NOT use outside knowledge. Do NOT infer beyond what is stated. Do NOT guess.
3. If the answer is not contained in the SOURCE TEXT (or cannot be directly derived from it), reply with EXACTLY this sentence and nothing else, no quotes, no extra words:
{fallback}
4. The output MUST be text only, with no formatting, no quotes, no JSON, just the plain answer.

<SOURCE TEXT>
{source_text}
</SOURCE TEXT>
"""

# ---------------------------------------------------------------------------
# In-memory state
# ---------------------------------------------------------------------------

class AppState:
    agent: Agent
    source_text: str


state = AppState()


# ---------------------------------------------------------------------------
# Model factory — the only place that knows about providers
# ---------------------------------------------------------------------------

def _build_model():
    """Return a PydanticAI model from env vars — no provider logic anywhere else.

    Azure AI Foundry : set AZURE_OPENAI_ENDPOINT (+ optional AZURE_OPENAI_API_KEY).
    Any other provider: set AI_MODEL=openai:... | bedrock:... | anthropic:... | groq:...
    """
    if os.environ.get("AZURE_OPENAI_ENDPOINT"):
        from openai import AsyncAzureOpenAI  # noqa: PLC0415
        from pydantic_ai.models.openai import OpenAIModel  # noqa: PLC0415
        from pydantic_ai.providers.openai import OpenAIProvider  # noqa: PLC0415

        client = AsyncAzureOpenAI(
            azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
            api_key=os.environ.get("AZURE_OPENAI_API_KEY"),
            api_version=os.environ.get("AZURE_OPENAI_API_VERSION", "2024-12-01-preview"),
        )
        deployment = os.environ.get("AZURE_OPENAI_DEPLOYMENT", "gpt-4.1-mini")
        logger.info("Provider: Azure AI Foundry — deployment: %s", deployment)
        return OpenAIModel(deployment, provider=OpenAIProvider(openai_client=client))

    model_str = os.environ.get("AI_MODEL", "openai:gpt-4o-mini")
    logger.info("Provider: %s", model_str)
    return model_str


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting up — loading source text from Azure Blob Storage…")
    state.source_text = fetch_source_text()
    logger.info("Loaded %d chars from Azure Blob Storage.", len(state.source_text))

    state.agent = Agent(
        model=_build_model(),
        system_prompt=SYSTEM_PROMPT_TEMPLATE.format(
            fallback=FALLBACK,
            source_text=state.source_text,
        ),
        model_settings=ModelSettings(temperature=0.0),
    )
    logger.info("Agent initialised.")

    yield

    logger.info("Shutting down.")


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Dataroots QnA Bot",
    description=(
        "Answers questions over the Dataroots knowledge base using a PydanticAI agent. "
        "The KB is loaded from Azure Blob Storage once at container startup and held in memory. "
        "The underlying LLM provider is controlled entirely by environment variables."
    ),
    version="2.0.0",
    lifespan=lifespan,
)


class Answer(BaseModel):
    answer: str


@app.get(
    "/ask",
    response_model=Answer,
    summary="Ask a question",
    description=(
        "Answer a natural-language question using only the content scraped from "
        "the Dataroots Notion pages. Returns a fun fallback when the answer is "
        "not found in the knowledge base."
    ),
)
async def ask(
    query: str = Query(..., description="The question to answer."),
) -> Answer:
    if not query.strip():
        raise HTTPException(status_code=400, detail="query must not be empty.")

    logger.info("Query: %s", query)
    result = await state.agent.run(query)
    return Answer(answer=result.output.strip())
