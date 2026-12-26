from pathlib import Path

from src.publishers.substack import render_substack_draft
from src.timeline import EditPlan

FRONTPORCH_PLAN = Path(__file__).resolve().parent.parent / "03_ready" / "frontporch_123a555e" / "edit_plan.json"


def _plan(*, newsletter: dict | None = None) -> EditPlan:
    pack = {
        "titles": ["The Independent Movement Is Real"],
        "captions": [
            "There is a growing desire for nonpartisan leadership.",
            "Recruit, systemize, and keep the pressure on.",
        ],
        "hashtags": ["IndependentMovement", "Nonpartisan", "PoliticalReform", "LocalElections"],
        "description": "A direct conversation on the growth of the independent movement.",
    }
    if newsletter is not None:
        pack["newsletter"] = newsletter
    return EditPlan.model_validate(
        {
            "keep_segments": [{"start": 0.0, "end": 4.0, "reason": "Hook"}],
            "vertical_clips": [
                {
                    "start": 0.0,
                    "end": 4.0,
                    "title": "The Independent Movement",
                    "hook": "The independent movement is real.",
                }
            ],
            "social_pack": pack,
        }
    )


def test_older_edit_plan_without_newsletter_still_validates():
    plan = EditPlan.model_validate_json(
        FRONTPORCH_PLAN.read_text(encoding="utf-8")
    )
    assert plan.social_pack.newsletter is None
    assert plan.social_pack.titles[0] == "The Independent Movement Is Real"


def test_fallback_draft_skips_raw_social_copy_dump():
    draft = render_substack_draft(
        _plan(),
        media_path=r"C:\dev\BablerMedia\BablerMedia\03_ready\frontporch_123a555e\frontporch_123a555e_HERO.mp4",
        job_slug="frontporch_123a555e",
    )
    assert draft.startswith("# The Independent Movement Is Real\n")
    assert "A direct conversation on the growth of the independent movement." in draft
    assert "## Post Notes / Highlights" in draft
    assert "* There is a growing desire for nonpartisan leadership." in draft
    assert "* The independent movement is real." in draft
    assert "**Media:** `frontporch_123a555e_HERO.mp4`" in draft
    assert "#IndependentMovement #Nonpartisan #PoliticalReform #LocalElections" in draft
    assert "# Social copy:" not in draft
    assert "## Titles" not in draft
    assert "C:\\dev\\" not in draft


def test_newsletter_draft_emits_synopsis_takeaways_and_pull_quotes():
    draft = render_substack_draft(
        _plan(
            newsletter={
                "synopsis": "We break down why local races are the proving ground for independent candidates.",
                "takeaways": [
                    "Recruit first: win by recruiting local candidates in 2027.",
                    "Shared data systems keep clean records for 2028.",
                ],
                "pull_quotes": [
                    {
                        "quote": "The front porch of every athletic institution is their athletic program.",
                        "start_sec": 0,
                        "context": "Opening thesis",
                    },
                    {
                        "quote": "They are scared and petrified of independence, 46% of US electorates.",
                        "start": 116,
                    },
                ],
            }
        ),
        media_path="frontporch_123a555e_HERO.mp4",
        job_slug="frontporch_123a555e",
    )
    assert draft.startswith("# The Independent Movement Is Real\n")
    assert "We break down why local races are the proving ground for independent candidates." in draft
    assert "## Key Takeaways" in draft
    assert "* Recruit first: win by recruiting local candidates in 2027." in draft
    assert "## Pull-Quotes" in draft
    assert '> "The front porch of every athletic institution is their athletic program." — `00:00`' in draft
    assert '> "They are scared and petrified of independence, 46% of US electorates." — `01:56`' in draft
    assert "**Media:** `frontporch_123a555e_HERO.mp4`" in draft
    assert "#IndependentMovement #Nonpartisan #PoliticalReform #LocalElections" in draft
    assert "# Social copy:" not in draft
    assert "## Post Notes / Highlights" not in draft
