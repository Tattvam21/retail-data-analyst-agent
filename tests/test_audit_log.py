"""Test the online audit log without a real AWS account."""

import json

import boto3
from botocore.stub import ANY, Stubber

from src.agents import audit_log
from src.agents.audit_log import save_log

ENTRY = {"question": "How many orders?", "sql_tries": [{"sql": "SELECT 1", "error": None}],
         "answer": "", "rows": 1, "seconds": 3.5}


def pretend_table(monkeypatch):
    """A real AWS client, but its calls are checked and answered here on the laptop."""
    table = boto3.resource("dynamodb", region_name="ap-south-1", aws_access_key_id="test",
                           aws_secret_access_key="test").Table("audit")
    monkeypatch.setenv("AUDIT_TABLE", "audit")
    monkeypatch.setattr(audit_log, "get_table", lambda name: table)
    return Stubber(table.meta.client)


def test_entry_is_saved_in_the_table(monkeypatch, tmp_path):
    with pretend_table(monkeypatch) as aws:
        aws.add_response("put_item", {}, {"TableName": "audit", "Item": ANY})
        save_log(ENTRY, tmp_path / "log.jsonl")
        aws.assert_no_pending_responses()
    assert not (tmp_path / "log.jsonl").exists()


def test_entry_is_printed_when_the_table_does_not_work(monkeypatch, tmp_path, capsys):
    with pretend_table(monkeypatch) as aws:
        aws.add_client_error("put_item", "AccessDeniedException")
        save_log(ENTRY, tmp_path / "log.jsonl")  # Must not stop the answer.
    printed = capsys.readouterr().err
    assert "How many orders?" in printed and printed.startswith("APP_ERROR")


def test_entry_goes_to_the_file_on_a_laptop(monkeypatch, tmp_path):
    monkeypatch.delenv("AUDIT_TABLE", raising=False)
    save_log(ENTRY, tmp_path / "log.jsonl")
    assert json.loads((tmp_path / "log.jsonl").read_text())["question"] == "How many orders?"
