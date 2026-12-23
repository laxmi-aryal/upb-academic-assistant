from pydantic import BaseModel, ConfigDict, Field

MAX_QUESTION_LENGTH = 1000


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)


class CitationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    index: int
    title: str
    url: str
    source_type: str
    page_number: int | None = None


class ChatResponse(BaseModel):
    answer: str
    citations: list[CitationResponse]
