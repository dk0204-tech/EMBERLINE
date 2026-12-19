"""Small regression checks for Phase 10.4 task classification additions."""

from app.services.task_classification import TaskType, classify_task


def test_data_analysis_and_long_form_writing_are_classified() -> None:
    data = classify_task("Analyze this CSV dataset for monthly trends")
    assert TaskType.DATA_ANALYSIS in data.types
    writing = classify_task("Write a long-form article about backups")
    assert TaskType.LONG_FORM_WRITING in writing.types


def test_comprehensive_document_summary_is_document_summarisation() -> None:
    profile = classify_task(
        "Give a comprehensive summary of all sections of the entire document",
        has_documents=True,
    )
    assert TaskType.DOCUMENT_SUMMARISATION in profile.types
