"""Task classification and taxonomy for the Emberline orchestration engine.

Provides a well-defined task taxonomy and classification logic based on
the prompt content. Uses lightweight, transparent heuristics only — no
claims of accurate semantic classification.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class TaskCategory(Enum):
    """Broad categories of tasks the orchestration engine supports."""
    GENERAL = "general"
    TECHNICAL = "technical"
    REASONING = "reasoning"
    KNOWLEDGE = "knowledge"
    MODAL = "modal"


class TaskType(Enum):
    """Specific task types within categories."""
    # General
    GENERAL_CONVERSATION = "general-conversation"
    QUESTION_ANSWERING = "question-answering"
    CREATIVE_WRITING = "creative-writing"
    EXPLANATION = "explanation"

    # Technical
    CODE_GENERATION = "code-generation"
    CODE_DEBUGGING = "code-debugging"
    CODE_EXPLANATION = "code-explanation"
    SOFTWARE_ARCHITECTURE = "software-architecture"
    TECHNICAL_DOCUMENTATION = "technical-documentation"

    # Reasoning
    MATHEMATICS = "mathematics"
    LOGICAL_REASONING = "logical-reasoning"
    ANALYTICAL_PROBLEM_SOLVING = "analytical-problem-solving"
    MULTI_STEP_REASONING = "multi-step-reasoning"

    # Knowledge
    SUMMARISATION = "summarisation"
    LONG_DOCUMENT_ANALYSIS = "long-document-analysis"
    INFORMATION_EXTRACTION = "information-extraction"
    RESEARCH_ASSISTANCE = "research-assistance"

    # Knowledge extended (Phase 10)
    TRANSLATION = "translation"
    DOCUMENT_QUESTION_ANSWERING = "document-question-answering"
    DOCUMENT_SUMMARISATION = "document-summarisation"
    DATA_ANALYSIS = "data-analysis"
    LONG_FORM_WRITING = "long-form-writing"
    # Phase 11.3 live web intelligence
    WEB_RESEARCH = "web-research"

    # Modal
    IMAGE_UNDERSTANDING = "image-understanding"
    IMAGE_GENERATION = "image-generation"
    AUDIO_TRANSCRIPTION = "audio-transcription"
    SPEECH_GENERATION = "speech-generation"


@dataclass
class TaskProfile:
    """Profile of a classified task with its category and types."""
    category: TaskCategory
    types: tuple[TaskType, ...] = field(default_factory=tuple)
    description: str = ""

    def includes(self, task_type: TaskType) -> bool:
        return task_type in self.types

    def any_of(self, other: "TaskProfile") -> bool:
        return any(t in self.types for t in other.types)


# Lightweight keyword-based classification.
# These mappings are explicit and transparent — no semantic inference.
_GENERAL_KEYWORDS = {
    TaskType.GENERAL_CONVERSATION: {"hello", "hi", "hey", "how are you", "thanks"},
    TaskType.QUESTION_ANSWERING: {"what is", "who is", "explain", "define", "how does"},
    TaskType.CREATIVE_WRITING: {"story", "poem", "write", "creative", "imagine"},
    TaskType.EXPLANATION: {"why", "how does", "describe", "compare"},
}

_TECHNICAL_KEYWORDS = {
    TaskType.CODE_GENERATION: {"code", "function", "class", "def ", "print(", "implement"},
    TaskType.CODE_DEBUGGING: {"debug", "error", "fix", "bug", "traceback", "exception"},
    TaskType.CODE_EXPLANATION: {"explain this code", "how does this work", "readability"},
    TaskType.SOFTWARE_ARCHITECTURE: {"architecture", "design", "pattern", "system design"},
    TaskType.TECHNICAL_DOCUMENTATION: {"documentation"},
}

_REASONING_KEYWORDS = {
    TaskType.MATHEMATICS: {"+", "-", "*", "/", "=", "solve", "calculate", "math"},
    TaskType.LOGICAL_REASONING: {"because", "therefore", "implies", "if then", "iff"},
    TaskType.ANALYTICAL_PROBLEM_SOLVING: {"analyze", "evaluate", "critique", "assess"},
    TaskType.MULTI_STEP_REASONING: {"first", "then", "step", "process", "workflow"},
}

_KNOWLEDGE_KEYWORDS = {
    TaskType.SUMMARISATION: {"summarize", "summary", "tl;dr", "condense"},
    TaskType.LONG_DOCUMENT_ANALYSIS: {"analyze this document", "long text", "full article", "entire document", "all sections"},
    TaskType.INFORMATION_EXTRACTION: {"extract", "find", "pull out", "key points"},
    TaskType.RESEARCH_ASSISTANCE: {"research", "references", "citations", "sources"},
    TaskType.DATA_ANALYSIS: {"dataset", "csv", "spreadsheet", "analyze data", "data analysis", "statistics"},
    TaskType.LONG_FORM_WRITING: {"long-form", "article", "essay", "report", "whitepaper"},
}

_MODAL_KEYWORDS = {
    TaskType.IMAGE_UNDERSTANDING: {"image", "picture", "photo", "visual", "see this"},
    TaskType.IMAGE_GENERATION: {"draw", "create an image", "generate", "make an image"},
}


# ---------------------------------------------------------------------------
# Phase 11.3 web-search intent and freshness detection
# ---------------------------------------------------------------------------

_EXPLICIT_SEARCH_PHRASES = (
    "search the web",
    "search online",
    "search the internet",
    "web search",
    "browse the web",
    "look up online",
    "look it up online",
    "find online",
    "google it",
    "search for latest",
)
_NEWS_TERMS = ("news", "headlines", "breaking news", "current events", "today's news", "latest headlines")
_TEMPORAL_TERMS = (
    "latest",
    "current",
    "currently",
    "recent",
    "recently",
    "today",
    "tonight",
    "this week",
    "this month",
    "this year",
    "right now",
    "up to date",
    "up-to-date",
    "newest",
    "breaking",
    "just released",
    "new release",
    "new version",
)
_CURRENT_FACT_TERMS = (
    "stock price",
    "share price",
    "exchange rate",
    "crypto price",
    "bitcoin price",
    "gold price",
    "weather",
    "who won",
    "release date",
    "launch date",
    "release schedule",
    "changelog",
    "current price",
    "price of",
    "prices of",
    "product specifications",
    "current policies",
    "current regulations",
    "recent research",
    "latest research",
    "recent paper",
    "latest papers",
    "recent documentation",
    "latest documentation",
    "current documentation",
    "recent software documentation",
    "current company",
    "company information",
    "latest developments",
    "current technology",
    "technology releases",
    "software releases",
)
_YEAR_TERMS = ("2025", "2026", "2027")


@dataclass(frozen=True)
class WebSearchIntent:
    """Result of lightweight web-search intent detection."""

    needed: bool = False
    news: bool = False
    freshness: str = "any"
    reasons: tuple[str, ...] = ()


def _contains_term(lowered: str, term: str) -> bool:
    if term.isalnum() or " " in term:
        return term in lowered
    return term in lowered


def detect_freshness(text: str) -> str:
    """Map explicit time wording to a supported freshness range."""
    lowered = (text or "").lower()
    if any(term in lowered for term in ("last 24 hours", "past 24 hours", "today", "tonight", "yesterday")):
        return "day"
    if any(term in lowered for term in ("last 7 days", "past week", "this week", "last week")):
        return "week"
    if any(term in lowered for term in ("last 30 days", "past month", "this month", "last month")):
        return "month"
    if any(term in lowered for term in ("last year", "this year", "past year")):
        return "year"
    return "any"


def is_news_query(text: str) -> bool:
    lowered = (text or "").lower()
    return any(term in lowered for term in _NEWS_TERMS)


def detect_web_search_intent(text: str) -> WebSearchIntent:
    """Detect a genuine need for current external information.

    Ordinary conversation, coding, static facts and Emberline identity
    questions do not trigger a web search. Explicit search requests, news
    queries and freshness/current-fact wording do.
    """
    lowered = " ".join((text or "").lower().split())
    if not lowered:
        return WebSearchIntent()
    reasons: list[str] = []
    if any(term in lowered for term in _EXPLICIT_SEARCH_PHRASES):
        reasons.append("explicit_search_request")
    news = is_news_query(lowered)
    if news:
        reasons.append("news") 
    if any(term in lowered for term in _TEMPORAL_TERMS):
        reasons.append("freshness") 
    if any(term in lowered for term in _CURRENT_FACT_TERMS):
        reasons.append("current_fact") 
    if any(term in lowered for term in _YEAR_TERMS) and any(
        term in lowered for term in ("latest", "current", "recent", "new", "release")
    ):
        reasons.append("dated_freshness") 
    needed = bool(reasons)
    freshness = detect_freshness(lowered)
    if news and freshness == "any":
        freshness = "week"
    return WebSearchIntent(
        needed=needed,
        news=news,
        freshness=freshness,
        reasons=tuple(dict.fromkeys(reasons)),
    )


def classify_task(
    prompt: str,
    *,
    has_images: bool = False,
    has_documents: bool = False,
    has_audio: bool = False,
    output_modality: str = "text",
) -> TaskProfile:
    """Classify a prompt into a TaskProfile using explicit keyword matching.

    This is a best-effort, transparent heuristic — it does not perform
    semantic inference and does not claim accurate classification.
    Unknown or unmatched prompts return a general profile. Attached
    modalities are explicit inputs, not guesses from prompt wording.
    """
    if not prompt:
        types: list[TaskType] = []
        if has_images:
            types.append(TaskType.IMAGE_UNDERSTANDING)
        if has_documents:
            types.append(TaskType.DOCUMENT_QUESTION_ANSWERING)
        if has_audio:
            types.append(TaskType.AUDIO_TRANSCRIPTION)
        if output_modality == "image":
            types.append(TaskType.IMAGE_GENERATION)
        if output_modality == "audio":
            types.append(TaskType.SPEECH_GENERATION)
        return TaskProfile(category=TaskCategory.GENERAL, types=tuple(types))

    lowered = prompt.lower().strip()

    # Score each category by keyword matches
    scores: dict[TaskCategory, int] = {c: 0 for c in TaskCategory}

    # General keywords
    for task_type, keywords in _GENERAL_KEYWORDS.items():
        for kw in keywords:
            if kw in lowered:
                scores[TaskCategory.GENERAL] += 1

    # Technical keywords
    for task_type, keywords in _TECHNICAL_KEYWORDS.items():
        for kw in keywords:
            if kw in lowered:
                scores[TaskCategory.TECHNICAL] += 1

    # Reasoning keywords
    for task_type, keywords in _REASONING_KEYWORDS.items():
        for kw in keywords:
            if kw in lowered:
                scores[TaskCategory.REASONING] += 1

    # Knowledge keywords
    for task_type, keywords in _KNOWLEDGE_KEYWORDS.items():
        for kw in keywords:
            if kw in lowered:
                scores[TaskCategory.KNOWLEDGE] += 1

    # Modal keywords (only if image-related terms present)
    has_image = any(word in lowered for word in {"image", "picture", "photo", "see", "visual"})
    if has_image:
        for task_type, keywords in _MODAL_KEYWORDS.items():
            for kw in keywords:
                if kw in lowered:
                    scores[TaskCategory.MODAL] += 1

    # Select the highest-scoring category; tie-break to GENERAL
    best = max(scores, key=lambda c: scores[c])
    web_intent = detect_web_search_intent(prompt)
    if scores[best] == 0:
        if web_intent.needed:
            # Phase 11.3: current-information requests are research tasks.
            return TaskProfile(
                category=TaskCategory.KNOWLEDGE,
                types=(TaskType.WEB_RESEARCH,),
                description="Detected a request for current web information",
            )
        # No keywords matched — return general
        return TaskProfile(category=TaskCategory.GENERAL)

    # Build the type list from matched keywords
    types: list[TaskType] = []

    if scores[TaskCategory.GENERAL] > 0:
        types.append(TaskType.GENERAL_CONVERSATION)
    if scores[TaskCategory.TECHNICAL] > 0:
        types.append(TaskType.CODE_GENERATION)
    if scores[TaskCategory.REASONING] > 0:
        types.append(TaskType.MATHEMATICS)
    if scores[TaskCategory.KNOWLEDGE] > 0:
        types.append(TaskType.SUMMARISATION)
    if scores[TaskCategory.MODAL] > 0 and has_image:
        types.append(TaskType.IMAGE_UNDERSTANDING)

    # Phase 10 explicit modality/task signals. These are only added when the
    # corresponding modality is actually attached or requested.
    lowered_words = {"translate", "translation"}
    if any(word in lowered for word in lowered_words):
        if TaskType.TRANSLATION not in types:
            types.append(TaskType.TRANSLATION)
    if any(term in lowered for term in ("dataset", "csv", "spreadsheet", "data analysis", "analyze data")):
        if TaskType.DATA_ANALYSIS not in types:
            types.append(TaskType.DATA_ANALYSIS)
    if any(term in lowered for term in ("long-form", "write an article", "write an essay", "blog post")):
        if TaskType.LONG_FORM_WRITING not in types:
            types.append(TaskType.LONG_FORM_WRITING)
    if has_documents:
        summary_terms = {
            "summarize", "summary", "tl;dr", "condense", "key points",
            "comprehensive", "entire document", "all sections", "whole document",
        }
        if any(term in lowered for term in summary_terms):
            types.append(TaskType.DOCUMENT_SUMMARISATION)
        types.append(TaskType.DOCUMENT_QUESTION_ANSWERING)
    if has_images and TaskType.IMAGE_UNDERSTANDING not in types:
        types.append(TaskType.IMAGE_UNDERSTANDING)
    if has_audio:
        types.append(TaskType.AUDIO_TRANSCRIPTION)
    if output_modality == "image":
        types.append(TaskType.IMAGE_GENERATION)
    if output_modality == "audio":
        types.append(TaskType.SPEECH_GENERATION)
    if web_intent.needed and TaskType.WEB_RESEARCH not in types:
        types.append(TaskType.WEB_RESEARCH)

    # Deduplicate while preserving order.
    types = list(dict.fromkeys(types))

    description = (
        f"Classified as {best.value} ({scores[best]} keyword match{'es' if scores[best] != 1 else ''})"
        if scores[best] > 0
        else ""
    )

    return TaskProfile(
        category=best,
        types=tuple(types) if types else (TaskType.GENERAL_CONVERSATION,),
        description=description,
    )


def task_description(task_type: TaskType) -> str:
    """Return a short human-readable description for a task type."""
    descriptions: dict[TaskType, str] = {
        TaskType.GENERAL_CONVERSATION: "General conversation and chat",
        TaskType.QUESTION_ANSWERING: "Answer questions about facts or concepts",
        TaskType.CREATIVE_WRITING: "Stories, poems, and creative content",
        TaskType.EXPLANATION: "Explain concepts, ideas, or how things work",

        TaskType.CODE_GENERATION: "Write or complete code",
        TaskType.CODE_DEBUGGING: "Find and fix bugs in code",
        TaskType.CODE_EXPLANATION: "Explain what code does",
        TaskType.SOFTWARE_ARCHITECTURE: "Design system architecture",
        TaskType.TECHNICAL_DOCUMENTATION: "Write technical documentation",

        TaskType.MATHEMATICS: "Solve mathematical problems",
        TaskType.LOGICAL_REASONING: "Logical deduction and reasoning",
        TaskType.ANALYTICAL_PROBLEM_SOLVING: "Analytical problem-solving",
        TaskType.MULTI_STEP_REASONING: "Multi-step reasoning tasks",

        TaskType.SUMMARISATION: "Summarize long text or documents",
        TaskType.LONG_DOCUMENT_ANALYSIS: "Analyze long documents",
        TaskType.INFORMATION_EXTRACTION: "Extract key information from text",
        TaskType.RESEARCH_ASSISTANCE: "Assist with research and sources",

        TaskType.TRANSLATION: "Translate text between languages",
        TaskType.DOCUMENT_QUESTION_ANSWERING: "Answer questions using document context",
        TaskType.DOCUMENT_SUMMARISATION: "Summarize uploaded documents",
        TaskType.DATA_ANALYSIS: "Interpret tables, datasets and structured data",
        TaskType.LONG_FORM_WRITING: "Write long-form structured content with a larger output budget",
        TaskType.WEB_RESEARCH: "Research current public information with live web sources",

        TaskType.IMAGE_UNDERSTANDING: "Describe or analyze images",
        TaskType.IMAGE_GENERATION: "Generate or create images",
        TaskType.AUDIO_TRANSCRIPTION: "Transcribe audio to text",
        TaskType.SPEECH_GENERATION: "Generate speech audio from text",
    }
    return descriptions.get(task_type, "Task")


# Explicit task selection — users can override the suggestion.
# This is not a replacement for sending the prompt to another model;
# it simply records the user's intent.
class ExplicitTaskSelection:
    """Wrapper to represent an explicitly selected task, overriding classification."""

    def __init__(self, task_profile: TaskProfile, source: str = "user"):
        self.task_profile = task_profile
        self.source = source  # "user" or "system"

    def profile(self) -> TaskProfile:
        return self.task_profile