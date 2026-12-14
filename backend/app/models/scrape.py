from pydantic import AnyHttpUrl, BaseModel


class Heading(BaseModel):
    level: int
    text: str


class Link(BaseModel):
    text: str
    url: str


class Image(BaseModel):
    url: str
    alt: str


class Blockquote(BaseModel):
    text: str
    cite: str = ""


class ListContent(BaseModel):
    ordered: bool
    items: list[str]


class TableContent(BaseModel):
    headers: list[str]
    rows: list[list[str]]


class ArticleMetadata(BaseModel):
    author: str = ""
    publication_date: str = ""


class ScrapeRequest(BaseModel):
    url: AnyHttpUrl
    render_javascript: bool = False


class ScrapeResponse(BaseModel):
    status: str
    url: AnyHttpUrl
    title: str
    meta_description: str
    headings: list[Heading]
    paragraphs: list[str]
    links: list[Link]
    images: list[Image]
    blockquotes: list[Blockquote]
    lists: list[ListContent]
    tables: list[TableContent]
    article_metadata: ArticleMetadata
    message: str
