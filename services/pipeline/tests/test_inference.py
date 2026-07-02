from app.agents.inference import infer_content_type
from app.agents.templates import build_plan
from app.models import ContentType


def test_infers_clean_verticals():
    assert infer_content_type({"title": "Buy running shoes", "keywords": ["shop", "product"]}) \
        is ContentType.ECOMMERCE
    assert infer_content_type({"title": "Drain repair", "keywords": ["plumbing", "service"]}) \
        is ContentType.LOCAL_SERVICES
    assert infer_content_type({"title": "Algebra course", "keywords": ["course", "learn"]}) \
        is ContentType.EDUCATION


def test_defaults_to_generic():
    assert infer_content_type({"title": "Hello world"}) is ContentType.GENERIC


def test_build_plan_shapes_content_per_type():
    plan = build_plan(ContentType.ECOMMERCE, {"title": "Widgets", "keywords": ["shop"]})
    assert plan.cta.label == "Shop now"
    assert len(plan.sections) == 3
    assert plan.title == "Widgets"
