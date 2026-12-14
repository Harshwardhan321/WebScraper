from fastapi import APIRouter

from app.models.scrape import ScrapeRequest, ScrapeResponse
from app.services.scraper import scrape_url, validate_url

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "webscraper-api"}


@router.post("/api/scrape", response_model=ScrapeResponse)
def scrape(request: ScrapeRequest) -> ScrapeResponse:
    url = str(request.url)
    validate_url(url)
    return scrape_url(url, render_javascript=request.render_javascript)
