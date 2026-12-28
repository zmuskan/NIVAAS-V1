from typing import Annotated, Any, List, Optional

from pydantic import BaseModel, Field

# One locality or attribute name; the longest real name is about 30 characters.
Name = Annotated[str, Field(max_length=100)]


class ConversationState(BaseModel):
    """Conversation memory, returned by the server and echoed back by the client.

    The server is stateless: any instance can serve any turn. Treated as
    untrusted input. Locality names are re-resolved against the database,
    unknown names are dropped, and every field is bounded.
    """

    localities: List[Name] = Field(default_factory=list, max_length=5)
    intent: Optional[str] = Field(default=None, max_length=40)
    attributes: List[Name] = Field(default_factory=list, max_length=12)
    budget_min: Optional[float] = Field(default=None, ge=0, le=10_000_000)
    budget_max: Optional[float] = Field(default=None, ge=0, le=10_000_000)
    budget_qualitative: bool = False
    lifestyle: Optional[str] = Field(default=None, max_length=40)
    priority: Optional[str] = Field(default=None, max_length=40)
    work_area: Optional[str] = Field(default=None, max_length=60)
    discussed: List[Name] = Field(default_factory=list, max_length=12)
    turns: int = Field(default=0, ge=0, le=100)
    ranked: List[Name] = Field(default_factory=list, max_length=5)
    # Where ``ranked`` came from ("engine", "ranking" or "rent_filter"), and how many
    # engine results were already shown ("show me something else").
    ranked_source: Optional[str] = Field(default=None, max_length=20)
    shown: int = Field(default=0, ge=0, le=50)
    # Localities the user excluded; active until lifted. Re-resolved like ``localities``.
    excluded: List[Name] = Field(default_factory=list, max_length=10)
    # Requested BHK: listing-count evidence only, never a ranking input.
    bhk: Optional[int] = Field(default=None, ge=1, le=10)
    # The questionnaire's request (additive): checked against known values in nlu.trusted_state.
    priorities: List[Annotated[str, Field(max_length=20)]] = Field(default_factory=list, max_length=2)
    destination_id: Optional[str] = Field(default=None, max_length=60)
    destination_text: Optional[str] = Field(default=None, max_length=120)


class NivBotRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    locality_name: str = Field(default="", max_length=150)
    mode: str = Field(default="locality", max_length=20)
    compare_names: List[Name] = Field(default_factory=list, max_length=10)
    state: Optional[ConversationState] = None


class Citation(BaseModel):
    id: str
    kind: str
    group: str
    locality: Optional[str] = None
    field: str
    label: str
    value: Any = None
    display: str
    source: str
    source_label: str  # plain-language provenance for display
    as_of: Optional[str] = None
    note: Optional[str] = None


class NivBotResponse(BaseModel):
    answer: str
    intent: str
    rewritten_query: str
    localities: List[str]
    is_followup: bool
    citations: List[Citation]
    evidence: List[Citation]
    unavailable: List[str]
    grounded: bool
    provider: str
    model: Optional[str] = None
    fallback_reason: Optional[str] = None
    validation: dict
    state: ConversationState
    trace_id: str
    timings_ms: dict
    # Additive (v3): rag/presentation.py; a reformatting of `answer`, never new content.
    presentation: Optional[dict] = None
