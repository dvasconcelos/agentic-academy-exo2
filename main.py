"""Dataroots QnA bot — containerised FastAPI app.

- Loads source text from Azure Blob Storage once at startup
- Holds the combined text in memory for the container's lifetime
- Answers GET ?query=... requests via Gemini
- Returns a fixed fallback when the answer is not in the source text

Usage:
    docker build -t qna-bot .
    docker run -p 8000:8000 \
        -e GEMINI_API_KEY=<key> \
        -e AZURE_STORAGE_CONNECTION_STRING=<conn_str> \
        qna-bot

Query:
    curl --get --data-urlencode "query=When was Dataroots founded?" \
         http://localhost:8000/ask
"""

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from google import genai
from google.genai import types
from pydantic import BaseModel

from scraper import fetch_source_text

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

FALLBACK = (
    "Life's a wobbly unicycle ride on a banana peel, "
    "so embrace the chaos and you might just land on something surprisingly awesome. 🍌"
)

SYSTEM_INSTRUCTION_TEMPLATE = """You are an expert Q&A assistant. Your job is to answer the user's questions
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
# In-memory state (populated once at startup, kept for the container lifetime)
# ---------------------------------------------------------------------------

class AppState:
    gemini_client: genai.Client
    source_text: str


state = AppState()


# ---------------------------------------------------------------------------
# Lifespan — replaces @modal.enter()
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load content from Azure Blob Storage and initialise the Gemini client at startup."""
    logger.info("Starting up — loading source text from Azure Blob Storage…")
    state.source_text = fetch_source_text()
    logger.info("Loaded %d chars from Azure Blob Storage.", len(state.source_text))

    state.gemini_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    logger.info("Gemini client initialised.")

    yield  # container is now ready to serve requests

    logger.info("Shutting down.")


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Dataroots QnA Bot",
    description=(
        "Answers questions over the Dataroots knowledge base using Gemini. "
        "The KB is loaded from Azure Blob Storage once at container startup and held in memory."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


class Answer(BaseModel):
    """The bot's reply — identical shape to the original Modal dataclass."""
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
def ask(
    query: str = Query(..., description="The question to answer."),
) -> Answer:
    if not query.strip():
        raise HTTPException(status_code=400, detail="query must not be empty.")

    logger.info("Query: %s", query)

    response = state.gemini_client.models.generate_content(
        model="gemini-2.5-flash-lite",
        contents=query,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION_TEMPLATE.format(
                fallback=FALLBACK,
                source_text=state.source_text,
            ),
            temperature=0.0,
            top_k=1,
            top_p=1.0,
        ),
    )
    return Answer(answer=(response.text or "").strip())
